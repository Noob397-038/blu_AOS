"""Google Chrome in Blu AOS (Siam, 8 Nov 2026: "use main chrome for now, will change later").

Google refuses to sign in from Blu AOS's own browser (QtWebEngine: "this browser or app may not be secure"), and Blu
must join Google Meet with its own Google account. So for now the Browser is Google Chrome, in a Blu AOS window, and
Blu's online meetings are joined in a Chrome of Blu's own:

    the admin's Chrome  ~/.local/share/bluaos/chrome/admin   the dock's Browser
    Blu's Chrome        ~/.local/share/bluaos/chrome/blu     Blu's Google account (signed in once by the admin, by
                                                              hand, from Settings › Accounts); Meet is joined here

Each runs as its own Chrome (its own profile folder) with an X class of its own (`bluchrome-admin`, `bluchrome-blu`), by
which the shell finds its window and holds it in a Blu AOS window (bluaos/system/xwindows.py), as it does an app's.

Blu's Chrome is driven the way the Browser's Agent mode drove its tab (bluaos/meetpage.py's fixed steps): over the
DevTools protocol on a pipe (--remote-debugging-pipe: file descriptors 3 and 4; nothing listens on the network, so
nothing else on the computer can drive it). `ChromeAgent.open(url)` and `ChromeAgent.run(script, callback)` are the two
things MeetDriver needs.

Chrome is Google's (its own terms); it is in the image for OceanBlu's own use. It is not Blu AOS's code.
"""

import json
import os
import shutil
import subprocess
import threading
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal

PROFILES = ("admin", "blu")
BINARIES = ("/opt/google/chrome/chrome", "/usr/bin/google-chrome-stable", "/usr/bin/google-chrome")
CALL_TIMEOUT_S = 20.0
FLAGS = [
    "--no-first-run", "--no-default-browser-check", "--disable-default-apps",
    "--password-store=basic",                  # no desktop keyring in Blu AOS: Chrome keeps its own
    "--ozone-platform=x11",
    "--disable-features=ChromeWhatsNewUI",
    "--disable-session-crashed-bubble", "--hide-crash-restore-bubble",
    "--start-maximized",
]
# Blu's own Chrome only: the meeting's microphone and camera asked for without a prompt (Blu turns both off before
# it asks to join: bluaos/meetpage.py), and the DevTools pipe its steps run over.
AGENT_FLAGS = ["--use-fake-ui-for-media-stream", "--remote-debugging-pipe", "--disable-infobars"]


def binary() -> str:
    """Chrome's program; "" when Chrome is not on this computer (BLUAOS_CHROME names another)."""
    other = os.environ.get("BLUAOS_CHROME")
    if other is not None:
        return other if other and os.access(other, os.X_OK) else ""
    for path in BINARIES:
        if os.access(path, os.X_OK):
            return path
    return shutil.which("google-chrome-stable") or ""


def present() -> bool:
    return bool(binary())


def profile_dir(profile: str) -> Path:
    if profile not in PROFILES:
        raise ValueError(profile)
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "bluaos" / "chrome" / profile


def window_class(profile: str) -> str:
    return "bluchrome-" + profile


def command(profile: str, url: str = "", agent: bool = False) -> list[str]:
    argv = [binary(), f"--user-data-dir={profile_dir(profile)}", f"--class={window_class(profile)}", *FLAGS]
    if agent:
        argv += AGENT_FLAGS
    argv += os.environ.get("BLUAOS_CHROME_FLAGS", "").split()      # a test's (--no-sandbox, --headless=new, ...)
    if url:
        argv.append(url)
    return argv


class Pipe:
    """The DevTools protocol over Chrome's pipe: JSON messages, each ended by a NUL byte. Calls wait for their answer;
    events are dropped (Blu's steps only ask)."""

    def __init__(self, to_chrome: int, from_chrome: int):
        self._out = to_chrome
        self._in = from_chrome
        self._next = 0
        self._waiting: dict[int, tuple[threading.Event, list]] = {}
        self._lock = threading.Lock()
        self.closed = False
        threading.Thread(target=self._read, daemon=True, name="chrome-pipe").start()

    def _read(self) -> None:
        buffer = b""
        try:
            while True:
                part = os.read(self._in, 1 << 16)
                if not part:
                    break
                buffer += part
                while b"\0" in buffer:
                    raw, buffer = buffer.split(b"\0", 1)
                    try:
                        message = json.loads(raw)
                    except ValueError:
                        continue
                    waiter = self._waiting.pop(message.get("id"), None) if "id" in message else None
                    if waiter is not None:
                        waiter[1].append(message)
                        waiter[0].set()
        except OSError:
            pass
        self.closed = True
        for event, _ in list(self._waiting.values()):
            event.set()

    def call(self, method: str, params: dict | None = None, session: str = "",
             timeout: float = CALL_TIMEOUT_S) -> dict:
        if self.closed:
            raise ConnectionError("Chrome has closed")
        with self._lock:
            self._next += 1
            call_id = self._next
            event, answer = threading.Event(), []
            self._waiting[call_id] = (event, answer)
            message = {"id": call_id, "method": method, "params": params or {}}
            if session:
                message["sessionId"] = session
            os.write(self._out, json.dumps(message).encode() + b"\0")
        if not event.wait(timeout) or not answer:
            self._waiting.pop(call_id, None)
            raise TimeoutError(method)
        if "error" in answer[0]:
            raise RuntimeError(f"{method}: {answer[0]['error'].get('message', '')}")
        return answer[0].get("result", {})


def _start_agent(url: str):
    """Blu's Chrome with its pipe on descriptors 3 (what it reads) and 4 (what it writes)."""
    to_chrome_r, to_chrome_w = os.pipe()
    from_chrome_r, from_chrome_w = os.pipe()

    def descriptors() -> None:                        # in the child, before Chrome starts: 3 and 4, and no other
        reads, writes = os.dup(to_chrome_r), os.dup(from_chrome_w)      # (out of 3 and 4's way first)
        os.dup2(reads, 3)
        os.dup2(writes, 4)
        os.closerange(5, 65536)

    profile_dir("blu").mkdir(parents=True, exist_ok=True)
    try:
        process = subprocess.Popen(command("blu", url, agent=True), stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, preexec_fn=descriptors,
                                   close_fds=False, start_new_session=True)
    finally:
        os.close(to_chrome_r)
        os.close(from_chrome_w)
    return process, Pipe(to_chrome_w, from_chrome_r)


class ChromeAgent(QObject):
    """Blu's own Chrome, for its online meetings: started on the first `open`, kept while it runs."""

    finished = pyqtSignal(str, object)        # (internal) a step's result, back on the shell's thread

    def __init__(self, parent: QObject | None = None, launch=None):
        super().__init__(parent)
        self._launch = launch or _start_agent
        self.process = None
        self.pipe: Pipe | None = None
        self._session = ""
        self._callbacks: dict[str, object] = {}
        self._count = 0
        self.finished.connect(self._deliver)

    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def _page_session(self) -> str:
        """Attached to Chrome's (first) page: the tab the steps run in."""
        targets = self.pipe.call("Target.getTargets")["targetInfos"]
        pages = [t for t in targets if t.get("type") == "page"]
        if pages:
            target = pages[0]["targetId"]
        else:
            target = self.pipe.call("Target.createTarget", {"url": "about:blank"})["targetId"]
        return self.pipe.call("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]

    def open(self, url: str) -> dict:
        """Opens `url` in Blu's Chrome (starting it if it is not running)."""
        if not present():
            return {"ok": False, "error": "no_chrome"}
        try:
            if not self.running() or self.pipe is None or self.pipe.closed:
                self.process, self.pipe = self._launch(url)
                self._session = ""
                return {"ok": True, "started": True}
            if not self._session:
                self._session = self._page_session()
            self.pipe.call("Page.navigate", {"url": url}, self._session)
            return {"ok": True}
        except (OSError, RuntimeError, TimeoutError, ConnectionError, KeyError) as error:
            return {"ok": False, "error": "chrome", "said": str(error)[:200]}

    def run(self, script: str, callback) -> None:
        """Runs a step's script in the page; `callback(result)` gets its value (a JSON text) or None, on the shell's
        thread."""
        self._count += 1
        key = f"r{self._count}"
        self._callbacks[key] = callback

        def work() -> None:
            value = None
            try:
                if self.pipe is None or self.pipe.closed:
                    raise ConnectionError("Chrome is not running")
                if not self._session:
                    self._session = self._page_session()
                result = self.pipe.call("Runtime.evaluate", {"expression": script, "returnByValue": True,
                                                             "awaitPromise": True}, self._session)
                value = (result.get("result") or {}).get("value")
            except (OSError, RuntimeError, TimeoutError, ConnectionError, KeyError):
                self._session = ""                        # the page went (a navigation): attach again next time
            self.finished.emit(key, value)

        threading.Thread(target=work, daemon=True, name="chrome-step").start()

    def _deliver(self, key: str, value) -> None:
        callback = self._callbacks.pop(key, None)
        if callback is not None:
            callback(value)

    def stop(self) -> None:
        if self.running():
            self.process.terminate()
        self.process, self.pipe, self._session = None, None, ""


def launch_window(profile: str, url: str = ""):
    """The admin's Chrome (the Browser): a process of its own; its window is found by `window_class(profile)`."""
    profile_dir(profile).mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(command(profile, url), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)

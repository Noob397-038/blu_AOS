"""bluaos_app: how an app talks to Blu AOS and, through it, to Blu (docs/contract/APP-SDK.md).

    import bluaos_app
    app = bluaos_app.connect()                       # $BLUAOS_SDK (/run/bluaos/app.sock in Blu AOS's sandbox)
    app.notice("Saved", "The report is ready")
    if app.permission("blu.work", "To summarise your sheet"):
        result = app.work("summarise", file="/picked/1/sales.xlsx", instructions="Three lines")
        print(result["text"])
    path = app.pick("Open a document", ["docx", "txt"])
    app.on("quit", lambda message: save_and_exit())
    app.bye()

Every call waits for Blu AOS's answer and returns it; an `error` answer raises SDKError(code). Messages Blu AOS sends by
itself (language, blu, quit, cursor-*) go to the handlers given with on(). Test an app anywhere with the stand-in:
python3 -m bluaos.appsdk.standin --run ./bin/app (from a bluaos-layer clone).
"""

import itertools
import json
import os
import queue
import socket
import threading

SDK = 1
__all__ = ["connect", "App", "SDKError"]


class SDKError(Exception):
    def __init__(self, code: str, message: dict | None = None):
        super().__init__(code)
        self.code, self.message = code, message or {}


class App:
    def __init__(self, path: str, version: str = ""):
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.connect(path)
        self._ids = itertools.count(1)
        self._waiting: dict[str, queue.Queue] = {}
        self._handlers: dict[str, list] = {}
        self._lock = threading.Lock()
        self._reader = threading.Thread(target=self._read, daemon=True, name="bluaos_app")
        self._reader.start()
        self.welcome = self._ask({"type": "hello", "sdk": SDK, "version": version})
        self.granted = set(self.welcome.get("granted", []))
        self.language = self.welcome.get("language", "en")

    # --- the wire ------------------------------------------------------------------------------------------------

    def _read(self) -> None:
        buffer = b""
        while True:
            try:
                part = self._sock.recv(65536)
            except OSError:
                part = b""
            if not part:
                for waiting in list(self._waiting.values()):
                    waiting.put({"type": "error", "code": "gone"})
                return
            buffer += part
            while b"\n" in buffer:
                line, buffer = buffer.split(b"\n", 1)
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                re_ = message.get("re")
                if re_ is not None and re_ in self._waiting and message.get("type") != "work-progress":
                    self._waiting[re_].put(message)
                    continue
                if message.get("type") == "language":
                    self.language = message.get("language", self.language)
                for handler in self._handlers.get(message.get("type"), []) + self._handlers.get("*", []):
                    handler(message)

    def send(self, message: dict) -> str:
        mid = message.setdefault("id", f"m{next(self._ids)}")
        data = (json.dumps(message, ensure_ascii=False) + "\n").encode()
        with self._lock:
            self._sock.sendall(data)
        return mid

    def _ask(self, message: dict, timeout: float | None = 60) -> dict:
        mid = message.setdefault("id", f"m{next(self._ids)}")
        self._waiting[mid] = queue.Queue()
        try:
            self.send(message)
            answer = self._waiting[mid].get(timeout=timeout)
        except queue.Empty:
            raise SDKError("timeout") from None
        finally:
            self._waiting.pop(mid, None)
        if answer.get("type") == "error":
            raise SDKError(answer.get("code", "failed"), answer)
        return answer

    def on(self, kind: str, handler) -> None:
        """A handler for what Blu AOS says by itself: "language", "blu", "quit", "work-progress", "cursor-paused"...
        ("*": everything)."""
        self._handlers.setdefault(kind, []).append(handler)

    # --- what an app asks ------------------------------------------------------------------------------------------

    def notice(self, title: str, body: str = "", level: str = "info") -> None:
        self._ask({"type": "notice", "title": title, "body": body, "level": level})

    def permission(self, access: str, why: str = "") -> bool:
        """Whether the person allows it now (asked, if it is one asked at first use); False for an access the app's
        manifest does not list."""
        try:
            answer = self._ask({"type": "permission", "access": access, "why": why}, timeout=None)
        except SDKError as error:
            if error.code == "not-granted":
                return False
            raise
        if answer.get("granted"):
            self.granted.add(access)
        return bool(answer.get("granted"))

    def pick(self, title: str = "", kinds: list[str] | None = None, write: bool = False) -> str | None:
        return self._ask({"type": "pick", "title": title, "kinds": kinds or [], "write": write}, timeout=None).get("path")

    def work(self, task: str, language: str | None = None, progress=None, timeout: float | None = 3600,
             work_id: str | None = None, **input) -> dict:
        """Work for Blu (summarise, translate, draft, extract, answer, transcribe): its result, {"ok", "text", "data",
        "files", "code"}. `progress(status, percent)` hears how it goes; with `work_id` given, another thread can
        cancel(work_id) it."""
        message = {"type": "work", "task": task, "input": input, "language": language or self.language}
        mid = message["id"] = work_id or f"m{next(self._ids)}"
        if progress is not None:
            self.on("work-progress", lambda m: m.get("re") == mid and progress(m.get("status", ""), m.get("percent")))
        return self._ask(message, timeout=timeout)

    def cancel(self, work_id: str) -> None:
        self._ask({"type": "work-cancel", "work": work_id})

    def bye(self) -> None:
        try:
            self.send({"type": "bye"})
            self._sock.close()
        except OSError:
            pass


def connect(path: str | None = None, version: str | None = None) -> App:
    where = path or os.environ.get("BLUAOS_SDK") or "/run/bluaos/app.sock"
    return App(where, version if version is not None else os.environ.get("BLUAOS_APP_VERSION", ""))

"""Settings > Updates, the shell's side: what the page shows and what its buttons ask (bluaos/update.py does it, as root).

    UpdateService       the page's: which Blu AOS runs, what the update server offers, an install's progress, an update
                        waiting for the next start, and how the last one went; and check, install, cancel, the server's
                        address (kept in settings, "updates.server")
    SystemUpdateSource  a machine's: asks by writing REQUEST (bluaos-update.path starts the updater), reads STATUS
    StubUpdateSource    a development copy's and the tests': the updater acted out, every state there is

The shell trusts nothing it reads back for anything but showing it, and the updater trusts nothing the shell writes but
which of three things to do (bluaos/update.py). The shell also says when it is up (`mark_ready`): a new system copy
after an update is kept only once its shell is up.
"""

import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from bluaos import settings, version

REQUEST = Path("/var/lib/bluaos/update/request.json")
STATUS = Path("/run/bluaos/update/status.json")
READY = Path("/run/bluaos/session/ready")
SETTING = "updates.server"
PORT = 8470
WATCH_MS, IDLE_MS = 1000, 15000         # how often the status is read: while a job runs or the page shows; otherwise
_HOST = re.compile(r"[a-z0-9.-]{1,253}|[0-9a-f:.]{2,45}")       # a name, or an address (urlsplit lowers it)


def mark_ready(path: Path = READY) -> bool:
    """The shell is up: written once it has shown its window and run a while (only on a machine, where the folder is)."""
    try:
        if not path.parent.is_dir():
            return False
        path.write_text(f"{version.current().number or 'development'} {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n")
        return True
    except OSError:
        return False


def normal_server(text: str) -> str | None:
    """An update server's address as the updater takes it, http://host:port; None if it is not one. A bare name or
    address is taken as http://it:8470."""
    text = (text or "").strip()
    if not text:
        return None
    if "://" not in text:
        text = "http://" + text
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        return None
    host = parts.hostname or ""
    if parts.scheme != "http" or not _HOST.fullmatch(host) or parts.username or parts.password or parts.query \
            or parts.fragment or parts.path not in ("", "/"):
        return None
    return f"http://{f'[{host}]' if ':' in host else host}:{port or PORT}"


class SystemUpdateSource:
    def __init__(self, request: Path = REQUEST, status: Path = STATUS):
        self._request, self._status = request, status

    def status(self) -> dict:
        try:
            data = json.loads(self._status.read_text())
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def ask(self, request: dict) -> int:
        """Write the request; its id is always after the one the file held (a shell started again goes on from there).
        Returns the id it went with, 0 if it could not be written."""
        try:
            before = json.loads(self._request.read_text()).get("id", 0)
        except (OSError, ValueError, AttributeError):
            before = 0
        request = {**request, "id": max(int(request.get("id", 0)), int(before) + 1 if isinstance(before, int) else 1)}
        try:
            part = self._request.with_name(self._request.name + ".part")
            part.write_text(json.dumps(request))
            os.replace(part, self._request)
            return request["id"]
        except OSError:
            return 0


class StubUpdateSource:
    """The updater acted out on a development copy (and in the tests): a server at any address offers OFFER; an install
    downloads in steps, checks, and waits for a restart that never comes. `fail`: what the next install fails with."""

    OFFER = "1.1.13.0"

    def __init__(self, current: str = "1.1.12.0", offer: str | None = OFFER, step_ms: int = 120):
        self.current, self.offer, self.fail = current, offer, ""
        self._status = {"slot": "a", "committed": "a", "version": current, "ready": None, "last": None}
        self._timer = QTimer()
        self._timer.setInterval(step_ms)
        self._timer.timeout.connect(self._step)
        self._job: dict | None = None

    def status(self) -> dict:
        return json.loads(json.dumps(self._status))

    def ask(self, request: dict) -> int:
        what = request.get("do")
        if what == "cancel":
            if self._job and self._job.get("phase") == "downloading":
                self._timer.stop()
                self._status["job"] = {**self._job, "phase": "done", "result": "cancelled"}
                self._job = None
            return request["id"]
        offer = {"version": self.offer, "channel": "Internal", "build": {"commit": "abc1234", "date": "2026-10-27"},
                 "size": 1_884_119_040} if self.offer else None
        if what == "check":
            self._status["job"] = {"id": request["id"], "do": "check", "phase": "done",
                                   "result": "available" if offer else "up-to-date", "offer": offer}
            return request["id"]
        if what == "install" and offer and request.get("version") == self.offer:
            self._job = {"id": request["id"], "do": "install", "phase": "downloading", "progress": 0.0,
                         "version": self.offer, "size": offer["size"]}
            self._status["job"] = dict(self._job)
            self._timer.start()
            return request["id"]
        self._status["job"] = {"id": request["id"], "do": what, "phase": "failed", "error": "gone"}
        return request["id"]

    def _step(self) -> None:
        job = self._job
        if job is None:
            self._timer.stop()
            return
        if job["phase"] == "downloading":
            job["progress"] = round(min(job["progress"] + 0.2, 1.0), 3)
            if self.fail and job["progress"] >= 0.6:
                job.update(phase="failed", error=self.fail)
                self._job = None
                self._timer.stop()
            elif job["progress"] >= 1.0:
                job["phase"] = "verifying"
        elif job["phase"] == "verifying":
            job["phase"] = "staging"
        elif job["phase"] == "staging":
            job.update(phase="done", result="ready")
            self._status["ready"] = {"version": job["version"]}
            self._job = None
            self._timer.stop()
        self._status["job"] = dict(job)


class UpdateService(QObject):
    changed = pyqtSignal()

    def __init__(self, source=None, parent: QObject | None = None):
        super().__init__(parent)
        self.source = source if source is not None else StubUpdateSource()
        self._last = self.source.status()
        self._asked = 0
        self._watched = False
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(IDLE_MS)

    # --- what the page shows -----------------------------------------------------------------------------------

    @property
    def server(self) -> str:
        return settings.get(SETTING, "") or ""

    def state(self) -> dict:
        status = self._last
        job = status.get("job") or {}
        running = job.get("phase") in ("checking", "downloading", "verifying", "staging")
        mine = version.current()
        return {
            "version": status.get("version") or mine.number,
            "name": mine.name, "build": mine.build_id,
            "slot": status.get("slot", ""), "server": self.server,
            "job": job, "busy": running or self._waiting(),
            "ready": status.get("ready"), "last": status.get("last"),
            "machine": bool(status),       # an installed machine answers; a development copy has its stand-in
        }

    def _waiting(self) -> bool:
        """Asked, and the updater has not taken it up yet."""
        return bool(self._asked) and (self._last.get("job") or {}).get("id", 0) < self._asked

    def watch(self, on: bool) -> None:
        """The page shows (or not): read the status often while it does."""
        self._watched = bool(on)
        self._pace()
        if on:
            self.refresh()

    def _pace(self) -> None:
        busy = self.state()["busy"]
        interval = WATCH_MS if (self._watched or busy) else IDLE_MS
        if self._timer.interval() != interval:
            self._timer.start(interval)

    def refresh(self) -> None:
        status = self.source.status()
        if status != self._last:
            self._last = status
            self.changed.emit()
        self._pace()

    # --- what the buttons ask ------------------------------------------------------------------------------------

    def set_server(self, text: str) -> dict:
        address = normal_server(text)
        if address is None:
            return {"ok": False, "error": "server"}
        settings.put(SETTING, address)
        self.changed.emit()
        return {"ok": True, "server": address}

    def _ask(self, what: str, **fields) -> dict:
        if what != "cancel" and not self.server:
            return {"ok": False, "error": "no-server"}
        if what != "cancel" and self.state()["busy"]:
            return {"ok": False, "error": "busy"}
        wanted = max(self._asked, (self._last.get("job") or {}).get("id", 0)) + 1
        used = self.source.ask({"id": wanted, "do": what, "server": self.server, **fields})
        if not used:
            return {"ok": False, "error": "failed"}
        self._asked = used
        self.refresh()
        self.changed.emit()
        return {"ok": True}

    def check(self) -> dict:
        return self._ask("check")

    def install(self, version_number: str) -> dict:
        if not isinstance(version_number, str) or not re.fullmatch(r"\d+\.\d+\.\d+\.\d+", version_number):
            return {"ok": False, "error": "gone"}
        return self._ask("install", version=version_number)

    def cancel(self) -> dict:
        return self._ask("cancel")

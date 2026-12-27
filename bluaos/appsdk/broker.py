"""The app broker (docs/contract/APP-SDK.md): one app, one socket, JSON lines both ways. What an app may do is decided
here, from its manifest's access, what the person granted, and the contract's limits; what is done for it is the
backend's (the stand-in's, or Blu AOS's: Blu over its link, the notices, the file picker, the agent cursor).

The backend:
    ask(access, why) -> "once" | "always" | "never"     the person is asked (a card)
    notice(title, body, level)
    pick(title, kinds, write) -> a path for the app, or None
    work(task, input, language, progress) -> {"ok", "text", "data", "files", "code"}   (progress(status, percent))
    cursor(message, reply)                              AGENT-CURSOR.md's messages, answered through reply
    language() -> "en" | "bn";  blu_running() -> bool;  bluaos_version() -> "A.B.C.D"
"""

import json
import socket
import threading

SDK = 1
MAX_LINE = 1 << 20
MAX_ID = 64
TEXT_MOST = 200_000
WORKS_AT_ONCE = 2
TASKS = ("summarise", "translate", "draft", "extract", "answer", "transcribe")
NEEDS = {"notice": "notices", "pick": "files.pick", "work": "blu.work"}
ASKED = {"microphone", "camera", "blu.work", "cursor", "files.write:Documents", "files.write:Downloads",
         "files.write:Pictures", "files.write:Music", "files.write:Videos", "files.write:Desktop"}
CURSOR = ("cursor-take", "cursor-move", "cursor-click", "cursor-drag", "cursor-scroll", "cursor-type", "cursor-key",
          "cursor-status", "cursor-release")
LEVELS = ("info", "warning")


class Session:
    """One running app's connection."""

    def __init__(self, app_id: str, access: list[str], granted: dict[str, str], backend, send):
        self.app_id = app_id
        self.access = set(access)                 # what its manifest lists: the most it may ever ask for
        self.granted = granted                    # access -> "always" (kept by the caller), "once" (this run)
        self.backend = backend
        self.send = send                          # (message: dict) -> None
        self.greeted = False
        self.works: dict[str, threading.Event] = {}
        self._lock = threading.Lock()

    # --- access ------------------------------------------------------------------------------------------------

    def allowed(self, access: str) -> bool:
        """Listed in the manifest, and, for the asked ones, allowed by the person (asked now, the first time)."""
        if access not in self.access:
            return False
        if access not in ASKED:
            return True
        if self.granted.get(access) in ("always", "once"):
            return True
        if self.granted.get(access) == "never-for-now":
            return False
        answer = self.backend.ask(access, "")
        if answer == "always":
            self.granted[access] = "always"
        elif answer == "once":
            self.granted[access] = "once"
        else:
            self.granted[access] = "never-for-now"
        return answer in ("always", "once")

    def granted_list(self) -> list[str]:
        return sorted(a for a in self.access if a not in ASKED or self.granted.get(a) in ("always", "once"))

    # --- one message -------------------------------------------------------------------------------------------

    def error(self, mid, code: str, **more) -> None:
        self.send({"type": "error", "re": mid, "code": code, **more})

    def take(self, line: bytes) -> None:
        try:
            message = json.loads(line)
        except (ValueError, UnicodeDecodeError):
            return self.error(None, "bad-message")
        if not isinstance(message, dict) or not isinstance(message.get("type"), str):
            return self.error(None, "bad-message")
        kind, mid = message["type"], message.get("id")
        if mid is not None and (not isinstance(mid, str) or len(mid) > MAX_ID):
            return self.error(None, "bad-message")
        if kind == "hello":
            self.greeted = True
            return self.send({"type": "welcome", "re": mid, "sdk": SDK, "bluaos": self.backend.bluaos_version(),
                              "language": self.backend.language(), "granted": self.granted_list(),
                              "blu": bool(self.backend.blu_running())})
        if not self.greeted:
            return self.error(mid, "bad-message", detail="hello first")
        if kind in NEEDS and not self.allowed(NEEDS[kind]):
            return self.error(mid, "not-granted")
        if kind == "notice":
            title, body = str(message.get("title", ""))[:120], str(message.get("body", ""))[:600]
            if not title:
                return self.error(mid, "bad-message")
            self.backend.notice(title, body, message.get("level") if message.get("level") in LEVELS else "info")
            return self.send({"type": "ok", "re": mid})
        if kind == "permission":
            access = str(message.get("access", ""))
            if access not in self.access:
                return self.error(mid, "not-granted")
            if access in ASKED and self.granted.get(access) not in ("always", "once"):
                answer = self.backend.ask(access, str(message.get("why", ""))[:200])
                if answer in ("always", "once"):
                    self.granted[access] = answer
            granted = access not in ASKED or self.granted.get(access) in ("always", "once")
            return self.send({"type": "permission", "re": mid, "access": access, "granted": granted,
                              "remember": self.granted.get(access, "always" if granted else "never")})
        if kind == "pick":
            path = self.backend.pick(str(message.get("title", ""))[:120],
                                     [str(k)[:12] for k in message.get("kinds", [])][:20], bool(message.get("write")))
            return self.send({"type": "picked", "re": mid, "path": path, "write": bool(message.get("write"))})
        if kind == "work":
            return self.work(mid, message)
        if kind == "work-cancel":
            cancel = self.works.get(str(message.get("work", "")))
            if cancel is not None:
                cancel.set()
            return self.send({"type": "ok", "re": mid})
        if kind in CURSOR:
            if kind == "cursor-take" and not self.allowed("cursor"):
                return self.error(mid, "not-granted")
            return self.backend.cursor(message, self.send)
        if kind == "bye":
            raise EOFError
        return self.error(mid, "unknown-type")

    def work(self, mid, message: dict) -> None:
        task, data = message.get("task"), message.get("input") or {}
        if task not in TASKS or not isinstance(data, dict) or not isinstance(mid, str):
            return self.error(mid, "not-allowed" if task not in TASKS else "bad-message")
        if len(str(data.get("text") or "")) > TEXT_MOST:
            return self.error(mid, "too-big")
        with self._lock:
            if len(self.works) >= WORKS_AT_ONCE:
                return self.error(mid, "busy")
            cancelled = threading.Event()
            self.works[mid] = cancelled
        if not self.backend.blu_running():
            self.works.pop(mid, None)
            return self.error(mid, "blu-not-running")

        def run():
            try:
                result = self.backend.work(task, data, message.get("language") if message.get("language") in ("en", "bn")
                                           else self.backend.language(),
                                           lambda status, percent=None: self.send(
                                               {"type": "work-progress", "re": mid, "status": str(status)[:200],
                                                "percent": percent}))
                if cancelled.is_set():
                    return self.error(mid, "cancelled")
                self.send({"type": "work-result", "re": mid, "ok": bool(result.get("ok")), "text": result.get("text", ""),
                           "data": result.get("data"), "files": result.get("files", []), "code": result.get("code")})
            finally:
                self.works.pop(mid, None)
        threading.Thread(target=run, daemon=True, name=f"work {mid}").start()


def serve(path: str, app_id: str, access: list[str], granted: dict, backend, on_end=None) -> socket.socket:
    """Listen on `path` (the app's own socket) and run each connection's session on a thread of its own."""
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(path)
    server.listen(4)

    def connection(conn: socket.socket) -> None:
        lock = threading.Lock()

        def send(message: dict) -> None:
            data = (json.dumps(message, ensure_ascii=False) + "\n").encode()
            with lock:
                try:
                    conn.sendall(data)
                except OSError:
                    pass
        session = Session(app_id, access, granted, backend, send)
        buffer = b""
        try:
            while True:
                part = conn.recv(65536)
                if not part:
                    break
                buffer += part
                while b"\n" in buffer:
                    line, buffer = buffer.split(b"\n", 1)
                    session.take(line)
                if len(buffer) > MAX_LINE:
                    session.error(None, "too-big")
                    break
        except EOFError:
            pass
        finally:
            conn.close()
            if on_end is not None:
                on_end()

    def accept() -> None:
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            threading.Thread(target=connection, args=(conn,), daemon=True).start()
    threading.Thread(target=accept, daemon=True, name=f"broker {app_id}").start()
    return server

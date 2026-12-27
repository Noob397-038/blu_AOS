"""Blu's mail as the admin sees it (Siam, 7 Nov 2026, BRIEF section 3): whether it is connected, every mail Blu sent
(to the admin's order, at the time the admin set, from a meeting), and the mails waiting for their time, which the admin
may cancel. On 6 Nov the dashboard's Mail tile said "Not connected yet" whatever was true: it was a fixed picture.

Everything here is Blu's messenger's own word (blu-theAGENT blu/reach/service.py, on its socket: "mail-status",
"mail-cancel"; only the shell's account is answered). The shell keeps none of it: it asks again every MAIL_MS.
"""

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from bluaos.whatsapppage import ask_reach

MAIL_MS = 20000


class MailService(QObject):
    changed = pyqtSignal()

    def __init__(self, ask=None, parent: QObject | None = None, every_ms: int = MAIL_MS):
        super().__init__(parent)
        self._ask = ask or ask_reach
        self.status = {"ok": False, "error": "no_messenger", "state": "", "address": "", "sent": [], "scheduled": []}
        self._timer = QTimer(self)
        self._timer.setInterval(every_ms)
        self._timer.timeout.connect(self.read)
        self._timer.start()
        QTimer.singleShot(0, self.read)

    def read(self) -> dict:
        reply = self._ask({"op": "mail-status", "limit": 200})
        status = {"ok": bool(reply.get("ok")), "error": str(reply.get("error", "")) if not reply.get("ok") else "",
                  "state": str(reply.get("state", "")), "address": str(reply.get("address", "")),
                  "sent": [e for e in reply.get("sent") or [] if isinstance(e, dict)][:200],
                  "scheduled": [e for e in reply.get("scheduled") or [] if isinstance(e, dict)][:200]}
        if status != self.status:
            self.status = status
            self.changed.emit()
        return status

    def cancel(self, ref: str) -> dict:
        reply = self._ask({"op": "mail-cancel", "ref": str(ref)[:60]})
        self.read()
        return {"ok": bool(reply.get("ok"))} if reply.get("ok") else {"ok": False, "error": "not_found"}

    def tile(self) -> tuple[str, str, str]:
        """The dashboard's Mail: (what it says, the line under it, "good"/"bad"/"")."""
        status = self.status
        if not status["ok"]:
            return "mail.tile.no_blu", "mail.tile.open", ""
        state = status["state"]
        if state == "not-set-up" or not state:
            return "mail.tile.not_connected", "mail.tile.connect", ""
        if state != "connected":
            return "mail.tile.refused", "mail.tile.connect", "bad"
        last = next((e for e in status["sent"] if e.get("ok")), None)
        return "mail.tile.connected", ("mail.tile.last" if last else "mail.tile.nothing_sent"), "good"

    def last_sent(self) -> dict | None:
        return next((e for e in self.status["sent"] if e.get("ok")), None)

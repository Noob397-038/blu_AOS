"""The agent cursor (docs/contract/AGENT-CURSOR.md): an agent (Blu, or an app with the `cursor` access) takes the mouse
with a pointer of its own, labelled with its name; the person always wins.

This holds the rules; the pointer itself is the X server's (bluaos/system/pointers.py, one per agent) and the card,
the label and the "Agents at work" panel are the shell's (bluaos/shell/agentcard.py). The rules worth stating:

  - one agent at a time works on the screen; another asking is told `busy` (and who holds it);
  - the moment the person moves, clicks or types while an agent works on the screen, the agent is paused (its input is
    refused, `paused`) and the card is asked for: Run in background, Pause 5 min, Give mouse back;
  - Run in background: its cursor leaves the screen; it goes on, on its hidden desk where there is one (`desk`), and
    only an agent that said it can (`can_background`) may; Pause 5 min: back where it was after PAUSE_S; Give mouse
    back: its session ends, and it may not take the mouse again for REFUSED_S unless the person asks it to;
  - while any agent is in the background or paused, the person's right button is grabbed (bluaos/system/pointers.py,
    grab_right): a press held LONG_PRESS_S, moving less than LONG_PRESS_PX, opens the "Agents at work" panel and
    nothing else; a shorter one, or one that moves further, is given back to the window under the pointer as an
    ordinary right click when it is let go (the X server takes no second press of a button already down, so a right
    drag cannot be handed on halfway: while an agent is at work, a right drag is a right click where it ends). With
    no agent at work, the right button is never touched;
  - the person's input is read on one watch only (the first session's pointer: the one that holds the grab), so a
    press is never seen twice;
  - at most RATE input messages a second; every session (agent, why, start, end, the person's choices) is logged,
    never what was typed.
"""

import itertools
import logging
import time
from dataclasses import dataclass, field

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

log = logging.getLogger(__name__)

PAUSE_S = 300.0
REFUSED_S = 300.0
LONG_PRESS_S = 0.6
LONG_PRESS_PX = 8
RATE = 60
INPUT = ("cursor-move", "cursor-click", "cursor-drag", "cursor-scroll", "cursor-type", "cursor-key")
CHOICES = ("background", "pause", "give-back")


@dataclass
class Session:
    id: str
    agent: str                  # who asked: "blu", or an app's id
    label: str                  # what its cursor's label says
    why: str
    can_background: bool
    reply: object               # (message: dict) -> None: back to the agent (the link, or the app's socket)
    pointers: object            # its pointer and keyboard (bluaos.system.pointers.X11Pointers, or a stand-in)
    state: str = "screen"       # screen, paused, background
    reason: str = ""            # why paused: "person" (the card waits) or "pause" (5 minutes)
    until: float | None = None
    status: str = ""
    began: float = field(default_factory=time.time)
    sent: list = field(default_factory=list)       # input times in the last second


class AgentCursorService(QObject):
    card_wanted = pyqtSignal(object)        # the person moved: the card for this session
    card_done = pyqtSignal(object)          # the card is no longer needed for this session
    panel_wanted = pyqtSignal()             # the right button held long: "Agents at work"
    changed = pyqtSignal()

    def __init__(self, make_pointers, desk=None, clock=None, person_pointer=None, parent: QObject | None = None):
        super().__init__(parent)
        self._make = make_pointers          # (label) -> pointers
        self._desk = desk or (lambda: "")   # () -> the hidden desk's X display (":21"), or "" when there is none
        self._clock = clock or time.monotonic
        self._person_pointer = person_pointer or (lambda: (0, 0))
        self.sessions: dict[str, Session] = {}
        self.refused: dict[str, float] = {}       # agent -> until when it may not take the mouse again
        self.history: list[dict] = []
        self._ids = itertools.count(1)
        self._pressed: tuple[float, tuple[int, int]] | None = None
        self._resume = QTimer(self)
        self._resume.setInterval(1000)
        self._resume.timeout.connect(self._wake)
        self._long = QTimer(self)
        self._long.setSingleShot(True)
        self._long.timeout.connect(self._long_press)
        self._grab_by: Session | None = None    # whose pointer holds the person's right button now
        self._held: str | None = None           # a grabbed right press: "held", "moved", "long" (the panel shown)
        self.changed.connect(self._sync_grab)

    # --- the agent's messages ------------------------------------------------------------------------------------

    def on_screen(self) -> Session | None:
        return next((s for s in self.sessions.values() if s.state in ("screen",) or
                     (s.state == "paused" and s.reason == "person")), None)

    def at_work(self) -> list[Session]:
        """Agents in the background or paused: what the long press shows."""
        return [s for s in self.sessions.values() if s.state in ("background", "paused")]

    def handle(self, agent: str, label: str, message: dict, reply, allowed: bool = True) -> None:
        """One message from an agent (Blu's link or an app's SDK socket): it is answered through `reply`."""
        kind = message.get("type")
        mid = str(message.get("id") or "")
        error = lambda code, **more: reply({"type": "error", "re": mid, "code": code, **more})   # noqa: E731
        if kind == "cursor-take":
            if not allowed:
                return error("not-granted")
            if self.refused.get(agent, 0) > self._clock():
                return error("refused-recently")
            holder = self.on_screen()
            if holder is not None and holder.agent != agent:
                return error("busy", holder=holder.label)
            try:
                pointers = self._make(label)
            except OSError as failed:
                log.warning("agent cursor: no pointer for %s: %s", label, failed)
                return error("failed")
            session = Session(f"s-{next(self._ids)}", agent, label, str(message.get("why", ""))[:120],
                              bool(message.get("can_background")), reply, pointers)
            pointers.set_cursor(True)
            self.sessions[session.id] = session
            self._record(session, "took")
            reply({"type": "cursor-granted", "re": mid, "session": session.id, "desk": "screen",
                   "screens": self._screens()})
            self.changed.emit()
            return None
        session = self.sessions.get(str(message.get("session") or ""))
        if session is None or session.agent != agent:
            return error("revoked")
        if kind == "cursor-status":
            session.status = str(message.get("text", ""))[:120]
            self.changed.emit()
            return reply({"type": "ok", "re": mid})
        if kind == "cursor-release":
            return self._end(session, None)
        if kind not in INPUT:
            return error("unknown-type")
        if session.state == "paused" or (session.state == "background" and not self._desk()):
            return error("paused")
        now = self._clock()
        session.sent = [t for t in session.sent if now - t < 1.0] + [now]
        if len(session.sent) > RATE:
            return error("busy")
        if not self._apply(session.pointers, kind, message):
            return error("bad-message")
        return reply({"type": "ok", "re": mid})

    @staticmethod
    def _apply(pointers, kind: str, message: dict) -> bool:
        try:
            if kind == "cursor-move":
                pointers.move(int(message["x"]), int(message["y"]))
            elif kind == "cursor-click":
                button = {"left": 1, "middle": 2, "right": 3}[message.get("button", "left")]
                pointers.click(button, 2 if int(message.get("count", 1)) == 2 else 1)
            elif kind == "cursor-drag":
                (x0, y0), (x1, y1) = message["from"], message["to"]
                pointers.move(int(x0), int(y0))
                pointers.button(1, True)
                pointers.move(int(x1), int(y1))
                pointers.button(1, False)
            elif kind == "cursor-scroll":
                pointers.scroll(int(message.get("dx", 0)), int(message.get("dy", 0)))
            elif kind == "cursor-type":
                pointers.type(str(message.get("text", ""))[:2000])
            elif kind == "cursor-key":
                return bool(pointers.combo(str(message.get("keys", ""))))
        except (KeyError, TypeError, ValueError):
            return False
        return True

    def _screens(self) -> list[dict]:
        return [{"x": 0, "y": 0, "w": 0, "h": 0, "primary": True}]     # the shell fills in its own (screens_from)

    # --- the person ----------------------------------------------------------------------------------------------

    def _watcher(self):
        """The one pointer whose watch on the person's input counts: the first session's."""
        return next(iter(self.sessions.values())).pointers if self.sessions else None

    def person_events(self, pointers, events) -> None:
        """What one session's watch read (pointers.read_events()); only the first session's counts."""
        if pointers is self._watcher():
            for kind, _source, detail in events:
                self.person_input(kind, detail)

    def _sync_grab(self) -> None:
        """The person's right button grabbed while any agent is at work, by the first session's pointer; let go when
        none is. A right press under way keeps it until it is let go."""
        if self._held is not None:
            return
        if self._grab_by is not None and self._grab_by.id not in self.sessions:
            self._grab_by = None                      # its pointer is closed, and its grab with it
        first = next(iter(self.sessions.values()), None)
        want = bool(self.at_work()) and first is not None and hasattr(first.pointers, "grab_right")
        if self._grab_by is not None and (not want or self._grab_by is not first):
            self._grab_by.pointers.grab_right(False)
            self._grab_by = None
        if want and self._grab_by is None and first.pointers.grab_right(True):
            self._grab_by = first

    def _moved(self) -> bool:
        if self._pressed is None:
            return False
        _, (x0, y0) = self._pressed
        x1, y1 = self._person_pointer()
        return abs(x1 - x0) > LONG_PRESS_PX or abs(y1 - y0) > LONG_PRESS_PX

    def person_input(self, kind: str, detail: int = 0) -> None:
        """The person's own mouse or keyboard did something (bluaos/system/pointers.py read it)."""
        grab = self._grab_by.pointers if self._grab_by is not None else None
        if kind == "press" and detail == 3 and self.at_work():
            self._pressed = (self._clock(), self._person_pointer())
            self._held = "held" if grab is not None else None
            self._long.start(int(LONG_PRESS_S * 1000))
        elif kind == "motion" and self._held == "held" and self._moved():
            self._long.stop()
            self._pressed, self._held = None, "moved"     # not the long press: a right click when it is let go
        elif kind == "release" and detail == 3:
            self._pressed = None
            self._long.stop()
            held, self._held = self._held, None
            if grab is not None and held in ("held", "moved"):
                grab.replay_right()                   # an ordinary right click, where the pointer is now
            if held is not None:
                self._sync_grab()                     # anything that changed while it was held
        session = next((s for s in self.sessions.values() if s.state == "screen"), None)
        if session is None:
            return
        session.state, session.reason, session.until = "paused", "person", None
        session.pointers.set_cursor(True)
        session.reply({"type": "cursor-paused", "session": session.id, "reason": "person", "until": None})
        self._record(session, "the person moved")
        self.card_wanted.emit(session)
        self.changed.emit()

    def _long_press(self) -> None:
        if self._pressed is None or not self.at_work():
            return
        moved = self._moved()
        self._pressed = None
        if not moved:
            if self._held == "held":
                self._held = "long"                   # let go later: nothing reaches the window
            self.panel_wanted.emit()
        elif self._held == "held":
            self._held = "moved"

    def choose(self, session_id: str, choice: str) -> dict:
        """The card's answer (or the panel's: "show", "pause", "stop")."""
        session = self.sessions.get(session_id)
        if session is None:
            return {"ok": False, "error": "gone"}
        if choice == "background":
            if not session.can_background:
                return {"ok": False, "error": "cannot_background"}
            session.state, session.reason, session.until = "background", "", None
            session.pointers.set_cursor(False)
            desk = self._desk()
            session.reply({"type": "cursor-resumed", "session": session.id, "desk": "background",
                           **({"display": desk} if desk else {}), "screens": self._screens()})
        elif choice == "pause":
            session.state, session.reason, session.until = "paused", "pause", self._clock() + PAUSE_S
            session.pointers.set_cursor(False)
            session.reply({"type": "cursor-paused", "session": session.id, "reason": "pause",
                           "until": _wall(session.until - self._clock())})
            self._resume.start()
        elif choice == "show":
            holder = self.on_screen()
            if holder is not None and holder is not session:
                return {"ok": False, "error": "busy"}
            self._back_on_screen(session)
        elif choice in ("give-back", "stop"):
            self._end(session, "person" if choice == "give-back" else "stopped")
            if choice == "give-back":
                self.refused[session.agent] = self._clock() + REFUSED_S
        else:
            return {"ok": False, "error": "unknown"}
        self._record(session, choice)
        self.card_done.emit(session)
        self.changed.emit()
        return {"ok": True}

    def _back_on_screen(self, session: Session) -> None:
        session.state, session.reason, session.until = "screen", "", None
        session.pointers.set_cursor(True)
        session.reply({"type": "cursor-resumed", "session": session.id, "desk": "screen", "screens": self._screens()})

    def _wake(self) -> None:
        now = self._clock()
        waiting = [s for s in self.sessions.values() if s.state == "paused" and s.reason == "pause"]
        for session in waiting:
            if session.until is not None and now >= session.until:
                if self.on_screen() is None:
                    self._back_on_screen(session)
                    self._record(session, "back after its pause")
                    self.changed.emit()
        if not any(s.state == "paused" and s.reason == "pause" for s in self.sessions.values()):
            self._resume.stop()

    def _end(self, session: Session, reason: str | None) -> None:
        self.sessions.pop(session.id, None)
        try:
            session.pointers.close()
        except Exception:
            pass
        if reason is not None:
            session.reply({"type": "cursor-revoked", "session": session.id, "reason": reason})
        self._record(session, "ended" if reason is None else f"revoked ({reason})")
        self.card_done.emit(session)
        self.changed.emit()

    def agent_gone(self, agent: str) -> None:
        """The agent went away (Blu stopped, the app quit): its sessions end."""
        for session in [s for s in self.sessions.values() if s.agent == agent]:
            self._end(session, "quit")

    def _record(self, session: Session, what: str) -> None:
        entry = {"session": session.id, "agent": session.agent, "why": session.why, "what": what,
                 "when": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        self.history = (self.history + [entry])[-500:]
        log.info("agent cursor: %s %s: %s", session.label, session.id, what)

    def snapshot(self) -> list[dict]:
        return [{"session": s.id, "agent": s.agent, "label": s.label, "why": s.why, "status": s.status, "state": s.state,
                 "until": _wall(s.until - self._clock()) if s.until is not None else None,
                 "can_background": s.can_background} for s in self.sessions.values()]

    def close(self) -> None:
        for session in list(self.sessions.values()):
            self._end(session, "quit")


def _wall(seconds_from_now: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(time.time() + max(0.0, seconds_from_now)))

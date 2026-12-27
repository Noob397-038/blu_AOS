"""Talking to Blu: the dashboard's talk panel (and the Voice Assistant, which opens the same panel).

Not an app of its own (Siam, 30 Oct): a toggle on the dashboard. It holds the conversation (what the person wrote or
said, and Blu's lines: its replies, its updates, and its "what next"), and how many approval cards wait in R&D. Text
goes to Blu as `talk`; push-to-talk records the person's voice while the button is held (the microphone switch on,
so the top bar shows it), into Blu's quarantine as a 16 kHz mono WAV, and Blu is told its name (`talk-voice`): Blu's
gate transcribes it, never the shell. Everything crosses the link (bluaos/blulink.py); with Blu not running, the panel
says so and keeps what was written.
"""

import os
import signal
import subprocess
from collections import deque
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from bluaos.meeting import blu_root

LINES = 200                  # the conversation kept on screen
TEXT_MAX = 4000              # one message, at most
KINDS = ("reply", "update", "next")
QUOTE_CHARS = 300            # a quoted message, as the panel shows it above a reply
WAIT_MS = 45000              # a message with no line from Blu by then: the panel says so (Blu answers later still)
SHORTEST_S = 0.4             # a press shorter than this is not speech: the recording is dropped
STOP_GRACE_MS = 3000


def voice_command(path: Path) -> list[str]:
    """What records the person's voice: PipeWire's PulseAudio side, 16 kHz mono 16-bit WAV (BLUAOS_TALK_RECORDER
    names another program, taking the file as its last argument)."""
    other = os.environ.get("BLUAOS_TALK_RECORDER")
    if other:
        return [other, str(path)]
    return ["parecord", "--rate=16000", "--channels=1", "--format=s16le", "--file-format=wav", str(path)]


def _launch(argv: list[str]):
    return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            close_fds=True)


class TalkService(QObject):
    changed = pyqtSignal()

    def __init__(self, link, launch=None, clock=None, parent: QObject | None = None, language=None):
        super().__init__(parent)
        self._language = language or (lambda: "en")
        self._link = link                         # bluaos.blulink.BluLink
        self._launch = launch or _launch
        self._clock = clock or datetime.now
        self.lines: deque[dict] = deque(maxlen=LINES)
        self.cards: list[dict] = []               # the approval cards waiting (Blu's `approvals`)
        self._count = 0
        # The panel's ids are unique across shell restarts: Blu keeps the chat's lines by them (a quote names one).
        self._session = f"{int(self._clock().timestamp()) % 10**8:x}{os.getpid() % 4096:x}"
        self._recording = None                    # (process, path, began) while push-to-talk is held
        link.say.connect(self._blu_said)
        link.approvals.connect(self._cards)
        link.upcoming.connect(self._upcoming)
        self.upcoming: list[dict] = []            # what is still to come (Blu's `upcoming`): reminders and tasks
        link.connected.connect(self._link_changed)
        # A message sent and not answered yet: never silence. Blu answers every message (blu-theAGENT
        # blu/mind/service.py); if no line of Blu's comes, or Blu stops before answering, the panel says so.
        self.waiting = False
        self._wait = QTimer(self)
        self._wait.setSingleShot(True)
        self._wait.setInterval(WAIT_MS)
        self._wait.timeout.connect(self._no_answer_yet)

    @property
    def up(self) -> bool:
        return self._link.up

    @property
    def recording(self) -> bool:
        return self._recording is not None

    def _line(self, who: str, text: str, kind: str = "reply", line_id: str | None = None, model: str = "",
              quote: dict | None = None) -> dict:
        self._count += 1
        line = {"id": line_id or f"l{self._session}-{self._count}", "who": who, "text": text, "kind": kind,
                "when": self._clock().isoformat(timespec="seconds")}
        if model:
            line["model"] = model[:120]            # which model wrote it (Siam, 7 Nov), shown under the reply
        if quote:
            line["quote"] = quote                  # the message this one replies to (WhatsApp-style: Siam, 8 Nov)
        self.lines.append(line)
        self.changed.emit()
        return line

    def find(self, line_id: str) -> dict | None:
        for line in reversed(self.lines):
            if line["id"] == line_id:
                return line
        return None

    def _quote(self, line_id: str) -> dict | None:
        line = self.find(line_id) if line_id else None
        if line is None:
            return None
        return {"id": line["id"], "who": line["who"], "text": line["text"][:QUOTE_CHARS]}

    def _answers_the_latest(self, line_id: str) -> bool:
        """Whether `line_id` is the admin's latest message: Blu's reply to it needs no quote (the chat stays tidy);
        a reply to an earlier one shows which message it answers."""
        for line in reversed(self.lines):
            if line["who"] == "you":
                return line["id"] == line_id
        return False

    def _blu_said(self, message: dict) -> None:
        if message.get("kind") == "heard":           # what Blu heard in a voice message: shown in that message
            line = self.find(str(message.get("reply_to") or ""))
            text = str(message.get("text", ""))[:TEXT_MAX].strip()
            if line is not None and line["who"] == "you":
                line["text"] = "🎤 " + text
                line["voice"] = True
                self.changed.emit()
            elif text:
                self._line("you", "🎤 " + text, "reply", str(message.get("id") or "") or None)
                self.lines[-1]["voice"] = True
            return
        kind = message.get("kind") if message.get("kind") in KINDS else "reply"
        if self.waiting:
            if message.get("kind") == "reply":
                self.waiting = False
                self._wait.stop()
            else:
                self._wait.start()                  # Blu is at it ("still thinking", what it heard): wait on
        answers = str(message.get("reply_to") or "")
        quote = None if not answers or self._answers_the_latest(answers) else self._quote(answers)
        self._line("blu", str(message.get("text", ""))[:TEXT_MAX], kind, str(message.get("id") or "") or None,
                   str(message.get("model") or ""), quote)

    def _expect(self) -> None:
        self.waiting = True
        self._wait.start()

    def _said_by_shell(self, key: str) -> None:
        from bluaos import i18n
        self._line("blu", i18n.tr(key, self._language()), "update")

    def _no_answer_yet(self) -> None:
        if self.waiting:
            self.waiting = False
            self._said_by_shell("talk.no_answer_yet")

    def _link_changed(self, up: bool) -> None:
        if not up and self.waiting:
            self.waiting = False
            self._wait.stop()
            self._said_by_shell("talk.blu_stopped")
        self.changed.emit()

    def _upcoming(self, items: list) -> None:
        clean = []
        for item in items[:100]:
            if not isinstance(item.get("id"), str) or not isinstance(item.get("what"), str):
                continue
            clean.append({"id": item["id"][:40], "kind": "reminder" if item.get("kind") == "reminder" else "task",
                          "what": item["what"][:300], "who": str(item.get("who") or "")[:120],
                          "when": str(item.get("when") or "")[:16], "from": str(item.get("from") or "")[:60]})
        self.upcoming = clean
        self.changed.emit()

    def tick(self, item_id: str) -> dict:
        """The admin ticked one of Upcoming off: Blu is told (it keeps the list)."""
        if not any(item["id"] == item_id for item in self.upcoming):
            return {"ok": False, "error": "unknown"}
        if not self._link.send({"type": "upcoming-done", "id": item_id}):
            return {"ok": False, "error": "blu_down"}
        self.upcoming = [item for item in self.upcoming if item["id"] != item_id]
        self.changed.emit()
        return {"ok": True}

    def _cards(self, cards: list) -> None:
        self.cards = list(cards)
        self.changed.emit()

    def _next_id(self) -> str:
        return f"l{self._session}-{self._count + 1}"

    def send(self, text: str, reply_to: str = "") -> dict:
        """A message to Blu; `reply_to` the id of the line it answers (chosen in the panel), quoted with it."""
        text = (text or "").strip()[:TEXT_MAX]
        if not text:
            return {"ok": False, "error": "empty"}
        quote = self._quote(reply_to)
        line_id = self._next_id()
        message = {"type": "talk", "id": line_id, "text": text}
        if quote:
            message["reply_to"] = quote
        if not self._link.send(message):
            return {"ok": False, "error": "blu_down"}
        self._line("you", text, quote=quote)
        self._expect()
        return {"ok": True}

    # --- push-to-talk -------------------------------------------------------------------------------------------

    def hold(self) -> dict:
        """The push-to-talk button pressed: record until it is let go."""
        if self._recording is not None:
            return {"ok": True}
        if not self._link.up:
            return {"ok": False, "error": "blu_down"}
        folder = blu_root() / "room" / "quarantine" / "talk"
        now = self._clock()
        path = folder / f"talk-{now.strftime('%Y%m%d-%H%M%S')}.wav"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            process = self._launch(voice_command(path))
        except OSError:
            return {"ok": False, "error": "no_recorder"}
        self._recording = (process, path, now)
        self.changed.emit()
        return {"ok": True}

    def let_go(self, reply_to: str = "") -> dict:
        """The button let go: the recording finishes, and Blu is told its name."""
        if self._recording is None:
            return {"ok": False, "error": "not_recording"}
        process, path, began = self._recording
        self._recording = None
        if process.poll() is None:
            try:
                process.send_signal(signal.SIGINT)        # parecord finishes the WAV's header on an interrupt
            except OSError:
                pass
            QTimer.singleShot(STOP_GRACE_MS, lambda: process.poll() is None and process.kill())
        self.changed.emit()
        if (self._clock() - began).total_seconds() < SHORTEST_S:
            return {"ok": False, "error": "too_short"}
        quote = self._quote(reply_to)
        line_id = self._next_id()
        message = {"type": "talk-voice", "id": line_id, "piece": path.name}
        if quote:
            message["reply_to"] = quote
        if not self._link.send(message):
            return {"ok": False, "error": "blu_down"}
        self._line("you", "🎤", "reply", quote=quote)
        self.lines[-1]["voice"] = True
        self._expect()
        return {"ok": True, "piece": path.name}

    def snapshot(self) -> dict:
        nexts = [line for line in self.lines if line["who"] == "blu" and line["kind"] == "next"][-5:]
        return {"up": self.up, "recording": self.recording, "lines": list(self.lines), "next": nexts,
                "waiting": len(self.cards), "thinking": self.waiting, "upcoming": self.upcoming}

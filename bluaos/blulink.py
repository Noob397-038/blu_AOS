"""The link to Blu: one Unix socket Blu serves (`/run/blu/link.sock`), JSON objects one to a line, either way.

Blu (the agent, `blu-mind` in its own room) says what the shell should show or do: its state on the nucleus, a notice,
a line in the talk panel, the approval cards waiting, the microphone switch on or off, the passcode page, a sound to
play, a step for the Browser's Agent mode. The shell says what the person did: meeting mode on or off, a message to
Blu, a card decided, the passcode page's result (never the passcode: the vault checks it), the floor given.

The whole contract is Blu's `docs/LINK.md` (blu-theAGENT). The shell must work with no Blu at all: the link keeps
trying every five seconds, and every Blu feature says "Blu is not running" until it is there. A message of a type it
does not know is passed on as `received` and otherwise ignored. A link made with no path (tests, a shell built
anywhere but the machine) never connects.
"""

import json
import os

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtNetwork import QLocalSocket

DEFAULT_PATH = "/run/blu/link.sock"
RETRY_MS = 5000
MAX_LINE = 1 << 20          # a line longer than this is not Blu's: the link is dropped and made again
# The messages Blu sends, each said on a signal of its own.
TYPES = ("state", "notice", "say", "approvals", "upcoming", "microphone", "passcode", "play", "chime", "meeting-state",
         "browser", "join")
# Blu taking the mouse with its own cursor (docs/contract/AGENT-CURSOR.md): all said on `cursor`.
CURSOR = ("cursor-take", "cursor-move", "cursor-click", "cursor-drag", "cursor-scroll", "cursor-type", "cursor-key",
          "cursor-status", "cursor-release")


def link_path() -> str:
    """Where Blu's link is: BLUAOS_BLU_LINK, else the machine's."""
    return os.environ.get("BLUAOS_BLU_LINK") or DEFAULT_PATH


class BluLink(QObject):
    connected = pyqtSignal(bool)        # the link came up (True) or went down (False)
    received = pyqtSignal(object)       # every message, as a dict
    state = pyqtSignal(str)             # "idle", "listening", "thinking", "speaking", "working", "hand-raised"
    notice = pyqtSignal(object)         # {"title", "body", "level"}
    say = pyqtSignal(object)            # {"id", "text", "kind"}
    approvals = pyqtSignal(object)      # [card, ...]: the whole list each time
    upcoming = pyqtSignal(object)       # [{"id", "kind", "what", "who", "when", "from"}, ...]: what is still to come
    microphone = pyqtSignal(object)     # {"want", "why"}
    passcode = pyqtSignal(object)       # {"meeting", "question"}
    play = pyqtSignal(object)           # {"id", "path"}
    chime = pyqtSignal()
    meeting_state = pyqtSignal(object)  # {"id", "on", "kind", "language", "pieces", "transcribed", "status", "notes"}
    browser = pyqtSignal(object)        # {"action", "link", "text"}
    join = pyqtSignal(object)           # {"id", "link", "kind", "language", "title", "passcode"}: a meeting the admin sent
    cursor = pyqtSignal(object)         # one of CURSOR: Blu's agent cursor

    def __init__(self, path: str | None = None, parent: QObject | None = None, hello=None):
        super().__init__(parent)
        self.path = path
        self.hello = hello or (lambda: {})      # () -> dict: what the shell says first, each time the link comes up
        self.up = False
        self._buffer = b""
        self._socket = QLocalSocket(self)
        self._socket.connected.connect(self._came_up)
        self._socket.disconnected.connect(self._went_down)
        self._socket.errorOccurred.connect(self._failed)
        self._socket.readyRead.connect(self._read)
        self._retry = QTimer(self)
        self._retry.setInterval(RETRY_MS)
        self._retry.timeout.connect(self._try)
        if path:
            self._retry.start()
            QTimer.singleShot(0, self._try)

    def _try(self) -> None:
        if self.path and self._socket.state() == QLocalSocket.LocalSocketState.UnconnectedState:
            self._socket.connectToServer(self.path)

    def _came_up(self) -> None:
        self.up = True
        self._buffer = b""
        self.send({"type": "hello", **self.hello()})
        self.connected.emit(True)

    def _went_down(self) -> None:
        was = self.up
        self.up = False
        self._buffer = b""
        if was:
            self.connected.emit(False)

    def _failed(self, _error) -> None:
        if self._socket.state() == QLocalSocket.LocalSocketState.UnconnectedState:
            self._went_down()

    def _read(self) -> None:
        self._buffer += bytes(self._socket.readAll())
        while b"\n" in self._buffer:
            line, self._buffer = self._buffer.split(b"\n", 1)
            self.take(line)
        if len(self._buffer) > MAX_LINE:
            self._socket.abort()

    def take(self, line: bytes | str) -> None:
        """One line from Blu: said on its own signal. Anything that is not a JSON object with a type is dropped."""
        try:
            message = json.loads(line)
        except (ValueError, UnicodeDecodeError):
            return
        if not isinstance(message, dict) or not isinstance(message.get("type"), str):
            return
        self.received.emit(message)
        kind = message["type"]
        if kind == "state" and isinstance(message.get("state"), str):
            self.state.emit(message["state"])
        elif kind == "notice":
            self.notice.emit(message)
        elif kind == "say" and isinstance(message.get("text"), str):
            self.say.emit(message)
        elif kind == "approvals" and isinstance(message.get("cards"), list):
            self.approvals.emit([card for card in message["cards"] if isinstance(card, dict)])
        elif kind == "upcoming" and isinstance(message.get("items"), list):
            self.upcoming.emit([item for item in message["items"] if isinstance(item, dict)])
        elif kind == "microphone":
            self.microphone.emit(message)
        elif kind == "passcode":
            self.passcode.emit(message)
        elif kind == "play" and isinstance(message.get("path"), str):
            self.play.emit(message)
        elif kind == "chime":
            self.chime.emit()
        elif kind == "meeting-state":
            self.meeting_state.emit(message)
        elif kind == "browser" and isinstance(message.get("action"), str):
            self.browser.emit(message)
        elif kind == "join" and isinstance(message.get("link"), str):
            self.join.emit(message)
        elif kind in CURSOR:
            self.cursor.emit(message)

    def send(self, message: dict) -> bool:
        """Say something to Blu. False (and nothing kept) while Blu is not there: the shell says so where it matters."""
        if not self.up:
            return False
        data = (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")
        self._socket.write(data)
        self._socket.flush()
        return True

    def close(self) -> None:
        self._retry.stop()
        self.path = None
        self._socket.abort()

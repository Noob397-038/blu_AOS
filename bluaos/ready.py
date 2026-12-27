"""Blu always ready: from Blu AOS's start, with the microphone switch on, Blu waits for its name and answers by voice,
in conversation, not only in meetings.

The shell runs Blu's recorder in its "ready" kind (`python3 -m blu.meet.recorder --kind ready`, Blu's own code) as a
process of its own in this session, because the microphone is this session's (PipeWire). It streams the microphone
to Blu's gate, which listens for Blu's name only and keeps nothing but the question that names Blu, for as long as
Whisper takes to read it (blu-theAGENT blu/gate/ready.py). Blu's answer comes back over the link like any other:
its line in the talk panel, and its voice on the speakers (`play`).

It runs while all of this holds, and is stopped (SIGTERM) the moment one does not:
  - Blu is running (the link is up);
  - the microphone switch is on (the top bar shows the microphone in use while it is);
  - no meeting is being recorded (meeting mode has a recorder and a way of answering of its own);
  - push-to-talk is not held (that message goes to Blu by itself);
  - the setting is on (`blu.ready`, on unless the admin turns it off).
A recorder that stops by itself is started again, after RETRY_MS, then less and less often.
"""

import os
import signal
import subprocess
import time

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from bluaos import settings
from bluaos.meeting import blu_code

SETTING = "blu.ready"
WATCH_MS = 2000
RETRY_MS = 5000
RETRY_MOST_MS = 120000
STEADY_S = 60.0                 # a recorder that ran this long had no trouble: the next retry is quick again
STOP_GRACE_MS = 5000


def ready_command(language: str) -> tuple[list[str], dict]:
    argv = [os.environ.get("BLUAOS_BLU_PYTHON") or "python3", "-m", "blu.meet.recorder", "--kind", "ready",
            "--language", language if language in ("bn", "en") else "bn"]
    env = dict(os.environ)
    env["PYTHONPATH"] = blu_code() + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return argv, env


def _launch(argv: list[str], env: dict):
    return subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, close_fds=True)


def enabled() -> bool:
    return bool(settings.get(SETTING, True))


class ReadyListener(QObject):
    changed = pyqtSignal(bool)                  # listening for Blu's name (True) or not

    def __init__(self, link, microphone_on, meeting_on, talking, language, launch=None, is_enabled=None,
                 parent: QObject | None = None):
        super().__init__(parent)
        self._link = link                       # bluaos.blulink.BluLink
        self._microphone_on = microphone_on     # () -> bool: the switch
        self._meeting_on = meeting_on           # () -> bool
        self._talking = talking                 # () -> bool: push-to-talk held
        self._language = language               # () -> "bn" | "en"
        self._launch = launch or _launch
        self._enabled = is_enabled or enabled
        self.process = None
        self._began = 0.0
        self.retry_ms = RETRY_MS
        self._held_back = False                 # waiting before a start again
        self._watch = QTimer(self)
        self._watch.setInterval(WATCH_MS)
        self._watch.timeout.connect(self._look)
        self._watch.start()
        self._again = QTimer(self)
        self._again.setSingleShot(True)
        self._again.timeout.connect(self._retry)
        link.connected.connect(lambda _up: self.update())

    @property
    def listening(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def wanted(self) -> bool:
        return bool(self._link.up and self._microphone_on() and not self._meeting_on() and not self._talking()
                    and self._enabled())

    def update(self) -> None:
        """Look again at whether Blu should be listening for its name, and start or stop the recorder."""
        if self.wanted():
            if not self.listening and not self._held_back:
                self._start()
        elif self.process is not None:
            self._stop()

    def _start(self) -> None:
        argv, env = ready_command(self._language())
        try:
            self.process = self._launch(argv, env)
            self._began = time.monotonic()
        except OSError:
            self.process = None
            self._hold_back()
            return
        self.changed.emit(True)

    def _stop(self) -> None:
        process, self.process = self.process, None
        self._again.stop()
        self._held_back = False
        if process.poll() is None:
            try:
                process.send_signal(signal.SIGTERM)
            except OSError:
                pass
            QTimer.singleShot(STOP_GRACE_MS, lambda: process.poll() is None and process.kill())
        self.changed.emit(False)

    def _look(self) -> None:
        if self.process is not None and self.process.poll() is not None:     # it stopped by itself
            self.process = None
            if time.monotonic() - self._began > STEADY_S:
                self.retry_ms = RETRY_MS
            self.changed.emit(False)
            self._hold_back()
        self.update()

    def _hold_back(self) -> None:
        self._held_back = True
        self._again.start(self.retry_ms)
        self.retry_ms = min(self.retry_ms * 2, RETRY_MOST_MS)

    def _retry(self) -> None:
        self._held_back = False
        self.update()

    def close(self) -> None:
        self._watch.stop()
        self._again.stop()
        if self.process is not None:
            self._stop()

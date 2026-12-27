"""Blu's voice and its chime, on the speakers: what Blu says aloud in a meeting in the room, and the soft chime when it
raises its hand.

A short sound played by PipeWire's PulseAudio side (`paplay`), a process of its own each time, beside the music (the
Music player is not interrupted). Blu Engine makes the voice's WAV in Blu's room; the shell only plays a file Blu names
there (`<BLU_ROOT>/room/out/voice/`), its own chime, or a meeting's recording from Home's Meetings. When it has played,
Blu is told (`played`).
"""

import os
import subprocess
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from bluaos.meeting import blu_root

CHIME = Path(__file__).resolve().parent / "data" / "sounds" / "chime.wav"
WATCH_MS = 200


def play_command(path: Path) -> list[str]:
    other = os.environ.get("BLUAOS_BLU_PLAYER")
    return [other, str(path)] if other else ["paplay", str(path)]


def _launch(argv: list[str]):
    return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            close_fds=True)


def allowed(path: Path, home: Path | None = None) -> bool:
    """Only Blu's voice folder, a meeting's recording in Home, or the chime: nothing else is played on Blu's word."""
    try:
        real = path.resolve(strict=True)
    except OSError:
        return False
    places = [(blu_root() / "room" / "out" / "voice").resolve(), CHIME.parent.resolve()]
    if home is not None:
        places.append((Path(home) / "Meetings").resolve())
    return real.is_file() and any(real.is_relative_to(place) for place in places)


class BluPlayer(QObject):
    finished = pyqtSignal(str)            # what was playing (its id) has played

    def __init__(self, home=None, launch=None, parent: QObject | None = None):
        super().__init__(parent)
        self._home = home or (lambda: None)
        self._launch = launch or _launch
        self._playing: list[tuple[str, object]] = []
        self._watch = QTimer(self)
        self._watch.setInterval(WATCH_MS)
        self._watch.timeout.connect(self._look)

    def play(self, path: str | Path, play_id: str = "") -> dict:
        path = Path(path)
        if not allowed(path, self._home()):
            return {"ok": False, "error": "not_allowed"}
        try:
            process = self._launch(play_command(path))
        except OSError:
            return {"ok": False, "error": "no_player"}
        self._playing.append((play_id, process))
        self._watch.start()
        return {"ok": True}

    def chime(self) -> dict:
        return self.play(CHIME, "")

    def stop(self) -> None:
        for _play_id, process in self._playing:
            if process.poll() is None:
                try:
                    process.terminate()
                except OSError:
                    pass

    def _look(self) -> None:
        still = []
        for play_id, process in self._playing:
            if process.poll() is None:
                still.append((play_id, process))
            elif play_id:
                self.finished.emit(play_id)
        self._playing = still
        if not still:
            self._watch.stop()

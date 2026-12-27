"""Meeting mode: the dock's Meeting button, on and off, and the meetings it leaves behind.

Turned on, recording starts at once: the shell starts Blu's recorder (`python3 -m blu.meet.recorder`, Blu's own code)
as a process of its own in this session, because the microphone and what the computer plays are this session's
(PipeWire). It writes the meeting, kept until the owner deletes it, into Home's Meetings folder:

    ~/Meetings/2026-10-31-0930/
        meeting.json      what the shell knows: kind, language, the link, when it began and ended
        audio.flac        16 kHz mono, lossless (the recorder's)
        screen.webm       an online meeting's whole screen, 1080p, a frame a second (the recorder's)

and cuts what is said into pieces in Blu's quarantine (`<BLU_ROOT>/room/quarantine/meet/<id>/`), for Blu's gate to
transcribe while the meeting goes on. The shell never reads the pieces. Turned off, the recorder is asked to stop
(SIGTERM) and finishes its files. The rest (the consent notice, the microphone switch, the nucleus, telling Blu) is
the shell window's (`ShellWindow.toggle_meeting`).

Blu's notes for a meeting are its fixed form `meeting-notes`, at `<BLU_ROOT>/room/out/meet/<id>/notes.json`.
"""

import json
import os
import re
import shutil
import signal
import subprocess
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from bluaos import settings

LANGUAGES = ("bn", "en")            # what a meeting is transcribed in: Bangla unless chosen otherwise
KINDS = ("offline", "online")
LANGUAGE_SETTING = "meeting.language"
ID = re.compile(r"^\d{4}-\d{2}-\d{2}-\d{4}(-\d{1,3})?$")
WATCH_MS = 1000                     # how often the recorder is looked at while it runs
STOP_GRACE_MS = 8000                # how long it has to finish its files after SIGTERM, before it is killed
RECORDINGS = ("audio.flac", "screen.webm")


def blu_root() -> Path:
    """Blu's room's base: BLUAOS_BLU_ROOT, else the machine's."""
    return Path(os.environ.get("BLUAOS_BLU_ROOT") or "/var/lib/blu")


def blu_code() -> str:
    """Where Blu's code is, for the recorder: BLUAOS_BLU_CODE, else the machine's."""
    return os.environ.get("BLUAOS_BLU_CODE") or "/opt/blu"


def recorder_command(meeting_id: str, kind: str, language: str, out: Path, pieces: Path) -> tuple[list[str], dict]:
    """The recorder's command line and its environment (Blu's code on its path)."""
    argv = [os.environ.get("BLUAOS_BLU_PYTHON") or "python3", "-m", "blu.meet.recorder", "--id", meeting_id,
            "--kind", kind, "--language", language, "--out", str(out), "--pieces", str(pieces)]
    if kind == "online":
        argv.append("--screen")
    code = blu_code()
    env = dict(os.environ)
    env["PYTHONPATH"] = code + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return argv, env


def new_id(now: datetime, folder: Path) -> str:
    """The meeting's name: when it began, to the minute (2026-10-31-0930); a second one that minute gets "-2"."""
    base = now.strftime("%Y-%m-%d-%H%M")
    name, n = base, 1
    while (folder / name).exists():
        n += 1
        name = f"{base}-{n}"
    return name


def _launch(argv: list[str], env: dict):
    return subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, close_fds=True)


class MeetingService(QObject):
    changed = pyqtSignal()
    failed = pyqtSignal(str)            # the recorder stopped by itself, in the middle of this meeting

    def __init__(self, home, launch=None, clock=None, parent: QObject | None = None):
        super().__init__(parent)
        self._home = home                         # () -> Path: the shell's Home
        self._launch = launch or _launch          # (argv, env) -> a process (Popen's poll, send_signal, kill)
        self._clock = clock or datetime.now       # () -> the machine's local time now
        self._process = None
        self._stopping = []                       # recorders asked to stop, still finishing their files
        self.current: dict | None = None          # the meeting on now: id, kind, language, link, started
        self.blu: dict = {}                       # what Blu last said of each meeting (`meeting-state`), by id
        self._watch = QTimer(self)
        self._watch.setInterval(WATCH_MS)
        self._watch.timeout.connect(self._look)

    # --- where things are --------------------------------------------------------------------------------------

    def folder(self) -> Path:
        return Path(self._home()) / "Meetings"

    @staticmethod
    def pieces(meeting_id: str) -> Path:
        return blu_root() / "room" / "quarantine" / "meet" / meeting_id

    @staticmethod
    def notes_path(meeting_id: str) -> Path:
        return blu_root() / "room" / "out" / "meet" / meeting_id / "notes.json"

    # --- the language the next meeting is in ---------------------------------------------------------------------

    @property
    def language(self) -> str:
        chosen = settings.get(LANGUAGE_SETTING, "bn")
        return chosen if chosen in LANGUAGES else "bn"

    def set_language(self, language: str) -> bool:
        if language not in LANGUAGES or self.current is not None:
            return False                          # a meeting's language is set before it starts
        settings.put(LANGUAGE_SETTING, language)
        self.changed.emit()
        return True

    # --- on and off ----------------------------------------------------------------------------------------------

    @property
    def on(self) -> bool:
        return self.current is not None

    def start(self, kind: str = "offline", language: str | None = None, link: str | None = None) -> dict:
        if self.current is not None:
            return {"ok": False, "error": "already_on"}
        if kind not in KINDS:
            return {"ok": False, "error": "unknown_kind"}
        language = language if language in LANGUAGES else self.language
        folder = self.folder()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            now = self._clock()
            meeting_id = new_id(now, folder)
            out = folder / meeting_id
            out.mkdir()
        except OSError:
            return {"ok": False, "error": "no_room"}
        self.current = {"id": meeting_id, "kind": kind, "language": language, "link": link,
                        "started": now.isoformat(timespec="seconds"), "ended": None, "recorder": "running"}
        self._write_record(out)
        argv, env = recorder_command(meeting_id, kind, language, out, self.pieces(meeting_id))
        try:
            self._process = self._launch(argv, env)
        except OSError:
            self._process = None
            self.current["recorder"] = "failed"
            self._write_record(out)
        if self._process is not None:
            self._watch.start()
        self.changed.emit()
        return {"ok": True, **self.current}

    def stop(self) -> dict:
        if self.current is None:
            return {"ok": False, "error": "not_on"}
        ended = dict(self.current)
        ended["ended"] = self._clock().isoformat(timespec="seconds")
        if ended["recorder"] == "running":
            ended["recorder"] = "stopped"
        self._finish(self._process)
        self._process = None
        self.current = None
        self._watch.stop()
        self._write_record(self.folder() / ended["id"], ended)
        self.changed.emit()
        return {"ok": True, **ended}

    def _finish(self, process) -> None:
        """Ask the recorder to stop and finish its files; kill it if it has not within the grace."""
        if process is None or process.poll() is not None:
            return
        try:
            process.send_signal(signal.SIGTERM)
        except OSError:
            return
        self._stopping.append(process)
        QTimer.singleShot(STOP_GRACE_MS, lambda: self._kill(process))

    def _kill(self, process) -> None:
        if process in self._stopping:
            self._stopping.remove(process)
        if process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass

    def _look(self) -> None:
        """While a meeting is on: did its recorder stop by itself?"""
        if self._process is None or self.current is None:
            return
        if self._process.poll() is not None:
            self._process = None
            self._watch.stop()
            self.current["recorder"] = "failed"
            self._write_record(self.folder() / self.current["id"])
            self.failed.emit(self.current["id"])
            self.changed.emit()

    def _write_record(self, out: Path, record: dict | None = None) -> None:
        try:
            (out / "meeting.json").write_text(json.dumps(record or self.current, ensure_ascii=False, indent=1) + "\n")
        except OSError:
            pass

    def close(self) -> None:
        """The shell is going: a meeting on is ended properly."""
        if self.current is not None:
            self.stop()

    # --- what Blu says, and what is kept -------------------------------------------------------------------------

    def take_blu_state(self, message: dict) -> None:
        meeting_id = message.get("id")
        if isinstance(meeting_id, str) and ID.match(meeting_id):
            self.blu[meeting_id] = {key: message.get(key) for key in
                                    ("on", "kind", "language", "pieces", "transcribed", "status", "notes")}
            self.changed.emit()

    def notes(self, meeting_id: str) -> dict | None:
        """Blu's notes for a meeting (its fixed form), or None while there are none."""
        if not ID.match(meeting_id or ""):
            return None
        try:
            notes = json.loads(self.notes_path(meeting_id).read_text())
        except (OSError, ValueError):
            return None
        return notes if isinstance(notes, dict) and notes.get("form") == "meeting-notes" else None

    def plan(self, meeting_id: str) -> list[dict]:
        """What Blu found to do while the meeting ran (blu-theAGENT: live-plan.json beside the notes): each item's kind
        (task, mail, reminder), who, what, and what Blu did with it."""
        if not ID.match(meeting_id or ""):
            return []
        try:
            data = json.loads((self.notes_path(meeting_id).parent / "live-plan.json").read_text())
        except (OSError, ValueError):
            return []
        items = data.get("items") if isinstance(data, dict) else None
        return [{k: str(i.get(k, ""))[:300] for k in ("kind", "who", "what", "done", "at", "when")}
                for i in (items or []) if isinstance(i, dict)][:300]

    def meetings(self) -> list[dict]:
        """Every meeting kept, newest first: what was recorded, and how far Blu is with it."""
        rows = []
        try:
            folders = [f for f in self.folder().iterdir() if f.is_dir() and ID.match(f.name)]
        except OSError:
            folders = []
        for folder in sorted(folders, key=lambda f: f.name, reverse=True):
            try:
                record = json.loads((folder / "meeting.json").read_text())
            except (OSError, ValueError):
                record = {"id": folder.name}
            files = {}
            for name in RECORDINGS:
                try:
                    files[name] = (folder / name).stat().st_size
                except OSError:
                    pass
            current = self.current is not None and self.current["id"] == folder.name
            rows.append({"id": folder.name, "kind": record.get("kind"), "language": record.get("language"),
                         "link": record.get("link"), "started": record.get("started"), "ended": record.get("ended"),
                         "recorder": record.get("recorder"), "on": current, "files": files,
                         "audio": str(folder / "audio.flac") if "audio.flac" in files else None,
                         "blu": self.blu.get(folder.name), "notes": self.notes(folder.name),
                         "plan": self.plan(folder.name)})
        return rows

    def delete(self, meeting_id: str) -> dict:
        """The owner deletes a meeting's recordings: its folder in Home goes. Never the one being recorded."""
        if not ID.match(meeting_id or ""):
            return {"ok": False, "error": "unknown"}
        if self.current is not None and self.current["id"] == meeting_id:
            return {"ok": False, "error": "recording"}
        folder = self.folder() / meeting_id
        if not folder.is_dir():
            return {"ok": False, "error": "unknown"}
        try:
            shutil.rmtree(folder)
        except OSError:
            return {"ok": False, "error": "failed"}
        self.blu.pop(meeting_id, None)
        self.changed.emit()
        return {"ok": True}

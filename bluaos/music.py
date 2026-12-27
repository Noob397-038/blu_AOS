"""Music: the person's own music, from BLU_FILES/Music (the portable SSD's) and Home/Music, played by Blu AOS's sound
process (bluaos/sound.py), which the shell keeps (so music goes on when the Music app's window is closed).

    Library        the folders to play from and what is in them: browsed by folder, nothing outside them reached
    MusicService   what is playing, the queue it is in, shuffle and repeat, the volume; and what the computer plays,
                   heard for the nucleus (`sound`)

What can be asked of it: play a track (the rest of its folder after it), play a folder (in order or shuffled),
pause, resume, the next and the previous track, seek, the volume, shuffle, repeat (off, all, one). What it says:
`changed` (its state, for the Music app and the dashboard), `sound` (what the nucleus shows of what the computer plays
and its microphone hears: how loud, the bass, mids and highs, and a beat as it comes; silence is all 0), and `heard`
(how loud each is in dB, and through what device, as whom: Settings › Sound shows it). The microphone is heard only
while the person's switch allows it (`allow_microphone`; bluaos/microphone.py).

The sound process is reached through a `Transport` (a real one runs `python3 -m bluaos.sound`; the tests hand in their
own). If it stops, nothing plays until something is asked again, when it is started again.
"""

import json
import random
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote

from PyQt6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, pyqtSignal

from bluaos import settings, tags

FORMATS = ("mp3", "m4a", "aac", "flac", "wav", "ogg", "oga", "opus")
REPEATS = ("off", "all", "one")
SETTING = "music"                  # {"volume": 0.8, "shuffle": false, "repeat": "off"}
RESTART_PREVIOUS_AFTER = 3.0       # seconds into a track: Previous starts it again rather than going back
DEFAULT_VOLUME = 0.8
CHANGED_MS = 120                   # several changes at once are said once
RESTARTS, RESTART_WINDOW, RESTART_MS = 3, 60.0, 2000    # the sound process started again by itself: at most 3 a minute


def hidden(name: str) -> bool:
    return name.startswith(".") or name in ("lost+found", "$RECYCLE.BIN", "System Volume Information")


def playable(name: str) -> bool:
    return "." in name and name.rsplit(".", 1)[1].lower() in FORMATS and not hidden(name)


@dataclass(frozen=True)
class Root:
    id: str              # "home", "files"
    name: str            # as it is shown: "Home", "BLU_FILES"
    path: Path           # its Music folder


class Library:
    """The folders music is played from, and what is in them. Every id is a root and a path inside it, resolved and
    refused unless it stays inside (a link out of the folder leads nowhere)."""

    def __init__(self, roots):
        self._roots = roots                  # () -> list[Root]: Home/Music, and BLU_FILES/Music when it is there

    def roots(self) -> list[Root]:
        return list(self._roots())

    def root(self, root_id: str) -> Root | None:
        return next((r for r in self.roots() if r.id == root_id), None)

    @staticmethod
    def track_id(root_id: str, relative: str) -> str:
        return f"{root_id}|{quote(relative)}"

    def resolve(self, root_id: str, relative: str) -> Path | None:
        root = self.root(root_id)
        if root is None:
            return None
        parts = [p for p in relative.split("/") if p]
        if any(p in (".", "..") or hidden(p) or "\x00" in p for p in parts):
            return None
        try:
            base = root.path.resolve(strict=True)
            real = base.joinpath(*parts).resolve(strict=True)
        except (OSError, ValueError):
            return None
        if real != base and base not in real.parents:
            return None
        return real

    def track(self, track_id: str) -> tuple[Root, str, Path] | None:
        root_id, bar, encoded = track_id.partition("|")
        relative = unquote(encoded)
        real = self.resolve(root_id, relative) if bar else None
        if real is None or not real.is_file() or not playable(real.name):
            return None
        return self.root(root_id), relative, real

    def list(self, root_id: str, path: str = "") -> dict:
        """A folder: its folders, then its tracks, by name. A Music folder not made yet is an empty one."""
        root = self.root(root_id)
        if root is not None and not path.strip("/") and not root.path.exists():
            return {"ok": True, "root": root_id, "path": "", "crumbs": [], "folders": [], "tracks": []}
        real = self.resolve(root_id, path)
        if real is None or not real.is_dir():
            return {"ok": False, "error": "not_found"}
        folders, tracks = [], []
        try:
            names = sorted(real.iterdir(), key=lambda p: p.name.casefold())
        except OSError:
            return {"ok": False, "error": "unreadable"}
        relative = "/".join(p for p in path.split("/") if p)
        for entry in names:
            if hidden(entry.name):
                continue
            inner = f"{relative}/{entry.name}" if relative else entry.name
            try:
                inside = entry.resolve(strict=True)
            except OSError:
                continue
            base = self.root(root_id).path.resolve()
            if inside != base and base not in inside.parents:
                continue
            if inside.is_dir():
                folders.append({"name": entry.name, "path": inner})
            elif inside.is_file() and playable(entry.name):
                own = tags.describe(inside, entry.name)          # its own tags, cleaned; its name where it has none
                tracks.append({"id": self.track_id(root_id, inner), "name": entry.name, "title": own.title,
                               "artist": own.artist, "album": own.album, "format": entry.name.rsplit(".", 1)[1].lower()})
        parts = [p for p in relative.split("/") if p]
        crumbs = [{"name": p, "path": "/".join(parts[:i + 1])} for i, p in enumerate(parts)]
        return {"ok": True, "root": root_id, "path": relative, "crumbs": crumbs, "folders": folders, "tracks": tracks}

    def tracks_in(self, root_id: str, path: str) -> list[str]:
        listing = self.list(root_id, path)
        return [t["id"] for t in listing.get("tracks", [])] if listing.get("ok") else []


def title_of(name: str) -> str:
    """A track's name when its own tags have none: the file's name, without its kind, the "01 - " before it and the
    web addresses download sites put in it."""
    return tags.clean(tags.name_title(name)) or tags.name_title(name)


class Transport(QObject):
    """The sound process, as the shell has it: send() a dict, `said` says what it said."""
    said = pyqtSignal(dict)            # what the sound process said: one of its lines
    stopped = pyqtSignal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._process: QProcess | None = None
        self._buffer = b""

    def running(self) -> bool:
        return self._process is not None and self._process.state() != QProcess.ProcessState.NotRunning

    def start(self) -> None:
        if self.running():
            return
        process = QProcess(self)
        process.setWorkingDirectory(str(Path(__file__).resolve().parents[1]))
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("PYTHONUNBUFFERED", "1")
        process.setProcessEnvironment(environment)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        process.readyReadStandardOutput.connect(self._read)
        process.readyReadStandardError.connect(lambda: process.readAllStandardError())   # GStreamer's chatter: not kept
        process.finished.connect(self._finished)
        process.start(sys.executable, ["-m", "bluaos.sound"])
        self._process = process

    def send(self, what: dict) -> None:
        if not self.running():
            self.start()
        self._process.write((json.dumps(what) + "\n").encode())

    def close(self) -> None:
        if self.running():
            self._process.write(b'{"do": "quit"}\n')
            if not self._process.waitForFinished(1500):
                self._process.kill()
                self._process.waitForFinished(1000)

    def _read(self) -> None:
        self._buffer += bytes(self._process.readAllStandardOutput())
        *lines, self._buffer = self._buffer.split(b"\n")
        for line in lines:
            try:
                said = json.loads(line)
            except ValueError:
                continue
            if isinstance(said, dict):
                self.said.emit(said)

    def _finished(self, *_args) -> None:
        self._buffer = b""
        self.stopped.emit()


class MusicService(QObject):
    changed = pyqtSignal()
    sound = pyqtSignal(float, float, float, float, float, float, float)  # level, bass, mids, highs, beat, voice,
                                                                        # energy: 0..1

    def __init__(self, library: Library, transport: Transport | None = None, parent: QObject | None = None):
        super().__init__(parent)
        self.library = library
        self.transport = transport or Transport(self)
        self.transport.said.connect(self._heard)
        self.transport.stopped.connect(self._gone)
        saved = settings.get(SETTING) or {}
        saved = saved if isinstance(saved, dict) else {}
        self.volume = min(max(float(saved.get("volume", DEFAULT_VOLUME)), 0.0), 1.0) \
            if isinstance(saved.get("volume", DEFAULT_VOLUME), (int, float)) else DEFAULT_VOLUME
        self.shuffle = bool(saved.get("shuffle", False))
        self.repeat = saved.get("repeat") if saved.get("repeat") in REPEATS else "off"
        self.status = "stopped"           # stopped, loading, playing, paused
        self.queue: list[str] = []        # the tracks of the folder being played, in its order
        self.order: list[int] = []        # the order they are played in (shuffled or not)
        self.at = -1                      # where in `order` the current track is
        self.position = 0.0
        self.duration: float | None = None
        self.tags: dict = {}
        self.error = ""
        self._failures = 0                # tracks in a row that would not play: past the queue's length, it stops
        self.listening = False            # whether anything wants the computer's sound heard
        self.microphone = False           # whether the microphone may be heard too: the person's switch
        self._listeners: set[str] = set()   # who does: "nucleus" (while it shows), "settings" (its levels, while they show)
        self.levels: dict = {"out": None, "in": None}   # how loud each ear hears now, in dBFS (None: not hearing)
        self.hearing: dict = {}           # what is heard, through what, as whom (the sound process's "hearing")
        self.shown: dict = {"level": 0.0, "gain": 1.0}  # what the nucleus is given now: its level and the gain on it
        self._beat_at = -1.0              # when the last beat came
        self._restarts: list[float] = []  # when the sound process was started again by itself (a few, then no more)
        self._announce = QTimer(self)
        self._announce.setSingleShot(True)
        self._announce.setInterval(CHANGED_MS)
        self._announce.timeout.connect(self.changed.emit)

    # --- what is playing ---------------------------------------------------------------------------------------

    def current(self) -> str:
        return self.queue[self.order[self.at]] if 0 <= self.at < len(self.order) else ""

    def state(self) -> dict:
        current = self.current()
        found = self.library.track(current) if current else None
        track = None
        if found is not None:
            root, relative, real = found
            folder = relative.rpartition("/")[0]
            track = {"id": current, "name": real.name, "title": self.tags.get("title") or title_of(real.name),
                     "artist": self.tags.get("artist", ""), "album": self.tags.get("album", ""),
                     "root": root.id, "root_name": root.name, "folder": folder,
                     "folder_name": folder.rpartition("/")[2] or root.name}
        upcoming = [self.queue[i] for i in self.order[self.at + 1:self.at + 21]] if self.at >= 0 else []
        return {"status": self.status if track else "stopped", "track": track, "position": self.position,
                "duration": self.duration, "volume": self.volume, "shuffle": self.shuffle, "repeat": self.repeat,
                "error": self.error, "count": len(self.queue), "index": self.at,
                "next": [{"id": t, "title": self._title(t)} for t in upcoming],
                "roots": [{"id": r.id, "name": r.name} for r in self.library.roots()]}

    def _title(self, track_id: str) -> str:
        found = self.library.track(track_id)
        return tags.describe(found[2]).title if found else title_of(unquote(track_id.partition("|")[2]).rpartition("/")[2])

    def _changed(self) -> None:
        if not self._announce.isActive():
            self._announce.start()

    def _remember(self) -> None:
        settings.put(SETTING, {"volume": round(self.volume, 3), "shuffle": self.shuffle, "repeat": self.repeat})

    # --- asking it -------------------------------------------------------------------------------------------

    def play_track(self, track_id: str) -> dict:
        """Play one track; the rest of its folder follows it (in order, or shuffled)."""
        found = self.library.track(track_id)
        if found is None:
            return {"ok": False, "error": "not_found"}
        root, relative, _real = found
        folder = relative.rpartition("/")[0]
        self.queue = self.library.tracks_in(root.id, folder) or [track_id]
        start = self.queue.index(track_id) if track_id in self.queue else 0
        self._arrange(start)
        self._failures = 0
        self._start()
        return {"ok": True}

    def play_folder(self, root_id: str, path: str = "", shuffle: bool | None = None) -> dict:
        tracks = self.library.tracks_in(root_id, path)
        if not tracks:
            return {"ok": False, "error": "empty"}
        if shuffle is not None and shuffle != self.shuffle:
            self.shuffle = shuffle
            self._remember()
        self.queue = tracks
        self._arrange(random.randrange(len(tracks)) if self.shuffle else 0)
        self._failures = 0
        self._start()
        return {"ok": True}

    def _arrange(self, first: int) -> None:
        """The order to play the queue in, `first` first: the folder's own order, or shuffled after it."""
        if self.shuffle:
            rest = [i for i in range(len(self.queue)) if i != first]
            random.shuffle(rest)
            self.order = [first] + rest
            self.at = 0
        else:
            self.order = list(range(len(self.queue)))
            self.at = first

    def _start(self) -> None:
        current = self.current()
        found = self.library.track(current) if current else None
        if found is None:
            self.status, self.position, self.duration = "stopped", 0.0, None
            self._changed()
            return
        own = tags.describe(found[2])          # what it is called, at once: before the sound process says its tags
        self.status, self.position, self.duration = "loading", 0.0, None
        self.tags = {k: v for k, v in (("title", own.title), ("artist", own.artist), ("album", own.album)) if v}
        self.transport.send({"do": "play", "path": str(found[2]), "volume": self.volume})
        self._changed()

    def toggle(self) -> dict:
        if self.status == "playing":
            return self.pause()
        if self.status in ("paused", "loading"):
            return self.resume()
        if self.current():
            self._start()
            return {"ok": True}
        return {"ok": False, "error": "nothing"}

    def pause(self) -> dict:
        if self.status not in ("playing", "loading"):
            return {"ok": False, "error": "not_playing"}
        self.transport.send({"do": "pause"})
        self.status = "paused"
        self._changed()
        return {"ok": True}

    def resume(self) -> dict:
        if self.status != "paused":
            return self.toggle() if self.status == "stopped" else {"ok": True}
        self.transport.send({"do": "resume"})
        self.status = "playing"
        self._changed()
        return {"ok": True}

    def stop(self) -> dict:
        self.transport.send({"do": "stop"})
        self.status, self.position = "stopped", 0.0
        self._changed()
        return {"ok": True}

    def next(self, ended: bool = False) -> dict:
        """The next track: after the last, the first again with repeat on, or the end. A track that ends by itself
        plays again with repeat one; Next goes on whatever repeat says."""
        if not self.queue:
            return {"ok": False, "error": "nothing"}
        if ended and self.repeat == "one":
            self._start()
            return {"ok": True}
        if self.at + 1 < len(self.order):
            self.at += 1
        elif self.repeat == "all" or (not ended and self.repeat == "one"):
            if self.shuffle:
                self._arrange(random.randrange(len(self.queue)))
            else:
                self.at = 0
        else:
            self.at = 0                            # at the end: back to the first, stopped, as a player does
            self.status, self.position, self.duration, self.tags = "stopped", 0.0, None, {}
            if not ended:
                self.transport.send({"do": "stop"})
            self._changed()
            return {"ok": True, "ended": True}
        self._start()
        return {"ok": True}

    def previous(self) -> dict:
        if not self.queue:
            return {"ok": False, "error": "nothing"}
        if self.position > RESTART_PREVIOUS_AFTER and self.status in ("playing", "paused"):
            return self.seek(0.0)
        if self.at > 0:
            self.at -= 1
        elif self.repeat == "all":
            self.at = len(self.order) - 1
        self._start()
        return {"ok": True}

    def seek(self, seconds: float) -> dict:
        if not self.current() or self.status not in ("playing", "paused", "loading"):
            return {"ok": False, "error": "not_playing"}
        seconds = max(0.0, float(seconds))
        if self.duration:
            seconds = min(seconds, max(self.duration - 0.5, 0.0))
        self.position = seconds
        self.transport.send({"do": "seek", "seconds": seconds})
        self._changed()
        return {"ok": True}

    def set_volume(self, value: float) -> dict:
        self.volume = min(max(float(value), 0.0), 1.0)
        if self.transport.running():
            self.transport.send({"do": "volume", "value": self.volume})
        self._remember()
        self._changed()
        return {"ok": True}

    def set_shuffle(self, on: bool) -> dict:
        self.shuffle = bool(on)
        if self.queue and self.at >= 0:
            current = self.order[self.at]
            self._arrange(current)
        self._remember()
        self._changed()
        return {"ok": True}

    def set_repeat(self, mode: str) -> dict:
        if mode not in REPEATS:
            return {"ok": False, "error": "invalid"}
        self.repeat = mode
        self._remember()
        self._changed()
        return {"ok": True}

    def listen(self, on: bool, who: str = "nucleus") -> None:
        """Hear what the computer plays and its microphone hears, for `who` (the nucleus while it is on the screen,
        Settings while its levels are), or stop hearing it for them; heard while anyone wants it."""
        (self._listeners.add if on else self._listeners.discard)(who)
        on = bool(self._listeners)
        if on == self.listening:
            return
        self.listening = on
        if on or self.transport.running():
            self._ask_listen(on)
        if not on:
            self.levels = {"out": None, "in": None}
            self.shown = {"level": 0.0, "gain": 1.0}
            self.sound.emit(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    def _ask_listen(self, on: bool) -> None:
        if on:                                   # the switch first, so the microphone's ear opens with the other or not
            self.transport.send({"do": "microphone", "on": self.microphone})
        self.transport.send({"do": "listen", "on": on})

    def allow_microphone(self, on: bool) -> None:
        """The person's microphone switch: off, nothing is heard from the microphone at all (its ear stays closed)."""
        on = bool(on)
        if on == self.microphone:
            return
        self.microphone = on
        if self.transport.running():
            self.transport.send({"do": "microphone", "on": on})

    def _listen_again(self) -> None:
        if self.listening and not self.transport.running():
            self._ask_listen(True)

    def heard(self) -> dict:
        """For Settings › Sound: how loud each ear hears now (dBFS); what the nucleus is given (the same level it shows,
        the gain on it, and whether a beat came in the last fifth of a second); and what is heard, through what, as
        whom."""
        recent = self.listening and time.monotonic() - self._beat_at < 0.2
        return {"listening": self.listening, "levels": dict(self.levels),
                "nucleus": {**self.shown, "beat": recent}, **self.hearing, "running": self.transport.running()}

    def close(self) -> None:
        self.transport.close()

    # --- what the sound process says ----------------------------------------------------------------------------

    def _heard(self, said: dict) -> None:
        kind = said.get("ev")
        if kind == "sound":
            values = [min(max(float(said.get(k) or 0.0), 0.0), 1.0) for k in ("level", "low", "mid", "high", "beat")]
            energy = said.get("energy", said.get("level"))                  # (an older sound process: its level)
            extra = [min(max(float(v or 0.0), 0.0), 1.0) for v in (said.get("voice"), energy)]
            self.sound.emit(*values, *extra)
            self.levels = {k: float(said[k]) if isinstance(said.get(k), (int, float)) else None for k in ("out", "in")}
            if values[4] > 0.2:
                self._beat_at = time.monotonic()
            gain = said.get("gain")
            self.shown = {"level": values[0], "gain": float(gain) if isinstance(gain, (int, float)) else 1.0}
            return
        if kind == "hearing":
            self.hearing = {k: v for k, v in said.items() if k != "ev"}
            return
        if kind == "playing":
            self.status, self._failures, self.error = "playing", 0, ""
        elif kind == "paused":
            self.status = "paused"
        elif kind == "position":
            self.position = float(said.get("position") or 0.0)
            duration = said.get("duration")
            self.duration = float(duration) if duration else self.duration
        elif kind == "tags":
            # GStreamer's reading of the same tags: it fills in only what ours did not find, cleaned the same way.
            for key in ("title", "artist", "album"):
                value = tags.clean(str(said.get(key) or ""))
                if value and not self.tags.get(key):
                    self.tags[key] = value
        elif kind == "ended":
            self.next(ended=True)
            return
        elif kind == "error":
            if not said.get("path"):                # the monitor, not a track: the nucleus just stays calm, and the
                print(f"bluaos music: {said.get('message', '')}", file=sys.stderr, flush=True)   # journal says why
                return
            self.error = "unplayable"
            self._failures += 1
            if self._failures >= max(len(self.queue), 1):
                self.status = "stopped"             # nothing in the queue will play
            else:
                self.next(ended=True) if self.repeat != "one" else self._skip()
                return
        elif kind == "ready" and self.listening:
            self._ask_listen(True)
        self._changed()

    def _skip(self) -> None:
        repeat, self.repeat = self.repeat, "off"
        self.next(ended=True)
        self.repeat = repeat

    def _gone(self) -> None:
        """The sound process stopped: what played stops, and it is started again when something is asked. While the
        nucleus listens it is started again by itself, a few times (not for ever, if it cannot stay up)."""
        if self.status in ("playing", "loading", "paused"):
            self.status = "stopped"
            self.position = 0.0
        self.sound.emit(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        self.levels, self.hearing = {"out": None, "in": None}, {}
        if self.listening:
            now = time.monotonic()
            self._restarts = [t for t in self._restarts if now - t < RESTART_WINDOW] + [now]
            if len(self._restarts) <= RESTARTS:
                QTimer.singleShot(RESTART_MS, self._listen_again)
        self._changed()

"""Blu AOS's sound process: plays music, and hears what the computer plays and what its microphone hears. The shell
runs it (bluaos/music.py) and talks to it in lines of JSON, one a line, on its input and output:  python3 -m bluaos.sound

It is a process of its own so that what goes wrong in it (a damaged file, a decoder that crashes) never stops the
shell, and so that music goes on when the Music app's window is closed. GStreamer does the work: playbin for a file
(mp3, m4a/aac, flac, wav, ogg); and two ears, `level` and `spectrum` measuring in C fifty times a second: the
default output's monitor (whatever any app plays: music, a video in the Browser) and the default microphone.

Asked (one line each):
    {"do": "play", "path": "/home/blu/Music/song.mp3", "volume": 0.8}
    {"do": "pause"} {"do": "resume"} {"do": "stop"} {"do": "seek", "seconds": 42.0} {"do": "volume", "value": 0.5}
    {"do": "listen", "on": true}     hear the computer, and the microphone if it is allowed (only while the nucleus, or
                                     Settings' levels, are on the screen)
    {"do": "microphone", "on": true} the person's microphone switch (bluaos/microphone.py): off, the default, its ear is
                                     never opened, and nothing is heard from it at all
    {"do": "quit"}
Said (one line each):
    {"ev": "ready", "formats": [...]}     {"ev": "playing", "path": ...}   {"ev": "paused"}   {"ev": "stopped"}
    {"ev": "position", "position": 12.5, "duration": 201.0}   {"ev": "tags", "title": ..., "artist": ..., "album": ...}
    {"ev": "ended"}   {"ev": "error", "path": ..., "message": ...}
    {"ev": "sound", "level": 0.42, "low": 0.6, "mid": 0.3, "high": 0.1, "beat": 0.8, "voice": 0.0, "energy": 0.3,
     "gain": 1.7, "out": -23.5, "in": -51.0}
        what the nucleus shows (0..1 each: quiet sound lifted by `gain`, louder sound still larger, silence all 0), a beat
        or an onset as it comes (its strength; 0 between), the microphone's own share (`voice`, lifted the same: a voice
        speaking), how loud it is before the lift (`energy`: how dramatic, quiet sound less than loud), and how loud
        each ear hears now, in dBFS (None: not hearing)
    {"ev": "hearing", "user": "blu", "server": ..., "microphone": false,
     "output": {"state": "on", "device": ..., "error": "", "floor": -70},
     "input": {"state": "off", "device": "", "error": "", "floor": -38, "noise": false}}
        what is heard, through what, as whom; whether the microphone is allowed; each ear's noise floor (dBFS: its steady
        background, learned, and ignored) and whether the microphone sends only noise; said when any of it changes
        (Settings shows it)

Each ear has a floor, and nothing under it moves the nucleus or is lifted by the gain. What the computer plays is
digital, and its silence is silence: its floor is fixed. The microphone's follows what it hears all the time (a room's
hum, a fan, a broken microphone's hiss) as against what comes and goes (a voice): see `Background`.

In silence it does almost nothing: after QUIET_S with nothing to show, the ears measure ten times a second instead of
fifty and a line is said twice a second; the first sound brings back fifty a second.

Each ear opens straight on the default device, whatever plays (1.1.11.0 opened the monitor only while PulseAudio's list
of streams had one, which the ASUS never had for the Browser's sound), follows the default as it changes, and is opened
again by itself if it fails (no sound server yet as the session starts, a card unplugged): after 3 s, then twice as
long each time, up to a minute.

For the tests only: BLUAOS_SOUND_SINK names where music goes instead of the sound card ("fakesink": nowhere, at the
music's own pace); BLUAOS_SOUND_SOURCE what is heard instead of the monitor, and BLUAOS_SOUND_MIC instead of the
microphone (GStreamer sources, e.g. a test tone). With BLUAOS_SOUND_SOURCE and no BLUAOS_SOUND_MIC, there is no
microphone.
"""

import getpass
import json
import math
import os
import subprocess
import sys
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

FORMATS = ("mp3", "m4a", "aac", "flac", "wav", "ogg", "oga", "opus")
TICK_MS = 500                       # how often the position is said while playing
SOUND_NS = 20_000_000               # 50 measurements a second: a sound is seen within a few hundredths of a second
RATE = 16000                        # what is measured: enough for bass, mids and highs
BANDS = 32                          # spectrum bands of RATE / 2 / BANDS = 250 Hz each
FLOOR_DB = -60.0                    # `loudness`: quieter than this is silence
OUTPUT_FLOOR = -70.0                # what the computer plays is digital: its silence is silence, all of what is above heard
MIC_FLOOR = (-66.0, -6.0)           # the microphone's silence is its background's: its floor is learned, within these
LEARN_S, PART_S = 20.0, 2.0         # the background: what was heard in the last 20 s, in parts of 2 s (`Background`)
TOP, WIDEST = 0.98, 12.0            # a part's top: all it heard but its loudest 2 %, and never more than this many dB
                                    # over its quietest fifth (a voice's part is wide: its quiet is the room's)
FLOOR_MARGIN = 4.0                  # the floor: this many dB over the quietest part's top
STEADY_PARTS, STEADY_DB = 3, 5.0    # a steady background: this many parts in a row alike (their quiet fifths, and their
STEADY_WIDTH = 14.0                 # loud fifths, within this many dB), each narrow (its loud fifth no more than this over
HOLD_DB = 6.0                       # its quiet one: a voice's part is wider); it holds while what is under everything
COVER_MARGIN, COVER_MOST = 2.0, 24.0    # else stays within HOLD_DB of it; it is covered whole: its loudest and this over
                                    # it, but never more than COVER_MOST over its quiet (a voice over it is still heard)
COVER_FALL = 1.0                    # dB each half second it comes down, once the background has been quieter (typing ended)
SUSTAIN_S = 0.05                    # the microphone counts once it has been over its floor this long: a syllable lasts
                                    # longer than that, a crackle does not
NOISE_TOP, NOISE_SPREAD = -44.0, 10.0   # a steady background covered over this (well over a quiet room's), or wandering
                                    # over this many dB: the microphone sends only noise
QUIET_S = 2.0                       # nothing to show for this long: measured ten times a second, not fifty, and a line
QUIET_NS = 100_000_000              # said only every QUIET_SAY_S; the first sound brings back fifty a second
QUIET_SAY_S = 0.5
AGC_HALF_LIFE = 4.0                 # how fast the loudest of late is forgotten
MIN_PEAK = 0.18                     # what the gain is never set by less than: a whisper is not made a shout
GAIN_TARGET, GAIN_POWER, MAX_GAIN = 0.85, 0.65, 2.6   # quiet sound lifted toward the target, part of the way, so louder
                                    # stays larger than quieter; never more than this
GATE = 0.06                         # quieter than this (before the gain) is silence: the nucleus is still in a quiet room
BAND_RANGE = 36.0                   # a band this far (dB) under the loudest one is nothing: what a tone spills, not music
BEAT_DB, BEAT_GAP_S = 3.5, 0.11     # a beat: the bass this many dB above its own last third of a second; and not two in
ONSET_DB = 4.0                      # this; an onset (a syllable, a note, any sudden sound): the level this many dB above
SLOW_S = 0.35                       # its own; the averages they are measured against, over about this long
EXPAND, EXPAND_S = 2.5, 0.5        # the level's movement round its own last half second, made this much wider: each
                                    # syllable and note shows, a steady sound stays where it is
VOICE_EXPAND, VOICE_EXPAND_S = 1.8, 0.3    # and the voice's round its own last third of a second: each syllable pulses
SYLLABLE = 0.4                      # the most the microphone's beats are: a voice's syllables (its pitch is in the bass)
                                    # kick the nucleolus, but only a beat of what the computer plays sends a shock ring
STALE_S = 0.25                      # an ear's last measurement counts this long
# The ears: the default output's monitor (what the computer is playing) and the default microphone. (1.1.9.0 and
# 1.1.10.0 quoted the client's name wrongly, a syntax error GStreamer refused; test_sound parses these very lines.)
MONITOR = 'pulsesrc device=@DEFAULT_MONITOR@ client-name="Blu AOS nucleus" buffer-time=40000 latency-time=10000'
MICROPHONE = ('pulsesrc device=@DEFAULT_SOURCE@ client-name="Blu AOS nucleus (microphone)" buffer-time=40000 '
              'latency-time=10000')
AGAIN_S, AGAIN_MOST_S = 3, 60      # an ear that failed is opened again after 3 s, then twice as long each time, to a minute
NOTHING_S = 5                       # an ear that has measured nothing this long has failed (a device that gives no sound:
                                    # the VM's microphone stayed "starting" for ever)


def monitor_description(source: str | None = None, name: str = "ear") -> str:
    """The pipeline that hears `source` (the monitor, unless given another) and measures it."""
    return (f"{source or MONITOR} name={name}-source ! audioconvert ! audioresample ! audio/x-raw,channels=1,rate={RATE} ! "
            f"level name={name}-level interval={SOUND_NS} post-messages=true ! "
            f"spectrum name={name}-spectrum bands={BANDS} interval={SOUND_NS} threshold={int(FLOOR_DB) - 20} "
            f"post-messages=true message-magnitude=true ! fakesink sync=false")


def say(event: str, **fields) -> None:
    sys.stdout.write(json.dumps({"ev": event, **fields}) + "\n")
    sys.stdout.flush()


def loudness(db: float, floor: float = FLOOR_DB) -> float:
    """A level in dB (0 is the loudest) as 0..1, as it is heard: `floor` and below is silence."""
    if db is None or not math.isfinite(db) or db <= floor:
        return 0.0
    return min(max((db - floor) / -floor, 0.0), 1.0)


def bands(magnitudes: list[float], floor: float = FLOOR_DB) -> tuple[float, float, float]:
    """Bass (up to 250 Hz), mids (500 Hz to 2 kHz) and highs (2 to 8 kHz), from 32 bands of 250 Hz each, in dB. The band
    between bass and mids is left out: a bass note spills into it, and would light the mids too. So is any band more
    than BAND_RANGE under the loudest: what a note spills round itself."""
    top = max(magnitudes, default=floor)
    gate = max(floor, top - BAND_RANGE)

    def part(values):
        return max((loudness(v, floor) for v in values if v >= gate), default=0.0)
    return part(magnitudes[:1]), part(magnitudes[2:8]), part(magnitudes[8:])


@dataclass
class Reading:
    """One ear's last measurement: how loud (dBFS, the louder channel's), and the spectrum's bands (dB); when it came, and
    when the sound it measured ended by its ear's own clock (s; None: not known)."""
    rms: float
    peak: float
    magnitudes: list[float] = field(default_factory=list)
    at: float = 0.0
    clock: float | None = None


class Onsets:
    """One ear's sudden rises: a beat (the bass leaping above its own last third of a second, in dB) and an onset (the
    whole level leaping, as a syllable or a struck note does). Measured in dB against a slow average, so a loud song and
    a quiet one have their beats alike."""

    def __init__(self):
        self.bass = None
        self.level = None
        self.last_beat = -1.0

    def frame(self, bass_db: float, level_db: float, bass: float, level: float, step: float, now: float) -> float:
        """This frame's beat or onset strength (0..1), 0 if none."""
        follow = 1.0 - math.exp(-step / SLOW_S)
        bass_db = max(bass_db, FLOOR_DB - 20) if math.isfinite(bass_db) else FLOOR_DB - 20
        level_db = max(level_db, FLOOR_DB - 20) if math.isfinite(level_db) else FLOOR_DB - 20
        if self.bass is None:
            self.bass, self.level = bass_db, level_db
        rise_bass, rise_level = bass_db - self.bass, level_db - self.level
        self.bass += (bass_db - self.bass) * follow
        self.level += (level_db - self.level) * follow
        if now - self.last_beat < BEAT_GAP_S:
            return 0.0
        strength = 0.0
        if rise_bass > BEAT_DB and bass > 0.15:
            strength = min(max((rise_bass - 2.5) / 6.0, 0.35), 1.0) * min(1.0, 0.4 + bass)
        elif rise_level > ONSET_DB and level > 0.12:
            strength = min(max((rise_level - 3.0) / 9.0, 0.25), 0.7)
        if strength:
            self.last_beat = now
        return strength


class Background:
    """One ear's steady background, learned from what it hears: what is there all the time (a room's hum, a fan, a broken
    microphone's hiss) as against what comes and goes (a voice, a note). What it heard in the last LEARN_S is kept in
    parts of PART_S, and each part's top taken: all it heard but its loudest 2 %, and no more than WIDEST over its quiet
    fifth (noise is narrow; a part with a voice in it is wide, and between its syllables is the room). The quietest
    part's top is the background's: a voice falls silent in some part of twenty seconds, and noise never does. The floor
    is FLOOR_MARGIN over it, within `least` and `most`; what is under it is nothing to the nucleus. It comes down as soon
    as a quieter part is heard, and goes up only once every part kept is louder.

    And a background that is the same in every part (STEADY_PARTS in a row alike: a room, a fan, a broken microphone's
    hiss and crackle) is covered whole: the floor is over the loudest it has sent (`cover`), so that not one crackle of
    it moves the nucleus. A voice over it is still heard (the cover is never more than COVER_MOST over the background's
    quiet), and does not end it: it holds for as long as the same background is under everything else (coming down
    slowly once the background has been quieter for a while: typing has ended), and ends when that changes (the noise
    goes, or grows, and is learnt again). Covered loud, or wandering widely, it is noise: the
    microphone sends only noise (`noise`)."""

    def __init__(self, least: float, most: float, start: float):
        self.least, self.most = least, most
        self.floor = min(max(start, least), most)
        self.noise = False
        self.parts: deque[tuple[int, list[float]]] = deque()
        self.learnt_at = float("-inf")
        self.cover: tuple[float, float, float] | None = None    # a steady background's quiet, loud and the floor over it
        self.wide = 0.0                                         # how widely it wanders (dB)

    @property
    def fixed(self) -> bool:
        return self.least == self.most

    def hear(self, db: float, now: float) -> bool:
        """One measurement (dBFS) at `now` (s); True when the floor (to a whole dB) or `noise` changed."""
        if self.fixed:
            return False
        slot = int(now // PART_S)
        if not self.parts or self.parts[-1][0] != slot:
            self.parts.append((slot, []))
            while self.parts[0][0] <= slot - LEARN_S / PART_S:
                self.parts.popleft()
        self.parts[-1][1].append(max(db, -120.0) if math.isfinite(db) else -120.0)
        if now - self.learnt_at < 0.5:
            return False
        self.learnt_at = now
        return self._learn()

    def _learn(self) -> bool:
        before = (round(self.floor), self.noise)
        heard = []                                           # each part's slot, quiet fifth, loud fifth, top, loudest
        for slot, values in self.parts:
            if len(values) >= 4:
                ordered, n = sorted(values), len(values)
                quiet = ordered[n // 5]
                heard.append((slot, quiet, ordered[n * 4 // 5], min(ordered[min(int(n * TOP), n - 1)], quiet + WIDEST),
                              ordered[-1]))
        if not heard:
            return False
        floor = min(part[3] for part in heard) + FLOOR_MARGIN
        done = [part for part in heard if part[0] != self.parts[-1][0]]      # the parts heard to their end
        steady = done[-STEADY_PARTS:]
        alike = (len(steady) == STEADY_PARTS and steady[-1][0] - steady[0][0] == STEADY_PARTS - 1
                 and all(p[2] - p[1] <= STEADY_WIDTH for p in steady)
                 and max(p[1] for p in steady) - min(p[1] for p in steady) <= STEADY_DB
                 and max(p[2] for p in steady) - min(p[2] for p in steady) <= STEADY_DB)
        if alike:
            quiet = sorted(p[1] for p in steady)[STEADY_PARTS // 2]
            loud = sorted(p[2] for p in steady)[STEADY_PARTS // 2]
            top = min(max(p[4] for p in steady) + COVER_MARGIN, quiet + COVER_MOST)
            if self.cover is not None and abs(self.cover[0] - quiet) <= HOLD_DB:
                top = max(top, self.cover[2] - COVER_FALL)  # the same background: its cover comes down slowly
            self.cover = (quiet, loud, top)
            values = sorted(v for slot, part in self.parts if steady[0][0] <= slot <= steady[-1][0] for v in part)
            self.wide = values[int(len(values) * 0.95)] - values[int(len(values) * 0.05)]
        elif self.cover is not None and done:
            quiet, loud, top = self.cover
            last = done[-1]
            if abs(last[1] - quiet) > HOLD_DB:              # what is under everything else changed: learnt again
                self.cover = None
            elif last[2] - loud <= STEADY_DB and last[2] - last[1] <= STEADY_WIDTH:   # it alone, louder at its peak
                self.cover = (quiet, loud, max(top, min(last[4] + COVER_MARGIN, quiet + COVER_MOST)))
        if self.cover is not None:
            floor = max(floor, self.cover[2])
        self.noise = self.cover is not None and (self.cover[2] > NOISE_TOP or self.wide > NOISE_SPREAD)
        self.floor = min(max(floor, self.least), self.most)
        return (round(self.floor), self.noise) != before


class Analyser:
    """What the nucleus is shown of the two ears: each heard above its own silence, the louder of them; nothing under a
    small gate (a quiet room is still); quiet sound lifted part of the way toward the loudest of late, by one gain for all
    four (so a quiet video or a speaking voice moves it clearly, louder sound still more, and the balance stays: a bass
    note lights the bass, not the highs); and the beats and onsets of either ear, as they come."""

    def __init__(self):
        self.peak = MIN_PEAK
        self.backgrounds = {"output": Background(OUTPUT_FLOOR, OUTPUT_FLOOR, OUTPUT_FLOOR),
                            "input": Background(*MIC_FLOOR, start=MIC_FLOOR[1])}   # nothing until the first is learnt
        self.changed = False                               # a floor, or whether the microphone sends only noise
        self.spoken_since: float | None = None             # since when the microphone has been over its floor
        self.onsets = {"output": Onsets(), "input": Onsets()}
        self.last = 0.0
        self.gain = 1.0
        self.mean = 0.0                                    # the level's last half second, for `EXPAND`
        self.voice_mean = 0.0                              # the voice's last third of a second, for `VOICE_EXPAND`
        self.time = 0.0                                    # its own time: the steps it is given, whatever clock they are by

    def forget(self, key: str) -> None:
        """An ear closed: what was learnt of it goes with it."""
        old = self.backgrounds[key]
        self.backgrounds[key] = Background(old.least, old.most, old.most)
        self.onsets[key] = Onsets()
        self.spoken_since = None
        self.changed = True

    @staticmethod
    def _values(reading: Reading | None, floor: float) -> tuple[list[float], float, float]:
        """An ear's level, bass, mids and highs (0..1 above `floor`), and its level and bass in dB."""
        if reading is None:
            return [0.0] * 4, float("-inf"), float("-inf")
        level_db = max(reading.rms, reading.peak - 6.0)
        bass_db = reading.magnitudes[0] if reading.magnitudes else float("-inf")
        return [loudness(level_db, floor), *bands(reading.magnitudes, floor)], level_db, bass_db

    def frame(self, output: Reading | None, microphone: Reading | None, now: float) -> dict:
        step = min(max(now - self.last, 0.0), 1.0) if self.last else SOUND_NS / 1e9
        self.last = now
        self.time += step
        beat = 0.0
        heard = [0.0] * 4
        spoken = 0.0                                       # the microphone's level alone
        for key, reading in (("output", output), ("input", microphone)):
            background = self.backgrounds[key]
            if reading is not None and background.hear(max(reading.rms, reading.peak - 6.0), self.time):
                self.changed = True
            values, level_db, bass_db = self._values(reading, background.floor)
            if key == "input":                             # over its floor long enough to be a sound, not a crackle
                self.spoken_since = (self.time if self.spoken_since is None else self.spoken_since) if values[0] else None
                if self.spoken_since is None or self.time - self.spoken_since < SUSTAIN_S - 0.021:
                    values = [0.0] * 4
            heard = [max(a, b) for a, b in zip(heard, values)]
            if key == "input":
                spoken = values[0]
            if reading is not None:
                found = self.onsets[key].frame(bass_db, level_db, values[1], values[0], step, self.time)
                beat = max(beat, found if key == "output" else min(found, SYLLABLE))
        self.peak = max(heard[0], self.peak * 0.5 ** (step / AGC_HALF_LIFE), MIN_PEAK)
        self.gain = min(max((GAIN_TARGET / self.peak) ** GAIN_POWER, 1.0), MAX_GAIN)
        gate = 0.0 if heard[0] <= GATE else min((heard[0] - GATE) / GATE, 1.0)     # a soft knee, not a click
        shown = [min(value * self.gain, 1.0) * gate for value in heard]
        voice = 0.0 if spoken <= GATE else min(spoken * self.gain, 1.0) * min((spoken - GATE) / GATE, 1.0)
        self.voice_mean += (voice - self.voice_mean) * (1.0 - math.exp(-step / VOICE_EXPAND_S))
        voice = min(max(self.voice_mean + (voice - self.voice_mean) * VOICE_EXPAND, 0.0), 1.0) if voice > 0 else 0.0
        level, low, mid, high = shown
        self.mean += (level - self.mean) * (1.0 - math.exp(-step / EXPAND_S))
        level = min(max(self.mean + (level - self.mean) * EXPAND, 0.0), 1.0) if level > 0 else 0.0
        return {"level": round(level, 3), "low": round(low, 3), "mid": round(mid, 3), "high": round(high, 3),
                "beat": round(beat * gate, 3), "voice": round(voice, 3), "energy": round(heard[0] * gate, 3),
                "gain": round(self.gain, 2),
                "out": round(output.rms, 1) if output is not None and math.isfinite(output.rms) else None,
                "in": round(microphone.rms, 1) if microphone is not None and math.isfinite(microphone.rms) else None}


class Ear:
    """One thing heard: a pipeline from its source to `level` and `spectrum`. It says how it is (`state`: off, opening,
    on, failed), from what device, and its last measurement."""

    def __init__(self, sound, key: str, source: str):
        self.sound, self.key, self.source = sound, key, source
        self.pipeline = None
        self.state, self.device, self.error = "off", "", ""
        self.reading: Reading | None = None
        self.again = None
        self.again_s = AGAIN_S
        self._level: tuple[float, float] | None = None
        self.heard_at = 0.0              # its last measurement, or when it was opened
        self.watch = None
        self.interval = SOUND_NS         # how often it measures: fifty a second, ten in silence (`pace`)

    def open(self, tell: bool = True) -> None:
        Gst = self.sound.Gst
        if self.pipeline is not None:
            return
        try:
            self.pipeline = Gst.parse_launch(monitor_description(self.source, self.key))
        except Exception as error:                       # GLib.Error: no such element, a line it cannot take
            self._failed(str(error))
            return
        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message", self._message)
        self.pace(self.interval)
        self.state, self.error = "opening", ""
        self.heard_at = time.monotonic()
        if self.watch is None:
            self.watch = self.sound.GLib.timeout_add_seconds(1, self._watching)
        if self.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            self._failed("it would not start")
            return
        if tell:
            self.sound.tell()

    def pace(self, interval: int) -> None:
        """Measure every `interval` ns from now on (both elements take a new interval while they run)."""
        self.interval = interval
        if self.pipeline is not None:
            for kind in ("level", "spectrum"):
                element = self.pipeline.get_by_name(f"{self.key}-{kind}")
                if element is not None and element.get_property("interval") != interval:
                    element.set_property("interval", interval)

    def _watching(self) -> bool:
        """Once a second while open: an ear that has measured nothing for NOTHING_S has failed, and is tried again."""
        if self.pipeline is None:
            self.watch = None
            return False
        if time.monotonic() - self.heard_at > NOTHING_S:
            self.watch = None
            self._failed("no sound has come from it")
            return False
        return True

    def close(self, tell: bool = True) -> None:
        if self.again is not None:
            self.sound.GLib.source_remove(self.again)
            self.again = None
        if self.watch is not None:
            self.sound.GLib.source_remove(self.watch)
            self.watch = None
        if self.pipeline is not None:
            self.pipeline.set_state(self.sound.Gst.State.NULL)
            self.pipeline.get_bus().remove_signal_watch()
            self.pipeline = None
        self.reading = None
        if self.state != "off":
            self.state, self.device = "off", ""
            if tell:
                self.sound.tell()

    def _failed(self, message: str) -> None:
        if self.pipeline is not None:
            self.pipeline.set_state(self.sound.Gst.State.NULL)
            self.pipeline.get_bus().remove_signal_watch()
            self.pipeline = None
        self.reading = None
        changed = (self.state, self.error) != ("failed", message)
        self.state, self.error, self.device = "failed", message, ""
        if changed:
            self.sound.tell()
            say("error", path="", message=f"cannot hear {'the computer' if self.key == 'output' else 'the microphone'}: "
                f"{message}")
        if self.sound.listening and self.again is None:
            self.again = self.sound.GLib.timeout_add_seconds(self.again_s, self._open_again)
            self.again_s = min(self.again_s * 2, AGAIN_MOST_S)

    def _open_again(self) -> bool:
        self.again = None
        if self.sound.listening:
            self.open()
        return False

    def _message(self, _bus, message) -> None:
        Gst = self.sound.Gst
        kind = message.type
        if kind == Gst.MessageType.ERROR:
            error, _debug = message.parse_error()
            self._failed(str(error.message))
            return
        if kind == Gst.MessageType.STATE_CHANGED and message.src == self.pipeline:
            _old, new, _pending = message.parse_state_changed()
            if new == Gst.State.PLAYING and self.state != "on":
                source = self.pipeline.get_by_name(f"{self.key}-source")
                device = ""
                for name in ("current-device", "device"):
                    if source is not None and source.find_property(name) is not None:
                        device = source.get_property(name) or device
                        if device:
                            break
                self.state, self.device, self.error, self.again_s = "on", str(device or ""), "", AGAIN_S
                self.sound.tell()
            return
        if kind != Gst.MessageType.ELEMENT:
            return
        structure = message.get_structure()
        if structure is None:
            return
        name = structure.get_name()
        if name == "level":
            rms, peak = structure.get_value("rms"), structure.get_value("peak")
            ok, start = structure.get_uint64("running-time")
            known, length = structure.get_uint64("duration")
            self._level = (max(rms) if rms else -200.0, max(peak) if peak else -200.0, (start + length) / 1e9 if ok and known else None)
        elif name == "spectrum" and self._level is not None:
            self.heard_at = time.monotonic()
            rms, peak, clock = self._level
            self.reading = Reading(rms, peak, list(structure.get_value("magnitude") or []), self.heard_at, clock)
            self.sound.heard(self)


def server_info() -> dict:
    """The sound server as `pactl info` has it: its name and version, and the default output and input."""
    try:
        done = subprocess.run(["pactl", "info"], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.TimeoutExpired):
        return {"server": "", "default_output": "", "default_input": ""}
    found = {}
    for line in done.stdout.splitlines():
        key, _, value = line.partition(":")
        found[key.strip()] = value.strip()
    name, version = found.get("Server Name", ""), found.get("Server Version", "")
    if version and not any(ch.isdigit() for ch in name):       # PipeWire's name has its own version in it already
        name = f"{name} {version}"
    return {"server": name, "default_output": found.get("Default Sink", ""), "default_input": found.get("Default Source", "")}


class Sound:
    def __init__(self, Gst, GLib):
        self.Gst, self.GLib = Gst, GLib
        self.player = Gst.ElementFactory.make("playbin3", "player") or Gst.ElementFactory.make("playbin", "player")
        self.player.set_property("flags", 0x2 | 0x10)          # audio, and soft volume: no video, no subtitles
        wanted = os.environ.get("BLUAOS_SOUND_SINK", "pulsesink")
        sink = Gst.ElementFactory.make(wanted, "speaker") or Gst.ElementFactory.make("autoaudiosink", "speaker")
        if sink is not None and sink.find_property("sync") is not None and wanted == "fakesink":
            sink.set_property("sync", True)
        if sink is not None and sink.find_property("client-name") is not None:
            sink.set_property("client-name", "Blu AOS Music")
        if sink is not None:
            self.player.set_property("audio-sink", sink)
        bus = self.player.get_bus()
        bus.add_signal_watch()
        bus.connect("message", self._player_message)
        self.path = ""
        self.tags: dict = {}
        self.ticking = None
        self.listening = False
        self.microphone = False                   # the person's switch: the microphone is heard only once it is on
        self.quiet = False                        # silence: measured ten times a second, said twice
        self._still_at: float | None = None       # since when there has been nothing to show
        self._said_at = 0.0
        self.sound = (0.0, 0.0, 0.0, 0.0)
        self.analyser = Analyser()
        self._told: dict = {}
        self._server: dict = {}
        try:
            self._user = getpass.getuser()
        except (KeyError, OSError):
            self._user = str(os.getuid())
        output = os.environ.get("BLUAOS_SOUND_SOURCE") or MONITOR
        microphone = os.environ.get("BLUAOS_SOUND_MIC") or ("" if os.environ.get("BLUAOS_SOUND_SOURCE") else MICROPHONE)
        self.ears = {"output": Ear(self, "output", output)}
        if microphone:
            self.ears["input"] = Ear(self, "input", microphone)

    # --- the player ---------------------------------------------------------------------------------------------

    def play(self, path: str, volume: float | None = None) -> None:
        self.player.set_state(self.Gst.State.NULL)
        self.path = path
        self.tags = {}
        if volume is not None:
            self.set_volume(volume)
        self.player.set_property("uri", Path(path).resolve().as_uri())
        if self.player.set_state(self.Gst.State.PLAYING) == self.Gst.StateChangeReturn.FAILURE:
            say("error", path=path, message="cannot be played")
            return
        say("playing", path=path)
        self._tick_on()

    def pause(self) -> None:
        if self.path:
            self.player.set_state(self.Gst.State.PAUSED)
            say("paused")
            self._say_position()

    def resume(self) -> None:
        if self.path:
            self.player.set_state(self.Gst.State.PLAYING)
            say("playing", path=self.path)
            self._tick_on()

    def stop(self) -> None:
        self.player.set_state(self.Gst.State.NULL)
        self.path = ""
        self._tick_off()
        say("stopped")

    def seek(self, seconds: float) -> None:
        if self.path:
            self.player.seek_simple(self.Gst.Format.TIME, self.Gst.SeekFlags.FLUSH | self.Gst.SeekFlags.ACCURATE,
                                    int(max(seconds, 0.0) * self.Gst.SECOND))
            self.GLib.timeout_add(150, lambda: self._say_position() and False)

    def set_volume(self, value: float) -> None:
        # The slider is as loudness is heard; the player's volume is the signal's: cubed, as GStreamer's own
        # StreamVolume does it.
        value = min(max(float(value), 0.0), 1.0)
        self.player.set_property("volume", value ** 3)

    def _tick_on(self) -> None:
        if self.ticking is None:
            self.ticking = self.GLib.timeout_add(TICK_MS, self._tick)

    def _tick_off(self) -> None:
        if self.ticking is not None:
            self.GLib.source_remove(self.ticking)
            self.ticking = None

    def _tick(self) -> bool:
        if not self.path:
            self.ticking = None
            return False
        self._say_position()
        return True

    def _say_position(self) -> bool:
        ok, position = self.player.query_position(self.Gst.Format.TIME)
        okd, duration = self.player.query_duration(self.Gst.Format.TIME)
        if ok:
            say("position", position=round(position / self.Gst.SECOND, 2),
                duration=round(duration / self.Gst.SECOND, 2) if okd and duration > 0 else None)
        return True

    def _player_message(self, _bus, message) -> None:
        kind = message.type
        if kind == self.Gst.MessageType.EOS:
            self.player.set_state(self.Gst.State.NULL)
            self._tick_off()
            self.path = ""
            say("ended")
        elif kind == self.Gst.MessageType.ERROR:
            error, _debug = message.parse_error()
            path, self.path = self.path, ""
            self.player.set_state(self.Gst.State.NULL)
            self._tick_off()
            say("error", path=path, message=str(error.message))
        elif kind == self.Gst.MessageType.TAG:
            tags = message.parse_tag()
            found = {}
            for name, key in (("title", "title"), ("artist", "artist"), ("album", "album")):
                ok, value = tags.get_string(key)
                if ok and value:
                    found[name] = value
            if found and found != self.tags:            # a stream says its tags again and again: said once
                self.tags = found
                say("tags", **found)

    # --- hearing: the computer and its microphone -------------------------------------------------------------

    def _wanted(self, key: str) -> bool:
        return self.listening and (key != "input" or self.microphone)

    def listen(self, on: bool) -> None:
        self.listening = bool(on)
        self._pace(False)
        for key, ear in self.ears.items():               # both, then said once
            ear.open(tell=False) if self._wanted(key) else ear.close(tell=False)
        self.tell(look=self.listening)
        if not self.listening:
            self.analyser = Analyser()
            self.sound = (0.0, 0.0, 0.0, 0.0)
            say("sound", **{"level": 0.0, "low": 0.0, "mid": 0.0, "high": 0.0, "beat": 0.0, "voice": 0.0, "energy": 0.0,
                            "out": None, "in": None})

    def allow_microphone(self, on: bool) -> None:
        """The person's switch: off, the microphone's ear is closed (or never opened) and what was learnt of it goes."""
        self.microphone = bool(on)
        ear = self.ears.get("input")
        if ear is not None:
            if self._wanted("input"):
                ear.open(tell=False)
            else:
                ear.close(tell=False)
                self.analyser.forget("input")
        self.tell()

    def _pace(self, quiet: bool) -> None:
        self.quiet, self._still_at = quiet, None
        for ear in self.ears.values():
            ear.pace(QUIET_NS if quiet else SOUND_NS)

    def heard(self, ear: Ear) -> None:
        """An ear has measured: what the nucleus shows, from both (each as fresh as it is). Said on each measurement of
        the computer's ear while it hears (fifty a second), else of the microphone's: none dropped when a sound card
        hands its sound over in bursts, and each timed by the sound's own clock, so the beats and averages keep time."""
        now = time.monotonic()
        fresh = {key: e.reading for key, e in self.ears.items() if e.reading is not None and now - e.reading.at < STALE_S}
        leading = "output" if "output" in fresh else ear.key
        if ear.key != leading:
            return
        clock = fresh[leading].clock if leading in fresh else None
        frame = self.analyser.frame(fresh.get("output"), fresh.get("input"), now if clock is None else clock)
        self.sound = (frame["level"], frame["low"], frame["mid"], frame["high"])
        moving = any(frame[key] for key in ("level", "low", "mid", "high", "beat", "voice", "energy"))
        if moving and self.quiet:
            self._pace(False)
        elif moving:
            self._still_at = None
        elif self._still_at is None:
            self._still_at = now
        elif not self.quiet and now - self._still_at >= QUIET_S:
            self._pace(True)
        if moving or not self.quiet or now - self._said_at >= QUIET_SAY_S:
            self._said_at = now
            say("sound", **frame)
        if self.analyser.changed:
            self.analyser.changed = False
            self.tell()

    def tell(self, look: bool = False) -> None:
        """Say what is heard, through what, as whom (`look`: ask the sound server again what it is and its defaults)."""
        if look or not self._server:
            self._server = server_info()
        told = {"user": self._user, **self._server, "microphone": self.microphone}
        for key, ear in self.ears.items():
            background = self.analyser.backgrounds[key]
            told[key] = {"state": ear.state, "device": ear.device, "error": ear.error,
                         "floor": round(background.floor) if ear.state == "on" or background.fixed else None}
            if key == "input":
                told[key]["noise"] = ear.state == "on" and background.noise
        if told != self._told:
            self._told = told
            say("hearing", **told)

    # --- the shell's lines --------------------------------------------------------------------------------------

    def command(self, line: str) -> bool:
        """One line from the shell; False when it says to go."""
        try:
            asked = json.loads(line)
        except ValueError:
            return True
        what = asked.get("do") if isinstance(asked, dict) else None
        if what == "play" and isinstance(asked.get("path"), str):
            self.play(asked["path"], asked.get("volume"))
        elif what == "pause":
            self.pause()
        elif what == "resume":
            self.resume()
        elif what == "stop":
            self.stop()
        elif what == "seek":
            self.seek(float(asked.get("seconds") or 0))
        elif what == "volume":
            self.set_volume(float(asked.get("value") or 0))
        elif what == "listen":
            self.listen(bool(asked.get("on")))
        elif what == "microphone":
            self.allow_microphone(bool(asked.get("on")))
        elif what == "quit":
            return False
        return True


def main() -> int:
    import gi
    gi.require_version("Gst", "1.0")
    from gi.repository import GLib, Gst
    Gst.init(None)
    sound = Sound(Gst, GLib)
    loop = GLib.MainLoop()
    pending = [b""]

    def heard(fd, _condition) -> bool:
        # Everything that has come, split into lines here: several sent at once (the microphone, then listen) are all
        # done now. (1.1.17.0 read one line a time and the rest waited, unseen, for the next to come.)
        chunk = os.read(fd, 65536)
        if not chunk:
            loop.quit()                       # the shell has gone: so does its sound
            return False
        *lines, pending[0] = (pending[0] + chunk).split(b"\n")
        for line in lines:
            if not sound.command(line.decode("utf-8", "replace")):
                loop.quit()
                return False
        return True

    GLib.io_add_watch(sys.stdin.fileno(), GLib.IO_IN | GLib.IO_HUP, heard)
    say("ready", formats=list(FORMATS))
    try:
        loop.run()
    finally:
        sound.player.set_state(Gst.State.NULL)
        for ear in sound.ears.values():
            ear.close()
    return 0


if __name__ == "__main__":
    os.environ.setdefault("PULSE_PROP_application.icon_name", "audio-x-generic")
    sys.exit(main())

"""The home screen's centre: a cell's nucleus, drawn as a textbook draws one, in fine glowing lines of the accent's blue.

Its parts, each named as a textbook names it:
    nucleolus        Blu, the agent: one dense, granular, glowing sphere, a little off the middle
    outer_membrane   the outer of the envelope's two membranes, small dots (ribosomes) sitting on it: the security wall
    inner_membrane   the inner membrane, close inside it: the security wall too
    pores            the nuclear pores: small openings through both membranes, round the circle
    nucleoplasm      what fills it
    reticulum        the nuclear reticulum: a fine network of dotted threads with small nodes, all through it
The nucleolus and the two membranes have their functions (the firewall's status is the wall's); the rest say
"function: connect later". Pointing at a part (or tapping it) lights it and dims the rest, and a note outside the
nucleus, with a line to the part, says its name, function and status. Nothing else is drawn round it: the nucleus alone.

It answers to sound (`set_sound`: what the computer plays and its microphone hears, measured by bluaos/sound.py, which
keeps quiet sound visible and loud sound in bounds) as liquid light: the nucleolus is soft, its edge rippling like a
liquid; it swells with how loud it is and bursts on every beat, throwing a splash of glowing sparks that drift out
through the nucleoplasm and fade; a strong beat sends a shock ring from it out through the nucleoplasm, which sets a
ripple running round the membranes when it reaches them, the pores glowing as it passes; the reticulum's threads sway
and flow (the net pushed aside as the nucleolus swells and as a ring goes through it) and its nodes flash with the
music, the more the higher the sound. A voice (the microphone's share) moves the nucleolus's edge as it speaks. How
much of all this, the sound's own loudness says: a quiet song clearly, a loud one dramatically. In silence it is still
but for a slow breath of the nucleolus.

Nothing in it is pushed about by the sound (1.1.18.0: Siam found 1.1.17.0's motion forced and hard). The sound is
smoothed before it moves anything: followed up in about a tenth of a second and let go in about half a second, through
two easings in a row so that no change starts with a corner. A beat is a round pulse, not a jolt. And every part has
weight: the nucleolus, both membranes, the reticulum and each ribosome hang on springs of their own (damped, with a
gentle overshoot), and are drawn toward where the sound would have them, so they float there and breathe back. Its
sparks are few and slow, drifting and fading; the envelope's waves are slow and liquid.

Its colours are one family, the accent's hue, so a changed accent changes it too.

What it costs is kept small for the machines Blu AOS is for (4-8 GB, Intel graphics):
  * every line and dot that does not move is drawn once per size, into pictures a frame only lays down; so are the
    glows (each spark and flash is a small picture laid down, adding light);
  * what moves is drawn in lines a pixel wide (a wider one costs ten times as much) and dots as small squares; the
    reticulum is drawn dot by dot only while it sways, else laid down as its picture;
  * 60 frames a second while it moves with sound, 15 while it only breathes; nothing at all while it cannot be seen
    (`set_running`), and then nothing is heard either (`wants_sound`); with reduced motion one picture, drawn when it
    changes; only the square it stands in is drawn again. How many it really draws in a second is counted (`rate`),
    shown in Settings › Sound and said in the journal once a minute while it moves.
It is the same drawing at every size, only scaled: a 1366 x 768 screen has the same net as a 1920 x 1080 one.
Which part is where is a picture of its own (`_hits`), each part in its own shade: pointing at one is one lookup.

It answers as the globe before it did: `set_state` (Blu's state lights the nucleolus), `set_load`, `set_running`,
`set_still`, `set_remote`, `radius()`, `centre()`, `lift`.
"""

import math
import random
import sys
import time

from PyQt6.QtCore import QElapsedTimer, QPointF, QRect, QRectF, Qt, QTimer
from PyQt6.QtGui import (
    QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient,
)
from PyQt6.QtWidgets import QWidget

from bluaos import i18n, theme
from bluaos.shell.cards import font
from bluaos.state import BluState

FRAME_MS = 16              # 60 frames a second, while it moves with sound
CALM_MS = 66               # 15 while it only breathes
BUSY_MS = (8.5, 5.0)       # a frame costing more than this (ms, on average: half a sixtieth of a second) has it drawn
                           # half as often while it moves; back at full pace under the second (an old, slow machine
                           # keeps up; a new one is not held back)
MAX_SIZE = 350             # the design's centre, across: it is never drawn larger
HIT_SCALE = 0.5            # the parts' picture, at half the size: a lookup, not a sum
PARTS = ("outer_membrane", "inner_membrane", "pores", "nucleoplasm", "reticulum", "nucleolus")
FUNCTIONS = {"nucleolus": "blu", "outer_membrane": "security", "inner_membrane": "security"}
# How much each of Blu's states lights the nucleolus, and how fast it breathes (1: as at rest).
STATE_LIGHT = {BluState.IDLE: (0.55, 1.0), BluState.LISTENING: (1.0, 1.5), BluState.THINKING: (0.8, 0.8),
               BluState.SPEAKING: (0.95, 1.3), BluState.WORKING: (0.85, 1.6), BluState.HAND_RAISED: (1.0, 1.2)}
HAND = (0.30, 0.045, 1.6)              # Blu's raised hand: how far above the nucleolus's top its bead stands, its size (in
                                       # radii), and how often a ring leaves it (s): a soft beacon, waiting for the floor
NUCLEOLUS = (-0.17, 0.10, 0.18)       # its centre (x, y) and radius, in the nucleus's radii: a little off the middle
GAP = 0.042                            # between the two membranes, in radii
PORES = 7                              # openings through both membranes, round the circle
REACH = 1.12                           # how far its glow reaches, in radii, at rest
SPAN = REACH * 1.12                    # and as the envelope breathes and flexes: the square drawn again each frame
DIM = 0.42                             # the parts not pointed at, while one is
RISE_S, SETTLE_S = 0.09, 0.55          # the sound, smoothed before it moves anything: followed up in about this long (s,
                                       # a tenth of the way to nine tenths) and let go in about this long
VOICE_S = (0.07, 0.40)                 # a voice, the same way: each syllable still shows
KICK_S = 0.035                         # a beat's pulse: round, at its height twice this long after the beat (70 ms), gone
                                       # by 0.3 s
SWELL = (2.7, 0.58)                    # the nucleolus's spring: how often it swings (a second), and how soon it settles
                                       # (of critical: under 1, a gentle overshoot)
NET = (1.3, 0.5)                       # the reticulum's, carried a little after the rest
STRONG = 0.45                          # a beat this strong sends a shock ring (and so a ripple round the membranes)
RING_S = 0.62                          # a shock ring's run, from the nucleolus's edge out through the nucleoplasm: it
                                       # meets the membrane about 0.17 s after the beat, and is gone by 0.3 s
RING_END = 0.85                        # (gone at this share of its run: never along the far membrane)
WAVE_S = 0.85                          # the ripple's run round the membranes, half way round each way
SPARKS = 90                            # the most of the nucleolus's splash in flight at once
SPARK_LIFE = (1.6, 2.8)                # how long a spark of it lives (s)
SPARK_SPEED = (0.55, 1.15)             # how fast it leaves (radii a second), slowing gently (SPARK_DRAG_S) to a drift
SPARK_DRAG_S = 0.7
FLASH_S = 0.28                         # a node's flash: up in a few hundredths of a second, a glow dying away this fast
BUCKETS = 6                            # the reticulum's dots, in groups that twinkle in turn with the highs
EDGE = 72                              # points round the nucleolus's liquid edge
EDGE_WAVES = (0.35, 0.5, 0.7, 0.7, 0.6)    # its waves (three to seven round it: ripples, not lobes), how much of each;
EDGE_BEAT = (9, 11)                    # and these, finer, only on a beat (a ring of peaks that dies with the kick)
FLEX = ((2.0, 0.42), (1.7, 0.48))      # the envelope's springs, outer and inner membrane: how often they swing (a second)
                                       # and how soon they settle (of critical): drawn out by a beat, back a little past
                                       # rest, and floating home
ENVELOPE_WAVES = ((2, 0.6, 0.6, 1.1), (3, 0.4, -0.5, -0.9), (8, 0.5, 1.3, 2.2), (11, 0.35, -1.0, -2.0))
                                       # waves running round it: times round, share, speed (rad/s) in silence, and more
                                       # with the sound (the first two with the bass, the last two with the highs)
NOTE_GAP = 1.16                        # the note stands outside this many radii: never over the nucleus
RING_PARTS = ("outer_membrane", "inner_membrane", "pores")  # their note stands toward the pointer; the others' in one place
INNER_SLOT = math.radians(-70)                  # above, a little to the right: clear of the meters at every size
TONES = {"good": theme.SUCCESS, "warn": theme.WARNING, "muted": theme.TEXT_3}   # "blu": the accent


def _spread(u: float) -> float:
    """How far a shock ring has gone (0..1) at `u` of its run: fast at first, then slowing, as a wave does."""
    return 1.0 - (1.0 - u) ** 3


def _drama(energy: float) -> float:
    """How dramatic the sound is (0..1) from how loud it really is: a quiet song 0 (it is still clearly alive by its
    lifted level), ordinary loud music most of it, very loud all of it."""
    x = min(max((energy - 0.45) / 0.4, 0.0), 1.0)
    return x * x * (3 - 2 * x)


def _ease(value: float, toward: float, step: float, attack: float, release: float) -> float:
    """`value` moved toward `toward` over `step` seconds: quickly up, slowly down."""
    tau = attack if toward > value else release
    return value + (toward - value) * (1.0 - math.exp(-step / tau))


def _follow(pair: list, toward: float, step: float, rise: float, settle: float) -> float:
    """`pair` (two easings in a row) moved toward `toward` over `step` seconds: up in about `rise` seconds and down in
    about `settle` (a tenth of the way to nine tenths), starting and ending gently. Where it is now."""
    for k in (0, 1):
        tau = (rise if toward > pair[k] else settle) / 3.36
        pair[k] += (toward - pair[k]) * (1.0 - math.exp(-step / tau))
        toward = pair[k]
    return pair[1]


def _spring(state: list, target: float, step: float, hz: float, settle: float) -> float:
    """`state` ([where, how fast]) drawn toward `target` for `step` seconds: a spring with weight, swinging `hz` times a
    second and damped `settle` of critical (under 1: a gentle overshoot, never a snap), worked in short steps (a spring
    is not to be hurried). Where it is now."""
    w = math.tau * hz
    count = max(int(math.ceil(step / 0.004)), 1)
    tick = step / count
    x, v = state
    for _ in range(count):
        v += (w * w * (target - x) - 2.0 * settle * w * v) * tick
        x += v * tick
    state[0], state[1] = x, v
    return x


PULSE = math.e ** 2 / 2                # what a beat adds to a pulse's first leak, for the pulse to reach the beat's strength


def _pulse(state: list, step: float, tau: float) -> float:
    """A round pulse (`state`: three leaks in a row; a beat adds PULSE times its strength to the first): it starts
    gently, is at its height 2 `tau` after the beat, and dies away smoothly. Where it is now."""
    fade, k = math.exp(-step / tau), step / tau
    a, b, c = state
    state[0], state[1], state[2] = a * fade, (b + a * k) * fade, (c + b * k + a * k * k / 2) * fade
    return state[2]


class Nucleus(QWidget):
    def __init__(self, parent: QWidget | None = None, interactive: bool = True):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)   # its room (the HUD) points it at parts
        self.interactive = interactive
        self.lift = 0.0
        self.still = theme.STILL
        self.language = i18n.DEFAULT_LANGUAGE
        self._state = BluState.IDLE
        self._load = 0.0
        self.security = "unknown"            # the firewall: "on", "off", "unknown"
        self._time = 0.0
        self._sound = [0.0] * 4              # level, bass, mids, highs: as heard
        self._shown = [0.0] * 4              # as drawn: smoothed (`_follow`)
        self._follows = [[0.0, 0.0] for _ in range(6)]    # their smoothing, and the voice's and the energy's
        self._voice = self._voice_shown = 0.0       # the microphone's share: a voice
        self._energy = self._energy_shown = 0.0     # how loud before the lift: how dramatic
        self._beat = 0.0                     # the last beat's strength, for as long as its pulse lasts
        self._kicks = [0.0, 0.0, 0.0]        # the beats' round pulse (`_pulse`)
        self._kick = 0.0                     # what shows of it now
        self._pushes = [0.0, 0.0, 0.0]       # the envelope's pulse: how far the beats draw it out (radii)
        self._swell = 1.0                    # the nucleolus's size now (its splash leaves from its edge)
        self._swelling = [0.0, 0.0]          # the sound's part of it: a spring (where, how fast)
        self._heard = 0.0                    # of which the sound's (what pushes the reticulum aside)
        self._carried = [0.0, 0.0]           # the reticulum's spring, following that
        self._now = 0.0                      # its own clock, in seconds (the effects' time; `_time` goes at Blu's pace)
        self._phases = [0.0] * (len(EDGE_WAVES) + len(EDGE_BEAT))     # how far each of its edge waves has run
        self._flow = [0.0, 0.0]              # how far the reticulum's two waves of sway have run
        self._sparks: list[list[float]] = [] # the splash in flight: x, y, vx, vy, age, life, size, turn (round its centre)
        self._splash = 0.0                   # sparks to throw at the next frame: a beat's burst
        self._corona = 0.0                   # and a syllable's or a soft onset's, small and close
        self._rings: list[list[float]] = []  # shock rings: [began, strength, reached the membrane, from (its radius)]
        self._waves: list[list[float]] = []  # ripples round the membranes: [began, strength]
        self._flashes: list[float] = []      # each node's flash
        self._flash_to: list[float] = []     # and what it is rising to
        self._flash_due = 0.0                # a beat's flash for the nodes, at the next frame
        self._rng = random.Random(7)         # the splash's own chance: the same sound, the same splash
        self._net: tuple | None = None       # the swaying reticulum's squares, as last worked out
        self._flex = [0.0, 0.0]              # the envelope's springs (outer, inner membrane): out of rest (radii)
        self._flex_v = [0.0, 0.0]            # and how fast they move (radii a second)
        self._breathe = 0.0                  # the envelope breathing with the loudness (radii): where its springs rest
        self._waves_amp = (0.0, 0.0)         # its waves running round: with the bass, with the highs (radii)
        self._env_phases = [0.0] * len(ENVELOPE_WAVES)
        self._flare = 0.0                    # the pores, opened by a beat
        self._bounces: list[list[float]] = []    # each ribosome's spring: [out of rest (radii), speed, how often (Hz),
                                                 # how far a beat draws it]
        self.cost = 0.0                      # what a frame costs to draw here (ms, a running average)
        self.slow = False                    # too much for this machine at sixty a second: half as often
        self.hovered: str | None = None
        self.pinned = False                  # a tap holds the note up until another tap
        self.pointer: QPointF | None = None
        self.keep_clear = lambda: []         # where its room has things the note must not cover (the HUD's meters)
        self._layers: dict[str, QImage] = {}
        self._layers_for: tuple = ()
        self._hits: QImage | None = None
        self._geometry: dict = {}
        self._tones: dict[str, QColor] = {}
        self.frames = 0
        self.rate = 0                        # frames really drawn in the last second
        self.moving_rate = 0                 # and in the last whole second it moved with sound (Settings shows it: while
                                             # Settings is open the nucleus is under its window, and nothing is drawn)
        self._drawn = self._ticked = 0       # frames drawn, and frames due, in the second being counted
        self._calm_seen = False              # a frame of it was only breathing
        self._rate_at = 0.0
        self._said_at = float("-inf")        # when the journal was last told the rate
        self._lively = False                 # moving with sound at the last frame
        self._base_ms = FRAME_MS
        self._clock = QElapsedTimer()
        self._clock.start()
        self._last = 0.0
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)
        self.tip = NucleusTip(parent if parent is not None else self, self) if interactive else None
        if not self.still:
            self._timer.start()

    # --- what it answers to ------------------------------------------------------------------------------------

    @property
    def state(self) -> BluState:
        return self._state

    def set_state(self, state: BluState | str) -> None:
        self._state = BluState(state)
        self._show_tip()
        self.update()

    @property
    def load(self) -> float:
        return self._load

    def set_load(self, load: float) -> None:
        self._load = min(max(float(load), 0.0), 1.0)

    def set_security(self, wall: str) -> None:
        self.security = wall if wall in ("on", "off") else "unknown"
        self._show_tip()

    def set_language(self, language: str) -> None:
        self.language = language
        self._show_tip()

    def set_sound(self, level: float, low: float = 0.0, mid: float = 0.0, high: float = 0.0, beat: float = 0.0,
                  voice: float = 0.0, energy: float = -1.0) -> None:
        """What is heard now (0..1 each): level, bass, mids, highs, a beat as it comes (its strength), the microphone's
        share (a voice), and how loud it is before the lift (how dramatic; the level, if not said)."""
        self._sound = [min(max(float(v), 0.0), 1.0) for v in (level, low, mid, high)]
        self._voice = min(max(float(voice), 0.0), 1.0)
        self._energy = self._sound[0] if energy < 0 else min(max(float(energy), 0.0), 1.0)
        beat = min(max(float(beat), 0.0), 1.0)
        if beat > 0.05 and not self.still and self._timer.isActive():
            # A round pulse, at its height KICK_S later: begun at once (a beat is not waited for), never a jolt.
            self._kicks[0] += beat * PULSE * max(1.0 - self._kick, 0.25)
            self._beat = max(self._beat, beat)
            drama = _drama(self._energy)
            if beat > STRONG:                             # a burst, the louder the more, and a shock ring (two at most)
                self._splash += 3 + 13 * beat * drama
                r = self.radius()
                self._rings = self._rings[-1:] + [[self._now, beat * (0.3 + 0.55 * drama), 0.0,
                                                   self._nucleolus(r)[2] * self._swell + 0.01 * r]]
            else:                                         # a syllable, a soft onset: a little corona, close
                self._corona += 0.6 + 2.4 * beat
            self._flash_due = max(self._flash_due, beat)
            # The envelope is drawn out, the louder the further, and its springs carry it there and back a little past
            # where it was; a syllable or a soft onset, less far. Its dots each follow on springs of their own.
            reach = (0.028 + 0.036 * drama) * min(0.55 + 0.6 * beat, 1.0) * (1.0 if beat > STRONG else 0.4)
            # (a loud song's beat: 5-6 % of its size, whatever the beat measured; a quiet one's, about 3 %)
            self._pushes[0] += reach * 1.12 * PULSE * max(1.0 - self._pushes[2] / 0.07, 0.25)
            pace = self._base_ms * (2 if self.slow else 1)
            if self._timer.interval() != pace:
                self._timer.start(pace)                   # moving now: at its full pace from this frame

    def sound(self) -> tuple[float, float, float, float]:
        """What it is showing of the sound now (eased): level, bass, mids, highs."""
        return tuple(self._shown)

    def beat(self) -> float:
        """How much of a beat it is showing now (dying away)."""
        return self._kick

    def set_running(self, running: bool) -> None:
        """Move only while some of it can be seen, and never with reduced motion."""
        if running and not self.still and not self._timer.isActive():
            self._last = self._clock.nsecsElapsed() / 1e9
            self._timer.start(self._base_ms)
        elif not running or self.still:
            self._timer.stop()
            self._sound = [0.0] * 4
            self._shown = [0.0] * 4
            self._follows = [[0.0, 0.0] for _ in range(6)]
            self._voice = self._voice_shown = self._energy = self._energy_shown = 0.0
            self._beat = self._kick = self._splash = self._corona = self._flash_due = 0.0
            self._kicks, self._pushes, self._swelling, self._carried = [0.0] * 3, [0.0] * 3, [0.0, 0.0], [0.0, 0.0]
            self._heard = 0.0
            self._sparks, self._rings, self._waves = [], [], []
            self._flex, self._flex_v, self._breathe, self._waves_amp, self._flare = [0.0, 0.0], [0.0, 0.0], 0.0, (0.0, 0.0), 0.0
            for bounce in self._bounces:
                bounce[0] = bounce[1] = 0.0
            self._flashes = [0.0] * len(self._flashes)
            self._flash_to = [0.0] * len(self._flash_to)
            self.rate, self._drawn, self._lively, self._calm_seen = 0, 0, False, True

    def running(self) -> bool:
        return self._timer.isActive()

    def wants_sound(self) -> bool:
        """Whether hearing the computer's sound would show: it moves, and can be seen."""
        return self._timer.isActive() and not self.still

    def set_still(self, still: bool) -> None:
        self.still = bool(still)
        self.set_running(not self.still)
        self.update()

    def restyle(self) -> None:
        self._layers_for = ()
        self.update()

    def frame_interval(self) -> int:
        """How often it is drawn while it moves (milliseconds)."""
        return self._base_ms

    def set_frame_interval(self, ms: int) -> None:
        self._base_ms = max(int(ms), 16)
        if self._timer.isActive():
            self._timer.start(self._base_ms)

    def set_remote(self, remote: bool) -> None:
        """Watched over a network (VNC): every frame has to be sent down the line, so half as many."""
        self.set_frame_interval(FRAME_MS * 2 if remote else FRAME_MS)

    def moving(self) -> bool:
        """Whether anything shows of sound now (else it only breathes, and is drawn less often)."""
        return (max(self._shown) > 0.004 or max(self._sound) > 0.004 or self._kick > 0.01 or self._kicks[0] > 0.01
                or self._voice_shown > 0.004 or bool(self._sparks or self._rings or self._waves)
                or self._splash >= 1 or self._corona >= 1
                or any(f > 0.01 for f in self._flashes) or self.hovered is not None
                or max(abs(x) for x in self._flex + self._flex_v + self._swelling + self._carried) > 0.0005
                or sum(self._pushes) > 0.0005)

    def frames_shown(self) -> dict:
        """How it is drawn on this machine: frames in the last second, whether it moves with sound (else it only
        breathes, at 15 a second), frames in the last whole second it moved with sound (0: not yet), what a frame
        costs (ms) and whether it is at half pace (a machine too slow)."""
        return {"frames": self.rate, "moving": self._lively, "moving_frames": self.moving_rate,
                "cost": round(self.cost, 1), "slow": self.slow}

    def _tick(self) -> None:
        now = self._clock.nsecsElapsed() / 1e9
        step = min(now - self._last, 0.25) if self._last else self._base_ms / 1000
        self._last = now
        self._time += step * STATE_LIGHT.get(self._state, (0.6, 1.0))[1]
        self._now += step
        for i, heard in enumerate(self._sound):
            self._shown[i] = _follow(self._follows[i], heard, step, RISE_S, SETTLE_S)
        self._voice_shown = _follow(self._follows[4], self._voice, step, *VOICE_S)
        self._energy_shown = _follow(self._follows[5], self._energy, step, RISE_S, SETTLE_S)
        self._kick = min(_pulse(self._kicks, step, KICK_S), 1.0)
        if self._kick < 0.01 and self._kicks[0] < 0.01:
            self._beat = 0.0
        self._move(step)
        if self.slow != (self.cost > BUSY_MS[0] if not self.slow else self.cost > BUSY_MS[1]):
            self.slow = not self.slow
        moving = self._base_ms * (2 if self.slow else 1)
        self._lively = self.moving()
        self._calm_seen = self._calm_seen or not self._lively
        pace = moving if self._lively else max(CALM_MS, moving)
        if self._timer.interval() != pace:
            self._timer.setInterval(pace)
        self.frames += 1
        self._ticked += 1
        if now - self._rate_at >= 1.0:                    # how many it really drew in the last second, when it was
            seen = self._drawn >= 0.8 * self._ticked      # drawn at all: under a window only a stray frame is drawn
            self.rate = round(self._drawn / (now - self._rate_at)) if self._rate_at and seen else 0
            if not self._calm_seen and self.rate:         # moving the whole second
                self.moving_rate = self.rate
            self._drawn, self._ticked, self._rate_at, self._calm_seen = 0, 0, now, False
            if self._lively and self.rate and now - self._said_at >= 60:
                self._said_at = now
                print(f"bluaos nucleus: {self.rate} frames a second, {self.cost:.1f} ms a frame"
                      f"{' (half pace: this machine is too slow for sixty)' if self.slow else ''}",
                      file=sys.stderr, flush=True)
        self.update(self._dirty())

    def _move(self, step: float) -> None:
        """What moves of itself, a frame on: the nucleolus's edge and the net's sway run on, the splash flies, the
        shock rings spread (and set ripples running round the membranes as they reach them), the nodes flash."""
        if self.still or not self.points_inside():
            return
        self._build()
        level, low, mid, high = self._shown
        voice, kick, energy = self._voice_shown, self._kick, self._energy_shown
        # How big the nucleolus is now: a slow breath; larger with how loud, more so the louder the sound really is
        # (quiet music clearly, loud music dramatically); with a voice; and a round swell on every beat. Where the
        # sound would have it, its spring carries it: it floats there, a little past, and back.
        drama = _drama(energy)
        wanted = (0.20 * level + 0.06 * low) * (0.55 + 0.45 * energy) + 0.14 * voice + kick * (0.14 + 0.24 * drama)
        self._heard = max(_spring(self._swelling, wanted, step, *SWELL), -0.05)
        self._swell = 1.0 + 0.02 * (0.5 + 0.5 * math.sin(self._time * math.tau / 6.5)) + self._heard
        _spring(self._carried, self._heard, step, *NET)   # the reticulum, carried after it
        busy = max(level, kick, voice)
        # The envelope: breathing with the loudness, drawn out by each beat (its pulse), its springs carrying it there
        # and floating it back; slow waves running round it (the bass's wide, the highs' fine), its pores opened by a
        # beat, its dots each on a spring of their own.
        self._breathe = level * (0.016 + 0.018 * drama) + 0.016 * voice
        push = _pulse(self._pushes, step, KICK_S * 1.2)
        wide = 0.036 * low * (0.6 + 0.4 * drama) + 0.008 * level + 0.016 * voice + 0.02 * kick * drama
        fine = 0.012 * high + 0.007 * voice + 0.006 * kick * drama
        self._waves_amp = (_ease(self._waves_amp[0], wide, step, 0.15, 0.6), _ease(self._waves_amp[1], fine, step, 0.15, 0.6))
        for i, (_times, _share, idle, more) in enumerate(ENVELOPE_WAVES):
            drive = low if i < 2 else high
            self._env_phases[i] += step * (idle * 0.3 + more * (drive + 0.5 * voice))
        self._flare = kick * (0.35 + 0.65 * drama)
        for i, ((hz, settle), share) in enumerate(zip(FLEX, (1.0, 0.85))):
            state = [self._flex[i], self._flex_v[i]]
            self._flex[i] = _spring(state, self._breathe * (1.0, 0.92)[i] + push * share, step, hz, settle)
            self._flex_v[i] = state[1]
        for bounce in self._bounces:                      # each a little bounce of its own above the membrane, which
            state = bounce[:2]                            # carries it already: they stay on it
            bounce[0] = _spring(state, push * bounce[3] * 0.3, step, bounce[2], 0.4)
            bounce[1] = state[1]
        for k in range(len(self._phases)):                # neighbouring waves run opposite ways: a liquid, not a spin
            self._phases[k] += step * (0.5 + 0.22 * k) * (0.35 + 1.0 * busy + 1.2 * voice) * (1 if k % 2 else -1)
        self._flow[0] += step * (0.35 + 0.9 * max(mid, level))
        self._flow[1] += step * (0.30 + 0.75 * max(mid, level))
        g = self._geometry
        r = self.radius()
        nx, ny, nr = self._nucleolus(r)
        rng = self._rng
        # The splash: let go from the nucleolus's edge in a few soft jets, slowing gently to a drift outward, curling a
        # little, fading in and out; gone before the membrane. A syllable's corona stays close round it.
        if level > 0.55 and energy > 0.5:
            self._splash += step * 10 * (energy - 0.5)    # loud: a few between the beats as well
        edge = nr * self._swell
        for pool, close in (("_splash", False), ("_corona", True)):
            count = int(getattr(self, pool))
            setattr(self, pool, getattr(self, pool) - count)
            jets = [rng.uniform(0, math.tau) for _ in range(rng.randint(3, 5))]
            for _ in range(count):
                a = rng.choice(jets) + rng.gauss(0, 0.22) if rng.random() < 0.7 else rng.uniform(0, math.tau)
                speed = r * rng.uniform(*SPARK_SPEED) * (0.7 + 0.5 * drama) * (0.5 if close else 1.0)
                spin = rng.uniform(-0.2, 0.2)
                life = rng.uniform(0.9, 1.5) if close else rng.uniform(*SPARK_LIFE)
                size = 0 if rng.random() < 0.55 else (1 if rng.random() < 0.75 else 2)
                self._sparks.append([nx + math.cos(a) * edge, ny + math.sin(a) * edge, math.cos(a + spin) * speed,
                                     math.sin(a + spin) * speed, 0.0, life, size, rng.uniform(-0.6, 0.6)])
        if len(self._sparks) > SPARKS:
            del self._sparks[:len(self._sparks) - SPARKS]
        drag, within, drift = math.exp(-step / SPARK_DRAG_S), g["within"] ** 2, 0.05 * r
        flying = []
        for spark in self._sparks:
            spark[4] += step
            if spark[4] >= spark[5]:
                continue
            turn = spark[7] * step
            vx, vy = spark[2] * drag, spark[3] * drag
            out_x, out_y = spark[0] - nx, spark[1] - ny        # slowed, it keeps drifting outward
            away = math.hypot(out_x, out_y) or 1.0
            if vx * vx + vy * vy < drift * drift:
                vx, vy = out_x / away * drift, out_y / away * drift
            spark[2], spark[3] = vx - vy * turn, vy + vx * turn
            spark[0] += spark[2] * step
            spark[1] += spark[3] * step
            if spark[0] * spark[0] + spark[1] * spark[1] < within:
                flying.append(spark)
        self._sparks = flying
        # The shock rings, each setting a ripple running round the membranes as it reaches the inner one.
        rings = []
        for ring in self._rings:
            spread = _spread((self._now - ring[0]) / RING_S)
            if spread >= RING_END:
                continue
            if not ring[2] and ring[3] + (g["far"] - ring[3]) * spread >= g["near"]:
                ring[2] = 1.0
                self._waves = self._waves[-1:] + [[self._now, ring[1]]]
            rings.append(ring)
        self._rings = rings
        self._waves = [wave for wave in self._waves if self._now - wave[0] < WAVE_S]
        # The nodes: a beat lights some of them, the more the higher the sound; the highs light them between beats. Each
        # glows up in a few hundredths of a second and dies away slowly: a glow, not a blink.
        fade = math.exp(-step / 0.12)
        due, self._flash_due = self._flash_due, 0.0
        chance = high ** 1.5 * step * 2.5
        flashes, rising = self._flashes, self._flash_to
        for i, flash in enumerate(flashes):
            to = rising[i] * fade
            if due and rng.random() < 0.14 + 0.4 * high:
                to = max(to, 0.45 + 0.55 * due * rng.random())
            elif chance and rng.random() < chance:
                to = max(to, 0.5 + 0.4 * rng.random())
            rising[i] = to
            flashes[i] = _ease(flash, to, step, 0.05, FLASH_S)

    # --- where things are ---------------------------------------------------------------------------------------

    def radius(self) -> float:
        """A share of the room it has (the design's 350 of the 1013 x 817 panel), never more than 350 across."""
        room = min(self.width(), self.height())
        return min(max(room * 0.24, 20.0), MAX_SIZE / 2)

    def centre(self) -> QPointF:
        return QPointF(self.width() / 2, self.height() * (0.5 - self.lift))

    def _dirty(self) -> QRect:
        """The square it stands in, glow and all: only that is drawn again each frame."""
        c, reach = self.centre(), self.radius() * SPAN
        return QRectF(c.x() - reach, c.y() - reach, 2 * reach, 2 * reach).toAlignedRect().adjusted(-3, -3, 3, 3)

    def _nucleolus(self, r: float) -> tuple[float, float, float]:
        x, y, size = NUCLEOLUS
        return x * r, y * r, size * r

    # --- the parts, drawn once per size --------------------------------------------------------------------------

    def _build(self) -> None:
        key = (self.width(), self.height(), self.devicePixelRatioF(), theme.ACCENT)
        if self._layers_for == key:
            return
        self._layers_for = key
        r = self.radius()
        k = r / 175                            # line widths and dot sizes follow the size, from the design's 350
        ratio = self.devicePixelRatioF()
        rng = random.Random(1972)              # the same nucleus every time: drawn, not dealt
        side = int(math.ceil(r * 2 * REACH)) + 4
        hue = QColor(theme.ACCENT).hsvHueF()
        hue = hue if hue >= 0 else 205 / 360

        def tone(sat: float, val: float, alpha: float = 1.0) -> QColor:
            """A colour of the accent's family: its hue, this much colour, this bright."""
            return QColor.fromHsvF(hue, sat, val, max(min(alpha, 1.0), 0.0))

        def sheet(size: int) -> tuple[QImage, QPainter]:
            image = QImage(int(size * ratio), int(size * ratio), QImage.Format.Format_ARGB32_Premultiplied)
            image.setDevicePixelRatio(ratio)
            image.fill(Qt.GlobalColor.transparent)
            p = QPainter(image)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            return image, p

        def stroke(colour: QColor, width: float) -> QPen:
            return QPen(colour, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)

        c = QPointF(side / 2, side / 2)
        outer, inner = r, r * (1 - GAP)
        nx, ny, nr = self._nucleolus(r)
        line = max(1.15 * k, 1.0)
        g: dict = {"side": side, "line": line}

        # --- the pores, a little unevenly spaced, and the membranes between them ---------------------------------
        spacing = math.tau / PORES
        pores = [-math.pi / 2 + i * spacing + rng.uniform(-0.16, 0.16) * spacing for i in range(PORES)]
        opening = max(r * 0.034, 5.0) / r     # each opening's half-width, as an angle
        g["pores"] = pores
        g["opening"] = opening
        # Ribosomes: small dots sitting on the outer membrane, unevenly, never in a pore.
        ribosomes = []
        for _ in range(28):
            for _attempt in range(30):
                a = rng.uniform(0, math.tau)
                if all(abs((a - p + math.pi) % math.tau - math.pi) > opening * 2.2 for p in pores):
                    break
            ribosomes.append((a, rng.uniform(1.3, 2.1) * max(k, 0.8)))
        g["ribosomes"] = ribosomes
        # The envelope's points round it (from the first pore round to it again), each with its waves' sines, and the
        # stretch between two pores each lies on, with how far it is from the nearer: a frame only multiplies.
        times = [w[0] for w in ENVELOPE_WAVES]
        count = 160
        grid, between = [], [[] for _ in pores]
        for j in range(count):
            a = pores[0] + math.tau * j / count
            i = max(n for n in range(len(pores)) if pores[n] + (math.tau if pores[n] < pores[0] else 0.0) <= a + 1e-9)
            start = pores[i]
            end = pores[(i + 1) % len(pores)] + (math.tau if i == len(pores) - 1 else 0.0)
            grid.append((a, math.cos(a), math.sin(a), [(math.sin(m * a), math.cos(m * a)) for m in times]))
            between[i].append((j, min(a - start, end - a)))
        g["env_grid"], g["env_between"] = grid, between
        g["env_bump"] = [0.02 * math.exp(-((math.tau * d / count) / 0.2) ** 2) for d in range(-14, 15)]   # a crest's
        g["env_dots"] = [(a, math.cos(a), math.sin(a), [(math.sin(m * a), math.cos(m * a)) for m in times])
                         for a, _size in ribosomes]
        if len(self._bounces) != len(ribosomes):          # each its own spring: they bounce, each at its own pace
            self._bounces = [[0.0, 0.0, rng.uniform(1.8, 3.0), rng.uniform(0.5, 1.1)] for _ in ribosomes]

        # --- the glow round it: soft, outside the outer membrane, a breath of it inside ---------------------------
        glow_image, p = sheet(side)
        glow = QRadialGradient(c, r * REACH)
        for stop, alpha in ((0.0, 0.035), (0.80, 0.05), (0.88, 0.16), (0.905, 0.23), (0.95, 0.07), (1.0, 0.0)):
            glow.setColorAt(stop, tone(0.85, 1.0, alpha))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(c, r * REACH, r * REACH)
        p.end()

        # --- the nucleoplasm: a dark body, a little lighter toward the middle; the panel does not show through it ---
        plasm_image, p = sheet(side)
        plasm = QRadialGradient(QPointF(c.x() - r * 0.12, c.y() - r * 0.15), inner * 1.1)
        for stop, val in ((0.0, 0.28), (0.65, 0.22), (1.0, 0.20)):
            plasm.setColorAt(stop, tone(0.86, val, 0.86))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(plasm)
        p.drawEllipse(c, inner, inner)
        p.end()

        # --- the nuclear reticulum: dotted threads crossing through it, small nodes along them ---------------------
        def clear_of_nucleolus(x: float, y: float, by: float) -> bool:
            return math.hypot(x - nx, y - ny) > nr * by

        within = inner * 0.965
        threads = []

        def spline(points: list[tuple[float, float]], each: float) -> list[tuple[float, float, float]]:
            """A smooth curve through `points` (Catmull-Rom), as points about `each` apart, with their heading."""
            out = []
            padded = [points[0]] + points + [points[-1]]
            for i in range(1, len(padded) - 2):
                p0, p1, p2, p3 = padded[i - 1], padded[i], padded[i + 1], padded[i + 2]
                span = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
                count = max(int(span / each), 1)
                for j in range(count):
                    s = j / count
                    s2, s3 = s * s, s * s * s
                    x = 0.5 * (2 * p1[0] + (-p0[0] + p2[0]) * s + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * s2
                               + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * s3)
                    y = 0.5 * (2 * p1[1] + (-p0[1] + p2[1]) * s + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * s2
                               + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * s3)
                    out.append((x, y))
            out.append(points[-1])
            headed = []
            for j, (x, y) in enumerate(out):
                a, b = out[max(j - 1, 0)], out[min(j + 1, len(out) - 1)]
                headed.append((x, y, math.atan2(b[1] - a[1], b[0] - a[0])))
            return headed

        # A loose net, as the textbook draws it: junctions scattered through the nucleoplasm (and a ring of them just
        # inside the inner membrane, which the net is tied to), each joined to its nearest neighbours by a gently bent
        # thread: open meshes of different sizes, no thread across the whole of it, none two threads close and parallel.
        # The same net at every size, only scaled.
        reach = r * 0.19
        rim = within * 0.995
        ring_count = 22
        joints = []
        for i in range(ring_count):
            a = math.tau * (i + rng.uniform(-0.3, 0.3)) / ring_count
            joints.append((math.cos(a) * rim, math.sin(a) * rim, True))
        for _attempt in range(4000):
            a, d = rng.uniform(0, math.tau), within * 0.88 * math.sqrt(rng.random())
            x, y = math.cos(a) * d, math.sin(a) * d
            if not clear_of_nucleolus(x, y, 1.6):
                continue
            if all(math.hypot(x - jx, y - jy) > reach * 0.78 for jx, jy, _ in joints):
                joints.append((x, y, False))
        near = {i: sorted((math.hypot(x - joints[j][0], y - joints[j][1]), j) for j in range(len(joints)) if j != i)
                for i, (x, y, _) in enumerate(joints)}
        edges = set()
        for i, around in near.items():
            for d, j in around:
                if d > reach * 1.9:
                    break
                if joints[i][2] and joints[j][2]:
                    continue                                  # two on the rim: that would run along the membrane
                # joined unless a third junction is nearer to both (a relative neighbourhood): open meshes, and the
                # threads at a junction always well apart
                if any(e < d and math.hypot(joints[m][0] - joints[j][0], joints[m][1] - joints[j][1]) < d
                       for e, m in around if m != j):
                    continue
                edges.add((min(i, j), max(i, j)))
        degree = [0] * len(joints)
        for i, j in sorted(edges):
            (x0, y0, _), (x1, y1, _) = joints[i], joints[j]
            length = math.hypot(x1 - x0, y1 - y0) or 1.0
            bend = rng.uniform(0.08, 0.15) * rng.choice((-1, 1)) * length
            mid = ((x0 + x1) / 2 - (y1 - y0) / length * bend, (y0 + y1) / 2 + (x1 - x0) / length * bend)
            threads.append([(x0, y0), mid, (x1, y1)])
            degree[i] += 1
            degree[j] += 1
        spacing_dots = max(4.2 * k, 3.4)
        dots, nodes = [], []
        for points in threads:
            path = spline(points, spacing_dots)
            for x, y, _heading in path[1:-1]:                 # a dot's width short of each end: no pile at a junction
                if math.hypot(x, y) > within or not clear_of_nucleolus(x, y, 1.3):
                    continue
                dots.append((x, y, rng.randrange(BUCKETS)))
            if len(path) > 14 and rng.random() < 0.5:         # now and then a small spindle along a thread
                x, y, heading = path[len(path) // 2]
                if clear_of_nucleolus(x, y, 1.5):
                    nodes.append((x, y, math.degrees(heading), 1.0, True))
        for (x, y, on_rim), count in zip(joints, degree):
            if not on_rim and count:
                nodes.append((x, y, 0.0, rng.uniform(0.85, 1.15), False))
        g["paths"] = [spline(points, max(4.0 * k, 3.0)) for points in threads]
        g["threads"] = threads
        g["dot_count"], g["node_count"] = len(dots), len(nodes)

        def soft(radius: float, core: QColor, edge: QColor) -> QImage:
            """A small glow, drawn once: laid down (adding light) wherever a spark or a flash is."""
            image, p = sheet(int(math.ceil(radius * 2)) + 2)
            middle = QPointF(image.width() / ratio / 2, image.height() / ratio / 2)
            light = QRadialGradient(middle, radius)
            light.setColorAt(0.0, core)
            light.setColorAt(0.3, edge)
            clear = QColor(edge)
            clear.setAlphaF(0.0)
            light.setColorAt(1.0, clear)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(light)
            p.drawEllipse(middle, radius, radius)
            p.end()
            return image

        # Each dot and node with what moves it: how firmly the membrane holds it (the net is tied to it), its place in
        # the two waves of sway, and where it is from the nucleolus (which pushes the net aside as it swells).
        def held(x: float, y: float) -> tuple:
            tie = max(1.0 - (math.hypot(x, y) / within) ** 4, 0.0)
            u, v = x / r, y / r
            a, b = 5.2 * u + 3.3 * v, 4.7 * v - 2.8 * u
            q = math.hypot(x - nx, y - ny) or 1.0
            near = math.exp(-max(q - nr, 0.0) / (0.22 * r))
            return x, y, tie, math.sin(a), math.cos(a), math.sin(b), math.cos(b), q, (x - nx) / q, (y - ny) / q, near

        g["net_dots"] = [held(x, y) for x, y, _bucket in dots]
        g["net_nodes"] = [held(x, y) for x, y, *_rest in nodes]
        g["buckets"] = [[i for i, (_x, _y, bucket) in enumerate(dots) if bucket == b] for b in range(BUCKETS)]
        g["dot"] = max(1.25 * k, 1.1)
        g["bead"] = max(2.4 * k, 2.1)                    # a node: a little larger and brighter than a dot
        if len(self._flashes) != len(nodes):
            self._flashes = [0.0] * len(nodes)
            self._flash_to = [0.0] * len(nodes)
        halo_image, p = sheet(int(math.ceil(nr * 2.6 * 1.6 * 2)) + 2)   # the nucleolus's light: as large as it swells
        middle = QPointF(halo_image.width() / ratio / 2, halo_image.height() / ratio / 2)
        light = QRadialGradient(middle, nr * 2.6 * 1.6)
        for stop, share in ((0.0, 0.55), (0.4, 0.28), (1.0, 0.0)):
            light.setColorAt(stop, tone(0.7, 1.0, share))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(light)
        p.drawEllipse(middle, nr * 2.6 * 1.6, nr * 2.6 * 1.6)
        p.end()
        sprites = {"halo": halo_image,
                   "sparks": [soft(max(r * size, 2.5), tone(0.18, 1.0, 1.0), tone(0.6, 1.0, 0.55))
                              for size in (0.013, 0.019, 0.028)],
                   "flash": soft(max(r * 0.04, 5.0), tone(0.08, 1.0, 1.0), tone(0.5, 1.0, 0.6)),
                   "pore": soft(max(r * 0.07, 8.0), tone(0.3, 1.0, 0.9), tone(0.75, 1.0, 0.45))}
        g["ring_table"] = [(math.cos(math.tau * j / 72), math.sin(math.tau * j / 72)) for j in range(73)]
        rounds = [n + 3 for n in range(len(EDGE_WAVES))] + list(EDGE_BEAT)     # how many times round, each wave
        g["edge_table"] = [(math.cos(math.tau * j / EDGE), math.sin(math.tau * j / EDGE),
                            [(math.sin(k * math.tau * j / EDGE), math.cos(k * math.tau * j / EDGE)) for k in rounds])
                           for j in range(EDGE)]
        offset = math.hypot(nx, ny)
        g["within"] = within
        g["far"] = inner + offset                               # a shock ring's run: to the membrane's far side
        g["near"] = inner - offset                              # where it meets the membrane's near side
        g["toward"] = math.atan2(ny, nx)                        # where it meets it: where its ripple starts
        reticulum_image, p = sheet(side)
        self._paint_net(p, self._squares([(c.x() + x, c.y() + y) for x, y, _b in dots],
                                         [(c.x() + x, c.y() + y) for x, y, *_rest in nodes], (g["dot"], g["bead"])),
                        (tone(0.6, 0.8, 0.9), tone(0.62, 0.86, 0.95)))
        p.end()
        g["still_dots"] = [(x, y) for x, y, _b in dots]
        g["still_nodes"] = [(x, y) for x, y, *_rest in nodes]

        # --- the membranes' glow, soft, under their fine lines (which are drawn as they move) -------------------------
        self._geometry = g
        rest = self._envelope_shape(r, False)          # (between the pores, and round their lips: they stay openings)
        glow_lines, p = sheet(side)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for arcs, widths in ((rest["outer"] + rest["inner"], ((5.0 * k, 0.06), (2.8 * k, 0.12))),
                             (rest["lips"], ((2.8 * k, 0.12),))):
            path = QPainterPath()
            for arc in arcs:
                path.moveTo(c.x() + arc[0][0], c.y() + arc[0][1])
                for x, y in arc[1:]:
                    path.lineTo(c.x() + x, c.y() + y)
            for width, alpha in widths:
                p.setPen(stroke(tone(0.85, 1.0, alpha), max(width, line + 1.0)))
                p.drawPath(path)
        p.end()
        body_glow, p = sheet(side)                     # the nucleoplasm and the membranes' glow: one picture, scaled
        p.drawImage(QPointF(0, 0), plasm_image)        # as the envelope breathes and flexes
        p.drawImage(QPointF(0, 0), glow_lines)
        p.end()

        # --- the nucleolus (Blu): its grains, dense, a picture of their own; its liquid body is drawn as it moves ------
        nside = int(math.ceil(nr * 2.2))
        grains, p = sheet(nside)
        sc = QPointF(nside / 2, nside / 2)
        dark, bright = [], []
        for _ in range(int(1300 * max(k, 0.6))):
            a, d = rng.uniform(0, math.tau), nr * (rng.random() ** 0.55) * 0.95
            point = QPointF(sc.x() + math.cos(a) * d, sc.y() + math.sin(a) * d)
            (dark if rng.random() < 0.46 else bright).append(point)
        grain = max(1.1 * k, 1.0)
        p.setPen(stroke(tone(0.95, 0.42, 0.6), grain))
        p.drawPoints(QPolygonF(dark))
        p.setPen(stroke(tone(0.12, 1.0, 0.75), grain))
        p.drawPoints(QPolygonF(bright))
        p.end()

        self._geometry = g
        # The colours a frame draws in, made once.
        self._tones = {
            "bloom": tone(0.7, 1.0), "lit": tone(0.45, 1.0), "lit_soft": tone(0.9, 1.0, 0.13), "leader": tone(0.6, 1.0, 0.65),
            "dot": tone(0.6, 0.8, 0.9), "dot_lit": tone(0.4, 1.0, 0.95), "twinkle": tone(0.3, 1.0, 1.0),
            "node": tone(0.62, 0.86, 0.95),
            "ring": tone(0.6, 1.0), "wave": tone(0.55, 1.0), "rim": tone(0.55, 1.0),
            "body": [(0.0, tone(0.10, 1.0, 0.95)), (0.35, tone(0.30, 1.0, 0.85)), (0.7, tone(0.62, 1.0, 0.55)),
                     (1.0, tone(0.80, 1.0, 0.12))],
            "body_lit": [(0.0, tone(0.20, 1.0, 1.0)), (0.4, tone(0.38, 1.0, 0.95)), (0.8, tone(0.55, 1.0, 0.6)),
                         (1.0, tone(0.6, 1.0, 0.15))],
            "membrane": tone(0.5, 1.0, 0.95),
        }
        dots_by_size = {}                              # the ribosomes: a small picture for each size of them
        for _a, size in ribosomes:
            key = round(size, 1)
            if key not in dots_by_size:
                image, p = sheet(int(math.ceil(key * 2)) + 2)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(tone(0.45, 1.0, 0.9))
                p.drawEllipse(QPointF(image.width() / ratio / 2, image.height() / ratio / 2), key, key)
                p.end()
                dots_by_size[key] = image
        g["dot_pictures"] = [dots_by_size[round(size, 1)] for _a, size in ribosomes]
        self._layers = {"glow": glow_image, "plasm": plasm_image, "reticulum": reticulum_image, "body_glow": body_glow,
                        "grains": grains, **sprites}
        body_image, p = sheet(side)                    # at rest (silence): the envelope as one picture, laid down
        p.drawImage(QPointF(0, 0), body_glow)
        self._paint_envelope(p, c, self._envelope_shape(r, False), {})
        p.end()
        self._layers["body"] = body_image
        self._hits = self._hit_picture(r)

    def _hit_picture(self, r: float) -> QImage:
        """Each part in a shade of its own, at half size: which part is under the pointer is one pixel. A part's place
        here is a little wider than it is drawn, so a finger can find a fine line."""
        size = int(math.ceil(r * 2 * REACH * HIT_SCALE)) + 2
        image = QImage(size, size, QImage.Format.Format_Grayscale8)
        image.fill(0)
        p = QPainter(image)
        p.scale(HIT_SCALE, HIT_SCALE)
        c = QPointF(r * REACH, r * REACH)
        outer, inner = r, r * (1 - GAP)
        nx, ny, nr = self._nucleolus(r)
        g = self._geometry
        wide = max(r * 0.03, 5.0)

        def shade(part: str) -> QColor:
            value = 10 + 20 * PARTS.index(part)
            return QColor(value, value, value)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(shade("nucleoplasm"))
        p.drawEllipse(c, inner, inner)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(shade("reticulum"), max(r * 0.03, 4.0), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for points in g["paths"]:
            path = QPainterPath(QPointF(c.x() + points[0][0], c.y() + points[0][1]))
            for x, y, _heading in points[1:]:
                path.lineTo(c.x() + x, c.y() + y)
            p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(shade("nucleoplasm"))       # the rim inside the inner membrane stays nucleoplasm, not a thread's end
        rim = QPainterPath()
        rim.addEllipse(c, inner, inner)
        rim.addEllipse(c, inner * 0.92, inner * 0.92)
        p.drawPath(rim)
        p.setBrush(shade("nucleolus"))
        p.drawEllipse(QPointF(c.x() + nx, c.y() + ny), nr * 1.15, nr * 1.15)
        middle = (outer + inner) / 2
        band = QPainterPath()
        band.addEllipse(c, outer + wide, outer + wide)
        band.addEllipse(c, middle, middle)
        p.setBrush(shade("outer_membrane"))
        p.drawPath(band)
        band = QPainterPath()
        band.addEllipse(c, middle, middle)
        band.addEllipse(c, inner - wide, inner - wide)
        p.setBrush(shade("inner_membrane"))
        p.drawPath(band)
        p.setBrush(shade("pores"))
        for a in g["pores"]:
            p.drawEllipse(QPointF(c.x() + math.cos(a) * middle, c.y() + math.sin(a) * middle), wide * 1.5, wide * 1.5)
        p.end()
        return image

    def part_at(self, position: QPointF) -> str | None:
        """Which part is at `position` (in this widget's own coordinates), if any."""
        if self._hits is None or not self.points_inside():
            return None
        c, r = self.centre(), self.radius()
        x = (position.x() - (c.x() - r * REACH)) * HIT_SCALE
        y = (position.y() - (c.y() - r * REACH)) * HIT_SCALE
        if not (0 <= x < self._hits.width() and 0 <= y < self._hits.height()):
            return None
        value = QColor(self._hits.pixel(int(x), int(y))).red()
        index = round((value - 10) / 20)
        return PARTS[index] if value and 0 <= index < len(PARTS) else None

    def points_inside(self) -> bool:
        return self.width() >= 40 and self.height() >= 40

    # --- pointing at it ------------------------------------------------------------------------------------------

    def hover_at(self, position: QPointF | None) -> None:
        """The pointer is at `position` (None: it left): the part under it lights, and says what it is."""
        if not self.interactive or self.pinned:
            return
        self._build()
        moved = position != self.pointer
        self.pointer = position
        part = self.part_at(position) if position is not None else None
        if part != self.hovered or (moved and part and not self.running()):
            self.hovered = part                  # (while it moves, its next frame draws the note's line again)
            self.update(self._dirty())
        self._show_tip()

    def tap_at(self, position: QPointF) -> bool:
        """A tap (or a click): a part's note is held up until the next tap. True if it was on a part."""
        if not self.interactive:
            return False
        self._build()
        part = self.part_at(position)
        self.pinned = bool(part) and not (self.pinned and part == self.hovered)
        self.hovered, self.pointer = (part, position) if self.pinned else (None, None)
        self.update(self._dirty())
        self._show_tip()
        return part is not None

    def describe(self, part: str) -> tuple[str, str, list[tuple[str, str]]]:
        """A part's name, its function, and its status as the note says them: each status line with its tone ("good",
        "warn", "muted", or "blu": the accent)."""
        lang = self.language
        name = i18n.tr(f"nucleus.{part}", lang)
        function = FUNCTIONS.get(part)
        if function == "blu":
            return name, i18n.tr("nucleus.function.blu", lang), [(i18n.tr(f"presence.{self._state.value}", lang), "blu")]
        if function == "security":
            wall = {"on": "good", "off": "warn"}.get(self.security, "muted")
            return name, i18n.tr("nucleus.function.security", lang), [
                (i18n.tr(f"nucleus.status.firewall.{self.security}", lang), wall)]
        return name, i18n.tr("nucleus.function.later", lang), []        # its function line says it all

    def _show_tip(self) -> None:
        if self.tip is None:
            return
        if self.hovered is None or self.pointer is None:
            self.tip.hide()
            return
        room = self.tip.parentWidget()
        anchor = QPointF(self.mapTo(room, self.pointer.toPoint()))
        centre = QPointF(self.mapTo(room, self.centre().toPoint()))
        self.tip.show_for(self.hovered, anchor, centre, self.radius(), self.keep_clear(), *self.describe(self.hovered))

    # --- drawing ---------------------------------------------------------------------------------------------------

    @staticmethod
    def _squares(dots: list, nodes: list, sizes: tuple[float, float]) -> tuple[list, list]:
        """The reticulum's dots and nodes (a little larger) at these places, as small squares: a round dot of that size
        costs forty times as much to draw, and at a pixel or two nothing tells them apart."""
        return tuple([QRectF(x - size / 2, y - size / 2, size, size) for x, y in places]
                     for places, size in ((dots, sizes[0]), (nodes, sizes[1])))

    @staticmethod
    def _paint_net(p: QPainter, squares: tuple[list, list], colours: tuple[QColor, QColor]) -> None:
        """The reticulum, as `_squares` has it: the same drawing still and swaying, so nothing jumps between."""
        p.setPen(Qt.PenStyle.NoPen)
        for these, colour in zip(squares, colours):
            p.setBrush(colour)
            p.drawRects(these)

    def _net_places(self, c: QPointF, r: float, sway: float, push: float, rings: list,
                    grow: float = 0.0) -> tuple[list, list]:
        """Where the reticulum's dots and nodes are now: swayed by its two waves, pushed aside by the nucleolus as it
        swells and by each shock ring as it goes through; held by the membrane at its rim, and carried with it as the
        envelope breathes and flexes (`grow`: how much larger it is now)."""
        g = self._geometry
        c1, s1 = math.cos(self._flow[0]), math.sin(self._flow[0])
        c2, s2 = math.cos(self._flow[1]), math.sin(self._flow[1])
        cx, cy = c.x(), c.y()
        scale = 1.0 + grow

        def place(points: list) -> list:
            out = []
            for x, y, tie, sa, ca, sb, cb, q, ux, uy, near in points:
                shove = push * near
                for radius, strength, width in rings:
                    d = q - radius
                    if -width < d < width:
                        d = 1.0 - (d / width) ** 2
                        shove += strength * d * d
                shove *= tie
                out.append((cx + x * scale + sway * tie * (sa * c1 + ca * s1) + ux * shove,
                            cy + y * scale + sway * tie * (sb * c2 + cb * s2) + uy * shove))
            return out

        return place(g["net_dots"]), place(g["net_nodes"])

    def _envelope_shape(self, r: float, moving: bool) -> dict:
        """The envelope as it is now (at rest, if not `moving`): each membrane's arcs between the pores (points round
        its centre), each pore's two lips, the ribosomes' places, and where each pore's middle is. Both membranes
        breathe, flex and wave together, the inner a little less, a little later and a little to one side, so the two
        stay two."""
        g = self._geometry
        outer, inner = r, r * (1 - GAP)
        if moving:                                        # (the springs carry its breathing as well as its beats)
            breathe, (flex_out, flex_in), (lows, highs) = 0.0, self._flex, self._waves_amp
            phases, flare = self._env_phases, self._flare
            crests = []
            for began, strength in self._waves:           # a ripple's crests: the membranes bulge as they pass
                run = (self._now - began) / WAVE_S
                height = strength * (1.0 - 0.6 * run)
                crests += [(g["toward"] + math.pi * run, height), (g["toward"] - math.pi * run, height)]
        else:
            breathe = flex_out = flex_in = lows = highs = flare = 0.0
            phases, crests = [0.0] * len(ENVELOPE_WAVES), []
        still = not (breathe or flex_out or flex_in or lows or highs or crests)
        amps = [share * (lows if i < 2 else highs) for i, (_m, share, _idle, _more) in enumerate(ENVELOPE_WAVES)]
        # sin(m a + phase) = sin(m a) cos(phase) + cos(m a) sin(phase): the phases' half of it, once a frame
        sides = {inside: [(amp * scale * math.cos(phase + shift), amp * scale * math.sin(phase + shift))
                          for amp, phase in zip(amps, phases)]
                 for inside, scale, shift in ((False, 1.0, 0.0), (True, 0.8, 0.55))}

        def wave(table: list, inside: bool, a: float) -> float:
            d = 0.0
            for (sm, cm), (cp, sp) in zip(table, sides[inside]):
                d += sm * cp + cm * sp
            for crest, height in crests:
                apart = (a - crest + math.pi) % math.tau - math.pi
                if -0.6 < apart < 0.6:
                    d += (0.8 if inside else 1.0) * height * 0.02 * math.exp(-(apart / 0.2) ** 2)
            return d

        def reach(base: float, a: float, flex: float, inside: bool, table: list | None = None) -> float:
            if still:
                return base
            if table is None:
                table = [(math.sin(m * a), math.cos(m * a)) for m, *_rest in ENVELOPE_WAVES]
            return base * (1.0 + breathe + flex + wave(table, inside, a))

        pores, opening = g["pores"], g["opening"] * (1.0 + 1.2 * flare)
        grid = g["env_grid"]
        count = len(grid)
        bumps = [0.0] * count                             # the ripple's crests, as each point of the grid has them
        for crest, height in crests:
            at = round((crest - pores[0]) / math.tau * count)
            for d, bump in enumerate(g["env_bump"], -14):
                bumps[(at + d) % count] += height * bump
        arcs = {"outer": [], "inner": []}
        lips, middles = [], []
        sides_at = {}                                     # each pore's two edges, on each membrane: worked out once
        for a in pores:
            for edge in (a - opening, a + opening):
                sides_at[edge] = (math.cos(edge), math.sin(edge), reach(outer, edge, flex_out, False),
                                  reach(inner, edge, flex_in, True))
        for i, a in enumerate(pores):
            edges = (a + opening, pores[(i + 1) % len(pores)] - opening)
            for name, base, flex, inside in (("outer", outer, flex_out, False), ("inner", inner, flex_in, True)):
                ca, sa, far, near = sides_at[edges[0]]
                arc = [(ca * (near if inside else far), sa * (near if inside else far))]
                if still:
                    arc += [(grid[j][1] * base, grid[j][2] * base) for j, away in g["env_between"][i] if away > opening]
                else:
                    (c0, s0), (c1, s1), (c2, s2), (c3, s3) = sides[inside]
                    rest, crest_share = base * (1.0 + breathe + flex), base * (0.8 if inside else 1.0)
                    for j, away in g["env_between"][i]:
                        if away > opening:
                            _x, ca, sa, ((m0, n0), (m1, n1), (m2, n2), (m3, n3)) = grid[j]
                            d = rest + base * (m0 * c0 + n0 * s0 + m1 * c1 + n1 * s1 + m2 * c2 + n2 * s2 + m3 * c3 + n3 * s3) \
                                + crest_share * bumps[j]
                            arc.append((ca * d, sa * d))
                ca, sa, far, near = sides_at[edges[1]]
                arc.append((ca * (near if inside else far), sa * (near if inside else far)))
                arcs[name].append(arc)
            for side_angle, turn in ((a - opening, -1), (a + opening, 1)):       # at each pore the outer membrane
                ca, sa, far, near = sides_at[side_angle]                         # turns round into the inner one
                half, mid = (far - near) / 2, (far + near) / 2
                tx, ty = -sa * turn, ca * turn
                lips.append([(ca * mid + half * (math.cos(u) * ca + math.sin(u) * tx),
                              sa * mid + half * (math.cos(u) * sa + math.sin(u) * ty))
                             for u in (math.pi * j / 8 for j in range(9))])
            ca, sa, far, near = sides_at[a - opening]
            _cb, _sb, far_b, near_b = sides_at[a + opening]
            middle = (far + near + far_b + near_b) / 4
            middles.append((math.cos(a) * middle, math.sin(a) * middle))
        dots = []
        bounces = self._bounces if moving else []
        for n, ((a, ca, sa, table), (_a, size)) in enumerate(zip(g["env_dots"], g["ribosomes"])):
            lift = bounces[n][0] * r if n < len(bounces) else 0.0
            d = reach(outer, a, flex_out, False, table) + size * 0.9 + lift
            dots.append((ca * d, sa * d))
        return {"outer": arcs["outer"], "inner": arcs["inner"], "lips": lips, "dots": dots, "middles": middles,
                "scale": 1.0 + breathe + (flex_out + flex_in) / 2, "flare": flare}

    def _paint_envelope(self, p: QPainter, c: QPointF, shape: dict, light: dict, thickness: float = 0.35) -> None:
        """The envelope's fine lines as `shape` has them, round `c`: each membrane a line a pixel wide with a second
        just outside it, as bright as `thickness` (the louder, the thicker it looks); the pores' lips; the ribosomes.
        `light`: each part's share of its light (1 if not said: a part pointed at elsewhere dims it), and "lit": the
        part pointed at, drawn brighter."""
        tones, g = self._tones, self._geometry
        lit = light.get("lit")
        cx, cy = c.x(), c.y()

        def line(colour: QColor, alpha: float) -> QPen:
            shade = QColor(colour)
            shade.setAlphaF(min(max(alpha, 0.0), 1.0))
            pen = QPen(shade, 1.0)
            pen.setCosmetic(True)
            return pen

        p.setBrush(Qt.BrushStyle.NoBrush)
        if light:                                         # a part pointed at: each drawn in its own light
            parts = (("inner_membrane", shape["inner"]), ("outer_membrane", shape["outer"]), ("pores", shape["lips"]))
        else:                                             # else all of it in two lines, as one
            parts = (("envelope", shape["inner"] + shape["outer"] + shape["lips"]),)
        for part, arcs in parts:
            path = QPainterPath()
            for arc in arcs:
                path.moveTo(cx + arc[0][0], cy + arc[0][1])
                for x, y in arc[1:]:
                    path.lineTo(cx + x, cy + y)
            share = light.get(part, 1.0)
            colour = tones["lit"] if part == lit else tones["membrane"]
            p.setPen(line(colour, 0.95 * share))
            p.drawPath(path)
            grow = 0.8 / (self.radius() or 1.0)
            p.save()
            p.translate(c)
            p.scale(1.0 + grow, 1.0 + grow)
            p.translate(-c)
            p.setPen(line(colour, (0.9 if part == lit else thickness) * share))
            p.drawPath(path)
            p.restore()
        share = light.get("outer_membrane", 1.0)
        p.setOpacity(share)
        for (x, y), image in zip(shape["dots"], g["dot_pictures"]):
            w = image.width() / image.devicePixelRatio()
            p.drawImage(QPointF(cx + x - w / 2, cy + y - w / 2), image)
        p.setOpacity(1.0)

    def _paint_nucleus(self, p: QPainter, c: QPointF, r: float) -> None:
        level, low, mid, high = self._shown
        kick, voice, energy = self._kick, self._voice_shown, self._energy_shown
        light, _pace = STATE_LIGHT.get(self._state, (0.6, 1.0))
        t, now = self._time, self._now
        alive = not self.still
        hovered = self.hovered
        g, tones, layers = self._geometry, self._tones, self._layers
        nx, ny, nr = self._nucleolus(r)
        outer, inner = r, r * (1 - GAP)
        side = g["side"]
        corner = QPointF(c.x() - side / 2, c.y() - side / 2)
        middle = QPointF(c.x() + nx, c.y() + ny)
        plus, over = QPainter.CompositionMode.CompositionMode_Plus, QPainter.CompositionMode.CompositionMode_SourceOver

        def shown(part: str) -> float:
            """How much of a part shows: all of it, unless another is pointed at. The nucleolus (Blu) stays the anchor,
            hardly dimmed; the membranes stay nearly whole while one of them, or a pore, is pointed at."""
            if hovered is None or hovered == part:
                return 1.0
            if part == "nucleolus" or (part in RING_PARTS and hovered in RING_PARTS):
                return 0.8
            return DIM

        def pen(colour: QColor, alpha: float) -> QPen:
            """A line a pixel wide, whatever the size (a wider one costs ten times as much), in this light."""
            shade = QColor(colour)
            shade.setAlphaF(min(max(alpha, 0.0), 1.0))
            line = QPen(shade, 1.0)
            line.setCosmetic(True)
            return line

        breath = 0.5 + 0.5 * math.sin(t * math.tau / 6.5) if alive else 0.0
        heard = self._heard if alive else 0.0
        swell = self._swell if alive else 1.0

        # The glow round it breathes with how loud it is; the nucleoplasm is a body, never dimmed.
        # The envelope: in silence its picture, still; with sound (or a membrane or pore pointed at) its glow and the
        # nucleoplasm scaled as it breathes and flexes, its fine lines drawn as they move.
        moving = alive and ((abs(self._flex[0]) + abs(self._flex[1])) * r > 0.12
                            or self._waves_amp[0] * r > 0.12 or self._waves_amp[1] * r > 0.12 or bool(self._waves)
                            or self._flare > 0.01 or any(abs(b[0]) * r > 0.15 for b in self._bounces))
        apart = hovered in RING_PARTS
        live = moving or apart
        shape = self._envelope_shape(r, moving) if live else {"scale": 1.0, "flare": 0.0}
        p.setOpacity(min(0.45 + 0.45 * level + kick * (0.15 + 0.30 * _drama(energy)) + 0.2 * voice, 1.0)
                     * (1.0 if hovered is None else 0.8))
        p.drawImage(corner, layers["glow"])                # (soft: a few pixels of flex do not show in it)
        p.setOpacity(1.0)
        if live and abs(shape["scale"] - 1.0) * side > 1.0:     # the nucleoplasm and the membranes' glow, as large as
            size = side * shape["scale"]                         # the envelope is now
            p.drawImage(QRectF(c.x() - size / 2, c.y() - size / 2, size, size), layers["body_glow"])
        else:
            p.drawImage(corner, layers["body_glow" if live else "body"])
        if hovered == "nucleoplasm":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(tones["lit_soft"])
            p.drawEllipse(c, inner, inner)

        # The shock rings: from the nucleolus's edge out through the nucleoplasm, fading, gone before the far membrane; a
        # soft band of light with a fine line in it, only inside the inner membrane.
        rings = []
        limit = (inner * 0.985 * shape["scale"]) ** 2
        for began, strength, _reached, start in self._rings:
            u = min(max((now - began) / RING_S, 0.0), 1.0)
            spread = _spread(u)
            radius = start + (g["far"] - start) * spread
            fade = (1.0 - u) ** 2.2 * max(1.0 - spread / RING_END, 0.0) ** 0.5
            rings.append((radius, strength * r * 0.05 * fade, r * 0.09))
            alpha = strength * fade * shown("nucleoplasm")
            if alpha < 0.02:
                continue
            band = r * 0.035
            core, runs, run = QPainterPath(), [], []
            for ca, sa in g["ring_table"]:
                x, y = nx + ca * radius, ny + sa * radius
                if x * x + y * y > limit:
                    if run:
                        runs.append(run)
                    run = []
                    continue
                run.append((ca, sa))
                point = QPointF(c.x() + x, c.y() + y)
                core.lineTo(point) if len(run) > 1 else core.moveTo(point)
            if run:
                runs.append(run)
            glow = QRadialGradient(middle, radius + band)
            clear = QColor(tones["ring"])
            clear.setAlphaF(0.0)
            lit = QColor(tones["ring"])
            lit.setAlphaF(min(0.45 * alpha, 1.0))
            glow.setColorAt((radius - band) / (radius + band), clear)
            glow.setColorAt(radius / (radius + band), lit)
            glow.setColorAt(1.0, clear)
            p.setCompositionMode(plus)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(glow)
            for run in runs:
                if len(run) < 2:
                    continue
                strip = QPolygonF([QPointF(middle.x() + ca * (radius + band), middle.y() + sa * (radius + band))
                                   for ca, sa in run] +
                                  [QPointF(middle.x() + ca * (radius - band), middle.y() + sa * (radius - band))
                                   for ca, sa in reversed(run)])
                p.drawPolygon(strip)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(pen(tones["ring"], 0.5 * alpha))
            p.drawPath(core)
            p.setCompositionMode(over)

        # The reticulum: swaying and pushed only while there is sound to move it; else its picture, still.
        sway = r * (0.026 * mid + 0.012 * level + 0.016 * voice) if alive else 0.0
        push = (self._carried[0] * nr * 0.9) if alive else 0.0     # carried after the nucleolus, on its own spring
        bright = min(0.75 + 0.25 * mid + 0.15 * kick, 1.0) * shown("reticulum")
        grow = shape["scale"] - 1.0 if alive else 0.0     # the net goes with the envelope
        if sway < 0.25 and push < 0.25 and not rings and abs(grow) * r < 0.25:
            self._net = None
            if high > 0.02 and alive:
                size = g["dot"]
                squares = [QRectF(c.x() + x - size / 2, c.y() + y - size / 2, size, size) for x, y in g["still_dots"]]
            else:
                squares = []
            nodes = [(c.x() + x, c.y() + y) for x, y in g["still_nodes"]]
            p.setOpacity(bright)
            p.drawImage(corner, layers["reticulum"])
            p.setOpacity(1.0)
            if hovered == "reticulum":
                p.setCompositionMode(plus)
                p.setOpacity(0.85)
                p.drawImage(corner, layers["reticulum"])
                p.setCompositionMode(over)
                p.setOpacity(1.0)
        else:
            # Where it is, worked out thirty times a second and laid down at every frame: it sways slowly, and this
            # is the costliest of it.
            if self._net is None or self.frames % 2 == 0 or self._net[0] != (c.x(), c.y()):
                dots, nodes = self._net_places(c, r, sway, push, rings, grow)
                self._net = ((c.x(), c.y()), self._squares(dots, nodes, (g["dot"], g["bead"])), nodes)
            _at, net, nodes = self._net
            p.setOpacity(bright)
            colours = (tones["dot_lit"], tones["twinkle"]) if hovered == "reticulum" else (tones["dot"], tones["node"])
            self._paint_net(p, net, colours)
            squares = net[0]
            p.setOpacity(1.0)
        if squares and high > 0.02:                       # the highs: the dots twinkle, the two brightest groups at a time
            lit = []
            for n in range(BUCKETS):
                one = 0.5 + 0.5 * math.sin(now * (6.0 + 0.9 * n) + n * 2.4)
                two = 0.5 + 0.5 * math.sin(now * (8.5 - 0.6 * n) + n * 4.1)
                lit.append((high * (0.45 + 0.55 * (one * two) ** 1.5) * shown("reticulum"), n))
            p.setPen(Qt.PenStyle.NoPen)
            for alpha, n in sorted(lit, reverse=True)[:2]:
                if alpha < 0.03:
                    continue
                shade = QColor(tones["twinkle"])
                shade.setAlphaF(min(alpha, 1.0))
                p.setBrush(shade)
                p.drawRects([squares[i] for i in g["buckets"][n]])
        flashes = self._flashes
        if alive and any(f > 0.03 for f in flashes):      # the nodes flashing with the music
            flash = layers["flash"]
            w = flash.width() / flash.devicePixelRatio()
            p.setCompositionMode(plus)
            for (x, y), f in zip(nodes, flashes):
                if f > 0.03:
                    p.setOpacity(min(f * (0.55 + 0.45 * high), 1.0) * shown("reticulum"))
                    p.drawImage(QPointF(x - w / 2, y - w / 2), flash)
            p.setCompositionMode(over)
            p.setOpacity(1.0)

        # The splash: sparks of the nucleolus's light, drifting out and fading, gone before the membrane.
        if self._sparks:
            sprites = layers["sparks"]
            sizes = [image.width() / image.devicePixelRatio() / 2 for image in sprites]
            rim = g["within"]
            p.setCompositionMode(plus)
            for x, y, _vx, _vy, age, life, size, _turn in self._sparks:
                fade = (min(age / 0.15, 1.0) * (1.0 - age / life) ** 1.6       # in softly, out slowly
                        * min((rim - math.hypot(x, y)) / (0.08 * r), 1.0))
                p.setOpacity(min(fade * (0.6 + 0.4 * energy), 1.0) * shown("nucleoplasm"))
                p.drawImage(QPointF(c.x() + x - sizes[size], c.y() + y - sizes[size]), sprites[size])
            p.setCompositionMode(over)
            p.setOpacity(1.0)

        # The membranes and their pores, still; then each ripple running round them, both ways from where its ring
        # reached them, a crest of light bulging a little outward, and the pores glowing as it passes.
        # The envelope's lines, as they move; the glow and thickness rising with the sound.
        if live:
            loud = min(level * (0.4 + 0.6 * _drama(energy)) + 0.5 * kick + 0.3 * voice, 1.0)
            shares = {part: shown(part) for part in RING_PARTS} if apart else {}
            if apart:
                shares["lit"] = hovered
            self._paint_envelope(p, c, shape, shares, 0.35 + 0.5 * loud)
        if shape["flare"] > 0.03 and alive:              # the pores flaring open on a beat
            sprite = layers["pore"]
            w = sprite.width() / sprite.devicePixelRatio()
            p.setCompositionMode(plus)
            p.setOpacity(min(0.5 * shape["flare"], 1.0) * shown("pores"))
            for x, y in shape["middles"]:
                p.drawImage(QPointF(c.x() + x - w / 2, c.y() + y - w / 2), sprite)
            p.setCompositionMode(over)
            p.setOpacity(1.0)
        if self._waves and alive:
            glow = [0.0] * len(g["pores"])
            lights = []
            for began, strength in self._waves:
                run = (now - began) / WAVE_S
                height = strength * (1.0 - 0.6 * run)
                for sign in (1.0, -1.0):
                    crest = g["toward"] + sign * math.pi * run
                    for i, pore in enumerate(g["pores"]):
                        apart = (pore - crest + math.pi) % math.tau - math.pi
                        glow[i] = max(glow[i], height * math.exp(-(apart / 0.26) ** 2))
                    lights.append((crest, height))
                if run >= 0.9:                            # the two crests meeting on the far side
                    lights.append((g["toward"] + math.pi, 0.7 * strength * (1.0 - (run - 0.9) / 0.1) / 0.6))
            sprite = layers["pore"]
            w = sprite.width() / sprite.devicePixelRatio()
            middle_r = (outer + inner) / 2
            p.setCompositionMode(plus)
            for crest, height in lights:                  # the crest's own light, between the membranes
                for d, share in ((-0.09, 0.35), (0.0, 0.6), (0.09, 0.35)):
                    p.setOpacity(min(share * height, 1.0) * shown("outer_membrane"))
                    p.drawImage(QPointF(c.x() + math.cos(crest + d) * middle_r - w / 2,
                                        c.y() + math.sin(crest + d) * middle_r - w / 2), sprite)
            for pore, shine in zip(g["pores"], glow):
                if shine > 0.02:
                    p.setOpacity(min(shine, 1.0) * shown("pores"))
                    p.drawImage(QPointF(c.x() + math.cos(pore) * middle_r - w / 2,
                                        c.y() + math.sin(pore) * middle_r - w / 2), sprite)
            p.setCompositionMode(over)
            p.setOpacity(1.0)

        # The nucleolus: Blu, liquid light. Its light spreads into the nucleoplasm; its edge ripples as a liquid does,
        # the more with a voice and on a beat; dense grains inside it; on a beat (and pointed at) it flares, its own blue.
        pointed = hovered == "nucleolus"
        bloom = min(0.10 + 0.08 * breath + 0.4 * level + 0.55 * kick + 0.35 * voice + 0.3 * pointed, 0.92)
        across = nr * 2.6 * swell * 2
        p.setOpacity(bloom * shown("nucleolus"))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(QRectF(middle.x() - across / 2, middle.y() - across / 2, across, across), layers["halo"])
        p.setPen(Qt.PenStyle.NoPen)
        drama = _drama(energy)
        wobble = ((0.03 if alive else 0.0) + 0.06 * level + 0.12 * voice + kick * (0.05 + 0.09 * drama)) / sum(EDGE_WAVES) * 1.6
        fine = 0.06 * kick if alive else 0.0              # the beat's ring of finer peaks
        size = nr * swell
        waves = [(math.cos(phase), math.sin(phase)) for phase in self._phases]
        edge = QPainterPath()
        shares = EDGE_WAVES + (fine,) * len(EDGE_BEAT)
        for j, (ca, sa, table) in enumerate(g["edge_table"]):
            d = 0.0
            for share, (sk, ck), (cp, sp) in zip(shares, table, waves):
                d += share * (sk * cp + ck * sp)
            reach = size * (1.0 + wobble * d / 1.6)
            point = QPointF(middle.x() + ca * reach, middle.y() + sa * reach)
            edge.lineTo(point) if j else edge.moveTo(point)
        edge.closeSubpath()

        def body(stops: list) -> QRadialGradient:
            fill = QRadialGradient(QPointF(middle.x() - size * 0.12, middle.y() - size * 0.15), size * 1.1)
            for stop, colour in stops:
                fill.setColorAt(stop, colour)
            return fill

        burn = min(0.25 * level + 0.75 * kick + 0.45 * voice + 0.4 * pointed, 0.9)    # loud, a beat, a voice, pointed
        stops = [(stop, QColor.fromRgbF(*(a + (b - a) * burn for a, b in zip(plain.getRgbF(), lit.getRgbF()))))   # at:
                 for (stop, plain), (_s, lit) in zip(tones["body"], tones["body_lit"])]                     # it flares
        p.setOpacity(min(0.84 + 0.16 * light + 0.16 * burn, 1.0) * shown("nucleolus"))
        p.setBrush(body(stops))
        p.drawPath(edge)
        p.save()
        p.setClipPath(edge)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        grains = layers["grains"]
        across = grains.width() / grains.devicePixelRatio() * swell
        p.setOpacity(0.8 * (1.0 - 0.4 * burn) * shown("nucleolus"))      # its light, flaring, washes them out a little
        if alive:                                         # turning slowly inside it: a mass that moves, not a picture
            p.translate(middle)
            p.rotate(math.degrees(self._phases[1]) * 0.14)
            p.translate(-middle)
        p.drawImage(QRectF(middle.x() - across / 2, middle.y() - across / 2, across, across), grains)
        p.restore()
        busy = max(level, kick, voice)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setOpacity(shown("nucleolus"))
        p.setPen(pen(tones["rim"], 0.28 + 0.32 * busy))
        p.drawPath(edge)
        p.setOpacity(1.0)
        if self._state == BluState.HAND_RAISED:
            self._paint_hand(p, middle, size, r)
        self._paint_leader(p)

    def _paint_hand(self, p: QPainter, middle: QPointF, size: float, r: float) -> None:
        """Blu's hand, raised: a fine stem of light rising from the nucleolus's top to a bead that glows, a soft ring
        leaving the bead now and then. It asks, quietly, for the floor (Blu was called by name in a meeting)."""
        rise, bead, every = HAND
        top = QPointF(middle.x(), middle.y() - size)
        tip = QPointF(middle.x(), top.y() - rise * r)
        beat = 0.0 if self.still else (self._now % every) / every       # how far the ring has gone (0..1)
        glow = 0.75 + 0.25 * math.sin(self._now * math.tau / every) if not self.still else 0.9
        stem = QColor(self._tones["rim"])
        stem.setAlphaF(0.55 * glow)
        line = QPen(stem, 1.0)
        line.setCosmetic(True)
        p.setPen(line)
        p.drawLine(top, QPointF(tip.x(), tip.y() + bead * r))
        halo = QRadialGradient(tip, bead * r * 3.2)
        lit = QColor(self._tones["lit"])
        lit.setAlphaF(0.45 * glow)
        clear = QColor(lit)
        clear.setAlphaF(0.0)
        halo.setColorAt(0.0, lit)
        halo.setColorAt(1.0, clear)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(tip, bead * r * 3.2, bead * r * 3.2)
        p.setBrush(self._tones["lit"])
        p.drawEllipse(tip, bead * r, bead * r)
        if beat:
            ring = QColor(self._tones["ring"])
            ring.setAlphaF(0.6 * (1.0 - beat) ** 1.5)
            line = QPen(ring, 1.0)
            line.setCosmetic(True)
            p.setPen(line)
            p.setBrush(Qt.BrushStyle.NoBrush)
            reach = bead * r * (1.4 + 3.6 * _spread(beat))
            p.drawEllipse(tip, reach, reach)

    def _paint_leader(self, p: QPainter) -> None:
        """A fine line from what is pointed at to its note."""
        if self.tip is None or not self.tip.isVisible() or self.pointer is None:
            return
        panel = self.tip.panel()
        room = self.tip.parentWidget()
        if room is not self:
            panel.moveTopLeft(QPointF(self.mapFrom(room, panel.topLeft().toPoint())))
        end = QPointF(min(max(self.pointer.x(), panel.left()), panel.right()),
                      min(max(self.pointer.y(), panel.top()), panel.bottom()))
        p.setPen(QPen(self._tones["leader"], 1.0))
        p.drawLine(self.pointer, end)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._tones["lit"])
        p.drawEllipse(self.pointer, 1.5, 1.5)

    def paintEvent(self, event) -> None:
        if not self.points_inside():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._build()
        began = time.perf_counter()
        self._drawn += 1
        self._paint_nucleus(p, self.centre(), self.radius())
        self.cost += ((time.perf_counter() - began) * 1000 - self.cost) * 0.05


class NucleusTip(QWidget):
    """The note a part says itself in, pointed at: its name, its function, its status. It stands outside the nucleus
    (never over what is pointed at), toward the part, clear of the HUD's meters; a line runs from the part to it."""

    SHADOW = 10                 # room round the panel for its shadow
    MIN, MAX = 160, 300         # its width, fitted to what it says

    def __init__(self, parent: QWidget, nucleus: Nucleus):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.nucleus = nucleus
        self.part: str | None = None
        self._toward = 0.0
        self.lines: tuple[str, str, list[tuple[str, str]]] = ("", "", [])
        self.hide()

    def _scale(self) -> float:
        return getattr(self.parentWidget(), "scale", 1.0) or 1.0

    def _faces(self) -> tuple[QFont, QFont, QFont]:
        s = self._scale()
        # Never smaller than ten pixels: Bangla's marks need them.
        return (font(max(int(round(13.5 * s)), 11), QFont.Weight.DemiBold), font(max(int(round(11.5 * s)), 10), QFont.Weight.Medium),
                font(max(int(round(11 * s)), 10), QFont.Weight.Normal))

    def panel(self) -> QRectF:
        """The note itself, in its room's coordinates (the widget has room round it for its shadow)."""
        m = self.SHADOW
        return QRectF(self.geometry()).adjusted(m, m, -m, -m)

    def show_for(self, part: str, anchor: QPointF, centre: QPointF, radius: float, avoid: list,
                 name: str, function: str, status: list[tuple[str, str]]) -> None:
        s = self._scale()
        title, sub, small = self._faces()
        widths = [QFontMetricsF(title).horizontalAdvance(name), QFontMetricsF(sub).horizontalAdvance(function)]
        widths += [12 * s + QFontMetricsF(small).horizontalAdvance(text) for text, _tone in status]
        width = min(max(22 * s + max(widths) + 16 * s, self.MIN * s), self.MAX * s)
        height = (10 + 22 + 19 + 19 * len(status) + 9) * s
        toward = math.atan2(anchor.y() - centre.y(), anchor.x() - centre.x())
        ring = part in RING_PARTS
        # It stays where it is while it can: the same part, still clear, and (round the ring) not left far behind.
        same = (part == self.part and self.isVisible() and abs(self.panel().width() - width) < 1
                and (not ring or abs((toward - self._toward + math.pi) % math.tau - math.pi) < math.radians(70)))
        self.part = part
        self.lines = (name, function, status)
        if not (same and self._fits(self.panel(), anchor, centre, radius, avoid)):
            spot = self._place(width, height, anchor, centre, radius, avoid, toward if ring else INNER_SLOT)
            self._toward = toward
            m = self.SHADOW
            self.setGeometry(QRectF(spot.x() - m, spot.y() - m, width + 2 * m, height + 2 * m).toAlignedRect())
        self.setAccessibleName(". ".join([name, function] + [text for text, _tone in status]))
        self.show()
        self.raise_()
        self.update()

    def _fits(self, rect: QRectF, anchor: QPointF, centre: QPointF, radius: float, avoid: list) -> bool:
        room = QRectF(self.parentWidget().rect()).adjusted(8, 8, -8, -8)
        if not room.contains(rect) or rect.adjusted(-12, -12, 12, 12).contains(anchor):
            return False
        if any(rect.intersects(QRectF(other)) for other in avoid):
            return False
        dx = max(rect.left() - centre.x(), 0.0, centre.x() - rect.right())
        dy = max(rect.top() - centre.y(), 0.0, centre.y() - rect.bottom())
        return math.hypot(dx, dy) >= radius * (NOTE_GAP - 0.06)

    def _place(self, width: float, height: float, anchor: QPointF, centre: QPointF, radius: float, avoid: list,
               toward: float) -> QPointF:
        """The clear place nearest a point outside the nucleus in the direction `toward`: looked for outward from it,
        nearest first, so it is found in a few looks."""
        aim = QPointF(centre.x() + math.cos(toward) * radius * 1.5, centre.y() + math.sin(toward) * radius * 1.5)
        room = QRectF(self.parentWidget().rect())
        step = 8.0
        for distance in range(0, int(max(room.width(), room.height()) / step) + 1):
            for i in range(-distance, distance + 1):
                for dx, dy in {(i, -distance), (i, distance), (-distance, i), (distance, i)}:
                    rect = QRectF(aim.x() + dx * step - width / 2, aim.y() + dy * step - height / 2, width, height)
                    if self._fits(rect, anchor, centre, radius, avoid):
                        return rect.topLeft()
        # Nowhere clear (a room too small for it): beside the pointer, inside the room.
        x = anchor.x() + 18 if anchor.x() + 18 + width < room.right() - 8 else anchor.x() - 18 - width
        y = anchor.y() + 14 if anchor.y() + 14 + height < room.bottom() - 8 else anchor.y() - 14 - height
        return QPointF(max(x, 8.0), max(y, 8.0))

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = self._scale()
        m = self.SHADOW
        box = QRectF(self.rect()).adjusted(m + 0.5, m + 0.5, -m - 0.5, -m - 0.5)
        radius = 10 * s
        # Its shadow (the design's card shadow): raised, over whatever is behind.
        p.setPen(Qt.PenStyle.NoPen)
        for grow, alpha in ((8, 0.05), (5, 0.09), (3, 0.14), (1.5, 0.2)):
            shade = QColor(theme.SHADOW)
            shade.setAlphaF(alpha)
            p.setBrush(shade)
            p.drawRoundedRect(box.adjusted(-grow, -grow + 3, grow, grow + 3), radius + grow, radius + grow)
        p.setPen(QPen(QColor(theme.LINE_STRONG), 1))
        p.setBrush(QColor(theme.SURFACE))
        p.drawRoundedRect(box, radius, radius)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.ACCENT))
        p.drawRoundedRect(QRectF(box.left() + 11 * s, box.top() + 14 * s, 3 * s, 14 * s), 1.5 * s, 1.5 * s)
        name, function, status = self.lines
        title, sub, small = self._faces()
        left, room = box.left() + 22 * s, box.width() - 22 * s - 12 * s
        align = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        p.setFont(title)
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(left, box.top() + 10 * s, room, 22 * s), align,
                   QFontMetricsF(title).elidedText(name, Qt.TextElideMode.ElideRight, room))
        p.setFont(sub)
        p.setPen(QColor(theme.ACCENT_SOFT))
        p.drawText(QRectF(left, box.top() + 32 * s, room, 19 * s), align,
                   QFontMetricsF(sub).elidedText(function, Qt.TextElideMode.ElideRight, room))
        p.setFont(small)
        for i, (text, tone) in enumerate(status):
            top = box.top() + (51 + 19 * i) * s
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.ACCENT if tone == "blu" else TONES.get(tone, theme.TEXT_3)))
            p.drawEllipse(QPointF(left + 3 * s, top + 9.5 * s), 3 * s, 3 * s)
            p.setPen(QColor(theme.TEXT_2))
            p.drawText(QRectF(left + 12 * s, top, room - 12 * s, 19 * s), align,
                       QFontMetricsF(small).elidedText(text, Qt.TextElideMode.ElideRight, room - 12 * s))

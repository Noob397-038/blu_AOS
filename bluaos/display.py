"""The screen: what size it is, what sizes it can be, and which one the shell asks for.

`DisplaySource` is the monitor (or the virtual one a VNC server gives). `DisplayService` is the
rule in front of it. The shell is drawn for 1920x1080 and laid out to fit anything from 1280x720
up. The first time it runs it looks at the monitor and picks the size that suits it best; after
that it keeps to what was picked, or to what is chosen in Settings.

A screen can also change size by itself: a VNC viewer that resizes the desktop to its own window, a
different monitor plugged in. The shell follows whatever the screen becomes (ShellWindow.fit_screen);
this module only decides what to ask for.

**Two monitors, and no more.** There is one *main* monitor (the one the shell is laid out for) and at
most one *second*. What the second is for is one of four things, as on any computer:

    main        the main screen only: the second is switched off
    duplicate   both show the same picture
    extend      the second is room of its own, to the right: app windows can be sent there
    second      the second screen only: the shell is on it, and the main one is switched off

Any others that are plugged in are left off. The first time a second screen is ever connected it shows the
same picture; after that it is used as it was last (or as Settings says a newly connected one is to be used).
Extended, it is to the right of the main one, or to the left if that is where it stands.

**Scale.** A dense panel (a small laptop screen with a great many dots) would draw the shell too small
to read at its own size. The shell is then drawn larger, sharply, by a whole factor Qt is given
before it starts (`QT_SCALE_FACTOR`): chosen from how many dots the glass has to the inch, or picked
in Settings. Qt takes it only at the start, so a change is seen the next time the shell starts.
"""

import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from bluaos import settings

Size = tuple[int, int]

DEFAULT: Size = (1920, 1080)
SMALLEST: Size = (1280, 720)        # below this the shell still fits, by scrolling, but it is not offered
STANDARD: tuple[Size, ...] = (
    (1280, 720), (1366, 768), (1440, 900), (1600, 900), (1680, 1050), (1920, 1080), (1920, 1200), (2560, 1440),
    (3840, 2160),
)
SETTING = "resolution"              # saved as "1920x1080"
MAIN_SETTING = "display.main"       # the monitor the shell is laid out for, by where it is plugged in ("HDMI-1"); unset: the machine's own
SECOND_SETTING = "display.second"   # what a second monitor is for
SECOND_MODES = ("main", "duplicate", "extend", "second")     # in the order Super+P goes through them
CONNECT_SETTING = "display.on_connect"   # what a second screen is for when it is connected
CONNECT_CHOICES = ("last", "duplicate", "extend", "second", "main")   # "last": as it was last used
SIDE_SETTING = "display.extend_side"    # where an extended second screen stands
SIDES = ("right", "left")
SCALE_SETTING = "display.scale"     # "auto", or a factor: "1.5"
SCALES: tuple[float, ...] = (1.0, 1.25, 1.5, 1.75, 2.0)
DENSE_DPI = 170                     # more dots to the inch than this is too small to read at its own size
ROOMY: Size = (1600, 900)           # scaling chosen for the user never leaves the shell less room than this
SCALE_ENV = "QT_SCALE_FACTOR"
SESSION_ENV = "BLUAOS_SESSION"      # "1": something starts the shell again when it stops (scripts/session.sh)
REMOTE_ENV = "BLUAOS_REMOTE"         # "1": the screen is a VNC server's (scripts/remote.sh sets it)
COMMAND_TIMEOUT = 8


class DisplayError(Exception):
    """The screen would not change."""


@dataclass(frozen=True)
class Monitor:
    id: str                          # where it is plugged in, as the machine calls it: "eDP-1", "HDMI-1"
    current: Size | None = None      # None: plugged in, and switched off
    native: Size | None = None
    modes: tuple[Size, ...] = ()
    mm: Size = (0, 0)                # how large the glass is; (0, 0) when it will not say (a projector, a virtual screen)
    name: str = ""                   # what it says it is ("AOC 24B2W1G5"), from its EDID; "" when it will not say
    pos: tuple[int, int] | None = None   # where it is in the picture, while it is on

    @property
    def built_in(self) -> bool:
        """The machine's own panel, not something plugged into it."""
        return self.id.upper().startswith(("EDP", "LVDS", "DSI"))


class DisplaySource(Protocol):
    # The main monitor: the one the shell is laid out for.
    def current(self) -> Size | None: ...          # the size it is now
    def native(self) -> Size | None: ...           # the monitor's own size
    def modes(self) -> list[Size]: ...             # every size it can be switched to; empty if it cannot be switched
    def any_size(self) -> bool: ...                # a virtual screen: it will take whatever is asked
    def set_mode(self, size: Size) -> None: ...    # raises DisplayError
    # All of them.
    def monitors(self) -> list[Monitor]: ...       # every monitor that is plugged in, in the machine's order
    def use(self, monitor_id: str) -> None: ...    # which of them is the main one from now on
    def arrange(self, main: str, size: Size, second: str | None, off: list[str], extend: bool = False,
                side: str = "right") -> None: ...
    #   `main` at this size, and the shell's; `second`, if there is one, showing the same picture, or (extend) beside it
    #   on `side` with room of its own; `off` switched off. Raises DisplayError.


def parse(text: object) -> Size | None:
    """"1920x1080" -> (1920, 1080)."""
    match = re.fullmatch(r"\s*(\d{3,5})\s*[x×]\s*(\d{3,5})\s*", text) if isinstance(text, str) else None
    return (int(match.group(1)), int(match.group(2))) if match else None


def label(size: Size) -> str:
    return f"{size[0]} × {size[1]}"


def is_remote(screen_name: str = "") -> bool:
    """Whether the shell is being shown through a VNC server. The environment says so (scripts/remote.sh
    sets BLUAOS_REMOTE=1, and "0" overrules the guess); failing that, a VNC server's screen is called VNC-0."""
    told = os.environ.get(REMOTE_ENV, "").strip()
    if told in ("0", "1"):
        return told == "1"
    return screen_name.upper().startswith("VNC")


def auto_scale(size: Size | None, mm: Size) -> float:
    """How much larger than life to draw the shell on a monitor of this many dots and this much glass.

    1.0 for anything that can be read as it is. A denser panel gets the smallest factor that brings it
    back to a readable density, but never so much that the shell is left with less room than 1600x900.
    A monitor that does not say how large it is gets 1.0.
    """
    if not size or mm[0] <= 0:
        return 1.0
    dpi = size[0] / (mm[0] / 25.4)
    wanted = next((scale for scale in SCALES if dpi / scale <= DENSE_DPI), SCALES[-1])
    fitting = [scale for scale in SCALES if scale <= wanted and size[0] / scale >= ROOMY[0] and size[1] / scale >= ROOMY[1]]
    return max(fitting, default=1.0)


_scale_in_force = 1.0       # what this run of the shell was started with


def scale_in_force() -> float:
    return _scale_in_force


def apply_scale(scale: float) -> None:
    """Has to happen before the application exists: Qt reads the factor once, as it starts. A factor
    somebody set by hand in the environment is left alone, and is the one in force."""
    global _scale_in_force
    told = os.environ.get(SCALE_ENV, "").strip()
    try:
        _scale_in_force = float(told) if told else float(scale)
    except ValueError:
        _scale_in_force = float(scale)
    if not told and scale != 1.0:
        os.environ[SCALE_ENV] = f"{scale:g}"


def can_restart() -> bool:
    """Whether the shell can simply stop and be started again by what runs it (the installed session does that)."""
    return os.environ.get(SESSION_ENV, "") == "1"


def best_fit(native: Size | None, offered: list[Size]) -> Size:
    """The size to start with on a monitor never seen before.

    The monitor's own size is the sharpest thing it can show, so that is the answer for anything up
    to 2560x1440. Past that, a shell drawn for 1920x1080 would be too small to read, so a monitor
    that is exactly twice a size on offer gets that size (a 4K panel shows 1920x1080 with every
    dot doubled, which is as sharp as its own). With nothing to go on, 1920x1080.
    """
    if native is None:
        return DEFAULT if DEFAULT in offered or not offered else max(offered, key=lambda s: s[0] * s[1])
    if native[0] > 2560 or native[1] > 1440:
        half = (native[0] // 2, native[1] // 2)
        if native[0] % 2 == 0 and native[1] % 2 == 0 and half in offered:
            return half
    if native in offered or not offered:
        return native
    inside = [s for s in offered if s[0] <= native[0] and s[1] <= native[1]]
    return max(inside or offered, key=lambda s: s[0] * s[1])


class DisplayService:
    def __init__(self, source: DisplaySource):
        self._source = source
        self._plugged = self._ports()     # what was plugged in when this was last looked at

    def _ports(self):
        plugged = getattr(self._source, "plugged", None)       # only a real graphics card can say
        return plugged() if plugged is not None else None

    def plugged_changed(self) -> bool:
        """Whether a monitor has been plugged in or pulled out since this was last asked. When one has, the next
        reading of the screens asks the monitors themselves (between such changes, what the display server
        already knows is enough: asking the monitors over and over re-reads their EDID, and some blink)."""
        now = self._ports()
        changed, self._plugged = now != self._plugged, now
        if changed and hasattr(self._source, "probe"):
            self._source.probe()
        return changed

    def current(self) -> Size | None:
        return self._source.current()

    def sizes(self) -> list[Size]:
        """What can be chosen: the standard sizes this screen can show, and its own if that is not one of them."""
        native, current, modes = self._source.native(), self._source.current(), self._source.modes()
        if self._source.any_size():
            limit = max([s for s in (native, current) if s] + [DEFAULT], key=lambda s: s[0] * s[1])
            offered = [s for s in STANDARD if s[0] <= max(limit[0], 2560) and s[1] <= max(limit[1], 1440)]
        else:
            offered = [s for s in STANDARD if s in modes]
        for own in (native, current):
            if own is not None and own not in offered and (own in modes or own == current):
                offered.append(own)
        return sorted(set(offered), key=lambda s: (s[0] * s[1], s[0]))

    def can_change(self) -> bool:
        return self._source.any_size() or len(self._source.modes()) > 1

    def chosen(self) -> Size | None:
        return parse(settings.get(SETTING))

    def snapshot(self) -> dict:
        main, second, extra = self.plan()
        named = second.name if second is not None else ""
        current, native = self._source.current(), self._source.native()
        mode = self.second_mode()
        # What each monitor is doing: the main one is the shell's unless only the second is in use.
        first, other = {"main": ("main", "off"), "duplicate": ("main", "duplicate"), "extend": ("main", "extend"),
                        "second": ("off", "only")}[mode] if second is not None else ("main", "")
        screens = [{"id": m.id, "name": m.name, "built_in": m.built_in, "size": label(m.current) if m.current else "",
                    "role": first if m is main else other if m is second else "unused"}
                   for m in ([main] if main else []) + ([second] if second else []) + extra]
        return {
            "current": label(current) if current else "",
            "can_change": self.can_change(),
            "sizes": [{"id": f"{w}x{h}", "label": label((w, h)), "current": (w, h) == current,
                       "native": (w, h) == native, "standard": (w, h) in STANDARD} for w, h in self.sizes()],
            "screens": screens, "second": mode, "modes": list(SECOND_MODES), "extra": len(extra),
            "has_second": second is not None, "second_name": named,
            "on_connect": self.on_connect(), "connect_choices": list(CONNECT_CHOICES),
            "side": self.extend_side(), "sides": list(SIDES),
            "scale": self.scale_state(),
        }

    # --- which monitor is which ---------------------------------------------------------------------

    def plan(self) -> tuple[Monitor | None, Monitor | None, list[Monitor]]:
        """The main monitor, the second if there is one, and any others (which are left off). The main one
        is the one chosen in Settings while it is plugged in; otherwise the machine's own panel, or
        failing that the first the machine lists."""
        found = sorted(self._source.monitors(), key=lambda m: not m.built_in)      # a stable sort: its own panel first
        wanted = settings.get(MAIN_SETTING)
        main = next((m for m in found if m.id == wanted), found[0] if found else None)
        rest = [m for m in found if m is not main]
        return main, (rest[0] if rest else None), rest[1:]

    def second_mode(self) -> str:
        """What a second monitor is for: the last one used. Until one is: the same picture, so that the first one
        plugged in shows something."""
        saved = settings.get(SECOND_SETTING)
        return saved if saved in SECOND_MODES else "duplicate"

    def on_connect(self) -> str:
        """What a second screen is for when it is connected: as it was last used, unless Settings says otherwise."""
        saved = settings.get(CONNECT_SETTING)
        return saved if saved in CONNECT_CHOICES else "last"

    def set_on_connect(self, choice: str) -> dict:
        if choice not in CONNECT_CHOICES:
            return {"ok": False, "error": "not_offered"}
        settings.put(CONNECT_SETTING, choice)
        return {"ok": True}

    def connected(self) -> str:
        """A second screen has just been connected (or was there as the shell started): what it is for now. The
        arrangement itself is `settle()`'s."""
        choice = self.on_connect()
        if choice != "last":
            settings.put(SECOND_SETTING, choice)
        return self.second_mode()

    def extend_side(self) -> str:
        saved = settings.get(SIDE_SETTING)
        return saved if saved in SIDES else "right"

    def set_extend_side(self, side: str) -> dict:
        """Where an extended second screen stands, beside the main one: the guess (the right) can be put right."""
        if side not in SIDES:
            return {"ok": False, "error": "not_offered"}
        settings.put(SIDE_SETTING, side)
        if self.second_mode() == "extend":
            self.settle(chosen=True)
        return {"ok": True}

    def holds(self) -> bool:
        """Whether the screens are as the mode says they should be. A monitor just plugged in can miss an
        arrangement asked for a moment too early (setup 01's stayed dark): this is how that is noticed."""
        main, second, _extra = self.plan()
        if main is None or second is None:
            return main is None or main.current is not None
        mode = self.second_mode()
        if mode == "main":
            return main.current is not None and second.current is None
        if mode == "second":
            return second.current is not None and main.current is None
        if main.current is None or second.current is None:
            return False
        if main.pos is None or second.pos is None:
            return True                   # a source that cannot say where they are: lit is all it can tell
        return (main.pos == second.pos) == (mode == "duplicate")

    def has_second(self) -> bool:
        return self.plan()[1] is not None

    def _shown(self) -> tuple[Monitor | None, Monitor | None, list[Monitor], str]:
        """The monitor the shell is on, the other one if there is one, any that are left off, and the mode in force."""
        main, second, extra = self.plan()
        mode = self.second_mode() if second is not None else "main"
        return (second, main, extra, mode) if mode == "second" else (main, second, extra, mode)

    def settle(self, size: Size | None = None, chosen: bool = False) -> bool:
        """Put the monitors as they should be: the one the shell is on at `size` (or the size chosen in
        Settings, if `chosen`; or the size it has), the other as the mode says, any more off. Called as the
        shell starts, when a monitor is plugged in or pulled out, and when Settings changes any of it.
        False if nothing needed doing or the machine would not do it."""
        shown, other, extra, mode = self._shown()
        if shown is None:
            return False
        self._source.use(shown.id)
        if chosen and size is None:
            size = self._wanted()
        if other is None and not extra and shown.current is not None and size in (None, shown.current):
            return False                          # one monitor, on, at the size wanted
        size = size or shown.current or self._wanted()
        beside = other if other is not None and mode in ("duplicate", "extend") else None
        off = [m.id for m in ([other] if other is not None and beside is None else []) + extra]
        try:
            if mode == "extend":
                self._source.arrange(shown.id, size, beside.id, off, extend=True, side=self.extend_side())
            else:
                self._source.arrange(shown.id, size, beside.id if beside else None, off)
        except DisplayError:
            return False
        return True

    def choose_main(self, monitor_id: str) -> dict:
        """Lay the shell out for this monitor from now on."""
        if not any(m.id == monitor_id for m in self._source.monitors()):
            return {"ok": False, "error": "not_found"}
        settings.put(MAIN_SETTING, monitor_id)
        self.settle(chosen=True)
        return {"ok": True}

    def set_second(self, mode: str) -> dict:
        """What a second monitor is for: one of SECOND_MODES."""
        if mode not in SECOND_MODES:
            return {"ok": False, "error": "not_offered"}
        settings.put(SECOND_SETTING, mode)
        self.settle(chosen=True)              # whichever monitor the shell is now on, at the size chosen for it
        return {"ok": True}

    def cycle_second(self) -> str | None:
        """The next of the four (Super+P). None with one monitor: there is nothing to choose between."""
        if not self.has_second():
            return None
        mode = SECOND_MODES[(SECOND_MODES.index(self.second_mode()) + 1) % len(SECOND_MODES)]
        self.set_second(mode)
        return mode

    # --- how large the shell is drawn ---------------------------------------------------------------

    def _main_mm(self) -> Size:
        shown = self._shown()[0]                 # the glass the shell is on
        return shown.mm if shown is not None else (0, 0)

    def scale_wanted(self) -> float:
        """The factor the shell should be drawn at: the one chosen in Settings, or the one that suits this monitor."""
        saved = settings.get(SCALE_SETTING)
        try:
            chosen = float(saved) if saved not in (None, "auto") else None
        except (TypeError, ValueError):
            chosen = None
        return chosen if chosen in self.scales() else auto_scale(self._wanted(), self._main_mm())

    def scales(self) -> list[float]:
        """The factors that leave the shell enough room on this monitor to be used at all."""
        size = self._wanted()
        return [s for s in SCALES if s == 1.0 or (size[0] / s >= SMALLEST[0] and size[1] / s >= SMALLEST[1])]

    def scale_state(self) -> dict:
        saved = settings.get(SCALE_SETTING)
        wanted, automatic = self.scale_wanted(), auto_scale(self._wanted(), self._main_mm())
        chosen = "auto" if saved in (None, "auto") or f"{wanted:g}" != str(saved) else f"{wanted:g}"
        return {
            "now": scale_in_force(), "chosen": chosen, "auto": automatic,
            "choices": ["auto", *(f"{s:g}" for s in self.scales())],
            "pending": abs(wanted - scale_in_force()) > 0.001,       # chosen, and not what is on the screen yet
            "can_restart": can_restart(),
        }

    def choose_scale(self, scale_id: str) -> dict:
        if scale_id != "auto":
            try:
                if float(scale_id) not in self.scales():
                    return {"ok": False, "error": "not_offered"}
            except (TypeError, ValueError):
                return {"ok": False, "error": "not_offered"}
            scale_id = f"{float(scale_id):g}"
        settings.put(SCALE_SETTING, scale_id)
        return {"ok": True, "pending": self.scale_state()["pending"]}

    # --- starting -----------------------------------------------------------------------------------

    def _wanted(self) -> Size:
        """The size the main monitor is to be: the one chosen, if it can show it, else the best fit."""
        offered = self.sizes()
        wanted = self.chosen()
        if wanted is None or wanted not in offered:
            wanted = best_fit(self._source.native() or self._source.current(), offered)
        return wanted

    def start(self) -> Size | None:
        """Called once as the shell starts. The first time, pick the best fit for this monitor and
        remember it; every time, put the screen at the remembered size if it is not there already
        and can be, with a second monitor showing the same or off as chosen. Returns the size asked
        for (which a screen that cannot change may not be)."""
        shown = self._shown()[0]
        if shown is not None:
            self._source.use(shown.id)
        wanted = self._wanted()
        if wanted != self.chosen():
            settings.put(SETTING, f"{wanted[0]}x{wanted[1]}")
        if len(self._source.monitors()) > 1:
            self.connected()                   # one there as it starts is one connected
            self.settle(wanted if self.can_change() else None)
        elif self.can_change() and wanted != self._source.current():
            try:
                self._source.set_mode(wanted)
            except DisplayError:
                pass          # it stays as it is, and the shell fits what it is
        return wanted

    def choose(self, size_id: str) -> dict:
        size = parse(size_id)
        if size is None or size not in self.sizes():
            return {"ok": False, "error": "not_offered"}
        if size != self._source.current():
            if not self.can_change():
                return {"ok": False, "error": "fixed"}
            try:
                self._source.set_mode(size)
            except DisplayError as error:
                return {"ok": False, "error": "failed", "detail": str(error)}
        settings.put(SETTING, f"{size[0]}x{size[1]}")
        if self.plan()[1] is not None:
            self.settle(size)         # a second monitor showing the same picture has to follow it
        return {"ok": True, "size": f"{size[0]}x{size[1]}"}


class FixedDisplaySource:
    """A screen that is the size it is: nothing here can change it (Wayland, a display with no RandR).
    `size` is asked for each time, so it is always the size the screen has now."""

    def __init__(self, size=lambda: None):
        self._size = size

    def current(self) -> Size | None:
        return self._size()

    def native(self) -> Size | None:
        return self._size()

    def modes(self) -> list[Size]:
        return []

    def any_size(self) -> bool:
        return False

    def set_mode(self, size: Size) -> None:
        raise DisplayError("this screen cannot be changed from here")

    def monitors(self) -> list[Monitor]:
        size = self._size()
        return [Monitor("screen", size, size)] if size else []

    def use(self, monitor_id: str) -> None:
        pass

    def arrange(self, main: str, size: Size, second: str | None, off: list[str], extend: bool = False,
                side: str = "right") -> None:
        raise DisplayError("this screen cannot be changed from here")


_OUTPUT = re.compile(r"^(\S+) connected(?: primary)?(?: (\d+)x(\d+)\+(\d+)\+(\d+))?")
_MODE = re.compile(r"^\s+((\d+)x(\d+)\S*)\s+(.*)$")
_GLASS = re.compile(r"(\d+)mm x (\d+)mm\s*$")


class XrandrDisplaySource:
    """An X11 screen, by way of xrandr: a real monitor, or the virtual one of a VNC server (which
    takes any size: a mode it does not list is made for it)."""

    def __init__(self, run=None, sys_root: Path = Path("/sys"), fresh_for: float = 0.0):
        self._ask = run or self._xrandr
        self._sys = sys_root
        self._main = ""                  # the monitor the shell is laid out for; "": the first that is plugged in
        self._fresh_for = fresh_for      # seconds one reading of the screen is good for (asking a real monitor is slow)
        self._reading: tuple[float, str] | None = None
        self._probe = True               # the next reading asks the monitors themselves (the first one does)
        self._names: dict[str, tuple[bytes, str]] = {}

    def probe(self) -> None:
        """Have the next reading ask the monitors themselves: one may have come or gone."""
        self._probe = True
        self._reading = None

    def _run(self, *arguments: str) -> str:
        """Ask xrandr. A reading of the screen is what the display server knows (--current); only after a monitor
        came or went does it ask the monitors (--query), which re-reads every one's EDID: setup 01's display
        server did that 2,224 times in an evening. A reading is kept for a moment, and thrown away by anything
        that changes the screens."""
        if arguments != ("--query",):
            self._reading = None
            return self._ask(*arguments)
        now = time.monotonic()
        if self._reading is None or now - self._reading[0] > self._fresh_for or not self._fresh_for:
            asked = "--query" if self._probe else "--current"
            self._probe = False
            self._reading = (now, self._ask(asked))
        return self._reading[1]

    @staticmethod
    def usable() -> bool:
        return bool(os.environ.get("DISPLAY")) and shutil.which("xrandr") is not None

    @staticmethod
    def _xrandr(*arguments: str) -> str:
        try:
            done = subprocess.run(["xrandr", *arguments], capture_output=True, text=True, timeout=COMMAND_TIMEOUT)
        except (OSError, subprocess.SubprocessError) as error:
            raise DisplayError(str(error)) from error
        if done.returncode != 0:
            raise DisplayError((done.stderr or done.stdout).strip() or f"xrandr exited with {done.returncode}")
        return done.stdout

    def _read_all(self) -> list[dict]:
        """Every connected output: its name, its size now (None while it is off), its own size, its modes, its glass."""
        try:
            text = self._run("--query")
        except DisplayError:
            return []
        outputs: list[dict] = []
        found = None
        for line in text.splitlines():
            output = _OUTPUT.match(line)
            if output:
                glass = _GLASS.search(line)
                found = {"output": output.group(1), "current": None, "native": None, "modes": [], "names": {},
                         "on": bool(output.group(2)), "mm": (int(glass.group(1)), int(glass.group(2))) if glass else (0, 0),
                         "pos": None}
                if output.group(2):
                    found["current"] = (int(output.group(2)), int(output.group(3)))
                    found["pos"] = (int(output.group(4)), int(output.group(5)))
                outputs.append(found)
                continue
            mode = _MODE.match(line) if found is not None else None
            if mode:
                size = (int(mode.group(2)), int(mode.group(3)))
                if size not in found["modes"]:
                    found["modes"].append(size)
                    found["names"][size] = mode.group(1)      # what xrandr calls it (not always "WxH")
                if "+" in mode.group(4) and found["native"] is None:
                    found["native"] = size
                if "*" in mode.group(4) and found["current"] is None and found["on"]:
                    found["current"] = size
            elif found is not None and not line.startswith(" "):
                found = None                    # an output that is not connected: its modes are nobody's
        return outputs

    def _read(self) -> dict:
        """The main output (the one chosen, while it is plugged in; else the first that is)."""
        outputs = self._read_all()
        chosen = next((o for o in outputs if o["output"] == self._main), outputs[0] if outputs else None)
        return chosen or {"output": "", "current": None, "native": None, "modes": [], "names": {}, "on": False,
                          "mm": (0, 0), "pos": None}

    def monitors(self) -> list[Monitor]:
        return [Monitor(o["output"], o["current"], o["native"] or o["current"], tuple(o["modes"]), o["mm"],
                        self.name_of(o["output"]), o["pos"] if o["current"] else None)
                for o in self._read_all()]

    def name_of(self, output: str) -> str:
        """What the monitor on this output says it is, from its EDID as the kernel has it (a small file, read
        without asking the monitor again); "" when it will not say."""
        wanted = {output, output.replace("HDMI-", "HDMI-A-", 1)}       # xrandr's HDMI-1 is the kernel's HDMI-A-1
        try:
            ports = list(self._sys.glob("class/drm/card*-*"))
        except OSError:
            return ""
        for port in ports:
            if port.name.split("-", 1)[-1] not in wanted:
                continue
            try:
                data = (port / "edid").read_bytes()
            except OSError:
                return ""
            known = self._names.get(output)
            if known is None or known[0] != data:
                known = (data, edid_name(data))
                self._names[output] = known
            return known[1]
        return ""

    def use(self, monitor_id: str) -> None:
        self._main = monitor_id

    def plugged(self) -> tuple[str, ...]:
        """What is plugged into the graphics card, read from the kernel (a few small files): for noticing
        that a monitor came or went without asking the X server, which makes some monitors blink."""
        try:
            ports = sorted(self._sys.glob("class/drm/card*-*/status"))
        except OSError:
            return ()
        found = []
        for port in ports:
            try:
                if port.read_text().strip() == "connected":
                    found.append(port.parent.name)
            except OSError:
                continue
        return tuple(found)

    def arrange(self, main: str, size: Size, second: str | None, off: list[str], extend: bool = False,
                side: str = "right") -> None:
        outputs = {o["output"]: o for o in self._read_all()}
        if main not in outputs:
            raise DisplayError(f"{main} is not plugged in")
        self._main = main
        asked = ["--output", main, "--primary", "--pos", "0x0"]
        first = outputs[main]
        if size in first["modes"]:
            asked += ["--mode", first["names"].get(size, f"{size[0]}x{size[1]}"), "--scale", "1x1"]
        elif first["current"] is None:
            asked += ["--auto", "--scale", "1x1"]           # it was off, and has no such size: its own
        if second is not None and second in outputs and extend:
            # Room of its own: beside the main one, at its own size, showing nothing of the main one's.
            asked += ["--output", second, "--auto", "--left-of" if side == "left" else "--right-of", main, "--scale", "1x1"]
        elif second is not None and second in outputs:
            other = outputs[second]
            shown = size if size in first["modes"] else (first["current"] or first["native"] or size)
            asked += ["--output", second, "--same-as", main]
            if shown in other["modes"]:
                asked += ["--mode", other["names"].get(shown, f"{shown[0]}x{shown[1]}"), "--scale", "1x1"]
            else:                                           # it has no such size: its own, showing the main one's picture scaled to fit
                asked += ["--auto", "--scale-from", f"{shown[0]}x{shown[1]}"]
        for name in off:
            if name in outputs:
                asked += ["--output", name, "--off"]
        try:
            self._run(*asked)
        except DisplayError:
            # "--scale 1x1" puts back a screen that was showing a scaled picture. A screen that cannot be
            # scaled at all (a virtual one) refuses the whole request for it, and has nothing to put back.
            plain = [word for at, word in enumerate(asked)
                     if not (word == "--scale" or (at and asked[at - 1] == "--scale"))]
            if plain == asked:
                raise
            self._run(*plain)

    def current(self) -> Size | None:
        return self._read()["current"]

    def native(self) -> Size | None:
        found = self._read()
        return found["native"] or found["current"]

    def modes(self) -> list[Size]:
        return self._read()["modes"]

    def any_size(self) -> bool:
        return self._read()["output"].upper().startswith("VNC")

    def set_mode(self, size: Size) -> None:
        found = self._read()
        if not found["output"]:
            raise DisplayError("no screen is connected")
        name = found["names"].get(size, f"{size[0]}x{size[1]}")
        if size not in found["modes"]:
            if not found["output"].upper().startswith("VNC"):
                raise DisplayError(f"the monitor has no {name} mode")
            # A virtual screen: describe the mode to it (the timings mean nothing to it) and add it.
            name = f"{size[0]}x{size[1]}_blu"
            w, h = size
            timing = [f"{w * h * 60 * 1.3 / 1e6:.2f}", str(w), str(w + 48), str(w + 80), str(w + 160),
                      str(h), str(h + 3), str(h + 8), str(h + 26)]
            for step in (("--newmode", name, *timing), ("--addmode", found["output"], name)):
                try:
                    self._run(*step)
                except DisplayError:
                    pass                        # it was added before
        self._run("--output", found["output"], "--mode", name)


# What a monitor's maker is called, by the three letters its EDID gives (the PNP ID), for the ones people buy.
MAKERS = {"AOC": "AOC", "DEL": "Dell", "GSM": "LG", "SAM": "Samsung", "SEC": "Samsung", "ACR": "Acer", "HWP": "HP",
          "HPN": "HP", "LEN": "Lenovo", "PHL": "Philips", "BNQ": "BenQ", "VSC": "ViewSonic", "AUS": "ASUS",
          "ACI": "ASUS", "SNY": "Sony", "MSI": "MSI", "GBT": "Gigabyte", "XMI": "Xiaomi", "IVM": "iiyama",
          "NEC": "NEC", "EIZ": "EIZO", "SHP": "Sharp", "TCL": "TCL", "HSD": "Hisense", "HKC": "HKC", "MEI": "Panasonic",
          "TSB": "Toshiba", "HIQ": "Hyundai", "WAC": "Wacom", "EPS": "Epson", "OPT": "Optoma", "INF": "InFocus"}


def edid_name(data: bytes) -> str:
    """ "AOC 24B2W1G5": the maker and the name a monitor's EDID gives itself; "" for no EDID, or one that says neither."""
    if len(data) < 128 or data[:8] != b"\x00\xff\xff\xff\xff\xff\xff\x00":
        return ""
    word = (data[8] << 8) | data[9]
    code = "".join(chr(((word >> shift) & 0x1F) + 64) for shift in (10, 5, 0))
    maker = MAKERS.get(code, code if code.isalpha() and code.isupper() else "")
    model = ""
    for start in (54, 72, 90, 108):
        block = data[start:start + 18]
        if block[:3] == b"\x00\x00\x00" and block[3] == 0xFC:
            model = block[5:18].split(b"\x0a")[0].decode("ascii", "replace").strip()
            break
    if model and maker and not model.lower().startswith(maker.lower()):
        return f"{maker} {model}"
    return model or maker

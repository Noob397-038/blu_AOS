"""The X server's keyboard (bluaos.keyboard.KeyboardSource): its layouts, and which one is in use.

Nothing here maps a key. The layouts are XKB's own files (the `xkb-data` every X machine has), and
an added pack is one more such file. The server is handed all of the switched-on layouts at once,
as XKB "groups", the way a desktop does it: `xkbcomp` compiles the description and loads it, and
switching between them is one call to the server (XkbLockGroup). English being among them is what
keeps shortcuts working while another layout is in use: Qt looks for the Latin letter in the others.

A keyboard plugged in later starts with the server's plain layout; the shell hands the layouts over
again when one appears (KeyboardService.refresh).
"""

import ctypes
import ctypes.util
import os
import tempfile
from pathlib import Path

from bluaos.keyboard import KeyboardError, Layout
from bluaos.system.run import have, run

CORE_KEYBOARD = 0x0100      # XkbUseCoreKbd: the keyboard as a whole, whichever device is typed on
DEVICES = Path("/dev/input")


def keymap(layouts: list[Layout]) -> str:
    """The whole keyboard, as XKB wants it described: the usual PC keys, then each layout as a group."""
    first, *others = [layout.symbols for layout in layouts]
    groups = "".join(f"+{symbols}:{number}" for number, symbols in enumerate(others, start=2))
    return ("xkb_keymap {\n"
            '  xkb_keycodes { include "evdev+aliases(qwerty)" };\n'
            '  xkb_types    { include "complete" };\n'
            '  xkb_compat   { include "complete" };\n'
            f'  xkb_symbols  {{ include "pc+{first}{groups}+inet(evdev)" }};\n'
            '  xkb_geometry { include "pc(pc105)" };\n'
            "};\n")


def _wrong(done) -> str:
    """What xkbcomp said went wrong, or "". It exits as if all were well even when it could not read a
    layout (and goes on without it), so what it printed is what counts: warnings are off, so anything
    it says about an error is one."""
    said = " ".join(f"{done.err} {done.out}".split())
    if done.ok and "error" not in said.lower():
        return ""
    return said or "xkbcomp would not read the layouts"


class _State(ctypes.Structure):
    """XkbStateRec, as libX11 lays it out."""
    _fields_ = [("group", ctypes.c_ubyte), ("locked_group", ctypes.c_ubyte), ("base_group", ctypes.c_ushort),
                ("latched_group", ctypes.c_ushort), ("mods", ctypes.c_ubyte), ("base_mods", ctypes.c_ubyte),
                ("latched_mods", ctypes.c_ubyte), ("locked_mods", ctypes.c_ubyte), ("compat_state", ctypes.c_ubyte),
                ("grab_mods", ctypes.c_ubyte), ("compat_grab_mods", ctypes.c_ubyte), ("lookup_mods", ctypes.c_ubyte),
                ("compat_lookup_mods", ctypes.c_ubyte), ("ptr_buttons", ctypes.c_ushort)]


class Xkb:
    """The two calls XKB has for the group in use, through libX11. Opens the display the first time it is asked."""

    def __init__(self, display: str | None = None):
        self._name = display
        self._lib = None
        self._display = None

    def _open(self) -> bool:
        if self._display:
            return True
        name = self._name or os.environ.get("DISPLAY", "")
        found = ctypes.util.find_library("X11") if name else None
        if not found:
            return False
        try:
            lib = ctypes.CDLL(found)
            lib.XOpenDisplay.restype = ctypes.c_void_p
            lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
            lib.XkbGetState.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(_State)]
            lib.XkbLockGroup.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint]
            lib.XkbKeycodeToKeysym.restype = ctypes.c_ulong
            lib.XkbKeycodeToKeysym.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_int, ctypes.c_int]
            lib.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
            lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
            display = lib.XOpenDisplay(name.encode())
        except (OSError, AttributeError):
            return False
        if not display:
            return False
        self._lib, self._display = lib, display
        return True

    def usable(self) -> bool:
        return self._open()

    def group(self) -> int | None:
        if not self._open():
            return None
        state = _State()
        if self._lib.XkbGetState(self._display, CORE_KEYBOARD, ctypes.byref(state)) != 0:      # Success is 0
            return None
        return int(state.group)

    def lock_group(self, index: int) -> bool:
        if not self._open():
            return False
        self._lib.XkbLockGroup(self._display, CORE_KEYBOARD, index)
        self._lib.XSync(self._display, 0)
        return True

    def keysym(self, keycode: int, group: int, level: int) -> int:
        """The symbol a key has in a group at a level (0 plain, 1 with Shift); 0 if it has none."""
        if not 8 <= keycode <= 255 or not self._open():
            return 0
        return int(self._lib.XkbKeycodeToKeysym(self._display, keycode, group, level))

    def close(self) -> None:
        if self._display:
            self._lib.XCloseDisplay(self._display)
            self._display = None


def keysym_text(keysym: int) -> str:
    """The character an X keysym types, or "" for one that types none (Shift, the arrows)."""
    if 0x20 <= keysym <= 0x7E or 0xA0 <= keysym <= 0xFF:
        return chr(keysym)                       # Latin-1: the keysym is the character
    if keysym & 0xFF000000 == 0x01000000:
        return chr(keysym & 0x00FFFFFF)          # any other character: Unicode, marked
    return ""


class XkbKeyboardSource:
    devices = DEVICES           # the shell watches this for a keyboard being plugged in

    def __init__(self, runner=run, installed=have, xkb: Xkb | None = None, display: str | None = None):
        self._run, self._have = runner, installed
        self._display = display
        self._xkb = xkb if xkb is not None else Xkb(display)

    def _screen(self) -> str:
        return self._display or os.environ.get("DISPLAY", "")

    def usable(self) -> bool:
        return bool(self._screen()) and self._have("xkbcomp") and self._xkb.usable()

    def apply(self, layouts: list[Layout], folder: Path) -> None:
        if not layouts:
            raise KeyboardError("no layout to set")
        # Tried on a file first. xkbcomp hands the server whatever it is left with: with a layout it could
        # not read, that is a keyboard with no letters on it at all, and nothing to type the way back with.
        wrong = self._compile(layouts, folder)
        if wrong:
            raise KeyboardError(wrong)
        wrong = _wrong(self._run("xkbcomp", "-w0", f"-I{folder}", "-", self._screen(), stdin=keymap(layouts), timeout=10))
        if wrong:
            raise KeyboardError(wrong)

    def compiles(self, layout: Layout, folder: Path) -> bool:
        """Whether XKB can read this layout: compiled to a file that is thrown away, with no screen involved."""
        return self._have("xkbcomp") and not self._compile([layout], folder)

    def _compile(self, layouts: list[Layout], folder: Path) -> str:
        """Compile these layouts to a file that is thrown away. What went wrong, or "" if nothing did."""
        with tempfile.TemporaryDirectory(prefix="bluaos-xkb-") as scratch:
            return _wrong(self._run("xkbcomp", "-w0", f"-I{folder}", "-xkm", "-", str(Path(scratch) / "layout.xkm"),
                                    stdin=keymap(layouts), timeout=10))

    def group(self) -> int | None:
        return self._xkb.group()

    def set_group(self, index: int) -> None:
        if not self._xkb.lock_group(index):
            raise KeyboardError("the keyboard could not be reached")

    def latin(self, keycode: int, shift: bool, caps: bool) -> str:
        """What a key types in the first group, English, whichever group is in use: Caps Lock turns letters
        only, the way it does in English."""
        text = keysym_text(self._xkb.keysym(keycode, 0, 1 if shift else 0))
        return text.swapcase() if caps and text.isalpha() else text

    def close(self) -> None:
        self._xkb.close()

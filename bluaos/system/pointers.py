"""An agent's own mouse pointer and keyboard on the X server (XInput 2's multi-pointer X), through libX11, libXi and
libXtst (ctypes): bluaos/agentcursor.py's back end.

    create(label)      a new master pointer and keyboard named after the agent ("Blu pointer", "Blu keyboard"), with
                       their XTEST slaves, through which the agent's input goes; the person's pointer is never moved
    move(x, y)         the agent's pointer only (XIWarpPointer on its master)
    click / press      its XTEST pointer's buttons; type / key: its XTEST keyboard (the window under its pointer)
    hide / show        its cursor: invisible, or Blu AOS's agent cursor
    remove()           the master goes; its slaves float
    person_moved       a callback for the person's own input (raw motion, buttons, keys from the person's own devices:
                       those attached to the Virtual core pointer and keyboard), read on a second connection watched by
                       the caller (fileno(), read_events())
    grab_right(on)     the person's right button, grabbed while agents are at work: its press comes here instead of to
                       the window under it; replay_right() gives it back as one right click once it is let go:
                       the long press opens "Agents at work" and nothing else

Everything is done on the display the shell runs on (DISPLAY), never another.
"""

import ctypes
import ctypes.util
import os

XIAllDevices, XIAllMasterDevices = 0, 1
XIAddMaster, XIRemoveMaster = 1, 2
XIFloating = 2
XIMasterPointer, XIMasterKeyboard, XISlavePointer, XISlaveKeyboard = 1, 2, 3, 4
XI_RawKeyPress, XI_RawButtonPress, XI_RawButtonRelease, XI_RawMotion = 13, 15, 16, 17
XI_ButtonPress, XI_ButtonRelease, XI_Motion = 4, 5, 6
XIAnyModifier = 1 << 31
GrabModeAsync = 1
GenericEvent = 35
PERSON_POINTER, PERSON_KEYBOARD = "Virtual core pointer", "Virtual core keyboard"
PERSON_XTEST = "Virtual core XTEST pointer"


class XIAddMasterInfo(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("name", ctypes.c_char_p), ("send_core", ctypes.c_int), ("enable", ctypes.c_int)]


class XIRemoveMasterInfo(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("deviceid", ctypes.c_int), ("return_mode", ctypes.c_int),
                ("return_pointer", ctypes.c_int), ("return_keyboard", ctypes.c_int)]


class XIDeviceInfo(ctypes.Structure):
    _fields_ = [("deviceid", ctypes.c_int), ("name", ctypes.c_char_p), ("use", ctypes.c_int), ("attachment", ctypes.c_int),
                ("enabled", ctypes.c_int), ("num_classes", ctypes.c_int), ("classes", ctypes.c_void_p)]


class XIGrabModifiers(ctypes.Structure):
    _fields_ = [("modifiers", ctypes.c_int), ("status", ctypes.c_int)]


class XIEventMask(ctypes.Structure):
    _fields_ = [("deviceid", ctypes.c_int), ("mask_len", ctypes.c_int), ("mask", ctypes.POINTER(ctypes.c_ubyte))]


class XGenericEventCookie(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("extension", ctypes.c_int), ("evtype", ctypes.c_int),
                ("cookie", ctypes.c_uint), ("data", ctypes.c_void_p)]


class XEvent(ctypes.Union):
    _fields_ = [("type", ctypes.c_int), ("xcookie", XGenericEventCookie), ("pad", ctypes.c_long * 24)]


class XIRawEvent(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("extension", ctypes.c_int), ("evtype", ctypes.c_int),
                ("time", ctypes.c_ulong), ("deviceid", ctypes.c_int), ("sourceid", ctypes.c_int),
                ("detail", ctypes.c_int), ("flags", ctypes.c_int)]


class XcursorImage(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint), ("size", ctypes.c_uint), ("width", ctypes.c_uint), ("height", ctypes.c_uint),
                ("xhot", ctypes.c_uint), ("yhot", ctypes.c_uint), ("delay", ctypes.c_uint),
                ("pixels", ctypes.POINTER(ctypes.c_uint32))]


def _lib(name: str):
    return ctypes.CDLL(ctypes.util.find_library(name) or f"lib{name}.so")


class X11Pointers:
    """One agent's pointer and keyboard. Raises OSError when there is no X server or no XInput 2 on it."""

    def __init__(self, label: str, display: str | None = None):
        self.x, self.xi, self.xtst = _lib("X11"), _lib("Xi"), _lib("Xtst")
        self.x.XOpenDisplay.restype = ctypes.c_void_p
        self.x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        for fn in ("XSync", "XFlush", "XDefaultRootWindow", "XCloseDisplay", "XConnectionNumber", "XPending"):
            getattr(self.x, fn).argtypes = [ctypes.c_void_p] + ([ctypes.c_int] if fn == "XSync" else [])
        self.x.XDefaultRootWindow.restype = ctypes.c_ulong
        name = (display or os.environ.get("DISPLAY") or "").encode() or None
        self.display = self.x.XOpenDisplay(name)
        self.events = self.x.XOpenDisplay(name)          # a second connection: the person's input is read there
        if not self.display or not self.events:
            raise OSError("no X server")
        self.root = self.x.XDefaultRootWindow(self.display)
        self.label = label
        self.pointer = self.keyboard = self.xtest_pointer = self.xtest_keyboard = 0
        self.person_pointer = self.person_keyboard = self.person_xtest = 0
        self._person_sources: set[int] = set()      # the person's own devices (slaves of the Virtual core masters)
        self._devices: dict[int, ctypes.c_void_p] = {}
        self._grabbed = False
        self._echo = 0                              # right-button events of our own replay still to come back
        self._create()

    # --- the devices ---------------------------------------------------------------------------------------------

    def _query(self) -> list[tuple[int, str, int, int]]:
        self.xi.XIQueryDevice.restype = ctypes.POINTER(XIDeviceInfo)
        self.xi.XIQueryDevice.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
        count = ctypes.c_int()
        found = self.xi.XIQueryDevice(self.display, XIAllDevices, ctypes.byref(count))
        if not found:
            raise OSError("no XInput 2")
        out = [(found[i].deviceid, found[i].name.decode(errors="replace"), found[i].use, found[i].attachment)
               for i in range(count.value)]
        self.xi.XIFreeDeviceInfo.argtypes = [ctypes.c_void_p]
        self.xi.XIFreeDeviceInfo(found)
        return out

    def _create(self) -> None:
        for device, name, use, _attachment in self._query():       # one left behind (a shell that stopped) goes first
            if name == f"{self.label} pointer" and use == XIMasterPointer:
                stale = XIRemoveMasterInfo(XIRemoveMaster, device, XIFloating, 0, 0)
                self.xi.XIChangeHierarchy.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
                self.xi.XIChangeHierarchy(self.display, ctypes.byref(stale), 1)
        self.x.XSync(self.display, 0)
        info = XIAddMasterInfo(XIAddMaster, self.label.encode(), 1, 1)
        self.xi.XIChangeHierarchy.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
        if self.xi.XIChangeHierarchy(self.display, ctypes.byref(info), 1) != 0:
            raise OSError("XInput 2 refused a new pointer")
        self.x.XSync(self.display, 0)
        for device, name, use, attachment in self._query():
            if name == f"{self.label} pointer" and use == XIMasterPointer:
                self.pointer = device
            elif name == f"{self.label} keyboard" and use == XIMasterKeyboard:
                self.keyboard = device
            elif name == f"{self.label} XTEST pointer":
                self.xtest_pointer = device
            elif name == f"{self.label} XTEST keyboard":
                self.xtest_keyboard = device
        if not (self.pointer and self.xtest_pointer):
            raise OSError("the agent's pointer was not made")
        self._people()

    def _people(self) -> None:
        """The person's masters, their XTEST pointer, and every device attached to them (a mouse plugged in later too)."""
        found = self._query()
        for device, name, use, _attachment in found:
            if name == PERSON_POINTER and use == XIMasterPointer:
                self.person_pointer = device
            elif name == PERSON_KEYBOARD and use == XIMasterKeyboard:
                self.person_keyboard = device
            elif name == PERSON_XTEST:
                self.person_xtest = device
        masters = {self.person_pointer, self.person_keyboard}
        self._person_sources = {device for device, _name, use, attachment in found
                                if use in (XISlavePointer, XISlaveKeyboard) and attachment in masters}

    def agent_devices(self) -> set[int]:
        return {self.pointer, self.keyboard, self.xtest_pointer, self.xtest_keyboard}

    def _device(self, deviceid: int):
        if deviceid not in self._devices:
            self.xi.XOpenDevice.restype = ctypes.c_void_p
            self.xi.XOpenDevice.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            self._devices[deviceid] = self.xi.XOpenDevice(self.display, deviceid)
        return self._devices[deviceid]

    # --- what the agent does -------------------------------------------------------------------------------------

    def move(self, x: int, y: int) -> None:
        self.xi.XIWarpPointer.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_double,
                                          ctypes.c_double, ctypes.c_uint, ctypes.c_uint, ctypes.c_double, ctypes.c_double]
        self.xi.XIWarpPointer(self.display, self.pointer, 0, self.root, 0, 0, 0, 0, float(x), float(y))
        self.x.XFlush(self.display)

    def position(self, deviceid: int | None = None) -> tuple[int, int]:
        """Where a master pointer is (the agent's, unless another is named)."""
        root, child = ctypes.c_ulong(), ctypes.c_ulong()
        rx, ry, wx, wy = (ctypes.c_double() for _ in range(4))
        buttons = (ctypes.c_int * 3)()
        mods = (ctypes.c_int * 4)()
        group = (ctypes.c_int * 4)()
        self.xi.XIQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ulong] + [ctypes.c_void_p] * 9
        self.xi.XIQueryPointer(self.display, deviceid or self.pointer, self.root, ctypes.byref(root), ctypes.byref(child),
                               ctypes.byref(rx), ctypes.byref(ry), ctypes.byref(wx), ctypes.byref(wy),
                               ctypes.byref(buttons), ctypes.byref(mods), ctypes.byref(group))
        return round(rx.value), round(ry.value)

    def button(self, number: int, press: bool) -> None:
        self.xtst.XTestFakeDeviceButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_int,
                                                         ctypes.c_void_p, ctypes.c_int, ctypes.c_ulong]
        self.xtst.XTestFakeDeviceButtonEvent(self.display, self._device(self.xtest_pointer), number, int(press), None, 0, 0)
        self.x.XFlush(self.display)

    def click(self, number: int = 1, count: int = 1) -> None:
        for _ in range(count):
            self.button(number, True)
            self.button(number, False)

    def key(self, keysym_name: str, press: bool | None = None) -> bool:
        """One key (an X keysym name: "Return", "a", "Control_L"); False if this keyboard has no such key."""
        self.x.XStringToKeysym.restype = ctypes.c_ulong
        self.x.XStringToKeysym.argtypes = [ctypes.c_char_p]
        self.x.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        keysym = self.x.XStringToKeysym(keysym_name.encode())
        code = self.x.XKeysymToKeycode(self.display, keysym) if keysym else 0
        if not code:
            return False
        self.xtst.XTestFakeDeviceKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_int,
                                                      ctypes.c_void_p, ctypes.c_int, ctypes.c_ulong]
        for down in ((True, False) if press is None else (press,)):
            self.xtst.XTestFakeDeviceKeyEvent(self.display, self._device(self.xtest_keyboard), code, int(down), None, 0, 0)
        self.x.XFlush(self.display)
        return True

    def combo(self, keys: str) -> bool:
        """"ctrl+s", "Return", "shift+Tab": the modifiers held while the last key is pressed."""
        names = {"ctrl": "Control_L", "control": "Control_L", "shift": "Shift_L", "alt": "Alt_L", "super": "Super_L",
                 "enter": "Return", "esc": "Escape", "tab": "Tab", "space": "space", "backspace": "BackSpace"}
        parts = [names.get(p.lower(), p) for p in keys.split("+") if p]
        if not parts:
            return False
        for held in parts[:-1]:
            self.key(held, True)
        done = self.key(parts[-1])
        for held in reversed(parts[:-1]):
            self.key(held, False)
        return done

    def type(self, text: str) -> int:
        """Typed key by key (letters, digits, the usual signs, spaces, new lines); how many characters went in."""
        typed = 0
        for char in text:
            name = {" ": "space", "\n": "Return", "\t": "Tab"}.get(char)
            if name is None and char.isascii() and char.isalnum():
                name = char
            if name is None:
                name = _ASCII_NAMES.get(char)
            shifted = char.isascii() and (char.isupper() or char in _SHIFTED)
            if name is None:
                continue                            # beyond what this keyboard has: not typed (Bangla: paste, later)
            if shifted:
                self.key("Shift_L", True)
            if self.key(name.lower() if char.isupper() else name):
                typed += 1
            if shifted:
                self.key("Shift_L", False)
        return typed

    def scroll(self, dx: int, dy: int) -> None:
        for _ in range(abs(dy)):
            self.click(4 if dy < 0 else 5)
        for _ in range(abs(dx)):
            self.click(6 if dx < 0 else 7)

    def set_cursor(self, visible: bool) -> None:
        """Blu AOS's agent cursor on the agent's own pointer, or none at all (while it works out of sight)."""
        self.xi.XIDefineCursor.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong]
        self.xi.XIDefineCursor(self.display, self.pointer, self.root, self._cursor(visible))
        self.x.XFlush(self.display)

    def _cursor(self, visible: bool) -> int:
        """A 24 px arrow in Blu's blue (#2AA7FF) with a white edge; or one fully clear pixel (no cursor)."""
        xcursor = _lib("Xcursor")
        xcursor.XcursorImageCreate.restype = ctypes.POINTER(XcursorImage)
        xcursor.XcursorImageCreate.argtypes = [ctypes.c_int, ctypes.c_int]
        size = 24 if visible else 1
        image = xcursor.XcursorImageCreate(size, size)
        pixels = image.contents.pixels
        for y in range(size):
            for x in range(size):
                inside = visible and x <= y * 0.62 and y < 20 and x < 14
                edge = visible and inside and (x == 0 or x >= int(y * 0.62) - 1 or y >= 19)
                pixels[y * size + x] = 0xFFFFFFFF if edge else (0xFF2AA7FF if inside else 0)
        image.contents.xhot = image.contents.yhot = 0
        xcursor.XcursorImageLoadCursor.restype = ctypes.c_ulong
        xcursor.XcursorImageLoadCursor.argtypes = [ctypes.c_void_p, ctypes.POINTER(XcursorImage)]
        cursor = xcursor.XcursorImageLoadCursor(self.display, image)
        xcursor.XcursorImageDestroy.argtypes = [ctypes.POINTER(XcursorImage)]
        xcursor.XcursorImageDestroy(image)
        return cursor

    # --- the person's input --------------------------------------------------------------------------------------

    def watch_person(self) -> int:
        """Ask for raw motion, buttons and keys from every device; the connection's file number, to watch."""
        mask = (ctypes.c_ubyte * 4)()
        for event in (XI_RawMotion, XI_RawButtonPress, XI_RawButtonRelease, XI_RawKeyPress):
            mask[event >> 3] |= 1 << (event & 7)
        selection = XIEventMask(XIAllMasterDevices, 4, ctypes.cast(mask, ctypes.POINTER(ctypes.c_ubyte)))
        self.xi.XISelectEvents.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(XIEventMask), ctypes.c_int]
        self.xi.XISelectEvents(self.events, self.x.XDefaultRootWindow(self.events), ctypes.byref(selection), 1)
        self.x.XFlush(self.events)
        return self.x.XConnectionNumber(self.events)

    def _persons(self, source: int) -> bool:
        if source not in self._person_sources and source not in self.agent_devices():
            self._people()                                       # a device not seen before: plugged in now
        return source in self._person_sources

    def read_events(self) -> list[tuple[str, int, int]]:
        """What arrived on the watched connection: ("motion" | "press" | "release" | "key", source device, detail),
        the person's own input only (no agent's, and not the right click this object replayed)."""
        out = []
        if not self.events:
            return out                                           # closed (its session ended): nothing more to read
        event = XEvent()
        self.x.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.POINTER(XEvent)]
        self.x.XGetEventData.argtypes = [ctypes.c_void_p, ctypes.POINTER(XGenericEventCookie)]
        self.x.XFreeEventData.argtypes = [ctypes.c_void_p, ctypes.POINTER(XGenericEventCookie)]
        kinds = {XI_RawMotion: "motion", XI_RawButtonPress: "press", XI_RawButtonRelease: "release",
                 XI_RawKeyPress: "key"}
        # While this connection holds the right button's grab, the server gives it the grabbed device's own events
        # instead of raw ones (the grab's mask): its motion and the release come that way. (The press that began the
        # grab came raw, and comes as the grab's press too: that one is not read twice.) The first fields of an
        # XIDeviceEvent are an XIRawEvent's.
        if self._grabbed:
            kinds.update({XI_Motion: "motion", XI_ButtonRelease: "release"})
        mine = self.agent_devices()
        while self.x.XPending(self.events):
            self.x.XNextEvent(self.events, ctypes.byref(event))
            cookie = event.xcookie
            if event.type != GenericEvent or not self.x.XGetEventData(self.events, ctypes.byref(cookie)):
                continue
            try:
                raw = ctypes.cast(cookie.data, ctypes.POINTER(XIRawEvent)).contents
                if cookie.evtype not in kinds or raw.sourceid in mine or not self._persons(raw.sourceid):
                    continue
                if (self._echo and raw.sourceid == self.person_xtest and raw.detail == 3
                        and cookie.evtype in (XI_RawButtonPress, XI_RawButtonRelease)):
                    self._echo -= 1                              # our own replay of the person's right click
                    continue
                out.append((kinds[cookie.evtype], raw.sourceid, raw.detail))
            finally:
                self.x.XFreeEventData(self.events, ctypes.byref(cookie))
        return out

    # --- the person's right button, while agents are at work (the long press) -------------------------------------

    def _modifiers(self):
        return (XIGrabModifiers * 1)(XIGrabModifiers(XIAnyModifier, 0))

    def grab_right(self, on: bool) -> bool:
        """The person's right button grabbed (a passive grab on the root window, on the watched connection), or let
        go. While it is, a right press comes here, not to the window under the pointer, until replay_right()."""
        if not self.person_pointer or not self.events:
            return False
        root = self.x.XDefaultRootWindow(self.events)
        if on and not self._grabbed:
            mask = (ctypes.c_ubyte * 1)((1 << XI_ButtonPress) | (1 << XI_ButtonRelease) | (1 << XI_Motion))
            selection = XIEventMask(self.person_pointer, 1, ctypes.cast(mask, ctypes.POINTER(ctypes.c_ubyte)))
            self.xi.XIGrabButton.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong,
                                             ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.POINTER(XIEventMask),
                                             ctypes.c_int, ctypes.POINTER(XIGrabModifiers)]
            failed = self.xi.XIGrabButton(self.events, self.person_pointer, 3, root, 0, GrabModeAsync, GrabModeAsync, 0,
                                          ctypes.byref(selection), 1, self._modifiers())
            self.x.XSync(self.events, 0)
            self._grabbed = failed == 0
            return self._grabbed
        if not on and self._grabbed:
            self._ungrab_button()
            self._grabbed = False
        return True

    def _ungrab_button(self) -> None:
        self.xi.XIUngrabButton.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_ulong, ctypes.c_int,
                                           ctypes.POINTER(XIGrabModifiers)]
        self.xi.XIUngrabButton(self.events, self.person_pointer, 3, self.x.XDefaultRootWindow(self.events), 1,
                               self._modifiers())
        self.x.XSync(self.events, 0)

    def _fake_right(self, press: bool) -> None:
        self.xtst.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        self._echo += 1
        self.xtst.XTestFakeButtonEvent(self.events, 3, int(press), 0)

    def replay_right(self) -> None:
        """The person's right press, let go already, given back to the window under the pointer as one right click
        (a press and a release where the pointer is now, through the person's own XTEST pointer); the grab is back
        after it. (A press cannot be handed on while the button is still down: the server takes no second press.)"""
        if not self._grabbed or not self.events:
            return
        self._ungrab_button()
        self._fake_right(True)
        self._fake_right(False)
        self.x.XSync(self.events, 0)
        self._grabbed = False
        self.grab_right(True)

    # --- the end -------------------------------------------------------------------------------------------------

    def remove(self) -> None:
        if not self.pointer:
            return
        self.xi.XCloseDevice.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        for device in self._devices.values():
            if device:
                self.xi.XCloseDevice(self.display, device)
        self._devices = {}
        info = XIRemoveMasterInfo(XIRemoveMaster, self.pointer, XIFloating, 0, 0)
        self.xi.XIChangeHierarchy(self.display, ctypes.byref(info), 1)
        self.x.XSync(self.display, 0)
        self.pointer = 0

    def close(self) -> None:
        if self._grabbed and self.events:
            self._ungrab_button()
            self._grabbed = False
        self.remove()
        for connection in (self.events, self.display):
            if connection:
                self.x.XCloseDisplay(connection)
        self.display = self.events = None


_ASCII_NAMES = {".": "period", ",": "comma", ":": "colon", ";": "semicolon", "-": "minus", "_": "underscore",
                "/": "slash", "?": "question", "!": "exclam", "@": "at", "#": "numbersign", "(": "parenleft",
                ")": "parenright", "'": "apostrophe", '"': "quotedbl", "=": "equal", "+": "plus", "&": "ampersand",
                "%": "percent", "*": "asterisk"}
_SHIFTED = set(':_?!@#()"+&%*')

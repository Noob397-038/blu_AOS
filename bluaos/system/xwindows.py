"""Finding an app's window on the X display (bluaos/apphost.py): Blu AOS has no window manager, so an app's own window
would open bare and be covered by the shell (the VM test of 1.2.37.10, 7 Nov). Each app runs with RESOURCE_NAME set
(bluaos/appsandbox.py), which Qt and GTK put in their windows' WM_CLASS; the shell finds the window by it and holds it in
an app window of its own.

    find(instance) -> [window id, ...]      top-level windows whose WM_CLASS instance is `instance`, mapped first
    find(klass=name)                        ... whose WM_CLASS class is `name` (Chrome's --class: bluaos/chrome.py)

Through libX11 with ctypes, on the shell's own display (DISPLAY, XAUTHORITY). Nothing is changed on the display.
"""

import ctypes
import ctypes.util


class _ClassHint(ctypes.Structure):
    _fields_ = [("res_name", ctypes.c_void_p), ("res_class", ctypes.c_void_p)]


class _Attributes(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int), ("y", ctypes.c_int), ("width", ctypes.c_int), ("height", ctypes.c_int),
                ("border_width", ctypes.c_int), ("depth", ctypes.c_int), ("visual", ctypes.c_void_p),
                ("root", ctypes.c_ulong), ("c_class", ctypes.c_int), ("bit_gravity", ctypes.c_int),
                ("win_gravity", ctypes.c_int), ("backing_store", ctypes.c_int), ("backing_planes", ctypes.c_ulong),
                ("backing_pixel", ctypes.c_ulong), ("save_under", ctypes.c_int), ("colormap", ctypes.c_ulong),
                ("map_installed", ctypes.c_int), ("map_state", ctypes.c_int), ("all_event_masks", ctypes.c_long),
                ("your_event_mask", ctypes.c_long), ("do_not_propagate_mask", ctypes.c_long),
                ("override_redirect", ctypes.c_int), ("screen", ctypes.c_void_p)]


_X = None


def _lib():
    global _X
    if _X is None:
        name = ctypes.util.find_library("X11") or "libX11.so.6"
        x = ctypes.CDLL(name)
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x.XDefaultRootWindow.restype = ctypes.c_ulong
        x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x.XQueryTree.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
                                 ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
                                 ctypes.POINTER(ctypes.c_uint)]
        x.XGetClassHint.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_ClassHint)]
        x.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_Attributes)]
        x.XFree.argtypes = [ctypes.c_void_p]
        x.XCloseDisplay.argtypes = [ctypes.c_void_p]
        _X = x
    return _X


def find(instance: str = "", klass: str = "") -> list[int]:
    """The top-level windows with this WM_CLASS instance (or class: `klass`), mapped ones first; [] when there is no
    display or none."""
    try:
        x = _lib()
    except OSError:
        return []
    display = x.XOpenDisplay(None)
    if not display:
        return []
    found: list[tuple[int, int]] = []
    try:
        root, parent = ctypes.c_ulong(), ctypes.c_ulong()
        children, count = ctypes.POINTER(ctypes.c_ulong)(), ctypes.c_uint()
        if not x.XQueryTree(display, x.XDefaultRootWindow(display), ctypes.byref(root), ctypes.byref(parent),
                            ctypes.byref(children), ctypes.byref(count)):
            return []
        try:
            for i in range(count.value):
                window = children[i]
                hint = _ClassHint()
                if not x.XGetClassHint(display, window, ctypes.byref(hint)):
                    continue
                name = ctypes.string_at(hint.res_name).decode("utf-8", "replace") if hint.res_name else ""
                kind = ctypes.string_at(hint.res_class).decode("utf-8", "replace") if hint.res_class else ""
                for part in (hint.res_name, hint.res_class):
                    if part:
                        x.XFree(part)
                if (klass and kind == klass) or (not klass and name == instance):
                    attributes = _Attributes()
                    x.XGetWindowAttributes(display, window, ctypes.byref(attributes))
                    if not attributes.override_redirect:         # menus and tooltips stay the app's own
                        found.append((0 if attributes.map_state == 2 else 1, int(window)))
        finally:
            if children:
                x.XFree(children)
    finally:
        x.XCloseDisplay(display)
    return [window for _, window in sorted(found)]

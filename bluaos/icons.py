"""The shell's icons. There are two kinds, and neither is a font glyph, so none of it depends on what
the machine has installed.

The drawn ones (`ART`) are the icon set itself: the apps, power, notifications and the things in
the status area, each in its own colour. They are SVG files in bluaos/data/icons, painted at
whatever size is asked for (`paint_art`), so they are sharp at every size.

The line ones (`ICONS`) are Lucide's (https://lucide.dev, ISC licence; the files in bluaos/data/lucide, taken
unchanged by scripts/fetch-lucide.sh): the new design's icons, in the frame, the apps and on a window's
controls. Outlines on a 24 px grid, one stroke weight, round ends, drawn in whatever colour the text around
them is (`paint`).

Web screens get both (`as_json()` and `art_json()`, injected by ScreenHost), so an icon is the
same drawing wherever it appears.
"""

import json
import math
import re
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen

from bluaos import svg
from bluaos.paths import parse  # noqa: F401  (icons.parse is how the rest of the shell reaches it)

GRID = 24.0
STROKE = 1.7


def _circle(cx: float, cy: float, r: float) -> str:
    return f"M{cx - r} {cy}a{r} {r} 0 1 0 {2 * r} 0a{r} {r} 0 1 0 {-2 * r} 0Z"


def _rect(x: float, y: float, w: float, h: float, r: float) -> str:
    return (f"M{x + r} {y}h{w - 2 * r}a{r} {r} 0 0 1 {r} {r}v{h - 2 * r}a{r} {r} 0 0 1 {-r} {r}"
            f"h{-(w - 2 * r)}a{r} {r} 0 0 1 {-r} {-r}v{-(h - 2 * r)}a{r} {r} 0 0 1 {r} {-r}Z")


def _gear(teeth: int = 8, outer: float = 9.6, root: float = 7.4) -> str:
    """A cog: `teeth` flat-topped teeth around a hub."""
    points = []
    step = math.tau / teeth
    for i in range(teeth):
        a = i * step - math.pi / 2
        for da, r in ((-0.30, root), (-0.17, outer), (0.17, outer), (0.30, root)):
            points.append((12 + r * math.cos(a + da * step * 1.6), 12 + r * math.sin(a + da * step * 1.6)))
    return "M" + "L".join(f"{x:.2f} {y:.2f}" for x, y in points) + "Z" + _circle(12, 12, 3.1)


def _star(points: int = 5, outer: float = 9.2, inner: float = 3.9) -> str:
    out = []
    for i in range(points * 2):
        r = outer if i % 2 == 0 else inner
        a = i * math.pi / points - math.pi / 2
        out.append(f"{12 + r * math.cos(a):.2f} {12.6 + r * math.sin(a):.2f}")
    return "M" + "L".join(out) + "Z"


LUCIDE_DIR = Path(__file__).resolve().parent / "data" / "lucide"

# What the shell calls a line icon -> the Lucide icon it is (bluaos/data/lucide, scripts/fetch-lucide.sh).
LUCIDE: dict[str, str] = {
    # a page on the web, and the first-boot wizard
    "globe": "globe", "setup": "wand-sparkles",
    # the three things power can do, and power itself
    "power": "power", "sleep": "moon", "reboot": "rotate-cw", "log-out": "log-out",
    # a window's own controls
    "close": "x", "minimise": "minus", "maximise": "maximize", "restore": "minimize-2", "other-screen": "monitor-up",
    # how a list is laid out and ordered
    "view-list": "list", "view-grid": "layout-grid", "view-category": "layout-list", "sort": "arrow-down-up",
    # going places
    "back": "arrow-left", "forward": "arrow-right", "reload": "refresh-cw", "home": "house", "menu": "menu",
    "external": "external-link", "chevron-up": "chevron-up", "chevron-down": "chevron-down",
    "chevron-right": "chevron-right", "chevron-left": "chevron-left",
    # doing things
    "plus": "plus", "search": "search", "check": "check", "download": "download", "upload": "upload",
    "share": "share-2", "eye": "eye", "trash": "trash-2", "play": "play", "stop": "square", "star": "star",
    "undo": "undo-2", "copy": "copy", "reply": "undo-2",
    # saying things
    "warning": "triangle-alert", "info": "info", "ok": "circle-check", "failed": "circle-x", "inbox": "inbox",
    "alert": "circle-alert", "help": "circle-help", "loading": "loader-circle", "bell": "bell",
    # things
    "folder": "folder", "file": "file", "file-text": "file-text", "image": "image", "clock": "clock",
    "calendar": "calendar", "lock": "lock", "unlock": "lock-open", "shield": "shield", "shield-check": "shield-check",
    "user": "user", "users": "users", "device": "monitor", "licence": "badge-check", "operations": "workflow",
    "connections": "plug", "backup": "archive", "updates": "download", "audit": "clipboard-list", "language": "languages",
    "appearance": "palette", "private": "eye-off", "key": "key-round", "keyboard": "keyboard", "company": "building-2",
    "model": "brain", "blu": "sparkles", "tour": "map", "voice": "mic", "mic-off": "mic-off", "archive": "archive", "list": "list", "gpu": "layers", "parts": "cpu",
    # the machine
    "network": "wifi", "wifi": "wifi", "wifi-off": "wifi-off", "wired": "ethernet-port", "bluetooth": "bluetooth",
    "sound": "volume-2", "muted": "volume-x", "display": "monitor", "brightness": "sun", "airplane": "plane",
    "cellular": "signal", "signal-lock": "lock-keyhole", "battery": "battery", "charging": "battery-charging",
    "cpu": "cpu", "memory": "memory-stick", "storage": "hard-drive", "thermometer": "thermometer", "fan": "fan",
    "zap": "zap", "cloud": "cloud", "sliders": "sliders-horizontal", "usb": "usb", "computer": "laptop", "read-only": "pencil-off",
    # music
    "pause": "pause", "previous": "skip-back", "next": "skip-forward", "shuffle": "shuffle", "repeat": "repeat",
    "repeat-one": "repeat-1", "playing": "audio-lines", "volume-low": "volume-1",
    # the frame of the new design: the rail's places and the top bar's buttons
    "dashboard": "layout-dashboard", "organization": "network", "system": "info", "performance": "activity",
    "processes": "layers", "optimizer": "gauge", "settings": "settings", "grid": "layout-grid", "panel": "panel-left",
    "app": "app-window", "music": "music", "mail": "mail", "news": "newspaper",
}


def _numbers(text: str) -> list[float]:
    return [float(n) for n in re.findall(r"-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", text or "")]


_START = re.compile(r"^\s*m\s*(-?(?:\d+\.?\d*|\.\d+))[\s,]*(-?(?:\d+\.?\d*|\.\d+))")


def _absolute_start(d: str) -> str:
    """A path's first moveto is where it is, even written relative ("m6 9 6 6"): run on after another path it
    would be read from that one's end. So it is written absolute, and the pairs after it stay relative lines,
    as they were ("M6 9l6 6")."""
    start = _START.match(d)
    if start is None:
        return d.strip()
    rest = d[start.end():].lstrip(" ,")
    joined = "l" if rest[:1] and (rest[0].isdigit() or rest[0] in "-.") else ""
    return f"M{start.group(1)} {start.group(2)}{joined}{rest}"


def _lucide(name: str) -> str:
    """One Lucide icon's drawing as path data: its paths as they are, and its circles, rectangles, lines and
    polylines written as paths (bluaos.paths reads path data only)."""
    out = []
    for node in ElementTree.parse(LUCIDE_DIR / f"{name}.svg").getroot().iter():
        tag, get = node.tag.rsplit("}", 1)[-1], node.attrib.get
        if tag == "path":
            out.append(_absolute_start(get("d", "")))
        elif tag == "circle":
            out.append(_circle(float(get("cx", 0)), float(get("cy", 0)), float(get("r", 0))))
        elif tag == "ellipse":
            cx, cy, rx, ry = (float(get(k, 0)) for k in ("cx", "cy", "rx", "ry"))
            out.append(f"M{cx - rx} {cy}a{rx} {ry} 0 1 0 {2 * rx} 0a{rx} {ry} 0 1 0 {-2 * rx} 0Z")
        elif tag == "rect":
            x, y, w, h = (float(get(k, 0)) for k in ("x", "y", "width", "height"))
            r = min(float(get("rx", get("ry", 0)) or 0), w / 2, h / 2)
            out.append(_rect(x, y, w, h, r) if r > 0 else f"M{x} {y}h{w}v{h}h{-w}Z")
        elif tag == "line":
            out.append(f"M{get('x1', 0)} {get('y1', 0)}L{get('x2', 0)} {get('y2', 0)}")
        elif tag in ("polyline", "polygon"):
            n = _numbers(get("points", ""))
            pairs = " L".join(f"{n[i]} {n[i + 1]}" for i in range(0, len(n) - 1, 2))
            out.append(f"M{pairs}" + ("Z" if tag == "polygon" else ""))
    return "".join(out)


ICONS: dict[str, str] = {shell: _lucide(name) for shell, name in LUCIDE.items()}

@lru_cache(maxsize=None)
def path(name: str) -> QPainterPath:
    return parse(ICONS[name])


def paint(p: QPainter, name: str, box: QRectF, tint: QColor, filled: bool = False, weight: float = STROKE) -> None:
    """Draw the icon in `box`, in one colour. `filled` is for the few that have a solid form (a kept star)."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(box.topLeft())
    p.scale(box.width() / GRID, box.height() / GRID)
    p.setPen(QPen(tint, weight, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(tint if filled else Qt.BrushStyle.NoBrush)
    p.drawPath(path(name))
    p.restore()


def as_json() -> str:
    """The line set, for the web screens: {name: path data}."""
    return json.dumps(ICONS, separators=(",", ":"))


# --- the drawn icons -------------------------------------------------------------------------------

ART_DIR = Path(__file__).resolve().parent / "data" / "icons"
APP_ART = ("files", "settings", "control_panel", "task_manager", "library", "browser", "notifications", "power")
STATUS_ART = ("wifi", "wired", "bluetooth", "sound", "microphone", "microphone-muted", "microphone-none",
              "airplane", "brightness", "cellular", "screens")
ART = {   # what the shell calls it -> its file
    "files": "files", "settings": "settings", "control_panel": "control-panel", "task_manager": "task-manager",
    "library": "app-library", "browser": "browser", "notifications": "notifications", "power": "power",
    "wifi": "wifi", "wired": "wired", "bluetooth": "bluetooth", "sound": "sound", "microphone": "microphone",
    "microphone-muted": "microphone-muted", "microphone-none": "microphone-none", "airplane": "airplane",
    "brightness": "brightness", "cellular": "cellular", "screens": "screens",
}
_PLATE = {"#2C3A54", "#141C2C"}             # the plate's edge and the dark of a hub: never an icon's colour
_GREYS = {"#7686A0", "#A0AABE", "#CDD6E6"}  # nor these, unless grey is all it has (Settings)


def art_source(name: str) -> str:
    return (ART_DIR / f"{ART[name]}.svg").read_text(encoding="utf-8")


@lru_cache(maxsize=None)
def art(name: str) -> svg.Drawing:
    return svg.Drawing(art_source(name))


@lru_cache(maxsize=None)
def tone(name: str) -> str:
    """The icon's own colour, "#RRGGBB": what a control lit in that icon's name is lit with."""
    used = [QColor(paint).name().upper() for shape in art(name).shapes for paint in (shape.fill, shape.stroke)
            if paint and not paint.startswith("url(")]
    used = [c for c in used if c not in _PLATE]
    return next((c for c in used if c not in _GREYS), used[0] if used else "#FFFFFF")


def paint_art(p: QPainter, name: str, box: QRectF, opacity: float = 1.0) -> None:
    """Draw one of the drawn icons to fill `box`."""
    art(name).paint(p, box, opacity)


def paint_battery(p: QPainter, box: QRectF, level: float, charging: bool, tint: QColor, charge: QColor) -> None:
    """A battery as full as `level` says, in the manner of the drawn set: `tint` for its case,
    `charge` for what is in it, and a bolt across it while it is taking charge."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    w, h = box.width(), box.height()
    case = QRectF(box.left() + 0.75, box.top() + h * 0.24, w * 0.84, h * 0.52)
    p.setPen(QPen(tint, max(w / 14.0, 1.1)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(case, case.height() * 0.28, case.height() * 0.28)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(tint)
    p.drawRoundedRect(QRectF(case.right() + w * 0.03, box.top() + h * 0.40, w * 0.07, h * 0.20), 1, 1)   # the terminal
    inset = max(w / 11.0, 1.6)
    room = case.adjusted(inset, inset, -inset, -inset)
    p.setBrush(charge)
    p.drawRoundedRect(QRectF(room.left(), room.top(), max(room.width() * min(max(level, 0.0), 1.0), 1.0), room.height()), 1.2, 1.2)
    if charging:
        bolt = QPainterPath()
        cx, cy, s = case.center().x(), case.center().y(), case.height() * 0.62
        for index, (dx, dy) in enumerate(((0.12, -1.0), (-0.42, 0.12), (-0.04, 0.12), (-0.12, 1.0), (0.42, -0.12), (0.04, -0.12))):
            point = QPointF(cx + dx * s, cy + dy * s)
            bolt.moveTo(point) if index == 0 else bolt.lineTo(point)
        bolt.closeSubpath()
        p.setPen(QPen(QColor(0, 0, 0, 150), 1.2))
        p.setBrush(tint)
        p.drawPath(bolt)
    p.restore()


def art_json() -> str:
    """The drawn set, for the web screens: {name: the SVG itself}."""
    return json.dumps({name: art_source(name) for name in ART}, separators=(",", ":"))

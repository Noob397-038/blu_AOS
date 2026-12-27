"""SVG path data ("M3 7.5a2 2 0 0 1 2-2h4.3…") as a QPainterPath.

Both of the shell's icon sets are written this way: the line icons in bluaos/icons.py, and the
paths inside the drawn ones (bluaos/svg.py).
"""

import math
import re

from PyQt6.QtCore import QPointF, QRectF
from PyQt6.QtGui import QPainterPath

_TOKEN = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_ARITY = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


def _arc(path: QPainterPath, x0: float, y0: float, rx: float, ry: float, large: bool, sweep: bool,
         x: float, y: float) -> None:
    """An SVG elliptical arc (no rotation: the icons use none), by its centre form."""
    if rx == 0 or ry == 0 or (x0 == x and y0 == y):
        path.lineTo(x, y)
        return
    rx, ry = abs(rx), abs(ry)
    dx, dy = (x0 - x) / 2, (y0 - y) / 2
    scale = (dx * dx) / (rx * rx) + (dy * dy) / (ry * ry)
    if scale > 1:                       # radii too small to span the chord: grow them, as SVG says
        rx, ry = rx * math.sqrt(scale), ry * math.sqrt(scale)
    num = rx * rx * ry * ry - rx * rx * dy * dy - ry * ry * dx * dx
    den = rx * rx * dy * dy + ry * ry * dx * dx
    k = math.sqrt(max(num / den, 0.0)) * (-1 if large == sweep else 1)
    cxp, cyp = k * rx * dy / ry, -k * ry * dx / rx
    cx, cy = cxp + (x0 + x) / 2, cyp + (y0 + y) / 2
    start = math.atan2((dy - cyp) / ry, (dx - cxp) / rx)
    end = math.atan2((-dy - cyp) / ry, (-dx - cxp) / rx)
    span = end - start
    if sweep and span < 0:
        span += math.tau
    elif not sweep and span > 0:
        span -= math.tau
    # Qt measures angles the other way round (y points up in its arcs).
    path.arcTo(QRectF(cx - rx, cy - ry, 2 * rx, 2 * ry), -math.degrees(start), -math.degrees(span))


_FLAGS = re.compile(r"([Aa])((?:[^MmLlHhVvCcSsQqTtAaZz])*)")
_ARC_ARGS = re.compile(r"\s*,?\s*(-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)")


def _spaced_arcs(d: str) -> str:
    """An arc's two flags may be written run together with what follows ("a2 2 0 01-2 2": flags 0 and 1, then
    -2): read them one character each, as SVG says, and write every argument apart."""
    def one(match) -> str:
        text, at, out = match.group(2), 0, []
        while True:
            for slot in range(7):
                if slot in (3, 4):
                    found = re.compile(r"\s*,?\s*([01])").match(text, at)
                else:
                    found = _ARC_ARGS.match(text, at)
                if found is None:
                    return match.group(1) + " ".join(out) + text[at:]
                out.append(found.group(1))
                at = found.end()
    return _FLAGS.sub(one, d)


def parse(d: str) -> QPainterPath:
    """SVG path data as a QPainterPath."""
    path = QPainterPath()
    tokens = _TOKEN.findall(_spaced_arcs(d))
    i, command = 0, ""
    x = y = sx = sy = 0.0           # the current point, and where the subpath began
    px, py, previous = 0.0, 0.0, ""  # the last control point, for the smooth curves
    while i < len(tokens):
        if tokens[i].isalpha():
            command = tokens[i]
            i += 1
        elif command in "Mm":       # further pairs after a moveto are linetos
            command = "L" if command == "M" else "l"
        kind, relative = command.upper(), command.islower()
        n = _ARITY[kind]
        a = [float(t) for t in tokens[i:i + n]]
        i += n
        ox, oy = (x, y) if relative else (0.0, 0.0)
        if kind == "M":
            x, y = a[0] + ox, a[1] + oy
            sx, sy = x, y
            path.moveTo(x, y)
        elif kind == "L":
            x, y = a[0] + ox, a[1] + oy
            path.lineTo(x, y)
        elif kind == "H":
            x = a[0] + ox
            path.lineTo(x, y)
        elif kind == "V":
            y = a[0] + oy
            path.lineTo(x, y)
        elif kind in "CS":
            if kind == "C":
                c1 = (a[0] + ox, a[1] + oy)
                rest = a[2:]
            else:
                c1 = (2 * x - px, 2 * y - py) if previous in "CS" else (x, y)
                rest = a
            px, py = rest[0] + ox, rest[1] + oy
            x, y = rest[2] + ox, rest[3] + oy
            path.cubicTo(QPointF(*c1), QPointF(px, py), QPointF(x, y))
        elif kind in "QT":
            if kind == "Q":
                px, py = a[0] + ox, a[1] + oy
                rest = a[2:]
            else:
                px, py = (2 * x - px, 2 * y - py) if previous in "QT" else (x, y)
                rest = a
            x, y = rest[0] + ox, rest[1] + oy
            path.quadTo(QPointF(px, py), QPointF(x, y))
        elif kind == "A":
            ex, ey = a[5] + ox, a[6] + oy
            _arc(path, x, y, a[0], a[1], bool(a[3]), bool(a[4]), ex, ey)
            x, y = ex, ey
        elif kind == "Z":
            path.closeSubpath()
            x, y = sx, sy
        previous = kind
    return path

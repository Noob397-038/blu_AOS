"""Just enough SVG to draw the shell's icons (bluaos/data/icons) with QPainter.

The icon set is a handful of small drawings made of plain shapes: rectangles, circles, lines,
polygons and paths, filled with a colour or a top-to-bottom gradient, sometimes grouped or turned.
That is all this reads. It is here, and not Qt's own SVG module, because that module is a separate
install the shell would otherwise need for fourteen pictures.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF, QTransform

from bluaos import paths

_NUMBER = re.compile(r"-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_TRANSFORM = re.compile(r"(rotate|translate|scale)\s*\(([^)]*)\)")
_INHERITED = ("fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin")
_CAPS = {"round": Qt.PenCapStyle.RoundCap, "square": Qt.PenCapStyle.SquareCap, "butt": Qt.PenCapStyle.FlatCap}
_JOINS = {"round": Qt.PenJoinStyle.RoundJoin, "bevel": Qt.PenJoinStyle.BevelJoin, "miter": Qt.PenJoinStyle.MiterJoin}


@dataclass
class Shape:
    """One thing to draw: an outline, what fills it, what strokes it."""
    path: QPainterPath
    fill: str | None              # "#RRGGBB", "url(#id)" or None
    stroke: str | None
    width: float
    cap: Qt.PenCapStyle
    join: Qt.PenJoinStyle
    opacity: float
    transform: QTransform


def _tag(element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _floats(text: str) -> list[float]:
    return [float(n) for n in _NUMBER.findall(text or "")]


def _transform(text: str | None) -> QTransform:
    result = QTransform()
    for name, arguments in _TRANSFORM.findall(text or ""):
        a = _floats(arguments)
        step = QTransform()
        if name == "rotate" and a:
            cx, cy = (a[1], a[2]) if len(a) >= 3 else (0.0, 0.0)
            step.translate(cx, cy)
            step.rotate(a[0])
            step.translate(-cx, -cy)
        elif name == "translate" and a:
            step.translate(a[0], a[1] if len(a) > 1 else 0.0)
        elif name == "scale" and a:
            step.scale(a[0], a[1] if len(a) > 1 else a[0])
        result = step * result          # the one written last is applied first
    return result


def _outline(element) -> QPainterPath | None:
    get = lambda name, default=0.0: float(element.get(name, default))   # noqa: E731
    kind = _tag(element)
    path = QPainterPath()
    if kind == "rect":
        rx = get("rx", element.get("ry", 0.0))
        ry = get("ry", rx)
        path.addRoundedRect(QRectF(get("x"), get("y"), get("width"), get("height")), rx, ry)
    elif kind == "circle":
        path.addEllipse(QPointF(get("cx"), get("cy")), get("r"), get("r"))
    elif kind == "ellipse":
        path.addEllipse(QPointF(get("cx"), get("cy")), get("rx"), get("ry"))
    elif kind == "line":
        path.moveTo(get("x1"), get("y1"))
        path.lineTo(get("x2"), get("y2"))
    elif kind in ("polygon", "polyline"):
        numbers = _floats(element.get("points", ""))
        points = [QPointF(x, y) for x, y in zip(numbers[0::2], numbers[1::2])]
        if len(points) < 2:
            return None
        path.addPolygon(QPolygonF(points))
        if kind == "polygon":
            path.closeSubpath()
    elif kind == "path":
        path = paths.parse(element.get("d", ""))
    else:
        return None
    return path


class Drawing:
    """An SVG file, read once, ready to be painted at any size."""

    def __init__(self, source: str):
        root = ElementTree.fromstring(source)
        box = _floats(root.get("viewBox", "")) or [0.0, 0.0, float(root.get("width", 64)), float(root.get("height", 64))]
        self.view = QRectF(*box[:4])
        self.gradients: dict[str, tuple[tuple[float, float, float, float], list[tuple[float, QColor]]]] = {}
        self.shapes: list[Shape] = []
        self._read(root, {"fill": "#000000", "stroke": "none", "stroke-width": "1",
                          "stroke-linecap": "butt", "stroke-linejoin": "miter"}, 1.0, QTransform())

    @classmethod
    def load(cls, path: Path) -> "Drawing":
        return cls(Path(path).read_text(encoding="utf-8"))

    def _read(self, node, inherited: dict[str, str], opacity: float, transform: QTransform) -> None:
        for element in node:
            kind = _tag(element)
            if kind == "defs":
                for gradient in element:
                    if _tag(gradient) == "linearGradient" and gradient.get("id"):
                        line = tuple(float(gradient.get(k, d)) for k, d in (("x1", 0), ("y1", 0), ("x2", 1), ("y2", 0)))
                        stops = []
                        for stop in gradient:
                            colour = QColor(stop.get("stop-color", "#000000"))
                            colour.setAlphaF(float(stop.get("stop-opacity", 1.0)))
                            stops.append((float(stop.get("offset", "0").rstrip("%")) / (100.0 if "%" in stop.get("offset", "") else 1.0), colour))
                        self.gradients[gradient.get("id")] = (line, stops)
                continue
            style = {**inherited, **{k: element.get(k) for k in _INHERITED if element.get(k) is not None}}
            strength = opacity * float(element.get("opacity", 1.0))
            placed = _transform(element.get("transform")) * transform
            if kind == "g":
                self._read(element, style, strength, placed)
                continue
            outline = _outline(element)
            if outline is None:
                continue
            fill = None if style["fill"] == "none" or kind == "line" else style["fill"]
            stroke = None if style["stroke"] == "none" else style["stroke"]
            self.shapes.append(Shape(outline, fill, stroke, float(style["stroke-width"]),
                                     _CAPS.get(style["stroke-linecap"], Qt.PenCapStyle.FlatCap),
                                     _JOINS.get(style["stroke-linejoin"], Qt.PenJoinStyle.MiterJoin), strength, placed))

    def _brush(self, paint: str, bounds: QRectF) -> QBrush:
        if paint.startswith("url("):
            line, stops = self.gradients.get(paint[4:-1].strip().lstrip("#"), ((0, 0, 1, 0), []))
            x1, y1, x2, y2 = line       # in units of the shape's own box, as SVG has it by default
            gradient = QLinearGradient(bounds.left() + x1 * bounds.width(), bounds.top() + y1 * bounds.height(),
                                       bounds.left() + x2 * bounds.width(), bounds.top() + y2 * bounds.height())
            for at, colour in stops:
                gradient.setColorAt(min(max(at, 0.0), 1.0), colour)
            return QBrush(gradient)
        return QBrush(QColor(paint))

    def colours(self) -> set[str]:
        """Every plain colour the drawing uses, as #RRGGBB."""
        found = set()
        for shape in self.shapes:
            for paint in (shape.fill, shape.stroke):
                if paint and not paint.startswith("url("):
                    found.add(QColor(paint).name().upper())
        return found

    def paint(self, p: QPainter, box: QRectF, opacity: float = 1.0) -> None:
        """Draw it to fill `box`."""
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(box.topLeft())
        p.scale(box.width() / self.view.width(), box.height() / self.view.height())
        p.translate(-self.view.left(), -self.view.top())
        outer = p.opacity()
        for shape in self.shapes:
            p.save()
            p.setTransform(shape.transform, True)
            p.setOpacity(outer * opacity * shape.opacity)
            if shape.stroke:
                p.setPen(QPen(self._brush(shape.stroke, shape.path.boundingRect()), shape.width, Qt.PenStyle.SolidLine, shape.cap, shape.join))
            else:
                p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self._brush(shape.fill, shape.path.boundingRect()) if shape.fill else Qt.BrushStyle.NoBrush)
            p.drawPath(shape.path)
            p.restore()
        p.restore()

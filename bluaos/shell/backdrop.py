"""The design's backdrop for the screens that cover everything (the locked screen, the repair screen, the
installer): the dashboard's deep blue glow, its faint 38-pixel grid, and Blu AOS's mark at the top left."""

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFontMetricsF, QFont, QLinearGradient, QPainter, QPen, QRadialGradient

from bluaos import theme
from bluaos.shell.cards import colour, font

GRID = 38.0


def paint_backdrop(p: QPainter, width: float, height: float, mark: bool = True) -> None:
    """Opaque: nothing under it shows through."""
    back = QRadialGradient(QPointF(width * 0.5, height * 0.42), max(width, height) * 0.62)
    back.setColorAt(0.0, QColor("#06304C"))
    back.setColorAt(0.45, QColor("#041725"))
    back.setColorAt(1.0, QColor(theme.BACKGROUND))
    p.fillRect(QRectF(0, 0, width, height), back)
    fade = QRadialGradient(QPointF(width / 2, height / 2), max(width, height) * 0.5)
    fade.setColorAt(0.1, colour("#118CEB", 0.07))
    fade.setColorAt(0.9, colour("#118CEB", 0.0))
    p.setPen(QPen(fade, 1))
    x = (width / 2) % GRID
    while x < width:
        p.drawLine(QPointF(x, 0), QPointF(x, height))
        x += GRID
    y = (height / 2) % GRID
    while y < height:
        p.drawLine(QPointF(0, y), QPointF(width, y))
        y += GRID
    if mark:
        paint_mark(p, QPointF(32, 30))


def paint_mark(p: QPainter, at: QPointF, cell: float = 16.0) -> None:
    """Blu AOS's mark and name, as the rail has them: four lit squares, then "Blu" in the accent and "AOS"."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    step = cell * 21 / 16
    for i in range(4):
        square = QRectF(at.x() + (i % 2) * step, at.y() + (i // 2) * step, cell, cell)
        fill = QLinearGradient(square.topLeft(), square.bottomRight())
        fill.setColorAt(0.0, QColor("#38BAFF"))
        fill.setColorAt(1.0, QColor("#126BFF"))
        p.setBrush(fill)
        p.drawRoundedRect(square, cell / 4, cell / 4)
    name = font(round(cell * 26 / 16), QFont.Weight.DemiBold, -1.0)
    p.setFont(name)
    left = at.x() + cell + step + cell * 0.8
    box = QRectF(left, at.y() - cell * 0.25, 220, cell * 2.5)
    p.setPen(QColor(theme.ACCENT))
    p.drawText(box, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "Blu")
    p.setPen(QColor(theme.TEXT))
    p.drawText(box.translated(QFontMetricsF(name).horizontalAdvance("Blu "), 0),
               Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "AOS")
    p.restore()


def paint_panel(p: QPainter, box: QRectF) -> None:
    """One of the design's panels, for what such a screen asks."""
    shade = QLinearGradient(box.topLeft(), box.bottomRight())
    shade.setColorAt(0.0, QColor(7, 21, 35, 236))
    shade.setColorAt(1.0, QColor(4, 17, 29, 235))
    p.setPen(QPen(QColor(theme.HAIRLINE), 1))
    p.setBrush(shade)
    p.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)

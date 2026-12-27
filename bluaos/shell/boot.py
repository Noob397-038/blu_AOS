"""The boot animation: the "blu AOS" card, as in the brand's reference video (blu AOS.mp4).

A sky that falls to night fills the screen. A soft five-sided ring fades in at the upper right, the
glass card with the wordmark comes up in the middle, a smaller ring follows at the lower left; they
hold, and leave in the order they came. Then the picture itself fades and the shell is underneath.

The timings are the video's, measured frame by frame, on a 1920x1080 canvas that is scaled to the
screen (the colours, also measured from it, are in bluaos/theme.py). Each piece is painted once per size into a pixmap; a frame is those pixmaps at the opacities
`timeline()` gives, so it stays smooth on a slow link, and nothing is repainted while it holds.
"""

import math
from dataclasses import dataclass

from PyQt6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QWidget

from bluaos import theme, version
from bluaos.shell.cards import colour, font

DESIGN_W, DESIGN_H = 1920.0, 1080.0
PICTURE_SECONDS = 5.0     # the video
HANDOVER_SECONDS = 0.6    # then the picture fades and the shell shows through
DURATION = PICTURE_SECONDS + HANDOVER_SECONDS
FRAME_MS = 16
DRIFT = 18.0              # how far a ring rises as it arrives, and again as it leaves

# The card, on the design canvas: a rounded rectangle with its upper right corner cut away.
CARD = QRectF(648, 248, 624, 682)
CARD_RADIUS = 72.0
CUT_TOP_X = 1075.0        # where the cut leaves the top edge
CUT_RIGHT_Y = 465.0       # and where it meets the right edge
CUT_RADIUS = 64.0
INK_LEFT, BASELINE = 698.0, 630.0
PLATE = QRectF(890, 521, 285, 124)
TYPE_PX = 124.0

# Under the card, the name and the generation (docs/VERSIONING.md: the boot screen shows "Blu AOS 1"), where
# the boot screen's messages go too: a message takes its place.
LABEL = QRectF(0, 952, 1920, 48)
LABEL_PX = 22

BIG_RING = (1436.0, 320.0, 150.0, -10.0)    # centre x, centre y, outer radius, turn in degrees
SMALL_RING = (410.0, 766.0, 90.0, -14.0)


def _unit(t: float, start: float, length: float) -> float:
    return min(max((t - start) / length, 0.0), 1.0)


def _out_quad(x: float) -> float:
    return 1.0 - (1.0 - x) ** 2


def _out_sine(x: float) -> float:
    return math.sin(x * math.pi / 2)


@dataclass(frozen=True)
class Frame:
    """What is on screen at one moment: the opacity of each piece, and how far each ring has risen."""
    sky: float
    card: float
    ink: float       # "blu"
    plate: float     # "AOS" on its plate
    big: float
    small: float
    big_rise: float
    small_rise: float


def timeline(t: float) -> Frame:
    """The picture at `t` seconds. Pure: the same moment always gives the same frame."""
    t = min(max(t, 0.0), DURATION)
    arrive = _out_sine(_unit(t, 0.13, 1.30))
    big_in, big_out = _out_quad(_unit(t, 0.02, 0.50)), _unit(t, 4.03, 0.39) ** 2
    small_in, small_out = _out_quad(_unit(t, 0.83, 0.50)), _unit(t, 4.63, 0.40) ** 2
    sky = 0.0 if t >= DURATION else 1.0 - _unit(t, PICTURE_SECONDS, HANDOVER_SECONDS)
    return Frame(
        sky=sky,
        card=arrive * (1.0 - _unit(t, 4.05, 1.00) ** 1.5),
        ink=arrive * (1.0 - _unit(t, 4.05, 0.75) ** 1.3),
        plate=arrive * (1.0 - _unit(t, 4.40, 0.65) ** 1.4),
        big=big_in * (1.0 - big_out),
        small=small_in * (1.0 - small_out),
        big_rise=DRIFT * (big_in - 1.0) + DRIFT * big_out,       # below its place, at it, then above
        small_rise=DRIFT * (small_in - 1.0) + DRIFT * small_out,
    )


def card_path() -> QPainterPath:
    """The card's outline on the design canvas."""
    r, c = CARD_RADIUS, CUT_RADIUS
    left, top, right, bottom = CARD.left(), CARD.top(), CARD.right(), CARD.bottom()
    dx, dy = right - CUT_TOP_X, CUT_RIGHT_Y - top
    length = math.hypot(dx, dy)
    ux, uy = dx / length, dy / length            # along the cut, top to right
    path = QPainterPath()
    path.moveTo(left + r, top)
    path.lineTo(CUT_TOP_X - c * 0.55, top)
    path.quadTo(QPointF(CUT_TOP_X, top), QPointF(CUT_TOP_X + ux * c * 0.55, top + uy * c * 0.55))
    path.lineTo(right - ux * c * 0.55, CUT_RIGHT_Y - uy * c * 0.55)
    path.quadTo(QPointF(right, CUT_RIGHT_Y), QPointF(right, CUT_RIGHT_Y + c * 0.55))
    path.lineTo(right, bottom - r)
    path.quadTo(QPointF(right, bottom), QPointF(right - r, bottom))
    path.lineTo(left + r, bottom)
    path.quadTo(QPointF(left, bottom), QPointF(left, bottom - r))
    path.lineTo(left, top + r)
    path.quadTo(QPointF(left, top), QPointF(left + r, top))
    path.closeSubpath()
    return path


def _pentagon(apex: float, turn: float, soften: float) -> QPainterPath:
    """A five-sided loop about the origin, its corners rounded off. `apex` is how far the rounded
    corners reach; `soften` is how much of each side the rounding takes (0 = sharp, 0.5 = all of it)."""
    radius = apex / (1.0 - 0.3455 * soften)      # the corner of the sharp pentagon this one is cut from
    points = [QPointF(radius * math.cos(math.radians(turn - 90 + 72 * i)),
                      radius * math.sin(math.radians(turn - 90 + 72 * i))) for i in range(5)]
    path = QPainterPath()
    for i in range(5):
        before, here, after = points[i - 1], points[i], points[(i + 1) % 5]
        a = here + (before - here) * soften
        b = here + (after - here) * soften
        path.moveTo(a) if i == 0 else path.lineTo(a)
        path.quadTo(here, b)
    path.closeSubpath()
    return path


# One ring is three bands laid on one another: (turn added, size, how far it sits right and down).
_BANDS = ((-9.0, 1.00, -0.030, 0.045), (7.0, 0.97, 0.030, 0.020), (0.0, 0.94, 0.0, -0.025))
HOLE = 0.585       # the hole's corners, as a share of the ring's radius


def paint_ring(p: QPainter, radius: float, turn: float) -> None:
    """A soft five-sided ring about the origin, `radius` to its outer corners, lit from above."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    body = QLinearGradient(0, -radius, 0, radius)      # light above, deep below
    body.setColorAt(0.00, QColor(theme.BOOT_RING_LIGHT))
    body.setColorAt(0.45, QColor(theme.BOOT_RING_MID))
    body.setColorAt(0.90, QColor(theme.BOOT_RING_DEEP))
    body.setColorAt(1.00, QColor(theme.BOOT_RING_DEEP).darker(112))
    lit = QLinearGradient(0, -radius, 0, radius * 0.4)   # light catching an upper edge
    lit.setColorAt(0.0, colour("#FFFFFF", 0.55))
    lit.setColorAt(1.0, colour("#FFFFFF", 0.0))
    shadow = QLinearGradient(0, -radius, 0, radius)      # where one band lies on the next
    shadow.setColorAt(0.0, colour(theme.BOOT_RING_MID, 0.30))
    shadow.setColorAt(1.0, colour(theme.BOOT_RING_DEEP, 0.55))
    round_pen = lambda brush, width: QPen(brush, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,  # noqa: E731
                                          Qt.PenJoinStyle.RoundJoin)
    for index, (twist, size, right, down) in enumerate(_BANDS):
        r = radius * size
        outer = _pentagon(r, turn + twist, 0.37)
        hole = _pentagon(r * HOLE, turn + twist * 0.6, 0.13)
        band = outer.subtracted(hole)
        middle = _pentagon(r * (1 + HOLE) / 2, turn + twist * 0.8, 0.34)
        p.save()
        p.translate(radius * right, radius * down)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for width, alpha in ((7.0, 0.10), (4.0, 0.16)):          # a soft edge, not a cut-out
            p.setPen(round_pen(QBrush(colour(theme.BOOT_RING_MID, alpha)), width * radius / 150))
            p.drawPath(band)
        p.fillPath(band, QBrush(body))
        if index < len(_BANDS) - 1:                               # the bands underneath sit in shade
            p.fillPath(band, colour(theme.BOOT_RING_DEEP, 0.10))
        p.setClipPath(band)
        p.setPen(round_pen(QBrush(shadow), radius * 0.085))       # the tube turns away at its edges
        p.drawPath(hole)
        p.setPen(round_pen(QBrush(shadow), radius * 0.05))
        p.drawPath(outer)
        for share, alpha in ((0.30, 0.16), (0.16, 0.20)):         # and is brightest along its crest, up top
            crest = QLinearGradient(0, -radius, 0, radius * 0.5)
            crest.setColorAt(0.0, colour("#FFFFFF", alpha))
            crest.setColorAt(1.0, colour("#FFFFFF", 0.0))
            p.setPen(round_pen(QBrush(crest), radius * share))
            p.drawPath(middle)
        p.setClipping(False)
        p.setPen(round_pen(QBrush(lit), max(radius / 110, 1.0)))
        p.drawPath(outer)
        p.restore()
    p.restore()


class BootAnimation(QWidget):
    """Covers its parent and plays the picture once. `finished` fires when the shell is fully shown."""

    finished = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)   # while it plays, keys go nowhere else
        self.skippable = False                            # --dev: a key or a click ends it early
        self._t = 0.0
        self._from = 0.0
        self._frame = timeline(0.0)
        self._running = False
        self._layers: dict[str, QPixmap] = {}
        self._layers_for = None
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)
        self.hide()
        if parent is not None:
            parent.installEventFilter(self)
            self.setGeometry(parent.rect())

    # --- playing ------------------------------------------------------------------------

    @property
    def running(self) -> bool:
        return self._running

    @property
    def time(self) -> float:
        return self._t

    def start(self, at: float = 0.0) -> None:
        """Play from `at` seconds: 0 from the beginning; 1.5 carries on from where the boot splash holds the
        same picture (image/plymouth/bluaos.script), so the two are one animation."""
        self._running = True
        self._from = min(max(at, 0.0), DURATION)
        if self.parentWidget() is not None:
            self.setGeometry(self.parentWidget().rect())
        self.set_time(self._from)
        self.show()
        self.raise_()
        self.setFocus()
        self._clock.start()
        self._timer.start()

    def set_time(self, seconds: float) -> None:
        """Show the picture as it is at `seconds`."""
        self._t = min(max(seconds, 0.0), DURATION)
        frame = timeline(self._t)
        if frame != self._frame or not self._layers:
            self._frame = frame
            self.update()        # nothing changes while it holds, so nothing is repainted

    def finish(self) -> None:
        """Put the picture away. Safe to call more than once; `finished` fires the first time."""
        self._timer.stop()
        self.hide()
        self._layers.clear()     # several screens' worth of pixels, not needed again
        if self._running:
            self._running = False
            self.finished.emit()

    def _elapsed(self) -> float:
        """Where the picture is: seconds since it started, from where it started."""
        return self._from + self._clock.nsecsElapsed() / 1e9

    def _tick(self) -> None:
        self.set_time(self._elapsed())
        if self._t >= DURATION:
            self.finish()

    def keyPressEvent(self, event) -> None:
        if self.skippable:
            self.finish()

    def mousePressEvent(self, event) -> None:
        if self.skippable:
            self.finish()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.parentWidget() and event.type() == event.Type.Resize:
            self.setGeometry(self.parentWidget().rect())
        return False

    # --- the picture ---------------------------------------------------------------------

    def _scale(self) -> float:
        return min(self.width() / DESIGN_W, self.height() / DESIGN_H)

    def _layer(self, paint, box: QRectF) -> QPixmap:
        """`paint(painter)` drawn on the design canvas, kept as the pixels of `box` (design units)."""
        s, ratio = self._scale(), self.devicePixelRatioF()
        pixmap = QPixmap(max(int(math.ceil(box.width() * s * ratio)), 1), max(int(math.ceil(box.height() * s * ratio)), 1))
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.GlobalColor.transparent)
        p = QPainter(pixmap)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        p.scale(s, s)
        p.translate(-box.left(), -box.top())
        paint(p)
        p.end()
        return pixmap

    @staticmethod
    def _ring_box(ring: tuple) -> QRectF:
        cx, cy, radius, _ = ring
        return QRectF(cx - radius * 1.15, cy - radius * 1.15, radius * 2.3, radius * 2.3)

    def _build_layers(self) -> None:
        key = (self.width(), self.height(), self.devicePixelRatioF())
        if self._layers and self._layers_for == key:
            return
        self._layers_for = key

        def card(p: QPainter) -> None:
            # Glass: a pale tint, strongest at the lit upper-left corner and all but gone at the far one.
            path = card_path()
            glass = QLinearGradient(CARD.topLeft(), CARD.topLeft() + QPointF(717, 563))
            glass.setColorAt(0.00, colour("#E4EFFC", 0.74))
            for stop in range(1, 11):
                glass.setColorAt(stop / 10, colour(theme.BOOT_GLASS_LIGHT, 0.80 * math.exp(-3.25 * stop / 10)))
            glass.setSpread(QLinearGradient.Spread.PadSpread)
            p.fillPath(path, QBrush(glass))
            rim = QLinearGradient(CARD.topLeft(), CARD.bottomRight())
            rim.setColorAt(0.0, colour("#FFFFFF", 0.42))
            rim.setColorAt(0.5, colour("#FFFFFF", 0.10))
            rim.setColorAt(1.0, colour("#FFFFFF", 0.06))
            p.strokePath(path, QPen(QBrush(rim), 1.5))

        def ink(p: QPainter) -> None:
            face = font(int(TYPE_PX), QFont.Weight.Bold, -4.0)
            p.setFont(face)
            p.setPen(QColor(theme.BOOT_INK))
            p.drawText(QPointF(INK_LEFT - 4, BASELINE), "blu")

        def plate(p: QPainter) -> None:
            p.fillRect(PLATE, QColor(theme.BOOT_PLATE))
            face = font(int(TYPE_PX), QFont.Weight.Normal, -1.0)
            p.setFont(face)
            p.setPen(QColor(theme.BOOT_PLATE_TEXT))
            width = QFontMetricsF(face).horizontalAdvance("AOS")
            p.drawText(QPointF(PLATE.left() + (PLATE.width() - width) / 2 - 2, BASELINE), "AOS")

        def label(p: QPainter) -> None:
            p.setFont(font(LABEL_PX, QFont.Weight.Medium, 0.5))
            p.setPen(QColor(theme.BOOT_LABEL))
            p.drawText(LABEL, Qt.AlignmentFlag.AlignCenter, version.current().short)

        def ring(spec: tuple):
            cx, cy, radius, turn = spec

            def paint(p: QPainter) -> None:
                p.translate(cx, cy)
                paint_ring(p, radius, turn)
            return paint

        self._layers = {
            "card": self._layer(card, CARD.adjusted(-4, -4, 4, 4)),
            "ink": self._layer(ink, CARD),
            "plate": self._layer(plate, CARD),
            "label": self._layer(label, LABEL),
            "big": self._layer(ring(BIG_RING), self._ring_box(BIG_RING)),
            "small": self._layer(ring(SMALL_RING), self._ring_box(SMALL_RING)),
        }

    def paintEvent(self, event) -> None:
        self._build_layers()
        frame = self._frame
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        w, h = float(self.width()), float(self.height())

        p.setOpacity(frame.sky)
        sky = QLinearGradient(0, 0, 0, h)
        for stop, shade in theme.BOOT_SKY:
            sky.setColorAt(stop, QColor(shade))
        p.fillRect(QRectF(0, 0, w, h), QBrush(sky))

        s = self._scale()
        origin = QPointF(w / 2 - DESIGN_W / 2 * s, h / 2 - DESIGN_H / 2 * s)   # the canvas, centred

        def place(name: str, box: QRectF, opacity: float, rise: float = 0.0) -> None:
            if opacity <= 0.001:
                return
            p.setOpacity(opacity * frame.sky)
            p.drawPixmap(QPointF(origin.x() + box.left() * s, origin.y() + (box.top() - rise) * s), self._layers[name])

        place("big", self._ring_box(BIG_RING), frame.big, frame.big_rise)
        place("card", CARD.adjusted(-4, -4, 4, 4), frame.card)
        place("ink", CARD, frame.ink)
        place("plate", CARD, frame.plate)
        place("label", LABEL, frame.plate)
        place("small", self._ring_box(SMALL_RING), frame.small, frame.small_rise)

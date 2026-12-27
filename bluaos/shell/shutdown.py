"""The shutdown animation: a heads-up display with Blu in a ring at its centre, powering down.

The look is the console in the design reference: a fine grid, a thin bracketed frame with a notch in its top
edge, and a lit ring with marks and arcs around it. The word in the ring is "Blu". The frame traces
itself in, the arcs turn while the charge runs down, then everything closes to a line and a point,
like a tube switching off, and the screen stays black until the machine goes.

`timeline()` says what is on screen at any moment; painting is only that, drawn.
"""

import math
from dataclasses import dataclass

from PyQt6.QtCore import QElapsedTimer, QLineF, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PyQt6.QtWidgets import QWidget

from bluaos import i18n, theme
from bluaos.shell.cards import colour, font

DESIGN_W, DESIGN_H = 1920.0, 1080.0
ARRIVE, HOLD_END, WIND_END, COLLAPSE_END, DURATION = 0.7, 2.9, 3.7, 4.2, 4.5
FRAME_MS = 16
GRID = 40.0             # one square of the grid, on the design canvas
INSET = 44.0            # the frame, in from the screen's edge
RING = 118.0            # the lit ring's radius
SPIN = 110.0            # degrees a second, while it holds
KINDS = ("power_off", "reboot")


def _unit(t: float, start: float, length: float) -> float:
    return min(max((t - start) / length, 0.0), 1.0)


def _smooth(x: float) -> float:
    return x * x * (3.0 - 2.0 * x)


def _out_back(x: float) -> float:
    k = 1.6
    return 1.0 + (k + 1.0) * (x - 1.0) ** 3 + k * (x - 1.0) ** 2


@dataclass(frozen=True)
class Frame:
    veil: float       # how much of the shell is covered: 0 none, 1 all
    grid: float       # the grid's strength
    frame: float      # how much of the frame has been traced, from the middle of each side outwards
    ring: float       # the ring and what surrounds it
    scale: float      # the ring's size, 1 = at rest
    spin: float       # degrees the arcs have turned
    charge: float     # 1 full, 0 empty: the arc that runs down
    word: float       # "Blu"
    status: float     # the line beneath the ring
    squash: float     # 0 open, 1 closed to a line
    pinch: float      # 0 a full line, 1 a point
    flash: float      # the line's brightness as it closes


def timeline(t: float) -> Frame:
    """The picture at `t` seconds. Pure: the same moment always gives the same frame."""
    t = min(max(t, 0.0), DURATION)
    arrive = _unit(t, 0.0, ARRIVE)
    wind = _unit(t, HOLD_END, WIND_END - HOLD_END)
    close = _unit(t, WIND_END, COLLAPSE_END - WIND_END)
    spin_hold = SPIN * min(t, HOLD_END)
    tau = (WIND_END - HOLD_END) * wind
    spin_wind = SPIN * (tau - tau * tau / (2 * (WIND_END - HOLD_END)))     # slowing to a stop
    return Frame(
        veil=_smooth(_unit(t, 0.0, 0.35)),
        grid=_smooth(_unit(t, 0.10, 0.50)) * (1.0 - 0.75 * _smooth(wind)),
        frame=_smooth(_unit(t, 0.15, 0.55)) * (1.0 - _smooth(_unit(t, HOLD_END + 0.2, 0.6))),
        ring=_smooth(_unit(t, 0.20, 0.40)),
        scale=0.55 + 0.45 * _out_back(arrive) - 0.10 * _smooth(wind),
        spin=spin_hold + spin_wind,
        charge=1.0 - _smooth(_unit(t, ARRIVE, HOLD_END - ARRIVE)),
        word=_smooth(_unit(t, 0.35, 0.35)) * (1.0 - _smooth(_unit(t, HOLD_END + 0.3, 0.4))),
        status=_smooth(_unit(t, 0.50, 0.30)) * (1.0 - _smooth(_unit(t, HOLD_END, 0.4))),
        squash=_smooth(_unit(close, 0.0, 0.55)),
        pinch=_smooth(_unit(close, 0.45, 0.55)),
        flash=math.sin(math.pi * close) if 0.0 < close < 1.0 else 0.0,
    )


def _glow_pen(shade: str, width: float, alpha: float = 1.0) -> QPen:
    return QPen(colour(shade, alpha), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)


def _stroke_glow(p: QPainter, draw, width: float, strength: float = 1.0) -> None:
    """A lit line: the line itself, and its light falling off around it."""
    for spread, alpha in ((9.0, 0.05), (5.0, 0.10), (2.4, 0.20)):
        p.setPen(_glow_pen(theme.HUD_LINE, width * spread, alpha * strength))
        draw()
    p.setPen(_glow_pen(theme.HUD_GLOW, width, min(strength, 1.0)))
    draw()


class ShutdownAnimation(QWidget):
    """Covers its parent and plays once. `finished` fires when the screen has gone dark; the widget
    stays up, black, because what follows is the machine switching off."""

    finished = pyqtSignal(str)   # the kind it was started with

    def __init__(self, parent: QWidget | None = None, language: str = i18n.DEFAULT_LANGUAGE):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.language = language
        self.kind = KINDS[0]
        self._t = 0.0
        self._frame = timeline(0.0)
        self._running = False
        self._grid: QPixmap | None = None
        self._grid_for = None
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

    def status_text(self) -> str:
        return i18n.tr(f"power.status.{self.kind}", self.language)

    def start(self, kind: str) -> None:
        self.kind = kind if kind in KINDS else KINDS[0]
        self._running = True
        self.set_time(0.0)
        self.show()
        self.raise_()
        self.setFocus()
        self._clock.start()
        self._timer.start()

    def set_time(self, seconds: float) -> None:
        self._t = min(max(seconds, 0.0), DURATION)
        self._frame = timeline(self._t)
        self.update()

    def dismiss(self) -> None:
        """Take the dark screen away again: the machine did not go down after all."""
        self._timer.stop()
        self._running = False
        self._grid = None
        self.hide()

    def _elapsed(self) -> float:
        """Seconds since it started."""
        return self._clock.nsecsElapsed() / 1e9

    def _tick(self) -> None:
        self.set_time(self._elapsed())
        if self._t >= DURATION:
            self._timer.stop()
            if self._running:
                self._running = False
                self.finished.emit(self.kind)

    def keyPressEvent(self, event) -> None:
        event.accept()           # nothing underneath hears a key while this is up

    def mousePressEvent(self, event) -> None:
        event.accept()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.parentWidget() and event.type() == event.Type.Resize:
            self.setGeometry(self.parentWidget().rect())
        return False

    # --- the picture ---------------------------------------------------------------------

    def _scale(self) -> float:
        return min(self.width() / DESIGN_W, self.height() / DESIGN_H)

    def _grid_pixmap(self) -> QPixmap:
        key = (self.width(), self.height(), self.devicePixelRatioF())
        if self._grid is not None and self._grid_for == key:
            return self._grid
        ratio = self.devicePixelRatioF()
        w, h = self.width(), self.height()
        pixmap = QPixmap(max(int(w * ratio), 1), max(int(h * ratio), 1))
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.GlobalColor.transparent)
        p = QPainter(pixmap)
        step = GRID * self._scale()
        cx, cy = w / 2, h / 2
        p.setPen(QPen(colour(theme.HUD_GRID, 0.9), 1.0))
        x = cx % step
        while x < w:
            p.drawLine(QLineF(x, 0, x, h))
            x += step
        y = cy % step
        while y < h:
            p.drawLine(QLineF(0, y, w, y))
            y += step
        # The grid is brightest about the ring and falls away to the corners.
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        fall = QRadialGradient(QPointF(cx, cy), math.hypot(cx, cy))
        fall.setColorAt(0.0, colour("#000000", 1.0))
        fall.setColorAt(0.55, colour("#000000", 0.62))
        fall.setColorAt(1.0, colour("#000000", 0.22))
        p.fillRect(QRectF(0, 0, w, h), QBrush(fall))
        p.end()
        self._grid, self._grid_for = pixmap, key
        return pixmap

    def _paint_frame(self, p: QPainter, w: float, h: float, s: float, traced: float) -> None:
        """The bracketed frame, traced from the middle of each side out to the corners."""
        if traced <= 0.001:
            return
        m = INSET * s
        left, top, right, bottom = m, m, w - m, h - m
        cx = w / 2
        notch, drop, cut = 150 * s, 16 * s, 26 * s     # the tab in the top edge, and the cut corners
        outline = QPainterPath()                       # clockwise from the top edge's middle
        outline.moveTo(cx, top + drop)
        outline.lineTo(cx + notch, top + drop)
        outline.lineTo(cx + notch + drop, top)
        outline.lineTo(right - cut, top)
        outline.lineTo(right, top + cut)
        outline.lineTo(right, bottom - cut)
        outline.lineTo(right - cut, bottom)
        outline.lineTo(cx, bottom)
        mirrored = QPainterPath()                      # and the same, the other way round
        mirrored.moveTo(cx, top + drop)
        mirrored.lineTo(cx - notch, top + drop)
        mirrored.lineTo(cx - notch - drop, top)
        mirrored.lineTo(left + cut, top)
        mirrored.lineTo(left, top + cut)
        mirrored.lineTo(left, bottom - cut)
        mirrored.lineTo(left + cut, bottom)
        mirrored.lineTo(cx, bottom)
        for side in (outline, mirrored):
            part = QPainterPath()
            total = side.length()
            steps = max(int(total * traced / 6), 2)
            part.moveTo(side.pointAtPercent(0.0))
            for i in range(1, steps + 1):
                part.lineTo(side.pointAtPercent(side.percentAtLength(total * traced * i / steps)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            _stroke_glow(p, lambda part=part: p.drawPath(part), 1.6 * s, 0.9)
        if traced > 0.6:                               # ticks along the top, once the edge is there
            fade = (traced - 0.6) / 0.4
            p.setPen(_glow_pen(theme.HUD_LINE, 1.2 * s, 0.7 * fade))
            x = left + 60 * s
            while x < right - 60 * s:
                if abs(x - cx) > notch + 30 * s:
                    p.drawLine(QLineF(x, top + 10 * s, x, top + 15 * s))
                x += GRID * s
            p.setPen(Qt.PenStyle.NoPen)                # and the corner studs
            p.setBrush(colour(theme.HUD_GLOW, 0.9 * fade))
            for x, y in ((left + cut, top), (right - cut, top), (left + cut, bottom), (right - cut, bottom)):
                p.drawRect(QRectF(x - 2.5 * s, y - 2.5 * s, 5 * s, 5 * s))

    def _paint_ring(self, p: QPainter, s: float, frame: Frame) -> None:
        """Blu in its ring, at the origin."""
        r = RING * s
        p.save()
        p.scale(frame.scale, frame.scale)
        p.setOpacity(frame.ring)

        halo = QRadialGradient(QPointF(0, 0), r * 2.6)
        halo.setColorAt(0.0, colour(theme.HUD_LINE, 0.34))
        halo.setColorAt(0.42, colour(theme.HUD_LINE, 0.16))
        halo.setColorAt(1.0, colour(theme.HUD_LINE, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(halo))
        p.drawEllipse(QPointF(0, 0), r * 2.6, r * 2.6)

        p.setBrush(QColor(theme.HUD_BACKGROUND))       # the dark disc the word sits on
        p.drawEllipse(QPointF(0, 0), r, r)
        p.setBrush(Qt.BrushStyle.NoBrush)
        _stroke_glow(p, lambda: p.drawEllipse(QPointF(0, 0), r, r), 7.0 * s)
        p.setPen(_glow_pen("#FFFFFF", 2.0 * s, 0.85))
        p.drawEllipse(QPointF(0, 0), r, r)

        # The charge: an arc just outside the ring that runs down as the machine does.
        box = QRectF(-r * 1.18, -r * 1.18, r * 2.36, r * 2.36)
        p.setPen(_glow_pen(theme.HUD_LINE, 2.0 * s, 0.25))
        p.drawEllipse(box)
        if frame.charge > 0.002:
            _stroke_glow(p, lambda: p.drawArc(box, 90 * 16, int(-360 * 16 * frame.charge)), 3.2 * s)

        # Two broken arcs turning against each other.
        for radius, sweep, gaps, direction, width in ((1.36, 62, 3, 1, 2.2), (1.52, 24, 6, -1, 1.4)):
            arc_box = QRectF(-r * radius, -r * radius, r * radius * 2, r * radius * 2)
            p.setPen(_glow_pen(theme.HUD_GLOW, width * s, 0.85))
            for i in range(gaps):
                start = direction * frame.spin + i * 360 / gaps
                p.drawArc(arc_box, int(start * 16), int(sweep * 16))

        # The dial: sixty marks, every fifth longer. They go out one by one as the charge runs down.
        lit = int(round(60 * (0.15 + 0.85 * frame.charge)))
        for i in range(60):
            a = math.radians(-90 + i * 6)
            inner = r * (1.66 if i % 5 else 1.62)
            outer = r * 1.72
            on = i < lit
            p.setPen(_glow_pen(theme.HUD_GLOW if on else theme.HUD_GRID, (1.6 if i % 5 == 0 else 1.0) * s, 0.9 if on else 0.6))
            p.drawLine(QLineF(inner * math.cos(a), inner * math.sin(a), outer * math.cos(a), outer * math.sin(a)))

        # Four markers at the compass points.
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(colour(theme.HUD_GLOW, 0.9))
        for a in (0, 90, 180, 270):
            x, y = r * 1.95 * math.cos(math.radians(a)), r * 1.95 * math.sin(math.radians(a))
            p.drawRect(QRectF(x - 4 * s, y - 4 * s, 8 * s, 8 * s))
            p.setBrush(colour(theme.HUD_LINE, 0.5))
            for k in (1, 2):
                dx, dy = math.cos(math.radians(a)) * 9 * s * k, math.sin(math.radians(a)) * 9 * s * k
                p.drawRect(QRectF(x + dx - 1.5 * s, y + dy - 1.5 * s, 3 * s, 3 * s))
            p.setBrush(colour(theme.HUD_GLOW, 0.9))

        p.setOpacity(frame.ring * frame.word)
        face = font(max(int(46 * s), 8), QFont.Weight.DemiBold, 3.0 * s)
        p.setFont(face)
        for spread, alpha in ((3, 0.10), (1.5, 0.20)):  # the word glows a little too
            p.setPen(colour(theme.HUD_LINE, alpha))
            for dx, dy in ((spread, 0), (-spread, 0), (0, spread), (0, -spread)):
                p.drawText(QRectF(-r + dx * s, -r + dy * s, 2 * r, 2 * r), Qt.AlignmentFlag.AlignCenter, "Blu")
        p.setPen(QColor(theme.HUD_TEXT))
        p.drawText(QRectF(-r, -r, 2 * r, 2 * r), Qt.AlignmentFlag.AlignCenter, "Blu")
        p.restore()

    def paintEvent(self, event) -> None:
        frame = self._frame
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        w, h = float(self.width()), float(self.height())
        s = self._scale()
        centre = QPointF(w / 2, h / 2)

        p.fillRect(QRectF(0, 0, w, h), colour("#000000", frame.veil))
        if frame.pinch >= 1.0 or frame.veil <= 0.0:
            return

        # Everything closes to a line across the middle, then the line to a point.
        p.save()
        p.translate(centre)
        p.scale(1.0 - frame.pinch * 0.998, max(1.0 - frame.squash, 0.003))
        p.translate(-centre)
        p.setOpacity(frame.veil)
        p.fillRect(QRectF(0, 0, w, h), QColor(theme.HUD_BACKGROUND))
        if frame.grid > 0.001:
            p.setOpacity(frame.veil * frame.grid)
            p.drawPixmap(0, 0, self._grid_pixmap())
        p.setOpacity(frame.veil)
        self._paint_frame(p, w, h, s, frame.frame)

        p.translate(centre)
        self._paint_ring(p, s, frame)
        if frame.status > 0.001:
            p.setOpacity(frame.veil * frame.status)
            p.setFont(font(max(int(15 * s), 8), QFont.Weight.Medium, 5.0 * s))
            p.setPen(QColor(theme.HUD_GLOW))
            line = QRectF(-w / 2, RING * s * 2.35, w, 30 * s)
            p.drawText(line, Qt.AlignmentFlag.AlignCenter, self.status_text().upper())
            p.setFont(font(max(int(12 * s), 7), QFont.Weight.Normal, 3.0 * s))
            p.setPen(colour(theme.HUD_LINE, 0.9))
            p.drawText(line.translated(0, 30 * s), Qt.AlignmentFlag.AlignCenter, f"{round(frame.charge * 100):d}%")
        p.restore()

        if frame.flash > 0.001:        # the line it closes to, burning for a moment
            p.setOpacity(1.0)
            half = (w / 2) * (1.0 - frame.pinch * 0.985)
            for width, alpha in ((14.0, 0.10), (7.0, 0.22), (2.5, 0.9)):
                p.setPen(_glow_pen(theme.HUD_GLOW if width < 3 else theme.HUD_LINE, width * s, alpha * frame.flash))
                p.drawLine(QLineF(centre.x() - half, centre.y(), centre.x() + half, centre.y()))

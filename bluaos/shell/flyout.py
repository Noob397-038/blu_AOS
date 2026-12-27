"""A flyout: a panel that opens from something in the shell's frame and closes when attention goes elsewhere.

Quick settings, notifications and the sidebar's two menus are all one of these. A flyout floats
over everything in the shell's window; a click anywhere else, or Escape, puts it away. It comes
and goes with a short fade and a few pixels of travel, so it reads as arriving from where it was
asked for.

Its middle (`body`) is solid and says so, and its rim (the shadow and the rounded edge) is drawn
once and kept: Blu moves behind the stage all day, and a flyout lying over it should cost nothing.
"""

from dataclasses import dataclass

from PyQt6 import sip
from PyQt6.QtCore import QEasingCurve, QEvent, QPoint, QRect, QRectF, Qt, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPalette, QPen, QPixmap
from PyQt6.QtWidgets import QApplication, QGraphicsOpacityEffect, QWidget

from bluaos import icons, theme
from bluaos.shell.cards import Glide, blend, colour, font

RADIUS = 14
SHADOW = 16             # room round the panel for its shadow
INSET = 5               # how far the solid middle keeps from the rounded edge
OPEN_MS = 140
TRAVEL = 8              # px it moves as it opens
EDGE = 8                # it never comes closer than this to the edge of the shell
ROW = 36                # one line of a menu


class Flyout(QWidget):
    opened = pyqtSignal()
    closed = pyqtSignal()

    def __init__(self, parent: QWidget, animate: bool = True):
        super().__init__(parent)
        self.animate = animate
        self.anchor: QWidget | None = None      # what it was opened from: a click there is that widget's business
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.body = QWidget(self)                # what a flyout shows goes in here
        surface = self.body.palette()
        surface.setColor(QPalette.ColorRole.Window, QColor(theme.PANEL))
        self.body.setPalette(surface)
        self.body.setAutoFillBackground(True)    # solid, so nothing behind it is ever drawn for its sake
        self._rim: QPixmap | None = None
        self._home = QPoint()                    # where it sits when open
        self._open = False
        self._had_focus: QWidget | None = None   # what had the keyboard before it opened, to hand it back
        self._motion = QVariantAnimation(self)
        self._motion.setDuration(OPEN_MS)
        self._motion.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._motion.valueChanged.connect(self._moved)
        self._motion.finished.connect(self._arrived)
        self._veil: QGraphicsOpacityEffect | None = None
        self.hide()

    # --- size and place -----------------------------------------------------------------------------

    def panel_rect(self) -> QRect:
        """The panel itself, inside the room left for its shadow."""
        return self.rect().adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)

    def set_panel_size(self, width: int, height: int) -> None:
        self.setFixedSize(width + 2 * SHADOW, height + 2 * SHADOW)
        self._fit_body()        # now, not when it is next shown: whoever sized it goes on to fill it

    def _fit_body(self) -> None:
        self._rim = None
        self.body.setGeometry(self.panel_rect().adjusted(INSET, INSET, -INSET, -INSET))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_body()

    def place(self, anchor: QRect, align: str = "left", gap: int = 6, above: bool = False) -> None:
        """Put the panel by `anchor` (a rectangle in the parent's coordinates): under it, or over it
        (`above`), its left or right edge in line with the anchor's, and wholly inside the shell."""
        room = self.parentWidget().rect()
        panel = self.panel_rect()
        x = anchor.left() if align == "left" else anchor.right() + 1 - panel.width()
        x = min(max(x, EDGE), room.width() - EDGE - panel.width())
        y = anchor.top() - gap - panel.height() if above else anchor.bottom() + 1 + gap
        y = min(max(y, EDGE), max(room.height() - EDGE - panel.height(), EDGE))
        self._home = QPoint(x - SHADOW, y - SHADOW)
        self.move(self._home)

    # --- coming and going ---------------------------------------------------------------------------

    def is_open(self) -> bool:
        return self._open

    def open(self) -> None:
        if self._open:
            return
        self._open = True
        QApplication.instance().installEventFilter(self)
        self._had_focus = QApplication.focusWidget()
        self.show()
        self.raise_()
        self.setFocus()                          # so that Escape reaches it
        self._run(1.0)
        self.opened.emit()

    def close_flyout(self, now: bool = False) -> None:
        if not self._open:
            return
        self._open = False
        QApplication.instance().removeEventFilter(self)
        before, self._had_focus = self._had_focus, None
        holder = QApplication.focusWidget()
        if before is not None and not sip.isdeleted(before) and before.isVisible() and (holder is None or self._belongs(holder)):
            before.setFocus()                    # the app that was being typed into is typed into again
        self._run(0.0, now)
        self.closed.emit()

    def _run(self, to: float, now: bool = False) -> None:
        self._motion.stop()
        if now or not self.animate or not self.parentWidget().isVisible():
            self._moved(to)
            self._arrived()
            return
        if self._veil is None:
            self._veil = QGraphicsOpacityEffect(self)
            self.setGraphicsEffect(self._veil)
        start = self._veil.opacity() if self.isVisible() and to == 0.0 else 0.0
        self._veil.setOpacity(start)
        self._motion.setStartValue(start)
        self._motion.setEndValue(to)
        self._motion.start()

    def _moved(self, value) -> None:
        k = float(value)
        if self._veil is not None:
            self._veil.setOpacity(k)
        self.move(self._home.x(), self._home.y() - round(TRAVEL * (1.0 - k)))

    def _arrived(self) -> None:
        if self._veil is not None:               # the veil is only for the journey: drawing through it costs
            self.setGraphicsEffect(None)
            self._veil = None
        if not self._open:
            self.hide()

    # --- attention elsewhere ------------------------------------------------------------------------

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.MouseButtonPress and self._open and isinstance(obj, QWidget):
            where = event.globalPosition().toPoint()
            inside = self.panel_rect().contains(self.mapFromGlobal(where))
            on_anchor = self.anchor is not None and self.anchor.isVisible() \
                and self.anchor.rect().contains(self.anchor.mapFromGlobal(where))
            if not inside and not on_anchor and not self._belongs(obj):
                self.close_flyout()
        return False

    def _belongs(self, widget: QWidget | None) -> bool:
        """Whether `widget` is part of this flyout."""
        while widget is not None:
            if widget is self:
                return True
            widget = widget.parentWidget()
        return False

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close_flyout()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        event.accept()       # a press on the panel's own surface is nobody else's

    # --- the rim ------------------------------------------------------------------------------------

    def paintEvent(self, event) -> None:
        if self._rim is None or self._rim.size() != self.size():
            self._rim = QPixmap(self.size())
            self._rim.fill(Qt.GlobalColor.transparent)
            p = QPainter(self._rim)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            panel = QRectF(self.panel_rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            p.setBrush(Qt.BrushStyle.NoBrush)
            for i in range(1, SHADOW):
                fall = (1.0 - i / SHADOW) ** 2
                p.setPen(QPen(colour("#000000", 0.20 * fall), 1.6))        # the design's popover shadow, deep
                p.drawRoundedRect(panel.adjusted(-i, -i + 3, i, i + 3), RADIUS + i, RADIUS + i)   # the light is above
            p.setPen(QPen(QColor("#257AB0"), 1))          # the design's popover: its border and fill
            p.setBrush(QColor("#092338"))
            p.drawRoundedRect(panel, RADIUS, RADIUS)
            p.end()
        QPainter(self).drawPixmap(event.rect(), self._rim, event.rect())


class Caption(QWidget):
    """A small heading inside a flyout: capitals, spaced, quiet."""

    def __init__(self, parent: QWidget, text: str = "", align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft):
        super().__init__(parent)
        self.text = text
        self.align = align
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def set_text(self, text: str) -> None:
        self.text = text
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setFont(font(11, QFont.Weight.DemiBold, 1.1))
        p.setPen(QColor("#75A8CC"))               # the design's section label, a blue-tinted grey
        p.drawText(QRectF(self.rect()), Qt.AlignmentFlag.AlignVCenter | self.align, self.text.upper())


@dataclass(frozen=True)
class MenuItem:
    key: str
    label: str
    icon: str = ""              # a line icon's name, or none
    checked: bool = False


class _MenuRow(QWidget):
    chosen = pyqtSignal(str)

    def __init__(self, item: MenuItem, parent: QWidget):
        super().__init__(parent)
        self.item = item
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(item.label)
        self._hover = Glide(self, 110)
        self._press = Glide(self, 80)

    def enterEvent(self, event) -> None:
        self._hover.to(1.0)

    def leaveEvent(self, event) -> None:
        self._hover.to(0.0)
        self._press.to(0.0)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press.to(1.0)

    def mouseReleaseEvent(self, event) -> None:
        self._press.to(0.0)
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.chosen.emit(self.item.key)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover, press = self._hover.value, self._press.value
        if hover > 0.01:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(blend(theme.SURFACE, theme.TEXT, 0.06 * press, hover))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)
        tint = colour(theme.TEXT, 0.78 + 0.22 * max(hover, 1.0 if self.item.checked else 0.0))
        x = 10
        if self.item.icon:
            icons.paint(p, self.item.icon, QRectF(x, (self.height() - 16) / 2, 16, 16), tint)
            x += 26
        p.setFont(font(13, QFont.Weight.DemiBold if self.item.checked else QFont.Weight.Medium))
        p.setPen(tint)
        p.drawText(QRectF(x, 0, self.width() - x - 32, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.item.label)
        if self.item.checked:
            icons.paint(p, "check", QRectF(self.width() - 26, (self.height() - 14) / 2, 14, 14), tint, weight=2.0)


class MenuFlyout(Flyout):
    """A short list to choose one thing from; the one in force is ticked."""

    chosen = pyqtSignal(str)

    def __init__(self, parent: QWidget, animate: bool = True):
        super().__init__(parent, animate)
        self.rows: list[_MenuRow] = []
        self.current = -1                   # the row the keyboard is on (-1: none)
        self.caption = Caption(self.body)

    def set_items(self, items: list[MenuItem], title: str = "") -> None:
        for row in self.rows:
            row.setParent(None)
            row.deleteLater()
        self.rows = [_MenuRow(item, self.body) for item in items]
        self.current = -1
        metrics = QFontMetrics(font(13, QFont.Weight.DemiBold))
        widest = max([metrics.horizontalAdvance(item.label) for item in items] + [0])
        width = max(10 + (26 if any(item.icon for item in items) else 0) + widest + 44, 184)
        head = 28 if title else 0
        self.set_panel_size(width + 2 * INSET, head + len(items) * ROW + 2 * INSET)
        self.caption.set_text(title)
        self.caption.setGeometry(10, 0, width - 20, head)
        self.caption.setVisible(bool(title))
        for index, row in enumerate(self.rows):
            row.setGeometry(0, head + index * ROW, width, ROW)
            row.chosen.connect(self._choose)
            row.show()

    def step(self, by: int) -> None:
        """The keyboard moves to the next row (or the one before), lit as the pointer lights one."""
        keys = [i for i, row in enumerate(self.rows) if row.item.key]
        if not keys:
            return
        at = keys.index(self.current) if self.current in keys else (-1 if by > 0 else len(keys))
        self.current = keys[min(max(at + by, 0), len(keys) - 1)]
        for i, row in enumerate(self.rows):
            row._hover.to(1.0 if i == self.current else 0.0)

    def current_key(self) -> str:
        return self.rows[self.current].item.key if 0 <= self.current < len(self.rows) else ""

    def labels(self) -> list[str]:
        return [row.item.label for row in self.rows]

    def checked(self) -> str | None:
        return next((row.item.key for row in self.rows if row.item.checked), None)

    def _choose(self, key: str) -> None:
        self.close_flyout()
        self.chosen.emit(key)

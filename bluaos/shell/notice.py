"""A notice: something the machine says for a moment, at the top right of the screen, and lets go of by itself.

A second screen being connected is said here (its name, and what it is being used for), with a button to
change that. A notice is news, not a task: it does not wait in the notifications panel to be dealt with.
It goes after a few seconds, or sooner when its button or its cross is pressed; the pointer over it holds it.
"""

from PyQt6.QtCore import QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QWidget

from bluaos import icons, theme
from bluaos.shell.cards import Glide, blend, colour, font

WIDTH, HEIGHT = 380, 84
STAY_MS = 6500
MARGIN = 16


class Notice(QWidget):
    acted = pyqtSignal(str)        # its button was pressed: what the notice was about

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.resize(WIDTH, HEIGHT)
        self.setMouseTracking(True)
        self.about = ""
        self.art = ""
        self.title = ""
        self.body = ""
        self.action = ""
        self._there = Glide(self, 180, moved=self._faded)
        self._hover = Glide(self, 120)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(STAY_MS)
        self._timer.timeout.connect(self.dismiss)
        self.hide()

    def say(self, about: str, art: str, title: str, body: str, action: str = "") -> None:
        self.about, self.art, self.title, self.body, self.action = about, art, title, body, action
        self.setAccessibleName(f"{title}. {body}")
        self.place()
        self.show()
        self.raise_()
        self._there.to(1.0)
        self._timer.start()
        self.update()

    def dismiss(self) -> None:
        self._timer.stop()
        self._there.to(0.0)

    def is_up(self) -> bool:
        return self.isVisible() and self._there.target > 0

    def place(self, top: int = 64) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.move(parent.width() - WIDTH - MARGIN, top + MARGIN // 2)

    def _faded(self) -> None:
        if self._there.value <= 0.001 and self._there.target == 0:
            self.hide()
        self.update()

    def _action_box(self) -> QRectF:
        return QRectF(WIDTH - 96, HEIGHT - 36, 80, 26)

    def _close_box(self) -> QRectF:
        return QRectF(WIDTH - 34, 10, 22, 22)

    def enterEvent(self, event) -> None:
        self._hover.to(1.0)
        self._timer.stop()

    def leaveEvent(self, event) -> None:
        self._hover.to(0.0)
        if self.is_up():
            self._timer.start()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        where = event.position()
        if self.action and self._action_box().contains(where):
            self.dismiss()
            self.acted.emit(self.about)
        elif self._close_box().contains(where):
            self.dismiss()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(self._there.value)
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(blend(theme.HAIRLINE, theme.ACCENT, 0.35), 1))
        p.setBrush(QColor(theme.PANEL))
        p.drawRoundedRect(box, 14, 14)
        if self.art:
            icons.paint_art(p, self.art, QRectF(16, 18, 30, 30))
        p.setFont(font(13, QFont.Weight.DemiBold))
        p.setPen(colour(theme.TEXT, 0.95))
        room = WIDTH - 62 - 40
        p.drawText(QRectF(60, 14, room, 20), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   p.fontMetrics().elidedText(self.title, Qt.TextElideMode.ElideRight, room))
        p.setFont(font(12))
        p.setPen(colour(theme.TEXT, 0.62))
        p.drawText(QRectF(60, 36, room, 18), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   p.fontMetrics().elidedText(self.body, Qt.TextElideMode.ElideRight, room))
        icons.paint(p, "close", self._close_box().adjusted(5, 5, -5, -5), colour(theme.TEXT, 0.5), weight=2.0)
        if self.action:
            action = self._action_box()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(colour(theme.ACCENT, 0.18 + 0.08 * self._hover.value))
            p.drawRoundedRect(action, 8, 8)
            p.setFont(font(12, QFont.Weight.DemiBold))
            p.setPen(colour(theme.TEXT, 0.95))
            p.drawText(action, Qt.AlignmentFlag.AlignCenter, self.action)

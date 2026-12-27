"""A pane that scrolls what it holds, when there is more of it than fits.

Both of the shell's side panels are these. The scrollbar is a thin line at the pane's edge that is
only there while the pointer is over the pane (or the pane is moving), and only when there is
something to scroll; it can be dragged, and the wheel glides rather than jumps.
"""

from PyQt6.QtCore import QEasingCurve, QEvent, QRect, QRectF, Qt, QTimer, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import QWidget

from bluaos import theme
from bluaos.shell.cards import Glide, colour

BAR_WIDTH = 10          # the strip the bar lives in
THUMB = 4               # how thick the bar is drawn (a little thicker under the pointer)
THUMB_MIN = 28
WHEEL_STEP = 72         # px for one notch of the wheel
GLIDE_MS = 170
LINGER_MS = 900         # how long the bar stays after the pane stops moving, when the pointer is elsewhere


class _Bar(QWidget):
    """The scrollbar itself. It belongs to the pane and is drawn over what the pane holds."""

    def __init__(self, pane: "ScrollPane"):
        super().__init__(pane)
        self._pane = pane
        self._show = Glide(self, 160)
        self._hover = Glide(self, 120)
        self._grab: tuple[int, int] | None = None    # (where the pointer went down, the offset then)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.hide()

    def strength(self) -> float:
        return self._show.value

    def reveal(self, shown: bool) -> None:
        self._show.to(1.0 if shown else 0.0)

    def thumb(self) -> QRectF:
        pane = self._pane
        total, view = pane.content_height(), pane.height()
        if total <= view or view <= 0:
            return QRectF()
        track = self.height() - 8
        length = max(track * view / total, THUMB_MIN)
        top = 4 + (track - length) * pane.offset() / max(total - view, 1)
        thick = THUMB + 2 * self._hover.value
        return QRectF(self.width() - 3 - thick, top, thick, length)

    def enterEvent(self, event) -> None:
        self._hover.to(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        if self._grab is None:
            self._hover.to(0.0)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        thumb = self.thumb()
        y = event.position().y()
        if thumb.top() <= y <= thumb.bottom():
            self._grab = (round(event.globalPosition().y()), self._pane.offset())
        else:                                            # on the track: a page towards the pointer
            self._pane.scroll_by(self._pane.height() * (0.9 if y > thumb.bottom() else -0.9))

    def mouseMoveEvent(self, event) -> None:
        if self._grab is None:
            return
        pane = self._pane
        start_y, start_offset = self._grab
        track = self.height() - 8 - self.thumb().height()
        if track > 0:
            moved = (event.globalPosition().y() - start_y) * pane.max_offset() / track
            pane.scroll_to(start_offset + moved, now=True)

    def mouseReleaseEvent(self, event) -> None:
        self._grab = None
        if not self.underMouse():
            self._hover.to(0.0)

    def paintEvent(self, event) -> None:
        thumb = self.thumb()
        if thumb.isEmpty() or self._show.value <= 0.01:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(colour(theme.TEXT, (0.22 + 0.22 * self._hover.value) * self._show.value))
        p.drawRoundedRect(thumb, thumb.width() / 2, thumb.width() / 2)


class ScrollPane(QWidget):
    """Shows `content` at the pane's width, and lets it be scrolled when it is taller than the pane.
    A shorter content is stretched to the pane's height, so a layout inside it can share the room out."""

    scrolled = pyqtSignal(int)

    def __init__(self, content: QWidget, parent: QWidget | None = None):
        super().__init__(parent)
        self.content = content
        content.setParent(self)
        content.installEventFilter(self)
        self._offset = 0.0
        self._target = 0.0
        self._glide = QVariantAnimation(self)
        self._glide.setDuration(GLIDE_MS)
        self._glide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._glide.valueChanged.connect(lambda value: self._set_offset(float(value)))
        self._bar = _Bar(self)
        self._inside = False
        self._linger = QTimer(self)
        self._linger.setSingleShot(True)
        self._linger.setInterval(LINGER_MS)
        self._linger.timeout.connect(self._settle_bar)
        self.refit()

    # --- how much there is, and where it is ---------------------------------------------------------

    def content_height(self) -> int:
        """How tall the content has to be: what it needs, or the pane's height if that is more."""
        hint = self.content.minimumSizeHint().height() if self.content.layout() is not None else 0
        return max(hint, self.content.minimumHeight(), self.height())

    def max_offset(self) -> int:
        return max(self.content_height() - self.height(), 0)

    def offset(self) -> int:
        return round(self._offset)

    def overflows(self) -> bool:
        return self.max_offset() > 0

    def bar(self) -> _Bar:
        return self._bar

    # --- moving it ----------------------------------------------------------------------------------

    def scroll_to(self, offset: float, now: bool = False) -> None:
        self._target = min(max(float(offset), 0.0), float(self.max_offset()))
        self._glide.stop()
        if now or not self.isVisible():
            self._set_offset(self._target)
            return
        self._glide.setStartValue(self._offset)
        self._glide.setEndValue(self._target)
        self._glide.start()

    def scroll_by(self, delta: float) -> None:
        self.scroll_to(self._target + delta)

    def ensure_visible(self, top: int, bottom: int) -> None:
        """Scroll just far enough that the content's rows from `top` to `bottom` can be seen."""
        if top < self._target:
            self.scroll_to(top)
        elif bottom > self._target + self.height():
            self.scroll_to(bottom - self.height())

    def _set_offset(self, offset: float) -> None:
        offset = min(max(offset, 0.0), float(self.max_offset()))
        moved = round(offset) != round(self._offset)
        self._offset = offset
        self.content.move(0, -round(offset))
        self._bar.update()
        if moved:
            self._bar.reveal(True)
            self._linger.start()
            self.scrolled.emit(round(offset))

    def refit(self) -> None:
        """The pane or what it holds changed size: lay the content out again and keep the offset legal."""
        height = self.content_height()
        self._offset = min(self._offset, float(max(height - self.height(), 0)))
        self._target = min(self._target, float(max(height - self.height(), 0)))
        self.content.setGeometry(0, -round(self._offset), self.width(), height)
        self._bar.setGeometry(QRect(self.width() - BAR_WIDTH, 0, BAR_WIDTH, self.height()))
        self._bar.setVisible(height > self.height())
        self._bar.raise_()
        self._bar.update()

    def _settle_bar(self) -> None:
        self._bar.reveal(self._inside and self.overflows())

    # --- events -------------------------------------------------------------------------------------

    def eventFilter(self, obj, event) -> bool:
        # Asked once more while the pane is being taken apart, it has nothing left to name: that is not an error.
        if obj is getattr(self, "content", None) and event.type() == QEvent.Type.LayoutRequest:
            self.refit()       # something inside wants a different height
        return False

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.refit()

    def wheelEvent(self, event) -> None:
        if not self.overflows():
            event.ignore()
            return
        pixels = event.pixelDelta().y()
        delta = -pixels if pixels else -event.angleDelta().y() / 120.0 * WHEEL_STEP
        self.scroll_by(delta)
        event.accept()

    def enterEvent(self, event) -> None:
        self._inside = True
        self._bar.reveal(self.overflows())
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._inside = False
        if not self._linger.isActive():
            self._bar.reveal(False)
        super().leaveEvent(event)

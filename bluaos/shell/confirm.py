"""A question put over the whole shell: the screen dims and a card asks, with two answers.

Used before the machine is put to sleep, switched off or restarted. The safe answer is the one that
has the keyboard, so Enter never confirms by accident; Escape cancels. `tell()` is the same card
with one button, for saying that something did not work.
"""

from PyQt6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QTextOption
from PyQt6.QtWidgets import QAbstractButton, QWidget

from bluaos import icons, theme
from bluaos.shell.cards import Glide, blend, colour, font

CARD_WIDTH = 420
PAD = 28
BUTTON_HEIGHT = 38
APPEAR_MS = 180


class DialogButton(QAbstractButton):
    """`primary` is the answer that does the thing; the other one leaves things as they are."""

    def __init__(self, parent: QWidget, primary: bool = False):
        super().__init__(parent)
        self.primary = primary
        self.danger = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedHeight(BUTTON_HEIGHT)
        self._hover = Glide(self, 120)

    def enterEvent(self, event) -> None:
        self._hover.to(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover.to(0.0)
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover = self._hover.value
        box = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        if self.primary:      # the design's primary button (its danger one for what cannot be undone)
            fill, lit, edge = ("#381322", "#4A1A2D", "#A8324C") if self.danger else ("#0A63B4", "#147CD3", "#199EFF")
            p.setPen(QPen(QColor(edge), 1))
            p.setBrush(blend(fill, lit, hover - (0.5 if self.isDown() else 0.0)))
            ink = QColor("#FF9CAD") if self.danger else QColor("#FFFFFF")
        else:                 # and its soft button
            p.setPen(QPen(QColor("#1F638D"), 1))
            p.setBrush(blend("#0B2740", "#113D5B", hover - (0.5 if self.isDown() else 0.0)))
            ink = QColor(theme.TEXT)
        p.drawRoundedRect(box, 8, 8)
        if self.hasFocus():
            p.setPen(QPen(QColor(theme.ACCENT), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75), 9.5, 9.5)
        p.setFont(font(13, QFont.Weight.DemiBold))
        p.setPen(ink)
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())


class ConfirmDialog(QWidget):
    confirmed = pyqtSignal(str)   # the subject that was asked about
    cancelled = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.subject = ""
        self.icon_name = "info"
        self.title = ""
        self.body = ""
        self.danger = False
        self._shown = 0.0             # 0 away .. 1 fully there
        self.cancel_button = DialogButton(self)
        self.confirm_button = DialogButton(self, primary=True)
        self.cancel_button.clicked.connect(self.cancel)
        self.confirm_button.clicked.connect(self.confirm)
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(APPEAR_MS)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self._set_shown)
        self._animation.finished.connect(self._settled)
        self.hide()
        if parent is not None:
            parent.installEventFilter(self)
            self.setGeometry(parent.rect())

    # --- asking -------------------------------------------------------------------------

    def ask(self, subject: str, icon: str, title: str, body: str, confirm: str, cancel: str, danger: bool = False) -> None:
        self.subject, self.icon_name, self.title, self.body, self.danger = subject, icon, title, body, danger
        self.confirm_button.setText(confirm)
        self.confirm_button.danger = danger
        self.confirm_button.show()
        self.cancel_button.setText(cancel)
        self._open()

    def tell(self, icon: str, title: str, body: str, dismiss: str) -> None:
        """Say something that needs no decision: one button, which puts it away."""
        self.subject, self.icon_name, self.title, self.body, self.danger = "", icon, title, body, False
        self.confirm_button.hide()
        self.cancel_button.setText(dismiss)
        self._open()

    def is_open(self) -> bool:
        return self.isVisible() and self._animation.endValue() != 0.0

    def _open(self) -> None:
        if self.parentWidget() is not None:
            self.setGeometry(self.parentWidget().rect())
        self._layout()
        self.show()
        self.raise_()
        self.cancel_button.setFocus()     # the answer that changes nothing has the keyboard
        self._glide(1.0)

    def _glide(self, target: float) -> None:
        self._animation.stop()
        self._animation.setStartValue(self._shown)
        self._animation.setEndValue(target)
        self._animation.start()

    def _set_shown(self, value) -> None:
        self._shown = float(value)
        self._layout()
        self.update()

    def _settled(self) -> None:
        if self._animation.endValue() == 0.0:
            self.hide()

    def confirm(self) -> None:
        if not self.is_open() or not self.confirm_button.isVisible():
            return
        subject = self.subject
        self._glide(0.0)
        self.confirmed.emit(subject)

    def cancel(self) -> None:
        if not self.is_open():
            return
        subject = self.subject
        self._glide(0.0)
        self.cancelled.emit(subject)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.cancel()
        event.accept()                 # nothing beneath the question hears a key

    def mousePressEvent(self, event) -> None:
        if not self.card().contains(event.position()):
            self.cancel()              # a click on the dimmed screen is "never mind"

    def eventFilter(self, obj, event) -> bool:
        if obj is self.parentWidget() and event.type() == event.Type.Resize:
            self.setGeometry(self.parentWidget().rect())
            self._layout()
        return False

    # --- the card ---------------------------------------------------------------------------

    def _body_height(self) -> float:
        metrics = QFontMetricsF(font(13))
        box = metrics.boundingRect(QRectF(0, 0, CARD_WIDTH - 2 * PAD, 1000), int(Qt.TextFlag.TextWordWrap), self.body)
        return box.height()

    def card(self) -> QRectF:
        height = PAD + 44 + 16 + 24 + 8 + self._body_height() + 24 + BUTTON_HEIGHT + PAD
        width = min(CARD_WIDTH, self.width() - 32)
        rise = (1.0 - self._shown) * 14
        return QRectF((self.width() - width) / 2, (self.height() - height) / 2 + rise, width, height)

    def _layout(self) -> None:
        card = self.card()
        y = int(card.bottom() - PAD - BUTTON_HEIGHT)
        if not self.confirm_button.isHidden():
            half = int((card.width() - 2 * PAD - 12) / 2)
            self.cancel_button.setGeometry(int(card.left() + PAD), y, half, BUTTON_HEIGHT)
            self.confirm_button.setGeometry(int(card.right() - PAD - half), y, half, BUTTON_HEIGHT)
        else:
            self.cancel_button.setGeometry(int(card.left() + PAD), y, int(card.width() - 2 * PAD), BUTTON_HEIGHT)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._layout()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        shown = self._shown
        p.fillRect(self.rect(), colour("#000000", 0.58 * shown))
        card = self.card()
        p.setOpacity(shown)
        for i in range(1, 19):          # the card's shadow on the dimmed screen
            p.setPen(QPen(colour("#000000", 0.05 * (1 - i / 19) ** 2), 1.6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(card.adjusted(-i, -i + 4, i, i + 4), 18 + i, 18 + i)
        p.setPen(QPen(QColor("#22618E"), 1))
        p.setBrush(QColor(theme.PANEL))
        p.drawRoundedRect(card.adjusted(0.5, 0.5, -0.5, -0.5), 18, 18)

        badge = QRectF(card.left() + PAD, card.top() + PAD, 44, 44)
        tone = theme.DANGER if self.danger else theme.ACCENT_SOFT
        p.setPen(QPen(QColor("#6B2A3B") if self.danger else QColor("#1F5A86"), 1))
        p.setBrush(QColor("#2A1320") if self.danger else QColor("#0F3A5E"))
        p.drawEllipse(badge.adjusted(0.5, 0.5, -0.5, -0.5))
        icons.paint(p, self.icon_name, badge.adjusted(11, 11, -11, -11), QColor(tone))

        p.setPen(QColor(theme.TEXT))
        p.setFont(font(17, QFont.Weight.DemiBold))
        top = badge.bottom() + 16
        p.drawText(QRectF(card.left() + PAD, top, card.width() - 2 * PAD, 24),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.title)
        p.setPen(colour(theme.TEXT, 0.68))
        p.setFont(font(13))
        wrap = QTextOption(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        wrap.setWrapMode(QTextOption.WrapMode.WordWrap)
        p.drawText(QRectF(QPointF(card.left() + PAD, top + 32), QPointF(card.right() - PAD, card.bottom() - PAD - BUTTON_HEIGHT - 8)),
                   self.body, wrap)

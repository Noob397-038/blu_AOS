"""The notifications panel: what the bell opens.

Every notification waiting is listed, newest first. Each one stays until it is acted on: reading
it does nothing to it. What can be done is on the notification itself, as buttons, and doing it
clears it: approve or decline a request, open the app it is about, or say "got it". One that
leads somewhere can also simply be pressed. There is no way to sweep the list clean without
dealing with what is in it. What the rules are is bluaos.notifications' business; this shows them.
"""

from datetime import datetime, timezone

from PyQt6.QtCore import QEasingCurve, QRect, QRectF, Qt, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PyQt6.QtWidgets import QWidget

from bluaos import i18n, icons, theme
from bluaos.shell.cards import Glide, blend, colour, font
from bluaos.shell.flyout import INSET, Caption, Flyout
from bluaos.shell.scroll import ScrollPane
from bluaos.shell.sidebar import APP_ICONS

WIDTH = 408
PAD = 12
HEAD = 40
CARD_GAP = 8
CARD_PAD = 14
ICON = 32
BUTTON_HEIGHT = 30
EMPTY_HEIGHT = 236
SETTLE_MS = 190
SOURCE_ICONS = {"approvals": "user", "tasks": "ok", "system": "info", "security": "shield"}


def when_text(when_iso: str, language: str, now: datetime | None = None) -> str:
    """How long ago, in words: "20 min ago", "Yesterday"."""
    try:
        when = datetime.fromisoformat(when_iso)
    except ValueError:
        return ""
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    seconds = ((now or datetime.now(timezone.utc)) - when).total_seconds()
    tr = lambda key, n=0: i18n.digits(i18n.tr(f"notifications.when.{key}", language).format(n=n), language)   # noqa: E731
    if seconds < 60:
        return tr("now")
    if seconds < 3600:
        return tr("minutes", int(seconds // 60))
    if seconds < 86400:
        return tr("hours", int(seconds // 3600))
    if seconds < 2 * 86400:
        return tr("yesterday")
    return tr("days", int(seconds // 86400))


def action_text(action: str, row: dict, language: str) -> str:
    text = i18n.tr(f"notifications.action.{action}", language)
    if action == "open":
        return text.format(app=i18n.tr(f"app.{row.get('target')}", language))
    return text


class ActionButton(QWidget):
    """One thing that can be done with a notification."""

    pressed = pyqtSignal(str)

    def __init__(self, action: str, text: str, parent: QWidget, primary: bool = False):
        super().__init__(parent)
        self.action = action
        self.text = text
        self.primary = primary
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(text)
        self._hover = Glide(self, 120)
        self._press = Glide(self, 80)
        self.setFixedSize(QFontMetrics(font(12, QFont.Weight.DemiBold)).horizontalAdvance(text) + 28, BUTTON_HEIGHT)

    def enterEvent(self, event) -> None:
        self._hover.to(1.0)

    def leaveEvent(self, event) -> None:
        self._hover.to(0.0)
        self._press.to(0.0)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press.to(1.0)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._press.to(0.0)
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.pressed.emit(self.action)
        event.accept()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover, press = self._hover.value, self._press.value
        box = QRectF(self.rect()).adjusted(0.5, 0.5 + press, -0.5, -0.5 + press)
        if self.primary:      # the main thing: the design's primary button
            p.setPen(QPen(QColor("#199EFF"), 1))
            p.setBrush(blend("#0A63B4", "#147CD3", hover - 0.4 * press))
            p.drawRoundedRect(box, 7, 7)
            p.setPen(QColor("#FFFFFF"))
        else:                 # and its soft one
            p.setPen(QPen(QColor("#1F638D"), 1))
            p.setBrush(blend("#0B2740", "#113D5B", hover - 0.4 * press))
            p.drawRoundedRect(box, 7, 7)
            p.setPen(colour(theme.TEXT, 0.88 + 0.12 * hover))
        p.setFont(font(12, QFont.Weight.DemiBold))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, self.text)


class NotificationCard(QWidget):
    acted = pyqtSignal(str, str)     # (the notification, what was done)

    def __init__(self, row: dict, language: str, parent: QWidget, width: int, now: datetime | None = None):
        super().__init__(parent)
        self.row = row
        self.notification_id = row["id"]
        self.pressable = bool(row.get("press"))
        self.source = i18n.tr(f"notifications.source.{row['source']}", language)
        self.when = when_text(row["when"], language, now)
        self.title, self.body_text = row["title"], row["body"]
        self._hover = Glide(self, 130)
        self._press = Glide(self, 90)
        self.setAccessibleName(f"{self.source}: {self.title}")
        if self.pressable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip(action_text(row["press"], row, language))
        self.buttons = [ActionButton(action, action_text(action, row, language), self, primary=index == 0)
                        for index, action in enumerate(row["actions"])]
        for button in self.buttons:
            button.pressed.connect(lambda action: self.acted.emit(self.notification_id, action))

        # Lay it out for this width, once: where the words wrap decides how tall it is.
        self._text_left = CARD_PAD + ICON + 12
        room = width - self._text_left - CARD_PAD
        wrap = int(Qt.TextFlag.TextWordWrap)
        self._title_font, self._body_font = font(14, QFont.Weight.DemiBold), font(13)
        title_h = QFontMetrics(self._title_font).boundingRect(QRect(0, 0, room, 2000), wrap, self.title).height()
        body_h = QFontMetrics(self._body_font).boundingRect(QRect(0, 0, room, 2000), wrap, self.body_text).height()
        self._title_box = QRectF(self._text_left, CARD_PAD + 18, room, title_h)
        self._body_box = QRectF(self._text_left, self._title_box.bottom() + 3, room, body_h)
        y = round(self._body_box.bottom()) + 12
        x = self._text_left
        for button in self.buttons:
            button.move(x, y)
            x += button.width() + 8
        self.setFixedSize(width, y + BUTTON_HEIGHT + CARD_PAD)

    def labels(self) -> list[str]:
        return [button.text for button in self.buttons]

    def enterEvent(self, event) -> None:
        self._hover.to(1.0)

    def leaveEvent(self, event) -> None:
        self._hover.to(0.0)
        self._press.to(0.0)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.pressable:
            self._press.to(1.0)

    def mouseReleaseEvent(self, event) -> None:
        self._press.to(0.0)
        if event.button() == Qt.MouseButton.LeftButton and self.pressable and self.rect().contains(event.position().toPoint()):
            self.acted.emit(self.notification_id, self.row["press"])

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover = self._hover.value * (1.0 if self.pressable else 0.35)
        press = self._press.value
        security = self.row["source"] == "security"
        p.setPen(QPen(blend(theme.HAIRLINE, theme.TEXT, 0.06 + 0.20 * hover), 1))
        p.setBrush(blend(theme.BACKGROUND, theme.SURFACE, 0.30 + 0.5 * hover - 0.2 * press))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 13, 13)
        # What it is about: the app it leads to, or what kind of thing it is.
        # The design's Lucide icon in a disc: the app it leads to, or what kind of thing it is; security's in red.
        icon_box = QRectF(CARD_PAD, CARD_PAD + 2, ICON, ICON)
        target = self.row.get("target")
        glyph = APP_ICONS.get(target) if target in APP_ICONS else SOURCE_ICONS.get(self.row["source"], "info")
        tone = QColor(theme.DANGER) if security else QColor(theme.ACCENT_SOFT)
        p.setPen(QPen(QColor("#6B2A3B") if security else QColor("#1F5A86"), 1))
        p.setBrush(QColor("#2A1320") if security else QColor("#0F3A5E"))
        p.drawEllipse(icon_box.adjusted(0.5, 0.5, -0.5, -0.5))
        icons.paint(p, glyph if glyph in icons.ICONS else "info", icon_box.adjusted(8, 8, -8, -8), tone)
        p.setFont(font(11, QFont.Weight.DemiBold, 0.9))
        p.setPen(colour(theme.DANGER, 0.95) if security else QColor("#75A8CC"))        # the design's kicker blue
        line = QRectF(self._text_left, CARD_PAD - 1, self.width() - self._text_left - CARD_PAD, 16)
        p.drawText(line, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.source.upper())
        p.setFont(font(11))
        p.setPen(QColor(theme.TEXT_3))
        p.drawText(line, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self.when)
        wrap = int(Qt.TextFlag.TextWordWrap) | int(Qt.AlignmentFlag.AlignLeft) | int(Qt.AlignmentFlag.AlignTop)
        p.setFont(self._title_font)
        p.setPen(QColor(theme.TEXT))
        p.drawText(self._title_box, wrap, self.title)
        p.setFont(self._body_font)
        p.setPen(QColor(theme.TEXT_2))
        p.drawText(self._body_box, wrap, self.body_text)


class _Empty(QWidget):
    """Nothing waiting: said plainly, with room around it."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.title = self.hint = ""

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        icons.paint_art(p, "notifications", QRectF((self.width() - 52) / 2, 38, 52, 52), 0.55)
        p.setFont(font(15, QFont.Weight.DemiBold))
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(24, 106, self.width() - 48, 24), Qt.AlignmentFlag.AlignCenter, self.title)
        p.setFont(font(13))
        p.setPen(QColor(theme.TEXT_2))
        p.drawText(QRectF(36, 134, self.width() - 72, 60),
                   int(Qt.AlignmentFlag.AlignHCenter) | int(Qt.AlignmentFlag.AlignTop) | int(Qt.TextFlag.TextWordWrap), self.hint)


class NotificationPanel(Flyout):
    acted = pyqtSignal(str, str)     # (the notification, the action): the shell does it and shows what is left

    def __init__(self, parent: QWidget, animate: bool = True):
        super().__init__(parent, animate)
        self.language = i18n.DEFAULT_LANGUAGE
        self.caption = Caption(self.body)
        self.count = Caption(self.body, align=Qt.AlignmentFlag.AlignRight)
        self.list = QWidget()
        self.scroll = ScrollPane(self.list, self.body)
        self.empty = _Empty(self.body)
        self.cards: list[NotificationCard] = []
        self.limit = 900                      # how tall the panel may be (the shell says, from the room it has)
        self._from: dict[QWidget, int] = {}
        self._to: dict[QWidget, int] = {}
        self._settle = QVariantAnimation(self)
        self._settle.setDuration(SETTLE_MS)
        self._settle.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._settle.setStartValue(0.0)
        self._settle.setEndValue(1.0)
        self._settle.valueChanged.connect(self._step)

    def labels(self) -> list[str]:
        return [card.title for card in self.cards]

    def card(self, notification_id: str) -> NotificationCard | None:
        return next((c for c in self.cards if c.notification_id == notification_id), None)

    def show_snapshot(self, snapshot: dict, language: str, now: datetime | None = None) -> None:
        """Show what NotificationService.snapshot() gives. Cards that are still there keep their place
        and glide up into the room left by any that have gone."""
        self.language = language
        inner = WIDTH - 2 * INSET
        left = PAD - INSET
        width = inner - 2 * left
        before = {card.notification_id: card.y() for card in self.cards}
        for card in self.cards:
            card.setParent(None)
            card.deleteLater()
        self.cards = []
        y = 0
        self._to, self._from = {}, {}
        for row in snapshot["items"]:
            card = NotificationCard(row, language, self.list, width, now)
            card.acted.connect(self.acted)
            self._to[card] = y
            self._from[card] = before.get(card.notification_id, y)
            card.move(0, self._from[card])
            card.show()
            self.cards.append(card)
            y += card.height() + CARD_GAP
        content = max(y - CARD_GAP, 0)
        self.list.setMinimumHeight(content)

        waiting = snapshot.get("count", len(self.cards))
        self.caption.set_text(i18n.tr("notifications.title", language))
        self.count.set_text("" if not waiting else i18n.tr(
            "notifications.count.one" if waiting == 1 else "notifications.count.many", language).format(n=waiting))
        self.empty.title = i18n.tr("notifications.empty", language)
        self.empty.hint = i18n.tr("notifications.empty.hint", language)
        self.empty.setVisible(not self.cards)
        self.scroll.setVisible(bool(self.cards))

        room = max(self.limit - 2 * INSET - HEAD - PAD, 160)
        shown = min(content, room) if self.cards else EMPTY_HEIGHT
        self.set_panel_size(WIDTH, HEAD + shown + PAD + 2 * INSET - (INSET if self.cards else 0))
        self.caption.setGeometry(left + 2, 4, 200, HEAD - 8)
        self.count.setGeometry(inner - left - 162, 4, 160, HEAD - 8)
        self.scroll.setGeometry(left, HEAD, width, shown)
        self.empty.setGeometry(0, HEAD - 8, inner, EMPTY_HEIGHT)
        self.scroll.refit()
        self._settle.stop()
        if self.animate and self.isVisible() and any(self._from[c] != self._to[c] for c in self.cards):
            self._settle.start()
        else:
            self._step(1.0)

    def _step(self, value) -> None:
        k = float(value)
        for card, end in self._to.items():
            start = self._from.get(card, end)
            card.move(0, round(start + (end - start) * k))


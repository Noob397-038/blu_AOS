"""What a key on the keyboard just changed, said on the screen for a moment.

A volume, mute or brightness key has no window of its own: the level moves, and this is where the
user sees it move. A small plate near the foot of the screen, with the control's icon, how far up
it is, and the figure; it goes by itself. It takes no clicks and no keys. The key that changes the
keyboard's layout is said here too: which layout it is now.
"""

from PyQt6.QtCore import QRectF, Qt, QTimer
from PyQt6.QtGui import QFont, QPainter, QPen
from PyQt6.QtWidgets import QWidget

from bluaos import icons, theme
from bluaos.shell.cards import Glide, blend, colour, font
from bluaos.shell.quick_panel import state_text

WIDTH, HEIGHT = 320, 56
FOOT = 72               # how far above the foot of the screen it sits
STAY_MS = 1400


class LevelHint(QWidget):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.resize(WIDTH, HEIGHT)
        self.control_id = ""
        self.art = ""
        self.text = ""
        self.level: float | None = None
        self.on = True
        self.badge = ""                  # a layout's short name, in place of an icon
        self._there = Glide(self, 160, moved=self._faded)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(STAY_MS)
        self._timer.timeout.connect(lambda: self._there.to(0.0))
        self.hide()

    def show_control(self, control: dict, language: str) -> None:
        """Show a control as bluaos.controls.ControlsService.snapshot() gives it."""
        self.control_id, self.badge = control["id"], ""
        self.art = control.get("mark") if control.get("missing") and control.get("mark") else control["id"]
        self.text = state_text(control, language)
        self.level = control.get("level") if control.get("level") is not None and not control.get("missing") else None
        self.on = bool(control["on"])
        self._come_up()

    def show_layout(self, keyboard: dict) -> None:
        """Show the layout the keyboard is in now, as bluaos.keyboard.KeyboardService.snapshot() gives it."""
        self.control_id, self.art, self.badge = "keyboard", "", keyboard["short"]
        native, name = keyboard["native"], keyboard["name"]
        self.text = native if native == name else f"{native}  ·  {name}"
        self.level, self.on = None, True
        self._come_up()

    def show_note(self, badge: str, text: str, stay_ms: int = STAY_MS) -> None:
        """Say something a key just changed, or that a key does, with no level and no icon: a short mark (the key), and
        what it means. It stays `stay_ms`."""
        self.control_id, self.art, self.badge, self.text = "note", "", badge, text
        self.level, self.on = None, True
        self._timer.setInterval(stay_ms)
        self._come_up()
        self._timer.setInterval(STAY_MS)

    def _come_up(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.move((parent.width() - WIDTH) // 2, parent.height() - HEIGHT - FOOT)
        self.show()
        self.raise_()
        self._there.to(1.0)
        self._timer.start()
        self.update()

    def _faded(self) -> None:
        if self._there.value <= 0.01 and self._there.target == 0.0:
            self.hide()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(self._there.value)
        p.setPen(QPen(blend(theme.HAIRLINE, theme.TEXT, 0.12), 1))
        p.setBrush(colour(theme.PANEL, 0.97))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 16, 16)
        p.setFont(font(13, QFont.Weight.DemiBold))
        if self.badge:
            tag = QRectF(12, (HEIGHT - 28) / 2, 36, 28)
            p.setPen(QPen(blend(theme.HAIRLINE, theme.TEXT, 0.3), 1))
            p.setBrush(colour(theme.SURFACE, 1.0))
            p.drawRoundedRect(tag, 8, 8)
            p.setPen(colour(theme.TEXT, 0.92))
            p.drawText(tag, Qt.AlignmentFlag.AlignCenter, self.badge)
        else:
            icons.paint_art(p, self.art, QRectF(16, (HEIGHT - 26) / 2, 26, 26), 1.0 if self.on or self.art != self.control_id else 0.5)
        p.setPen(colour(theme.TEXT, 0.92))
        if self.level is None:                   # nothing to measure: say what it is doing
            p.drawText(QRectF(54, 0, WIDTH - 70, HEIGHT), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text)
            return
        track = QRectF(54, HEIGHT / 2 - 3, WIDTH - 54 - 78, 6)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(blend(theme.SURFACE, theme.TEXT, 0.10))
        p.drawRoundedRect(track, 3, 3)
        tone = icons.tone(self.control_id)
        p.setBrush(blend(blend(theme.SURFACE, theme.TEXT, 0.4).name(), tone, 1.0 if self.on else 0.0))
        p.drawRoundedRect(QRectF(track.left(), track.top(), track.width() * min(max(self.level, 0.0), 1.0), track.height()), 3, 3)
        p.setPen(colour(theme.TEXT, 0.92))
        p.drawText(QRectF(WIDTH - 70, 0, 54, HEIGHT), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self.text)

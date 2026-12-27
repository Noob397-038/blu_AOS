"""The top bar, as the design package has it (screens/1920x1080/dashboard.png, src/styles.css .topbar):

    [ search apps and settings  Ctrl K ] [▦] [🔔] [⚙]            [📅 Wed, 21 Oct 2026] [09:06 AM] [↓↑ net] [🌡] [fan] [⚡] [status] [EN]

On the left, the search (Ctrl+K: apps and Settings' sections, found as they are typed), the launcher (every
app), the bell (what is waiting, with its count) and Settings. On the right, the date and the time (either
opens the calendar), then what the machine is doing that the design shows: the network's speed, the
processor's temperature, a fan's speed and the power drawn from the battery. Each of those is there only
when the machine can say it (bluaos/sensors.py): a laptop with no fan sensor shows no fan. Then the
microphone (one press turns it on or off: lit, and marked with a warm light, while it is on; not there on a
machine with none), the status chip, the way a phone's status area is (an icon while its control is on and
has something to say; pressing it opens quick settings), and the keyboard's layout.

Every size is the design's at 1920 x 1080 times `scale`, which the shell sets for the screen it is on.
"""

from PyQt6.QtCore import QEvent, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QKeySequence, QPainter, QPen, QRadialGradient, QShortcut
from PyQt6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton, QWidget

from bluaos import i18n, icons, theme
from bluaos.controls import STATUS
from bluaos.shell.cards import Glide, blend, colour, font

HEIGHT = 70
STATUS_ICON = 17
STATUS_GAP = 10
BATTERY_WIDTH = 64        # the battery and its percentage
# The status area's line icons (bluaos/icons.py, Lucide), for what each control is.
STATUS_ICONS = {"wifi": "wifi", "wired": "wired", "bluetooth": "bluetooth", "sound": "sound", "microphone": "voice",
                "microphone-muted": "mic-off", "microphone-none": "mic-off", "airplane": "airplane",
                "brightness": "brightness", "cellular": "cellular"}


def chip_face(p: QPainter, rect: QRectF, hover: float, lit: bool = False, scale: float = 1.0) -> None:
    """A chip or a square button as the design draws them: navy, a blue edge, both brighter under the pointer."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    on = max(hover, 1.0 if lit else 0.0)
    p.setPen(QPen(blend("#1A3852", "#238CD4", on), 1))
    p.setBrush(blend("#071A2A", "#103451", on))
    p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 8 * scale, 8 * scale)


class Chip(QPushButton):
    """One of the top bar's chips: an icon, and a line or two beside it ("09:06 AM" over "LOCAL TIME")."""

    def __init__(self, icon: str = "", parent: QWidget | None = None, size: float = 12,
                 weight: QFont.Weight = QFont.Weight.DemiBold):
        super().__init__(parent)
        self.icon = icon
        self.main = ""
        self.under = ""
        self.text_size, self.text_weight = size, weight     # the main line's type: the date plain, the time large and bold
        self.lit = False
        self.scale = 1.0
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)             # Tab reaches it; Space or Enter presses it
        self._hover = Glide(self, 140)
        self._fit()

    def set_text(self, main: str, under: str = "") -> None:
        if (main, under) != (self.main, self.under):
            self.main, self.under = main, under
            self.setAccessibleName(f"{main} {under}".strip())
            self._fit()
            self.update()

    def set_scale(self, scale: float) -> None:
        self.scale = scale
        self._fit()

    def _fit(self) -> None:
        s = self.scale
        width = font(round(self.text_size * s), self.text_weight)
        text = max(QFontMetricsF(width).horizontalAdvance(self.main),
                   QFontMetricsF(font(round(10 * s))).horizontalAdvance(self.under.upper()) if self.under else 0)
        room = (11 + (18 + 7 if self.icon else 0) + 11) * s + text
        self.setFixedSize(int(room + 1), int(43 * s))

    def set_lit(self, lit: bool) -> None:
        self.lit = lit
        self.update()

    def enterEvent(self, event) -> None:
        self._hover.to(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover.to(0.0)
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        s = self.scale
        chip_face(p, QRectF(self.rect()), self._hover.value, self.lit, s)
        x = 11 * s
        if self.icon:
            icons.paint(p, self.icon, QRectF(x, (self.height() - 18 * s) / 2, 18 * s, 18 * s), QColor(theme.ACCENT_SOFT))
            x += 25 * s
        room = QRectF(x, 0, self.width() - x - 9 * s, self.height())
        if self.under:
            p.setFont(font(round(self.text_size * s), self.text_weight))
            p.setPen(QColor("#CBDCEC"))
            p.drawText(QRectF(room.left(), room.top(), room.width(), self.height() / 2 + 1 * s),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, self.main)
            p.setFont(font(round(10 * s)))
            p.setPen(QColor(theme.TEXT_3))
            p.drawText(QRectF(room.left(), self.height() / 2 + 1 * s, room.width(), self.height() / 2),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, self.under)
        else:
            p.setFont(font(round(self.text_size * s), self.text_weight))
            p.setPen(QColor("#CBDCEC"))
            p.drawText(room, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.main)


class SquareButton(QPushButton):
    """The design's icon button: 43 x 43, one icon."""

    def __init__(self, icon: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.icon = icon
        self.lit = False
        self.scale = 1.0
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)             # Tab reaches it; Space or Enter presses it
        self._hover = Glide(self, 140)
        self.set_scale(1.0)

    def set_scale(self, scale: float) -> None:
        self.scale = scale
        self.setFixedSize(int(43 * scale), int(43 * scale))

    def set_lit(self, lit: bool) -> None:
        self.lit = lit
        self.update()

    def enterEvent(self, event) -> None:
        self._hover.to(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover.to(0.0)
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        s = self.scale
        chip_face(p, QRectF(self.rect()), self._hover.value, self.lit, s)
        side = 18 * s
        icons.paint(p, self.icon, QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side),
                    QColor("#CBDCEC"))


class NotificationButton(SquareButton):
    """The bell, with how many notifications are waiting to be acted on. The count turns to the
    failure colour when a security event is among them."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__("bell", parent)
        self.setObjectName("notifications-button")
        self.unread = 0
        self.security = 0
        self.language = i18n.DEFAULT_LANGUAGE

    def set_counts(self, unread: int, security: int) -> None:
        if (unread, security) != (self.unread, self.security):
            self.unread, self.security = unread, security
            self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self.unread:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = self.scale
        text = i18n.digits(str(min(self.unread, 99)), self.language)
        p.setFont(font(round(9.5 * s), QFont.Weight.Bold))
        width = max(p.fontMetrics().horizontalAdvance(text) + 8 * s, 16 * s)
        badge = QRectF(self.width() - width - 4 * s, 4 * s, width, 16 * s)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.DANGER if self.security else theme.ACCENT))
        p.drawRoundedRect(badge, 8 * s, 8 * s)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)


class MicrophoneButton(SquareButton):
    """The microphone switch (bluaos/microphone.py), one press away. Off, as Blu AOS starts: a quiet microphone with a
    line through it. On: the button lit, the microphone in the accent's light, and a warm light at its corner, the one
    warm light in the bar (a phone marks a microphone in use so), for as long as anything may hear. Nothing moves
    while it stays as it is: it eases between the two and is still."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__("mic-off", parent)
        self.setObjectName("microphone-button")
        self.state = "off"                       # "on", "off", or "none": the machine has no microphone (hidden)
        self._on = Glide(self, 200)

    def set_state(self, state: str) -> None:
        self.state = state
        self.icon = "voice" if state == "on" else "mic-off"
        self._on.to(1.0 if state == "on" else 0.0)
        self.setVisible(state != "none")
        self.update()

    def focusInEvent(self, event) -> None:
        self._hover.to(1.0)                      # the keyboard's place shows as the pointer's does
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:
        if not self.underMouse():
            self._hover.to(0.0)
        super().focusOutEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s, on = self.scale, self._on.value
        chip_face(p, QRectF(self.rect()), max(self._hover.value, on), False, s)
        side = 18 * s
        box = QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)
        ink = (blend("#CBDCEC", theme.ACCENT_SOFT, on) if self.state == "on"
               else colour("#CBDCEC", 0.62 + 0.38 * self._hover.value))
        icons.paint(p, self.icon, box, ink)
        if on > 0.01:                            # the warm light: over the microphone's corner, on a ring of the face
            r = 3.6 * s * (0.6 + 0.4 * on)
            centre = QPointF(box.right() + 1.0 * s, box.top() + 1.5 * s)
            p.setPen(Qt.PenStyle.NoPen)
            glow = QRadialGradient(centre, r + 4.5 * s)
            glow.setColorAt(0.0, colour(theme.LISTENING, 0.55 * on))
            glow.setColorAt(1.0, colour(theme.LISTENING, 0.0))
            p.setBrush(glow)
            p.drawEllipse(centre, r + 4.5 * s, r + 4.5 * s)
            p.setBrush(QColor("#103451"))
            p.drawEllipse(centre, r + 1.6 * s, r + 1.6 * s)
            p.setBrush(colour(theme.LISTENING, on))
            p.drawEllipse(centre, r, r)


class LayoutButton(QPushButton):
    """Which layout the keyboard is in ("EN", "বাং"), at the end of the bar; pressing it switches between
    English and the other one, or lists them when more than two are on. It is only there when there is
    more than one, and it is filled while the keyboard is in anything but English, so that what a key will
    type can be told at a glance."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("layout-button")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)       # pressing it must not take the keyboard from what is being typed in
        self.short = ""
        self.english = True
        self.lit = False              # its list is open
        self.scale = 1.0
        self._hover = Glide(self, 130)
        self.set_scale(1.0)
        self.hide()

    def set_scale(self, scale: float) -> None:
        self.scale = scale
        self.setFixedSize(int(48 * scale), int(43 * scale))

    def set_layout(self, keyboard: dict) -> None:
        """Show the keyboard as bluaos.keyboard.KeyboardService.snapshot() gives it."""
        self.short = keyboard["short"]
        self.english = keyboard["active"] == "us"
        self.setVisible(bool(keyboard["available"] and keyboard["can_switch"]))
        self.update()

    def set_lit(self, lit: bool) -> None:
        self.lit = lit
        self.update()

    def enterEvent(self, event) -> None:
        self._hover.to(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover.to(0.0)
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        s = self.scale
        chip_face(p, QRectF(self.rect()), self._hover.value, self.lit or not self.english, s)
        p.setFont(font(round((13 if not self.english else 12) * s), QFont.Weight.DemiBold))
        p.setPen(QColor("#FFFFFF") if not self.english else QColor("#CBDCEC"))
        p.drawText(QRectF(self.rect()), Qt.AlignmentFlag.AlignCenter, self.short)


class StatusArea(QWidget):
    """The status icons, as one chip. An icon eases in when its control comes on and out when it goes off;
    the arrow at the end is always there, so there is always something to press."""

    clicked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("status-area")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.scale = 1.0
        self.setFixedHeight(43)
        self.shown: list[str] = []
        self.battery: dict | None = None       # bluaos.battery.Battery.as_dict(), when the machine has one
        self.language = i18n.DEFAULT_LANGUAGE  # its percentage in the language's own digits
        self.lit = False                       # quick settings is open
        self._cell = Glide(self, 180, moved=self._fit)
        self._there = {mark: Glide(self, 180, moved=self._fit) for mark in STATUS}
        self._hover = Glide(self, 130)
        self._press = Glide(self, 90)
        self._fit()

    def set_scale(self, scale: float) -> None:
        self.scale = scale
        self.setFixedHeight(int(43 * scale))
        self._fit()

    def set_status(self, shown: list[str]) -> None:
        """The marks that are to be there (bluaos.controls.STATUS), in order."""
        self.shown = [c for c in STATUS if c in shown]
        for control, glide in self._there.items():
            glide.to(1.0 if control in self.shown else 0.0)
        self._fit()

    def set_battery(self, battery: dict | None) -> None:
        """Show the battery's charge after the icons; a machine with no battery shows none."""
        self.battery = battery if battery and battery.get("present") else None
        self._cell.to(1.0 if self.battery else 0.0)
        self._fit()
        self.update()

    def battery_text(self) -> str:
        return i18n.digits(f"{round(self.battery['level'] * 100)}%", self.language) if self.battery else ""

    def set_lit(self, lit: bool) -> None:
        self.lit = lit
        self.update()

    def _fit(self, *_args) -> None:
        if not hasattr(self, "_cell"):
            return
        s = self.scale
        icons_width = sum((STATUS_ICON + STATUS_GAP) * glide.value for glide in self._there.values()) * s
        self.setFixedWidth(round(12 * s + icons_width + BATTERY_WIDTH * s * self._cell.value + 22 * s))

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
            self.clicked.emit()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        s = self.scale
        hover, press = self._hover.value, self._press.value
        chip_face(p, QRectF(self.rect()), hover, self.lit, s)
        x = 12.0 * s
        side = STATUS_ICON * s
        top = (self.height() - side) / 2
        for control in STATUS:
            there = self._there[control].value
            if there > 0.01:
                p.setOpacity(there)
                icons.paint(p, STATUS_ICONS.get(control, control), QRectF(x, top + 3 * (1 - there), side, side),
                            QColor(theme.ACCENT_SOFT))
                p.setOpacity(1.0)
            x += (STATUS_ICON + STATUS_GAP) * s * there
        cell = self._cell.value
        if cell > 0.01 and self.battery:
            low = bool(self.battery.get("low"))
            p.setOpacity(cell)
            icons.paint_battery(p, QRectF(x, (self.height() - 18 * s) / 2, 22 * s, 18 * s), self.battery["level"],
                                bool(self.battery.get("charging")), colour("#CBDCEC", 0.9),
                                QColor(theme.DANGER if low else theme.SUCCESS))
            p.setFont(font(round(12 * s), QFont.Weight.DemiBold))
            p.setPen(QColor(theme.DANGER) if low else QColor("#CBDCEC"))
            p.drawText(QRectF(x + 26 * s, 0, BATTERY_WIDTH * s - 28 * s, self.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.battery_text())
            p.setOpacity(1.0)
        x += BATTERY_WIDTH * s * cell
        p.translate(x + 4 * s, self.height() / 2 + 0.5)
        p.rotate(180 * (1.0 if self.lit else 0.0))
        icons.paint(p, "chevron-down", QRectF(-5 * s, -5 * s + press, 10 * s, 10 * s), colour("#CBDCEC", 0.55 + 0.45 * hover),
                    weight=2.4)


class SearchField(QLineEdit):
    """The design's search: a field 410 wide with a magnifier and the key that reaches it (Ctrl K)."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("top-search")
        self.scale = 1.0
        self.setClearButtonEnabled(False)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)     # Ctrl K or a click: never just because the shell started
        self.set_scale(1.0)

    def set_scale(self, scale: float) -> None:
        self.scale = scale
        self.setFixedSize(int(410 * scale), int(43 * scale))
        pad = int(38 * scale)
        self.setTextMargins(pad - 10, 0, int(56 * scale), 0)
        self.setStyleSheet(
            f"#top-search {{ background: #091B2A; border: 1px solid #1C4766; border-radius: {int(9 * scale)}px;"
            f" color: {theme.TEXT}; font-size: {max(int(12 * scale), 10)}px; padding-left: 10px; }}"
            f"#top-search:focus {{ border-color: {theme.ACCENT}; }}")

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = self.scale
        icons.paint(p, "search", QRectF(13 * s, (self.height() - 17 * s) / 2, 17 * s, 17 * s), QColor("#CBDCEC"))
        if not self.text():
            keys = QRectF(self.width() - 52 * s, (self.height() - 20 * s) / 2, 42 * s, 20 * s)
            p.setPen(QPen(QColor("#173B58"), 1))
            p.setBrush(QColor("#0C263A"))
            p.drawRoundedRect(keys, 5 * s, 5 * s)
            mono = QFont(theme.MONO)
            mono.setPixelSize(max(round(10 * s), 8))
            p.setFont(mono)
            p.setPen(QColor("#6B8DAC"))
            p.drawText(keys, Qt.AlignmentFlag.AlignCenter, "Ctrl K")


class TopBar(QWidget):
    search_changed = pyqtSignal(str)       # what is typed in the search, as it is typed
    search_done = pyqtSignal(str)          # Enter in the search
    launcher_clicked = pyqtSignal()
    settings_clicked = pyqtSignal()
    microphone_clicked = pyqtSignal()
    clock_clicked = pyqtSignal()

    def __init__(self, owner: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("topbar")
        self._language = i18n.DEFAULT_LANGUAGE
        self.scale = 1.0
        self.owner = owner                 # said in the rail's profile, not here

        self.search = SearchField(self)
        self.search.textChanged.connect(self.search_changed)
        self.search.returnPressed.connect(lambda: self.search_done.emit(self.search.text()))
        self.launcher = SquareButton("grid", self)
        self.launcher.clicked.connect(self.launcher_clicked)
        self.bell = NotificationButton(self)
        self.settings_button = SquareButton("settings", self)
        self.settings_button.clicked.connect(self.settings_clicked)
        self.date_chip = Chip("calendar", self, weight=QFont.Weight.Normal)
        self.time_chip = Chip("", self, size=14, weight=QFont.Weight.Bold)
        for chip in (self.date_chip, self.time_chip):
            chip.clicked.connect(self.clock_clicked)
        self.network_chip = Chip("globe", self)
        self.temperature_chip = Chip("thermometer", self)
        self.fan_chip = Chip("fan", self)
        self.power_chip = Chip("zap", self)
        self.microphone = MicrophoneButton(self)
        self.microphone.clicked.connect(self.microphone_clicked)
        self.status = StatusArea(self)
        self.layout_button = LayoutButton(self)
        self._keyboard: dict | None = None
        # The readings shown where the machine has them (`set_readings`), and given up, the least needed first,
        # where the bar is too narrow for them all (`_fit`): it never makes the screen wider than it is.
        self._wanted = {chip: False for chip in (self.network_chip, self.temperature_chip, self.fan_chip,
                                                 self.power_chip)}
        self._wanted[self.date_chip] = True
        for chip in (self.network_chip, self.temperature_chip, self.fan_chip, self.power_chip):
            chip.hide()
        self.setMinimumWidth(1)

        row = QHBoxLayout(self)
        row.setSpacing(8)
        for widget in (self.search, self.launcher, self.bell, self.settings_button):
            row.addWidget(widget)
        row.addStretch(1)
        for widget in (self.date_chip, self.time_chip, self.network_chip, self.temperature_chip, self.fan_chip,
                       self.power_chip, self.microphone, self.status, self.layout_button):
            row.addWidget(widget)
        self._row = row
        self._fitting = False
        for widget in (self.date_chip, self.time_chip, self.network_chip, self.temperature_chip, self.fan_chip,
                       self.power_chip, self.microphone, self.status, self.layout_button):
            widget.installEventFilter(self)          # a chip or the status area that grows may leave too little room
        focus = QShortcut(QKeySequence("Ctrl+K"), self)
        focus.setContext(Qt.ShortcutContext.WindowShortcut)
        focus.activated.connect(self.focus_search)
        self.set_scale(1.0)
        self.set_language(self._language)

    # --- sizes ----------------------------------------------------------------------------------------------------

    def set_scale(self, scale: float) -> None:
        self.scale = scale
        self.setFixedHeight(int(HEIGHT * scale))
        self._row.setContentsMargins(int(18 * scale), int(10 * scale), int(18 * scale), int(10 * scale))
        self._row.setSpacing(int(8 * scale))
        for widget in (self.search, self.launcher, self.bell, self.settings_button, self.date_chip, self.time_chip,
                       self.network_chip, self.temperature_chip, self.fan_chip, self.power_chip, self.microphone,
                       self.status, self.layout_button):
            widget.set_scale(scale)
        self._fit()

    # The least needed first: what goes when the bar is too narrow for everything.
    def _droppable(self) -> list:
        return [self.power_chip, self.fan_chip, self.temperature_chip, self.network_chip, self.date_chip]

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.Resize and not self._fitting:
            self._fit()
        return False

    def _fit(self) -> None:
        """Everything wanted, in a bar as wide as the screen: the search narrows first, then readings go."""
        if getattr(self, "_fitting", True):
            return
        self._fitting = True
        try:
            self._fit_now()
        finally:
            self._fitting = False

    def _fit_now(self) -> None:
        s, room = self.scale, self.width()
        for chip, wanted in self._wanted.items():
            chip.setVisible(wanted)
        def need(search: int) -> int:
            shown = [w for w in (self.launcher, self.bell, self.settings_button, self.date_chip, self.time_chip,
                                 self.network_chip, self.temperature_chip, self.fan_chip, self.power_chip,
                                 self.microphone, self.status, self.layout_button) if not w.isHidden()]
            margins = self._row.contentsMargins()
            return (margins.left() + margins.right() + search + sum(w.width() for w in shown)
                    + self._row.spacing() * (len(shown) + 1) + int(24 * s))
        widest, narrowest = int(410 * s), int(220 * s)
        search = max(min(widest, room - need(0)), narrowest)
        for chip in self._droppable():
            if need(search) <= room:
                break
            chip.hide()
            search = max(min(widest, room - need(0)), narrowest)
        if need(search) > room:
            search = max(room - need(0), int(90 * s))      # the magnifier and a little room to type
        self.search.setFixedWidth(search)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def focus_search(self) -> None:
        self.search.setFocus()
        self.search.selectAll()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), colour("#03101B", 0.81))
        p.setPen(QPen(QColor("#173C58"), 1))
        p.drawLine(QPointF(0, self.height() - 0.5), QPointF(self.width(), self.height() - 0.5))

    def restyle(self) -> None:
        self.search.set_scale(self.scale)
        self.update()
        for child in self.findChildren(QWidget):
            child.update()

    # --- what it shows --------------------------------------------------------------------------------------------

    def set_owner(self, name: str) -> None:
        self.owner = name

    def set_clock(self, now) -> None:
        """The date and the time, in the language in use: "Wed, 21 Oct 2026" and "09:06 AM"."""
        language = self._language
        day = i18n.tr(f"day.{now.weekday()}", language)
        month = i18n.tr(f"month.{now.month}", language)
        self.date_chip.set_text(i18n.digits(f"{day}, {now.day} {month} {now.year}", language))
        hour = now.hour % 12 or 12
        half = i18n.tr("time.am" if now.hour < 12 else "time.pm", language)
        self.time_chip.set_text(i18n.digits(f"{hour:02d}:{now.minute:02d}", language) + f" {half}",
                                i18n.tr("time.local", language).upper() if language == "en" else i18n.tr("time.local", language))
        self._fit()

    def set_readings(self, down: str, up: str, temperature: float | None, fan: int | None, power: float | None) -> None:
        """The chips that say what the machine is doing: each hidden where the machine cannot say it."""
        language = self._language
        self.network_chip.set_text(i18n.digits(f"↓ {down}", language), i18n.digits(f"↑ {up}", language))
        self._wanted[self.network_chip] = True
        for chip, value, text in ((self.temperature_chip, temperature, f"{temperature:.0f} °C" if temperature is not None else ""),
                                  (self.fan_chip, fan, f"{fan} RPM" if fan is not None else ""),
                                  (self.power_chip, power, f"{power:.0f} W" if power is not None else "")):
            self._wanted[chip] = value is not None
            if value is not None:
                chip.set_text(i18n.digits(text, language))
        self._fit()

    def set_notification_counts(self, waiting: int, security: int) -> None:
        self.bell.set_counts(waiting, security)
        self.bell.setAccessibleName(f"{i18n.tr('panel.notifications', self._language)}: {waiting}")

    def set_status(self, shown: list[str]) -> None:
        """Which controls the status area shows (bluaos.controls.ControlsService.status())."""
        self.status.set_status(shown)
        self._name_status()

    def set_battery(self, battery: dict | None) -> None:
        self.status.set_battery(battery)
        self._name_status()

    def set_microphone(self, state: str) -> None:
        """The microphone switch: "on", "off", or "none" (no microphone: the button is not there)."""
        self.microphone.set_state(state)
        self._name_microphone()
        self._fit()

    def _name_microphone(self) -> None:
        state = self.microphone.state
        said = i18n.tr(f"top.microphone.{state}", self._language)
        self.microphone.setAccessibleName(said)
        self.microphone.setToolTip(said + ("\n" + i18n.tr(f"top.microphone.{state}.do", self._language)
                                           if state != "none" else ""))

    def _name_status(self) -> None:
        names = [i18n.tr(f"quick.{control}", self._language) for control in self.status.shown]
        if self.status.battery:
            names.append(f"{i18n.tr('quick.battery', self._language)} {self.status.battery_text()}")
        self.status.setAccessibleName(", ".join(names) or i18n.tr("quick.open", self._language))

    def set_layout(self, keyboard: dict) -> None:
        """Which layout the keyboard is in (bluaos.keyboard.KeyboardService.snapshot())."""
        self._keyboard = keyboard
        self.layout_button.set_layout(keyboard)
        named = "native" if self._language == "bn" else "name"
        said = i18n.tr("keyboard.layout", self._language).format(name=keyboard[named])
        other = next((l[named] for l in keyboard["layouts"] if l["id"] == keyboard["other"]), "")
        how = i18n.tr("keyboard.choose" if keyboard["choose"] else "keyboard.change", self._language).format(other=other)
        self.layout_button.setToolTip(f"{said}\n{how}")
        self.layout_button.setAccessibleName(said)

    def set_language(self, language: str) -> None:
        self._language = language
        self.bell.language = language
        self.bell.update()
        self.bell.setToolTip(i18n.tr("panel.notifications", language))
        self.status.setToolTip(i18n.tr("quick.open", language))
        self.status.language = language
        self.status.update()
        self.search.setPlaceholderText(i18n.tr("top.search", language))
        self.launcher.setToolTip(i18n.tr("top.launcher", language))
        self.launcher.setAccessibleName(i18n.tr("top.launcher", language))
        self.settings_button.setToolTip(i18n.tr("top.settings", language))
        self.settings_button.setAccessibleName(i18n.tr("top.settings", language))
        self.network_chip.setToolTip(i18n.tr("top.network", language))
        self.temperature_chip.setToolTip(i18n.tr("top.temperature", language))
        self.fan_chip.setToolTip(i18n.tr("top.fan", language))
        self.power_chip.setToolTip(i18n.tr("top.power", language))
        self.set_status(self.status.shown)
        self._name_microphone()
        if self._keyboard is not None:
            self.set_layout(self._keyboard)

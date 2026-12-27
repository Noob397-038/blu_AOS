"""Quick settings: the panel the status area opens.

A tile for each control the machine has, each an icon with its name and what it is doing; pressing
a tile switches it. While a second screen is connected it has a tile too, beside Wi-Fi and Bluetooth: what
the second screen is for (pressing it goes to the next of the four, its arrow lists them). Sound and brightness also have a level, so each has a slider beneath. A tile's arrow
goes to the part of the Settings app that has the rest: the panel is the shortcut, Settings is the
detail. Nothing here decides anything: it shows what bluaos.controls.ControlsService says and asks
it to change things.
"""

from PyQt6.QtCore import QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QWidget

from bluaos import i18n, icons, theme
from bluaos.controls import CONTROLS, LEVELS
from bluaos.shell.cards import Glide, blend, colour, font
from bluaos.shell.flyout import INSET, Caption, Flyout

WIDTH = 400
PAD = 12
GAP = 8
TILE_HEIGHT = 66
SLIDER_HEIGHT = 44
SLIDERS = ("sound", "brightness")      # the levels set from here; the microphone's is in Settings
SCREENS = "screens"                    # the second screen's tile: not a control of ControlsService's, the display's
SCREENS_MENU = "screens-menu"          # what its arrow asks for: the four, to choose from
MORE = 30               # the width of a tile's arrow
NOTE_MS = 3200


def state_text(control: dict, language: str) -> str:
    """What a control is doing, in a few words: the network it is on, its level, or just on or off."""
    tr = lambda key: i18n.tr(f"quick.{key}", language)   # noqa: E731
    if control.get("missing"):
        return tr("microphone.none")
    if not control["available"]:
        return tr("unavailable")
    if control["id"] == "wired":         # a cable is in, or it is not: there is nothing else to it
        return tr("wired.connected" if control["on"] else "wired.unplugged")
    if control["id"] == "microphone":       # a switch: whether anything may hear it (its level is in Settings)
        return tr("on" if control["on"] else "off")
    if control["id"] in LEVELS:
        if not control["on"]:
            return tr("dimmed" if control["id"] == "brightness" else "muted")
        return i18n.digits(f"{round((control['level'] or 0.0) * 100)}%", language)
    if not control["on"]:
        return tr("off")
    if control["detail"]:
        return control["detail"]
    # Wi-Fi that is on and names no network is not connected; where it is not ours to run, that is not ours to say.
    return tr("searching" if control["id"] == "wifi" and control.get("can_change", True) else "on")


class QuickTile(QWidget):
    toggled = pyqtSignal(str)        # the control was pressed
    more = pyqtSignal(str)           # its arrow was pressed

    def __init__(self, control_id: str, parent: QWidget):
        super().__init__(parent)
        self.control_id = control_id
        self.art = control_id            # the drawing: the control's own, or the one that says it is not there
        self.name = ""
        self.state = ""
        self.available = True
        self.on = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self._lit = Glide(self, 200)
        self._hover = Glide(self, 120)
        self._arrow = Glide(self, 120)      # the pointer is over the arrow
        self._press = Glide(self, 90)

    def show_control(self, control: dict, language: str) -> None:
        self.name = i18n.tr(f"quick.{self.control_id}", language)
        self.state = state_text(control, language)
        # A microphone that is not there still has its tile: it says so, and pressing it says why.
        self.available, self.on = control["available"] or bool(control.get("missing")), control["on"]
        self.art = control.get("mark") if control.get("missing") and control.get("mark") else self.control_id
        self._lit.to(1.0 if self.on and self.available else 0.0)
        self.setAccessibleName(f"{self.name}: {self.state}")
        self.setToolTip(i18n.tr("quick.more", language).format(name=self.name) if self._arrow.target else "")
        self.setCursor(Qt.CursorShape.PointingHandCursor if self.available else Qt.CursorShape.ArrowCursor)
        self.update()

    def _on_arrow(self, x: float) -> bool:
        return x >= self.width() - MORE

    def enterEvent(self, event) -> None:
        self._hover.to(1.0)

    def leaveEvent(self, event) -> None:
        self._hover.to(0.0)
        self._arrow.to(0.0)
        self._press.to(0.0)

    def mouseMoveEvent(self, event) -> None:
        self._arrow.to(1.0 if self._on_arrow(event.position().x()) else 0.0)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self._on_arrow(event.position().x()) and self.available:
            self._press.to(1.0)

    def mouseReleaseEvent(self, event) -> None:
        self._press.to(0.0)
        if event.button() != Qt.MouseButton.LeftButton or not self.rect().contains(event.position().toPoint()):
            return
        if self._on_arrow(event.position().x()):
            self.more.emit(self.control_id)
        elif self.available:
            self.toggled.emit(self.control_id)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        lit, hover, arrow, press = self._lit.value, self._hover.value, self._arrow.value, self._press.value
        tone = icons.tone(self.control_id)
        dim = 1.0 if self.available else 0.45
        p.setOpacity(dim)
        box = QRectF(self.rect()).adjusted(0.5 + press, 0.5 + press, -0.5 - press, -0.5 - press)
        # Lit, it is washed in its icon's own colour; unlit, it is a quiet well.
        rest = blend(theme.BACKGROUND, theme.SURFACE, 0.35 + 0.65 * hover * (1 - arrow))
        wash = blend(rest.name(), tone, 0.16 + 0.05 * hover * (1 - arrow))
        p.setPen(QPen(blend(blend(theme.HAIRLINE, theme.TEXT, 0.10 * hover).name(), tone, 0.42 * lit), 1))
        p.setBrush(blend(rest.name(), wash.name(), lit))
        p.drawRoundedRect(box, 13, 13)
        icons.paint_art(p, self.art, QRectF(13, (self.height() - 26) / 2, 26, 26),
                        1.0 if self.art != self.control_id else 0.42 + 0.58 * lit)
        left, room = 50.0, self.width() - 50 - MORE - 2
        p.setFont(font(13, QFont.Weight.DemiBold))
        p.setPen(colour(theme.TEXT, 0.82 + 0.18 * lit))
        p.drawText(QRectF(left, 13, room, 19), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   p.fontMetrics().elidedText(self.name, Qt.TextElideMode.ElideRight, int(room)))
        p.setFont(font(12))
        p.setPen(colour(theme.TEXT, 0.52 + 0.14 * lit))
        p.drawText(QRectF(left, 33, room, 18), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   p.fontMetrics().elidedText(self.state, Qt.TextElideMode.ElideRight, int(room)))
        # The arrow: the rest of this control, in Settings.
        zone = QRectF(self.width() - MORE, 6, MORE - 6, self.height() - 12)
        if arrow > 0.01:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(colour(theme.TEXT, 0.10 * arrow))
            p.drawRoundedRect(zone, 9, 9)
        icons.paint(p, "chevron-right", QRectF(zone.center().x() - 6, zone.center().y() - 6, 12, 12),
                    colour(theme.TEXT, 0.34 + 0.2 * hover + 0.46 * arrow), weight=2.2)


class LevelSlider(QWidget):
    """How loud, or how bright: a line to drag along, in the control's own colour."""

    moved = pyqtSignal(str, float)

    def __init__(self, control_id: str, parent: QWidget):
        super().__init__(parent)
        self.control_id = control_id
        self.level = 0.0
        self.on = True
        self.available = True
        self.dragging = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hover = Glide(self, 120)
        self._live = Glide(self, 200, 1.0)     # full colour while the control is on

    def show_control(self, control: dict, language: str) -> None:
        self.available, self.on = control["available"], control["on"]
        if not self.dragging:
            self.level = float(control["level"] or 0.0)
        self._live.to(1.0 if self.on and self.available else 0.0)
        name = i18n.tr(f"quick.{self.control_id}", language)
        self.setAccessibleName(f"{name}: {round(self.level * 100)}%")
        self.setToolTip(name)
        self.update()

    def track(self) -> QRectF:
        return QRectF(44, self.height() / 2 - 3, self.width() - 44 - 58, 6)

    def _level_at(self, x: float) -> float:
        track = self.track()
        return min(max((x - track.left()) / max(track.width(), 1.0), 0.0), 1.0)

    def _set(self, level: float) -> None:
        level = round(level, 3)
        if level != self.level:
            self.level = level
            self.update()
            self.moved.emit(self.control_id, level)

    def enterEvent(self, event) -> None:
        self._hover.to(1.0)

    def leaveEvent(self, event) -> None:
        if not self.dragging:
            self._hover.to(0.0)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.available:
            self.dragging = True
            self._set(self._level_at(event.position().x()))

    def mouseMoveEvent(self, event) -> None:
        if self.dragging:
            self._set(self._level_at(event.position().x()))

    def mouseReleaseEvent(self, event) -> None:
        self.dragging = False
        if not self.underMouse():
            self._hover.to(0.0)

    def wheelEvent(self, event) -> None:
        if self.available and event.angleDelta().y():
            self._set(min(max(self.level + (0.05 if event.angleDelta().y() > 0 else -0.05), 0.0), 1.0))
            event.accept()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover, live = self._hover.value, self._live.value
        p.setOpacity(1.0 if self.available else 0.45)
        tone = icons.tone(self.control_id)
        icons.paint_art(p, self.control_id, QRectF(13, (self.height() - 22) / 2, 22, 22), 0.45 + 0.55 * live)
        track = self.track()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(blend(theme.SURFACE, theme.TEXT, 0.08 + 0.05 * hover))
        p.drawRoundedRect(track, 3, 3)
        filled = QRectF(track.left(), track.top(), track.width() * self.level, track.height())
        p.setBrush(blend(blend(theme.SURFACE, theme.TEXT, 0.4).name(), tone, live))
        p.drawRoundedRect(filled, 3, 3)
        knob = 6.0 + 2.0 * hover + (1.0 if self.dragging else 0.0)
        p.setPen(QPen(QColor(theme.PANEL), 2))
        p.setBrush(QColor(theme.TEXT))
        p.drawEllipse(filled.topRight() + (track.bottomLeft() - track.topLeft()) / 2, knob, knob)
        p.setFont(font(12, QFont.Weight.Medium))
        p.setPen(colour(theme.TEXT, 0.6 + 0.3 * hover))
        p.drawText(QRectF(self.width() - 50, 0, 40, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, f"{round(self.level * 100)}%")


def duration_text(seconds: int, language: str) -> str:
    """How long, in hours and minutes: "2 h 5 min", "40 min"."""
    minutes = max(int(seconds) // 60, 1)
    if minutes >= 60:
        return i18n.digits(i18n.tr("quick.time.hours", language).format(h=minutes // 60, m=minutes % 60), language)
    return i18n.digits(i18n.tr("quick.time.minutes", language).format(m=minutes), language)


def battery_text(battery: dict, language: str) -> str:
    """What the battery is doing, in a few words."""
    tr = lambda key: i18n.tr(f"quick.battery.{key}", language)   # noqa: E731
    seconds = battery.get("seconds")
    if battery.get("charging"):
        return tr("until_full").format(time=duration_text(seconds, language)) if seconds else tr("charging")
    if battery.get("on_mains"):
        return tr("full") if battery.get("level", 0) >= 0.99 else tr("mains")
    return tr("left").format(time=duration_text(seconds, language)) if seconds else tr("on_battery")


class BatteryRow(QWidget):
    """The battery: how full, and how long it has. Only there on a machine that has one."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.battery: dict | None = None
        self.text = ""
        self.title = ""
        self.language = i18n.DEFAULT_LANGUAGE

    def show_battery(self, battery: dict | None, language: str) -> None:
        self.language = language
        self.battery = battery if battery and battery.get("present") else None
        self.title = i18n.tr("quick.battery", language)
        self.text = battery_text(self.battery, language) if self.battery else ""
        self.setAccessibleName(f"{self.title}: {self.percent()}, {self.text}" if self.battery else "")
        self.update()

    def percent(self) -> str:
        return i18n.digits(f"{round(self.battery['level'] * 100)}%", self.language) if self.battery else ""

    def paintEvent(self, event) -> None:
        if not self.battery:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        low = bool(self.battery.get("low"))
        p.setPen(QPen(blend(theme.HAIRLINE, theme.TEXT, 0.06), 1))
        p.drawLine(6, 0, self.width() - 6, 0)
        icons.paint_battery(p, QRectF(11, (self.height() - 22) / 2 + 1, 26, 22), self.battery["level"],
                            bool(self.battery.get("charging")), colour(theme.TEXT, 0.9),
                            QColor(theme.DANGER if low else theme.BATTERY))
        p.setFont(font(13, QFont.Weight.DemiBold))
        p.setPen(QColor(theme.DANGER) if low else colour(theme.TEXT, 0.92))
        p.drawText(QRectF(44, 1, 120, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   f"{self.title}  {self.percent()}")
        p.setFont(font(12))
        p.setPen(colour(theme.TEXT, 0.6))
        p.drawText(QRectF(160, 1, self.width() - 170, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self.text)


class QuickPanel(Flyout):
    toggled = pyqtSignal(str)                 # a tile was pressed: switch this control
    level_changed = pyqtSignal(str, float)    # a slider was moved
    more = pyqtSignal(str)                    # a tile's arrow: open Settings at this section

    def __init__(self, parent: QWidget, animate: bool = True):
        super().__init__(parent, animate)
        self.language = i18n.DEFAULT_LANGUAGE
        self.caption = Caption(self.body)
        self.tiles = {control: QuickTile(control, self.body) for control in (*CONTROLS, SCREENS)}
        self.sliders = {control: LevelSlider(control, self.body) for control in SLIDERS}
        self.battery = BatteryRow(self.body)
        self.nothing = Caption(self.body)             # said when the machine has none of the six
        self.shown: list[str] = []                    # the controls this machine has, in order
        self._sections: dict[str, str] = {}
        self._note = ""
        self._note_timer = QTimer(self)
        self._note_timer.setSingleShot(True)
        self._note_timer.setInterval(NOTE_MS)
        self._note_timer.timeout.connect(lambda: self.set_note(""))
        for tile in self.tiles.values():
            tile.toggled.connect(self.toggled)
            tile.more.connect(lambda control: self.more.emit(self._sections.get(control, "")))
        for slider in self.sliders.values():
            slider.moved.connect(self.level_changed)
        self._arrange(list(CONTROLS), False)
        self._retitle()

    def _arrange(self, shown: list[str], battery: bool) -> None:
        """Lay out a tile for each control the machine has (two to a row), their sliders, and the battery."""
        self.shown = shown
        inner = WIDTH - 2 * INSET
        left = PAD - INSET
        column = (inner - 2 * left - GAP) // 2
        self.caption.setGeometry(left + 2, PAD - INSET - 2, inner - 2 * left, 26)
        top = self.caption.geometry().bottom() + 6
        for control, tile in self.tiles.items():
            tile.setVisible(control in shown)
        for index, control in enumerate(shown):
            self.tiles[control].setGeometry(left + (index % 2) * (column + GAP), top + (index // 2) * (TILE_HEIGHT + GAP),
                                            column, TILE_HEIGHT)
        y = top + -(-len(shown) // 2) * (TILE_HEIGHT + GAP) + (4 if shown else 0)
        self.nothing.setVisible(not shown and not battery)
        if not shown and not battery:
            self.nothing.setGeometry(left + 2, y, inner - 2 * left, 40)
            y += 44
        for control, slider in self.sliders.items():
            slider.setVisible(control in shown)
            if control in shown:
                slider.setGeometry(left, y, inner - 2 * left, SLIDER_HEIGHT)
                y += SLIDER_HEIGHT
        self.battery.setVisible(battery)
        if battery:
            self.battery.setGeometry(left, y + 4, inner - 2 * left, SLIDER_HEIGHT)
            y += SLIDER_HEIGHT + 4
        self.set_panel_size(WIDTH, y + PAD + INSET)

    def _retitle(self) -> None:
        self.caption.set_text(self._note or i18n.tr("quick.title", self.language))
        self.nothing.set_text(i18n.tr("quick.nothing", self.language))

    def set_note(self, text: str) -> None:
        """Say something in the panel's heading for a moment (why a control would not switch)."""
        self._note = text
        self._retitle()
        if text:
            self._note_timer.start()

    def note(self) -> str:
        return self._note

    def show_snapshot(self, snapshot: dict, language: str, battery: dict | None = None,
                      screens: dict | None = None) -> None:
        """Show the controls as ControlsService.snapshot() gives them, and (`screens`, DisplayService.snapshot())
        the second screen's tile while one is connected. A control the machine does not have gets no tile: the
        panel is as big as what there is to switch."""
        self.language = language
        self._retitle()
        shown = [c["id"] for c in snapshot["controls"] if (c["available"] or c.get("missing")) and c["id"] in self.tiles]
        if screens is not None and screens.get("has_second"):
            radios = [index for index, control in enumerate(shown) if control in ("wifi", "wired", "bluetooth")]
            shown.insert(radios[-1] + 1 if radios else 0, SCREENS)
            mode = screens.get("second", "duplicate")
            self.tiles[SCREENS].show_control({"id": SCREENS, "available": True, "on": mode != "main",
                                              "detail": i18n.tr(f"settings.display.mode.{mode}", language)}, language)
            self._sections[SCREENS] = SCREENS_MENU
        has_battery = bool(battery and battery.get("present"))
        if shown != self.shown or has_battery != self.battery.isVisibleTo(self.body):
            self._arrange(shown, has_battery)
        self.battery.show_battery(battery, language)
        for control in snapshot["controls"]:
            self._sections[control["id"]] = control["section"]
            if control["id"] in self.tiles:
                self.tiles[control["id"]].show_control(control, language)
            if control["id"] in self.sliders:
                self.sliders[control["id"]].show_control(control, language)

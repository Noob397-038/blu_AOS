"""The rail on the left (the design package's .rail): Blu AOS's mark, the Dashboard, every app in one list,
then the owner and the power control in a block of their own at its foot.

The list is alphabetical unless the user orders it otherwise, and can be shown three ways: a plain
list, a grid of icons, or the list under category headings. Two small buttons at its head choose
the view and the order; both choices are remembered. Clicking an app opens its window on the
stage, or brings it back and forward if it is already open. A mark at an app's edge says its
window is open (a short one: it is minimised), and the app in front is highlighted. When there are
more apps than fit, the list scrolls.

Below the apps, apart from them, is Power. It opens upwards into Sleep, Power off and Reboot; the
shell asks before it does any of them.

It looks as the design's rail does: a navy band edged in blue, an app a row with its Lucide icon, the one in
front lit with a bar of the accent at its edge. Its order by default is the design's (`standard`). Every size
is the design's at 1920 x 1080 times `scale`.
"""

import time
from dataclasses import dataclass

from PyQt6.QtCore import QEasingCurve, QPointF, QRect, QRectF, Qt, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PyQt6.QtWidgets import QFrame, QVBoxLayout, QWidget

from bluaos import i18n, icons, settings, theme
from bluaos.i18n import tr
from bluaos.power import ACTIONS
from bluaos.shell.cards import Glide, blend, colour, font
from bluaos.shell.flyout import MenuFlyout, MenuItem
from bluaos.shell.scroll import ScrollPane

WIDTH = 232            # the design's rail
BRAND = 110            # its mark and name, at the top, down to the line under them
HOME_ROW = 74          # the Dashboard, 22 under that line, as in the design
PROFILE = 72           # the owner, over the power block
HEADER = 40
PAD = 12               # between the panel's edge and what is in it
ROW_HEIGHT = 53        # an app in the list (the design's 48, and its 5 between)
ROW_ICON = 20
GRID_HEIGHT = 92       # an app in the grid, two to a row
GRID_ICON = 40
HEADING = 30           # a category's name
ROW = 40               # one power option
POWER_ICONS = {"sleep": "sleep", "power_off": "power", "reboot": "reboot"}
EXPAND_MS = 200
ARRANGE_MS = 190

VIEWS = ("list", "grid", "category")
VIEW_ICONS = {"list": "view-list", "grid": "view-grid", "category": "view-category"}
SORTS = ("standard", "name", "name_desc", "recent", "most")
# The design's order: the company's things first, then the machine's, and Settings last.
STANDARD = ("organization", "meet", "rnd", "control_panel", "performance", "task_manager", "files", "browser", "music", "voice",
            "library", "security", "settings")
# Each app's line icon in the rail (bluaos/icons.py: Lucide).
APP_ICONS = {"organization": "organization", "control_panel": "system", "performance": "performance",
             "task_manager": "processes", "files": "folder", "browser": "globe", "music": "music", "voice": "voice", "library": "grid",
             "settings": "settings", "meet": "users", "mail": "mail", "rnd": "licence", "security": "shield-check"}
CATEGORIES = ("work", "system")
VIEW_SETTING = "apps.view"
SORT_SETTING = "apps.sort"
USAGE_SETTING = "apps.usage"     # {app id: [times opened, when last (seconds since the epoch)]}


@dataclass(frozen=True)
class AppEntry:
    id: str                       # names the app everywhere: its string is "app.<id>", its icon is icons.ART[id]
    screen: str                   # the web screen its window shows
    category: str = "work"        # one of CATEGORIES


APPS = [
    AppEntry("browser", "browser", "work"),
    AppEntry("control_panel", "control_panel", "system"),
    AppEntry("files", "files", "work"),
    AppEntry("library", "library", "work"),
    AppEntry("meet", "meet", "work"),
    AppEntry("music", "music", "work"),
    AppEntry("organization", "organization", "work"),
    AppEntry("performance", "performance", "system"),
    AppEntry("rnd", "rnd", "work"),
    AppEntry("security", "security", "system"),
    AppEntry("settings", "settings", "system"),
    AppEntry("task_manager", "task_manager", "system"),
    AppEntry("voice", "voice", "work"),
]


# Windows with no place in the rail: opened from the dashboard (the Mail tile opens Blu's Mail, bluaos/mailbox.py).
WINDOWS_ONLY = [AppEntry("mail", "mail", "work")]


def draw_icon(p: QPainter, app_id: str, box: QRectF, opacity: float = 1.0, tint: QColor | None = None) -> None:
    """The app's icon: its Lucide line icon, in the rail's light blue (or `tint`)."""
    p.save()
    p.setOpacity(p.opacity() * opacity)
    icons.paint(p, APP_ICONS.get(app_id, "app"), box, tint if tint is not None else QColor("#C6DDEC"))
    p.restore()


def ordered(apps: list[AppEntry], sort: str, language: str, usage: dict) -> list[AppEntry]:
    """`apps` in the order `sort` asks for. Names are compared as they read in `language`; apps never
    opened come after the ones that have been, by name."""
    name = lambda entry: tr(f"app.{entry.id}", language).casefold()   # noqa: E731
    by_name = sorted(apps, key=name)
    count = lambda entry: (usage.get(entry.id) or [0, 0])[0]           # noqa: E731
    last = lambda entry: (usage.get(entry.id) or [0, 0])[1]            # noqa: E731
    if sort == "standard":
        place = {app: index for index, app in enumerate(STANDARD)}
        return sorted(by_name, key=lambda entry: place.get(entry.id, len(STANDARD)))
    if sort == "name_desc":
        return by_name[::-1]
    if sort == "recent":
        return sorted(by_name, key=lambda entry: -last(entry))
    if sort == "most":
        return sorted(by_name, key=lambda entry: -count(entry))
    return by_name


class _Pressable(QWidget):
    """What the sidebar's controls share: a hand cursor, and a hover and a press that ease in and out."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)    # reached with Tab, pressed with Enter or Space: no mouse needed
        self._hover = Glide(self, 130)
        self._press = Glide(self, 90)

    def enterEvent(self, event) -> None:
        self._hover.to(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        if not self.hasFocus():
            self._hover.to(0.0)
        self._press.to(0.0)
        super().leaveEvent(event)

    def focusInEvent(self, event) -> None:
        self._hover.to(1.0)                              # the keyboard is here: it shows as the pointer would
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:
        if not self.underMouse():
            self._hover.to(0.0)
        super().focusOutEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and not event.isAutoRepeat():
            self.clicked()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press.to(1.0)

    def mouseReleaseEvent(self, event) -> None:
        self._press.to(0.0)
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked()

    def clicked(self) -> None:
        raise NotImplementedError


class IconButton(_Pressable):
    """A small square button with a line icon: the two at the head of the app list."""

    pressed = pyqtSignal()

    def __init__(self, icon: str, parent: QWidget | None = None, side: int = 30):
        super().__init__(parent)
        self.icon_name = icon
        self.lit = False              # its menu is open
        self.setFixedSize(side, side)

    def set_icon(self, icon: str) -> None:
        self.icon_name = icon
        self.update()

    def set_lit(self, lit: bool) -> None:
        self.lit = lit
        self.update()

    def set_label(self, text: str) -> None:
        self.setToolTip(text)
        self.setAccessibleName(text)

    def clicked(self) -> None:
        self.pressed.emit()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover, press = max(self._hover.value, 1.0 if self.lit else 0.0), self._press.value
        if hover > 0.01:
            p.setPen(QPen(blend(theme.HAIRLINE, theme.TEXT, 0.18, hover), 1))
            p.setBrush(blend(theme.SURFACE, theme.TEXT, 0.05 * press, hover))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        side = 16.0 - press
        icons.paint(p, self.icon_name, QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side),
                    colour(theme.TEXT, 0.62 + 0.38 * hover))


class AppTile(_Pressable):
    activated = pyqtSignal(object)  # the AppEntry

    def __init__(self, entry: AppEntry, language: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.entry = entry
        self.setObjectName("tile")
        self.grid = False              # drawn as a square of the grid, not a row of the list
        self.active = False            # its window is the one in front
        self.status = "closed"         # "closed", "open" or "minimised"
        self.label_text = ""
        self._front = Glide(self, 180)
        self._mark = Glide(self, 180)  # 0 closed, 0.5 minimised, 1 open
        self.scale = 1.0
        self.set_language(language)

    def set_language(self, language: str) -> None:
        self.label_text = tr(f"app.{self.entry.id}", language)
        self.setToolTip(self.label_text)
        self.setAccessibleName(self.label_text)
        self.update()

    def set_grid(self, grid: bool) -> None:
        if grid != self.grid:
            self.grid = grid
            self.update()

    def set_state(self, status: str, active: bool) -> None:
        self.status, self.active = status, active
        self._front.to(1.0 if active else 0.0)
        self._mark.to({"closed": 0.0, "minimised": 0.5, "open": 1.0}[status])

    def icon_rect(self) -> QRectF:
        """Where its icon is drawn (a window flies out of here, and back into it)."""
        s = self.scale
        if self.grid:
            return QRectF((self.width() - 26 * s) / 2, 18 * s, 26 * s, 26 * s)
        return QRectF(18 * s, (self.height() - ROW_ICON * s) / 2, ROW_ICON * s, ROW_ICON * s)

    def clicked(self) -> None:
        self.activated.emit(self.entry)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover, press, front, mark = self._hover.value, self._press.value, self._front.value, self._mark.value
        paint_nav(p, QRectF(self.rect()).adjusted(0, 2.5 * self.scale, 0, -2.5 * self.scale), hover, front, self.scale)
        if mark > 0.01:      # a dot at its far end: its window is open (dimmer: minimised)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(colour(theme.ACCENT_SOFT, min(mark * 2, 1.0) * (0.5 + 0.5 * max(mark * 2 - 1, 0.0))))
            r = 3 * self.scale
            if self.grid:
                p.drawEllipse(QRectF(self.width() / 2 - r, self.height() - 10 * self.scale, 2 * r, 2 * r))
            else:
                p.drawEllipse(QRectF(self.width() - 16 * self.scale - r, self.height() / 2 - r, 2 * r, 2 * r))
        box = self.icon_rect()
        shrink = 1.0 * press
        tint = QColor("#54BEFF") if self.active else QColor("#C6DDEC")
        draw_icon(p, self.entry.id, box.adjusted(shrink, shrink, -shrink, -shrink), tint=tint)
        p.setPen(QColor("#FFFFFF") if max(front, hover) > 0.5 else QColor("#B2C9DC"))
        s = self.scale
        if self.grid:
            p.setFont(font(max(round(11 * s), 8), QFont.Weight.DemiBold if self.active else QFont.Weight.Medium))
            text = p.fontMetrics().elidedText(self.label_text, Qt.TextElideMode.ElideRight, self.width() - 12)
            p.drawText(QRectF(0, box.bottom() + 8 * s, self.width(), 18 * s), Qt.AlignmentFlag.AlignCenter, text)
        else:
            p.setFont(font(max(round(13 * s), 9), QFont.Weight.Normal))
            left = box.right() + 16 * s
            text = p.fontMetrics().elidedText(self.label_text, Qt.TextElideMode.ElideRight, int(self.width() - left - 24 * s))
            p.drawText(QRectF(left, 0, self.width() - left - 24 * s, self.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)


def paint_nav(p: QPainter, plate: QRectF, hover: float, front: float, scale: float = 1.0) -> None:
    """A row of the rail as the design draws it: lit from the left in the accent while it is in front, a quiet
    wash under the pointer."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    radius = 8 * scale
    if front > 0.01:
        lit = QLinearGradient(plate.topLeft(), plate.topRight())
        lit.setColorAt(0.0, colour("#0B3968", front))
        lit.setColorAt(1.0, colour("#081E32", front))
        p.setPen(QPen(colour("#14578A", front), 1))
        p.setBrush(lit)
        p.drawRoundedRect(plate.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(colour(theme.ACCENT, front))
        p.drawRoundedRect(QRectF(plate.left() + 0.5, plate.top() + 0.5, 3 * scale, plate.height() - 1), 1.5, 1.5)
    elif hover > 0.01:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(colour("#102B42", hover))
        p.drawRoundedRect(plate, radius, radius)


class _Heading(QWidget):
    """A category's name, over its apps."""

    def __init__(self, category: str, parent: QWidget):
        super().__init__(parent)
        self.category = category
        self.text = ""
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setFont(font(10, QFont.Weight.DemiBold, 1.2))
        p.setPen(QColor(theme.TEXT_3))
        p.drawText(QRectF(14, 6, self.width() - 24, self.height() - 6),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text.upper())


class AppList(QWidget):
    """The apps, laid out for the view in force. It is as tall as its apps need; the pane it is in scrolls."""

    def __init__(self, apps: list[AppEntry], language: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.language = language
        self.view = "list"
        self.sort = "name"
        self.usage: dict = {}
        self.scale = 1.0
        self.tiles = [AppTile(entry, language, self) for entry in apps]
        self.headings = {category: _Heading(category, self) for category in CATEGORIES}
        self._from: dict[QWidget, QRect] = {}
        self._to: dict[QWidget, QRect] = {}
        self._motion = QVariantAnimation(self)
        self._motion.setDuration(ARRANGE_MS)
        self._motion.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._motion.setStartValue(0.0)
        self._motion.setEndValue(1.0)
        self._motion.valueChanged.connect(self._step)
        self._retitle()

    def _retitle(self) -> None:
        for category, heading in self.headings.items():
            heading.text = tr(f"apps.category.{category}", self.language)
            heading.update()

    def order(self) -> list[AppEntry]:
        """The apps in the order they are shown, top to bottom (then left to right in the grid)."""
        entries = ordered([tile.entry for tile in self.tiles], self.sort, self.language, self.usage)
        if self.view != "category":
            return entries
        return [entry for category in CATEGORIES for entry in entries if entry.category == category]

    def arrange(self, animate: bool = False) -> None:
        """Work out where everything goes, and go there (gliding, if asked and on show)."""
        s = self.scale
        pad, row, grid_h, heading_h = round(PAD * s), round(ROW_HEIGHT * s), round(GRID_HEIGHT * s), round(HEADING * s)
        width = max(self.width(), 2 * pad + 40)
        tiles = {tile.entry.id: tile for tile in self.tiles}
        places: dict[QWidget, QRect] = {}
        y = 2
        grid = self.view == "grid"
        for tile in self.tiles:
            tile.scale = s
        if grid:
            column = (width - 2 * pad) // 2
            for index, entry in enumerate(self.order()):
                places[tiles[entry.id]] = QRect(pad + (index % 2) * column, y + (index // 2) * grid_h, column, grid_h)
            y += -(-len(self.tiles) // 2) * grid_h
        else:
            shown: set[str] = set()
            for entry in self.order():
                if self.view == "category" and entry.category not in shown:
                    shown.add(entry.category)
                    places[self.headings[entry.category]] = QRect(pad, y, width - 2 * pad, heading_h)
                    y += heading_h
                places[tiles[entry.id]] = QRect(pad, y, width - 2 * pad, row)
                y += row
        for heading in self.headings.values():
            heading.setVisible(heading in places)
        for tile in self.tiles:
            tile.set_grid(grid)
        self.setMinimumHeight(y + 6)
        self._motion.stop()
        self._to = places
        if animate and self.isVisible():
            self._from = {widget: widget.geometry() for widget in places}
            self._motion.start()
        else:
            self._step(1.0)

    def _step(self, value) -> None:
        k = float(value)
        for widget, end in self._to.items():
            start = self._from.get(widget, end) if k < 1.0 else end
            widget.setGeometry(QRect(round(start.x() + (end.x() - start.x()) * k), round(start.y() + (end.y() - start.y()) * k),
                                     round(start.width() + (end.width() - start.width()) * k),
                                     round(start.height() + (end.height() - start.height()) * k)))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self.arrange()

    def set_language(self, language: str) -> None:
        self.language = language
        for tile in self.tiles:
            tile.set_language(language)
        self._retitle()
        self.arrange()      # names sort differently in another language


class PowerRow(_Pressable):
    """One line of the power block: an icon and a word."""

    chosen = pyqtSignal(str)

    def __init__(self, key: str, icon: str, parent: QWidget | None = None, arrow: bool = False):
        super().__init__(parent)
        self.key = key
        self.icon_name = icon
        self.arrow = arrow            # the control itself: its icon is the drawn one, and it has an arrow that turns as the block opens
        self.turn = 0.0
        self.reveal = 1.0             # an option fades in as the block opens
        self.label_text = ""
        self.setFixedHeight(ROW)

    def set_label(self, text: str) -> None:
        self.label_text = text
        self.setToolTip(text)
        self.setAccessibleName(text)
        self.update()

    def clicked(self) -> None:
        self.chosen.emit(self.key)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(self.reveal)
        hover, press = self._hover.value, self._press.value
        if hover > 0.01:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(colour("#102B42", hover))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(4, 3, -4, -3), 8, 8)
        tint = QColor("#FFFFFF") if hover > 0.5 else QColor("#B2C9DC")
        side = 18 - press
        if self.arrow:     # Power itself, in the accent
            icons.paint(p, self.icon_name, QRectF(15 + (18 - side) / 2, (self.height() - side) / 2, side, side),
                        QColor(theme.ACCENT_SOFT))
        else:      # what power can do, drawn in the failure colour's softer shade: it ends what is running
            icons.paint(p, self.icon_name, QRectF(15 + (18 - side) / 2, (self.height() - side) / 2, side, side),
                        blend(theme.POWER, theme.POWER_LIGHT, hover))
        left = 46
        p.setFont(font(13, QFont.Weight.Medium))
        p.setPen(tint)
        room = self.width() - left - (26 if self.arrow else 8)
        text = p.fontMetrics().elidedText(self.label_text, Qt.TextElideMode.ElideRight, room)
        p.drawText(QRectF(left, 0, room, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        if self.arrow:
            p.translate(self.width() - 18, self.height() / 2)
            p.rotate(180 * self.turn)
            icons.paint(p, "chevron-up", QRectF(-5, -5, 10, 10), QColor(theme.TEXT_2), weight=2.4)


class PowerBlock(QWidget):
    """Power, at the foot of the sidebar. Closed it is one line; clicking it opens the three things it can do."""

    chosen = pyqtSignal(str)          # "sleep", "power_off" or "reboot": asked for, not yet confirmed
    height_changed = pyqtSignal()

    def __init__(self, language: str = i18n.DEFAULT_LANGUAGE, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("power")
        self.expanded = False
        self._open = 0.0                                  # 0 closed .. 1 open
        self.toggle = PowerRow("power", "power", self, arrow=True)
        self.toggle.chosen.connect(lambda _key: self.set_expanded(not self.expanded))
        self._tray = QWidget(self)                        # clips the options as they slide out
        self.options = [PowerRow(action, POWER_ICONS[action], self._tray) for action in ACTIONS]
        for row in self.options:
            row.chosen.connect(self._choose)
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(EXPAND_MS)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(lambda v: self._set_open(float(v)))
        self.set_language(language)
        self._set_open(0.0)

    def set_language(self, language: str) -> None:
        self.toggle.set_label(tr("power.title", language))
        for row in self.options:
            row.set_label(tr(f"power.{row.key}", language))

    def labels(self) -> list[str]:
        return [row.label_text for row in self.options]

    def set_expanded(self, expanded: bool, now: bool = False) -> None:
        if expanded == self.expanded and not now:
            return
        self.expanded = expanded
        self._animation.stop()
        if now or not self.isVisible():
            self._set_open(1.0 if expanded else 0.0)
            return
        self._animation.setStartValue(self._open)
        self._animation.setEndValue(1.0 if expanded else 0.0)
        self._animation.start()

    def _choose(self, action: str) -> None:
        self.set_expanded(False)
        self.chosen.emit(action)

    def _set_open(self, value: float) -> None:
        self._open = value
        self.toggle.turn = value
        self.toggle.update()
        self.setFixedHeight(self.height_for(value))
        self._place()
        self.height_changed.emit()

    @staticmethod
    def height_for(opening: float) -> int:
        return PAD + round(len(ACTIONS) * ROW * opening) + ROW + PAD

    def _place(self) -> None:
        """The options sit in a tray just above the control, and are uncovered from it upwards."""
        width = max(self.width() - 2 * PAD, 0)
        bottom = self.height() - PAD
        total = len(ACTIONS) * ROW
        shown = round(total * self._open)
        self.toggle.setGeometry(PAD, bottom - ROW, width, ROW)
        self._tray.setGeometry(PAD, bottom - ROW - shown, width, shown)
        self._tray.setVisible(shown > 0)
        for index, row in enumerate(self.options):
            row.setGeometry(0, shown - total + index * ROW, width, ROW)
            row.reveal = self._open
            row.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor("#173C59"), 1))
        p.setBrush(colour("#061624", 0.9))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(PAD + 0.5, PAD + 0.5, -PAD - 0.5, -PAD - 0.5), 8, 8)
        if self._open > 0.01:        # a line between the options and the control
            p.setPen(QPen(colour("#173C59", self._open), 1))
            y = self.height() - PAD - ROW - 0.5
            p.drawLine(int(PAD + 10), int(y), int(self.width() - PAD - 10), int(y))


class _Header(QWidget):
    """The head of the app list: what it is, and the two buttons that change how it is shown and ordered."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedHeight(HEADER)
        self.title = ""
        self.view_button = IconButton("view-list", self)
        self.sort_button = IconButton("sort", self)

    def resizeEvent(self, event) -> None:
        y = (self.height() - self.view_button.height()) // 2 + 2
        self.sort_button.move(self.width() - PAD - 4 - self.sort_button.width(), y)
        self.view_button.move(self.sort_button.x() - 4 - self.view_button.width(), y)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setPen(QPen(QColor("#153047"), 1))
        p.drawLine(PAD + 10, 0, self.width() - PAD - 10, 0)
        p.setFont(font(10, QFont.Weight.DemiBold, 1.2 if self.title.isascii() else 0.0))   # spaced, Bangla breaks apart
        p.setPen(QColor(theme.TEXT_3))
        p.drawText(QRectF(PAD + 14, 4, self.view_button.x() - PAD - 18, self.height() - 4),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.title.upper())


class Brand(QWidget):
    """Blu AOS's mark at the top of the rail: four lit squares, the name, and under it what the machine is."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.scale = 1.0
        self.tagline = ""
        self.setFixedHeight(BRAND)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = self.scale
        left, top = 21 * s, 32 * s
        for i in range(4):
            x, y = left + (i % 2) * 21 * s, top + (i // 2) * 21 * s
            square = QRectF(x, y, 16 * s, 16 * s)
            fill = QLinearGradient(square.topLeft(), square.bottomRight())
            fill.setColorAt(0.0, QColor("#38BAFF"))
            fill.setColorAt(1.0, QColor("#126BFF"))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(fill)
            p.drawRoundedRect(square, 4 * s, 4 * s)
        x = left + 50 * s
        name = font(max(round(28 * s), 14), QFont.Weight.DemiBold, -1.1 * s)
        p.setFont(name)
        metrics = p.fontMetrics()
        p.setPen(QColor(theme.ACCENT))
        p.drawText(QRectF(x, 24 * s, 200 * s, 34 * s), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "Blu")
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(x + metrics.horizontalAdvance("Blu "), 24 * s, 200 * s, 34 * s),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "AOS")
        latin = self.tagline.isascii()               # Bangla is drawn larger and unspaced, or it smears at this size
        p.setFont(font(max(round(8.5 * s), 7), QFont.Weight.Medium, 1.1 * s) if latin
                  else font(max(round(10.5 * s), 9), QFont.Weight.Medium))
        p.setPen(QColor("#86A4BF"))
        p.drawText(QRectF(x, 58 * s, 118 * s, 30 * s), Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft
                   | Qt.TextFlag.TextWordWrap, self.tagline)       # "PRECISION CONTROL / CENTER", on two lines
        p.setPen(QPen(QColor("#183248"), 1))
        p.drawLine(QPointF(12 * s, self.height() - 0.5), QPointF(self.width() - 12 * s, self.height() - 0.5))


class HomeTile(_Pressable):
    """The Dashboard, first in the rail: the home screen, where no window is in front."""

    activated = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.scale = 1.0
        self.active = True
        self.label_text = ""
        self._front = Glide(self, 180, value=1.0)
        self.setFixedHeight(HOME_ROW)

    def set_label(self, text: str) -> None:
        self.label_text = text
        self.setAccessibleName(text)
        self.setToolTip(text)
        self.update()

    def set_active(self, active: bool) -> None:
        self.active = active
        self._front.to(1.0 if active else 0.0)

    def clicked(self) -> None:
        self.activated.emit()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        s = self.scale
        plate = QRectF(PAD, 22 * s, self.width() - 2 * PAD, 48 * s)
        paint_nav(p, plate, self._hover.value, self._front.value, s)
        icons.paint(p, "dashboard", QRectF(plate.left() + 18 * s, plate.center().y() - 10 * s, 20 * s, 20 * s),
                    QColor("#54BEFF") if self.active else QColor("#C6DDEC"))
        p.setFont(font(max(round(13 * s), 9), QFont.Weight.Normal))
        p.setPen(QColor("#FFFFFF") if self.active or self._hover.value > 0.5 else QColor("#B2C9DC"))
        p.drawText(QRectF(plate.left() + 54 * s, plate.top(), plate.width() - 60 * s, plate.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.label_text)


class Profile(QWidget):
    """The owner, over the power block: an avatar ring and the name, and what this is. Clicking it opens Settings."""

    clicked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.scale = 1.0
        self.owner = ""
        self.detail = ""
        self.setFixedHeight(PROFILE)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()

    def set_owner(self, name: str, detail: str) -> None:
        self.owner, self.detail = name, detail
        self.setAccessibleName(f"{name}, {detail}")
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = self.scale
        p.setPen(QPen(QColor("#173C59"), 1))
        p.drawLine(QPointF(12 * s, 0.5), QPointF(self.width() - 12 * s, 0.5))
        ring = QRectF(20 * s, (self.height() - 43 * s) / 2, 43 * s, 43 * s)
        p.setPen(QPen(QColor(theme.ACCENT), 1.2))
        p.setBrush(QColor("#0A2940"))
        p.drawEllipse(ring)
        icons.paint(p, "user", ring.adjusted(10 * s, 10 * s, -10 * s, -10 * s), QColor(theme.ACCENT_SOFT))
        left = ring.right() + 11 * s
        icons.paint(p, "chevron-right", QRectF(self.width() - 32 * s, self.height() / 2 - 8 * s, 16 * s, 16 * s),
                    QColor("#B2C9DC"))
        p.setFont(font(max(round(12 * s), 9), QFont.Weight.DemiBold))
        p.setPen(QColor(theme.TEXT))
        room = int(self.width() - left - 40 * s)
        p.drawText(QRectF(left, ring.top() + 3 * s, room, 18 * s), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self.owner, Qt.TextElideMode.ElideRight, room))
        p.setFont(font(max(round(10 * s), 8)))
        p.setPen(QColor(theme.TEXT_2))
        p.drawText(QRectF(left, ring.top() + 22 * s, room, 16 * s), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self.detail, Qt.TextElideMode.ElideRight, room))


class Sidebar(QFrame):
    app_selected = pyqtSignal(str)   # the screen of the app that was clicked
    power_chosen = pyqtSignal(str)   # a power option was clicked (the shell asks before acting)
    home_selected = pyqtSignal()     # the Dashboard was clicked

    def __init__(self, apps: list[AppEntry] | None = None, language: str = i18n.DEFAULT_LANGUAGE,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setFixedWidth(WIDTH)
        self.language = language
        self.animate = True
        self.active: str | None = None    # the screen of the app whose window is in front
        self.scale = 1.0
        self.brand = Brand()
        self.home = HomeTile()
        self.home.activated.connect(self.home_selected)
        self.profile = Profile()
        self.profile.clicked.connect(lambda: self.app_selected.emit("settings"))
        self.header = _Header()
        self.list = AppList(list(APPS if apps is None else apps), language)
        self.tiles = self.list.tiles
        for tile in self.tiles:
            tile.activated.connect(lambda entry: self.app_selected.emit(entry.screen))
        self.scroll = ScrollPane(self.list)
        self.power = PowerBlock(language)
        self.power.chosen.connect(self.power_chosen)
        self.view_menu: MenuFlyout | None = None      # made when first asked for, on the shell's own window
        self.sort_menu: MenuFlyout | None = None
        self.header.view_button.pressed.connect(self.open_view_menu)
        self.header.sort_button.pressed.connect(self.open_sort_menu)

        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.brand)
        column.addWidget(self.home)
        column.addWidget(self.header)
        column.addWidget(self.scroll, 1)
        column.addWidget(self.profile)
        column.addWidget(self.power)

        saved_view, saved_sort, usage = settings.get(VIEW_SETTING), settings.get(SORT_SETTING), settings.get(USAGE_SETTING)
        self.list.view = saved_view if saved_view in VIEWS else "list"
        self.list.sort = saved_sort if saved_sort in SORTS else "standard"
        self.list.usage = usage if isinstance(usage, dict) else {}
        self.set_language(language)

    # --- how the list is shown and ordered ----------------------------------------------------

    @property
    def view(self) -> str:
        return self.list.view

    @property
    def sort(self) -> str:
        return self.list.sort

    def set_view(self, view: str) -> None:
        if view in VIEWS and view != self.list.view:
            self.list.view = view
            settings.put(VIEW_SETTING, view)
            self.header.view_button.set_icon(VIEW_ICONS[view])
            self.list.arrange(animate=self.animate)
            self.scroll.refit()

    def set_sort(self, sort: str) -> None:
        if sort in SORTS and sort != self.list.sort:
            self.list.sort = sort
            settings.put(SORT_SETTING, sort)
            self.list.arrange(animate=self.animate)

    def note_use(self, app_id: str, now: float | None = None) -> None:
        """An app was opened: remember it, for the orders that go by use."""
        count, _last = self.list.usage.get(app_id) or [0, 0]
        self.list.usage[app_id] = [count + 1, now if now is not None else time.time()]
        settings.put(USAGE_SETTING, self.list.usage)
        if self.list.sort in ("recent", "most"):
            self.list.arrange(animate=self.animate)

    def _menu(self, current: MenuFlyout | None) -> MenuFlyout:
        if current is None or current.parentWidget() is not self.window():
            current = MenuFlyout(self.window(), animate=self.animate)
        return current

    def _place_menu(self, menu: MenuFlyout, button: IconButton) -> None:
        anchor = QRect(button.mapTo(self.window(), button.rect().topLeft()), button.size())
        menu.anchor = button
        menu.place(anchor, align="left")

    def open_view_menu(self) -> None:
        if self.view_menu is not None and self.view_menu.is_open():
            self.view_menu.close_flyout()
            return
        first = self.view_menu is None
        self.view_menu = self._menu(self.view_menu)
        if first:
            self.view_menu.chosen.connect(self.set_view)
            self.view_menu.opened.connect(lambda: self.header.view_button.set_lit(True))
            self.view_menu.closed.connect(lambda: self.header.view_button.set_lit(False))
        self.view_menu.set_items(
            [MenuItem(view, tr(f"apps.view.{view}", self.language), VIEW_ICONS[view], view == self.view) for view in VIEWS],
            tr("apps.view", self.language))
        self._place_menu(self.view_menu, self.header.view_button)
        self.view_menu.open()

    def open_sort_menu(self) -> None:
        if self.sort_menu is not None and self.sort_menu.is_open():
            self.sort_menu.close_flyout()
            return
        first = self.sort_menu is None
        self.sort_menu = self._menu(self.sort_menu)
        if first:
            self.sort_menu.chosen.connect(self.set_sort)
            self.sort_menu.opened.connect(lambda: self.header.sort_button.set_lit(True))
            self.sort_menu.closed.connect(lambda: self.header.sort_button.set_lit(False))
        self.sort_menu.set_items(
            [MenuItem(sort, tr(f"apps.sort.{sort}", self.language), "", sort == self.sort) for sort in SORTS],
            tr("apps.sort", self.language))
        self._place_menu(self.sort_menu, self.header.sort_button)
        self.sort_menu.open()

    # --- painting, language, state ---------------------------------------------------------------

    def set_scale(self, scale: float) -> None:
        self.scale = scale
        self.setFixedWidth(int(WIDTH * scale))
        for part, height in ((self.brand, BRAND), (self.home, HOME_ROW), (self.profile, PROFILE)):
            part.scale = scale
            part.setFixedHeight(int(height * scale))
            part.update()
        self.list.scale = scale
        self.list.arrange()
        self.scroll.refit()

    def set_owner(self, name: str, detail: str = "") -> None:
        self.profile.set_owner(name, detail or tr("rail.this_computer", self.language))

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        band = QLinearGradient(QRectF(self.rect()).topLeft(), QRectF(self.rect()).bottomRight())
        band.setColorAt(0.0, QColor("#061624"))
        band.setColorAt(0.6, QColor("#03101D"))
        band.setColorAt(1.0, QColor("#071E33"))
        p.fillRect(self.rect(), band)
        p.setPen(QPen(QColor("#1D4561"), 1))
        p.drawLine(QPointF(self.width() - 0.5, 0), QPointF(self.width() - 0.5, self.height()))

    def set_language(self, language: str) -> None:
        self.language = language
        self.header.title = tr("apps.title", language)
        self.brand.tagline = tr("rail.tagline", language).upper() if language == "en" else tr("rail.tagline", language)
        self.brand.update()
        self.home.set_label(tr("app.home", language))
        if self.profile.owner:
            self.profile.set_owner(self.profile.owner, tr("rail.this_computer", language))
        self.header.view_button.set_icon(VIEW_ICONS[self.view])
        self.header.view_button.set_label(tr("apps.view", language))
        self.header.sort_button.set_label(tr("apps.sort", language))
        self.header.update()
        self.list.set_language(language)
        self.power.set_language(language)
        self.scroll.refit()

    def set_states(self, states: dict[str, str], active: str | None) -> None:
        """Mark which apps are open or minimised (`states`: screen -> "open" / "minimised"), and
        highlight the one in front."""
        names = {t.entry.screen for t in self.tiles}
        self.active = active if active in names else None
        self.home.set_active(self.active is None)
        for tile in self.tiles:
            tile.set_state(states.get(tile.entry.screen, "closed"), tile.entry.screen == self.active)

    def tile(self, screen: str) -> AppTile | None:
        return next((t for t in self.tiles if t.entry.screen == screen), None)

    def visible_names(self) -> list[str]:
        """The apps' names, in the order they are shown."""
        return [tr(f"app.{entry.id}", self.language) for entry in self.list.order()]

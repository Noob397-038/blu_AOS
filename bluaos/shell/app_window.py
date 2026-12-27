"""An app's window: a title bar with minimise, maximise and close, and the app beneath it.

It is a widget inside the shell, not a window of the system's: the shell is one locked, fullscreen
surface, and these live on the stage, over Blu. Dragging the title bar moves it, the frame around
the app resizes it, and a double click on the title bar maximises it. What "minimised", "maximised"
and "in front" mean is the WindowManager's business (bluaos/shell/windows.py); a window only says
what was asked of it.
"""

from PyQt6.QtCore import QPoint, QRect, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPalette, QPen
from PyQt6.QtWidgets import QAbstractButton, QWidget

from bluaos import i18n, icons, theme
from bluaos.shell.cards import Glide, blend, colour, font
from bluaos.shell.sidebar import APP_ICONS

TITLE_HEIGHT = 40
BEZEL = 6              # the frame around the app: what is grabbed to resize, and room for the round corners
RADIUS = 12
CORNER = 20            # how far along an edge a corner's grip reaches
MIN_WIDTH, MIN_HEIGHT = 440, 320
KEEP = 96              # how much of a title bar stays within reach when a window is dragged off an edge
RESTORE_AFTER = 8      # how far a maximised window is dragged before it comes back to its own size
BUTTON = (34, 26)

_CURSORS = {
    "l": Qt.CursorShape.SizeHorCursor, "r": Qt.CursorShape.SizeHorCursor,
    "t": Qt.CursorShape.SizeVerCursor, "b": Qt.CursorShape.SizeVerCursor,
    "tl": Qt.CursorShape.SizeFDiagCursor, "br": Qt.CursorShape.SizeFDiagCursor,
    "tr": Qt.CursorShape.SizeBDiagCursor, "bl": Qt.CursorShape.SizeBDiagCursor,
}


class TitleButton(QAbstractButton):
    """One of a window's three controls: an icon that lights up under the pointer."""

    def __init__(self, icon: str, parent: QWidget, danger: bool = False):
        super().__init__(parent)
        self.icon_name = icon
        self.danger = danger
        self.setFixedSize(*BUTTON)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._hover = Glide(self, 120)

    def set_icon(self, icon: str) -> None:
        self.icon_name = icon
        self.update()

    def enterEvent(self, event) -> None:
        self._hover.to(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover.to(0.0)
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        lit = self._hover.value
        if lit > 0.01:
            wash = theme.DANGER if self.danger else theme.TEXT
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(colour(wash, (0.85 if self.danger else 0.12) * lit * (1.25 if self.isDown() else 1.0)))
            p.drawRoundedRect(QRectF(self.rect()), 7, 7)
        tint = blend(theme.TEXT, theme.BACKGROUND if self.danger else theme.TEXT, lit, 0.72 + 0.28 * lit)
        side = 14.0
        icons.paint(p, self.icon_name, QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side), tint, weight=2.0)


class AppWindow(QWidget):
    close_requested = pyqtSignal(str)
    minimise_requested = pyqtSignal(str)
    maximise_requested = pyqtSignal(str)   # maximise, or put back if it already is
    pressed = pyqtSignal(str)              # the pointer went down on its frame or title bar
    reshaped = pyqtSignal(str)             # the user moved or resized it
    other_screen_requested = pyqtSignal(str)      # send it to the other screen (there are two, each with room of its own)
    dropped_outside = pyqtSignal(str, QPoint)     # it was dragged by its title bar and let go off its own screen: where

    def __init__(self, app_id: str, language: str = i18n.DEFAULT_LANGUAGE, parent: QWidget | None = None):
        super().__init__(parent)
        self.app_id = app_id
        self.title = ""
        self.own_title = ""                          # an installed app's own name (its window is "app:<id>")
        self.active = False
        self.maximised = False
        self.minimised = False
        self.normal_geometry: QRect | None = None   # where it goes back to from maximised
        self.host = None                            # the ScreenHost showing the app (set by whoever fills the window)
        self.focus_widget: QWidget | None = None    # what takes the keyboard when the window comes forward
        self.arriving: object | None = None         # set while it is on its way in (see WindowManager)
        self.setMouseTracking(True)
        self.setMinimumSize(MIN_WIDTH, MIN_HEIGHT)
        self.setAccessibleName(app_id)

        self.content = QWidget(self)                 # the app's screen goes in here
        self.content.setObjectName("window-content")
        # Solid from edge to edge, and it says so: whatever moves on the stage behind a window (Blu,
        # all day long) is then not drawn under it, and the window is not drawn again for its sake.
        surface = self.content.palette()
        surface.setColor(QPalette.ColorRole.Window, QColor(theme.PANEL))
        self.content.setPalette(surface)
        self.content.setAutoFillBackground(True)
        self.minimise_button = TitleButton("minimise", self)
        self.maximise_button = TitleButton("maximise", self)
        self.close_button = TitleButton("close", self, danger=True)
        self.screen_button = TitleButton("external", self)      # only there while there is another screen to send it to
        self.screen_button.hide()
        self.screen_button.clicked.connect(lambda: self.other_screen_requested.emit(self.app_id))
        self.minimise_button.clicked.connect(lambda: self.minimise_requested.emit(self.app_id))
        self.maximise_button.clicked.connect(lambda: self.maximise_requested.emit(self.app_id))
        self.close_button.clicked.connect(lambda: self.close_requested.emit(self.app_id))

        self._focus = Glide(self, 160)
        self._drag: tuple[str, QPoint, QRect] | None = None   # (what, where the pointer went down, the geometry then)
        self.set_language(language)

    # --- what it shows ------------------------------------------------------------------

    def set_language(self, language: str) -> None:
        self.title = self.own_title or i18n.tr(f"app.{self.app_id}", language)
        maximise = "window.restore" if self.maximised else "window.maximise"
        for button, key in ((self.minimise_button, "window.minimise"), (self.maximise_button, maximise),
                            (self.close_button, "window.close"), (self.screen_button, "window.other_screen")):
            button.setToolTip(i18n.tr(key, language))
            button.setAccessibleName(i18n.tr(key, language))
        self._language = language
        self.update()

    def set_active(self, active: bool) -> None:
        if active != self.active:
            self.active = active
            self._focus.to(1.0 if active else 0.0)

    def set_maximised(self, maximised: bool) -> None:
        self.maximised = maximised
        self.maximise_button.set_icon("restore" if maximised else "maximise")
        self.set_language(self._language)
        self.unsetCursor()

    def set_movable(self, movable: bool) -> None:
        """Whether there is another screen it can be sent to: its title bar then has the button for it."""
        if movable != self.screen_button.isVisibleTo(self):
            self.screen_button.setVisible(movable)
            self.update()

    def title_bar(self) -> QRect:
        return QRect(0, 0, self.width(), TITLE_HEIGHT)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.content.setGeometry(BEZEL, TITLE_HEIGHT, max(self.width() - 2 * BEZEL, 0),
                                 max(self.height() - TITLE_HEIGHT - BEZEL, 0))
        width, height = BUTTON
        x = self.width() - 8 - width
        y = (TITLE_HEIGHT - height) // 2 + 1
        for button in (self.close_button, self.maximise_button, self.minimise_button, self.screen_button):
            button.move(x, y)
            x -= width + 2

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        focus = self._focus.value
        outline = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        shape = QPainterPath()
        shape.addRoundedRect(outline, RADIUS, RADIUS)
        p.fillPath(shape, QColor(theme.PANEL))
        p.save()
        p.setClipPath(shape)
        p.fillRect(QRectF(0, 0, self.width(), TITLE_HEIGHT), blend(theme.PANEL, theme.SURFACE, focus))
        p.restore()
        p.setPen(QPen(blend(theme.HAIRLINE, theme.LINE_STRONG, focus), 1))      # the design's border, stronger in front
        p.drawLine(QPoint(1, TITLE_HEIGHT), QPoint(self.width() - 2, TITLE_HEIGHT))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(shape)

        tint = colour(theme.TEXT, 0.50 + 0.50 * focus)
        # The app's own icon, as the rail draws it (the design's Lucide set, in its soft blue).
        glyph = APP_ICONS.get(self.app_id, self.app_id)
        icons.paint(p, glyph if glyph in icons.ICONS else "file", QRectF(14, (TITLE_HEIGHT - 16) / 2 + 1, 16, 16),
                    colour(theme.ACCENT_SOFT, 0.55 + 0.45 * focus))
        p.setFont(font(13, QFont.Weight.Medium))
        p.setPen(tint)
        last = self.screen_button if self.screen_button.isVisibleTo(self) else self.minimise_button
        room = last.x() - 42 - 8
        text = p.fontMetrics().elidedText(self.title, Qt.TextElideMode.ElideRight, max(room, 0))
        p.drawText(QRectF(42, 1, max(room, 0), TITLE_HEIGHT), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)

    # --- moving and resizing ---------------------------------------------------------------

    def zone(self, pos: QPoint) -> str:
        """What a press at `pos` would take hold of: an edge or corner ("l", "tr", ...), the title
        bar ("move"), or nothing ("")."""
        x, y, w, h = pos.x(), pos.y(), self.width(), self.height()
        if not self.maximised:
            near_left, near_right = x < BEZEL, x >= w - BEZEL
            near_top, near_bottom = y < BEZEL - 2, y >= h - BEZEL
            if near_left or near_right or near_top or near_bottom:
                vertical = "t" if y < CORNER and (near_top or near_left or near_right) else \
                           "b" if y >= h - CORNER and (near_bottom or near_left or near_right) else ""
                horizontal = "l" if x < CORNER and (near_left or near_top or near_bottom) else \
                             "r" if x >= w - CORNER and (near_right or near_top or near_bottom) else ""
                return (vertical + horizontal) or ("l" if near_left else "r" if near_right else "t" if near_top else "b")
        return "move" if y < TITLE_HEIGHT else ""

    def _bounds(self) -> QRect:
        parent = self.parentWidget()
        return parent.rect() if parent is not None else QRect(0, 0, 100000, 100000)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.pressed.emit(self.app_id)
        what = self.zone(event.position().toPoint())
        if what == "move" and self.maximised:
            # A maximised window dragged by its title bar comes back to its own size under the pointer, and goes
            # where it is dragged, to the other screen too (setup 02: a maximised window would not move at all).
            self._drag = ("restore", event.globalPosition().toPoint(), self.geometry())
        elif what and not self.maximised:
            self._drag = (what, event.globalPosition().toPoint(), self.geometry())

    def mouseMoveEvent(self, event) -> None:
        if self._drag is None:
            self.setCursor(_CURSORS.get(self.zone(event.position().toPoint()), Qt.CursorShape.ArrowCursor))
            return
        what, origin, start = self._drag
        delta = event.globalPosition().toPoint() - origin
        if what == "restore":
            if delta.manhattanLength() < RESTORE_AFTER:
                return
            across = (origin.x() - self.mapToGlobal(QPoint(0, 0)).x()) / max(self.width(), 1)   # where along the bar it was held
            self.maximise_requested.emit(self.app_id)                                           # back to its own size
            if self.maximised:
                self._drag = None
                return
            grip = QPoint(int(self.width() * across), TITLE_HEIGHT // 2)
            here = self.parentWidget().mapFromGlobal(origin) if self.parentWidget() is not None else origin
            self.move(here - grip)
            what, start = "move", self.geometry()
            self._drag = (what, origin, start)
        bounds = self._bounds()
        if what == "move":
            x = min(max(start.x() + delta.x(), KEEP - start.width()), bounds.width() - KEEP)
            y = min(max(start.y() + delta.y(), 0), max(bounds.height() - TITLE_HEIGHT, 0))
            self.move(x, y)
        else:
            left, top, right, bottom = start.left(), start.top(), start.left() + start.width(), start.top() + start.height()
            if "l" in what:
                left = min(max(left + delta.x(), 0), right - MIN_WIDTH)
            if "r" in what:
                right = max(min(right + delta.x(), bounds.width()), left + MIN_WIDTH)
            if "t" in what:
                top = min(max(top + delta.y(), 0), bottom - MIN_HEIGHT)
            if "b" in what:
                bottom = max(min(bottom + delta.y(), bounds.height()), top + MIN_HEIGHT)
            self.setGeometry(left, top, right - left, bottom - top)
        self.reshaped.emit(self.app_id)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            moved = self._drag is not None and self._drag[0] == "move"     # ("restore": held, and let go where it was)
            self._drag = None
            where = event.globalPosition().toPoint()
            if moved and not self.window().geometry().contains(where):
                self.dropped_outside.emit(self.app_id, where)       # let go on the other screen: it goes there

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.zone(event.position().toPoint()) == "move":
            self._drag = None
            self.maximise_requested.emit(self.app_id)

    def leaveEvent(self, event) -> None:
        if self._drag is None:
            self.unsetCursor()
        super().leaveEvent(event)

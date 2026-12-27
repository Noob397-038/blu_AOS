"""The windows on the stage: which apps are open, which is in front, where each one is.

`WindowLayer` is the clear sheet over the stage that the windows live on; it draws their shadows and
nothing else, so Blu stays visible behind and between them. When a second screen has room of its own
there is a second such sheet on it, and a window can be sent from one to the other. `WindowManager` keeps the rules: one
window per app, the one last used in front, a minimised window out of sight but still running, a
maximised one filling the stage. `Ghost` is the outline that travels between a window and its icon
in the sidebar, so opening, minimising and closing read as movement instead of a jump.
"""

from typing import Callable

from PyQt6.QtCore import QEasingCurve, QEvent, QObject, QPoint, QRect, QRectF, Qt, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QPainter, QPen, QPixmap, QRegion
from PyQt6.QtWidgets import QApplication, QWidget

from bluaos import i18n, icons, theme
from bluaos.shell.app_window import MIN_HEIGHT, MIN_WIDTH, RADIUS, TITLE_HEIGHT, AppWindow
from bluaos.shell.cards import blend, colour

FLY_MS = 200            # a ghost's journey
SETTLE_MS = 120         # and how long it takes to clear once the window is there
CASCADE = 30            # each new window opens this much down and right of the last
# How much of the stage a new window takes: (width, height).
SHARE = {"browser": (0.90, 0.92), "performance": (0.94, 0.94)}
DEFAULT_SHARE = (0.74, 0.84)
SHADOW = 14


SHADOW_DROP = 2          # the light is above: a shadow sits this far below its window
_EDGE = RADIUS + SHADOW + 2   # how much of a shadow's picture is corner


def shadow_box(geometry: QRect) -> QRect:
    """Everything a window at `geometry` darkens: itself and the shadow around it."""
    return geometry.adjusted(-SHADOW - 1, -SHADOW - 1 + SHADOW_DROP, SHADOW + 1, SHADOW + 1 + SHADOW_DROP)


class WindowLayer(QWidget):
    """Where the windows are. It has no background of its own, and takes the pointer only where a window (or its
    shadow) is: everything else of what it lies over (the dashboard's dock, the nucleus, its areas) is clicked and
    pointed at through it. With no window showing it takes none at all."""

    resized = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("window-layer")
        self._shadows: dict[bool, QPixmap] = {}     # a shadow drawn once, for the window in front and for the rest
        self._reshape()

    def windows(self) -> list[AppWindow]:
        return [child for child in self.children() if isinstance(child, AppWindow)]   # back to front

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.resized.emit()
        self._reshape()

    # --- where it takes the pointer ---------------------------------------------------------------------------

    def childEvent(self, event) -> None:
        super().childEvent(event)
        if event.type() == QEvent.Type.ChildAdded and event.child().isWidgetType():
            event.child().installEventFilter(self)
        if event.type() in (QEvent.Type.ChildAdded, QEvent.Type.ChildRemoved):
            self._reshape()

    def eventFilter(self, obj, event) -> bool:
        if event.type() in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide) \
                and isinstance(obj, QWidget) and obj.parentWidget() is self:
            self._reshape()
        return False

    def reach(self) -> QRegion:
        """Where it takes the pointer: each window showing on it, with its shadow."""
        region = QRegion()
        for child in self.children():
            if isinstance(child, QWidget) and child.isVisibleTo(self):
                box = shadow_box(child.geometry()) if isinstance(child, AppWindow) and not child.maximised \
                    else child.geometry()
                region = region.united(QRegion(box))
        return region

    def _reshape(self) -> None:
        region = self.reach()
        if region.isEmpty():
            self.clearMask()
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        else:
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
            self.setMask(region)

    def _shadow(self, active: bool) -> QPixmap:
        """The shadow of a small window, to be cut into corners and edges and laid round a real one."""
        if active not in self._shadows:
            side = 2 * _EDGE + 2
            picture = QPixmap(side, side)
            picture.fill(Qt.GlobalColor.transparent)
            p = QPainter(picture)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setBrush(Qt.BrushStyle.NoBrush)
            box = QRectF(SHADOW + 1.5, SHADOW + 1.5, side - 2 * SHADOW - 3, side - 2 * SHADOW - 3)
            depth = 1.0 if active else 0.6
            for i in range(1, SHADOW + 1):
                fall = (1.0 - i / (SHADOW + 1)) ** 2
                p.setPen(QPen(colour("#000000", 0.085 * fall * depth), 1.6))
                p.drawRoundedRect(box.adjusted(-i, -i, i, i), RADIUS + i, RADIUS + i)
            p.end()
            self._shadows[active] = picture
        return self._shadows[active]

    def paintEvent(self, event) -> None:
        dirty = event.rect()
        p = QPainter(self)
        for window in self.windows():
            if not window.isVisible() or window.maximised:
                continue
            box = shadow_box(window.geometry())
            if not box.intersects(dirty):
                continue
            picture = self._shadow(window.active)
            e, side = _EDGE, picture.width()
            xs = ((box.left(), e, 0, e), (box.left() + e, box.width() - 2 * e, e, side - 2 * e), (box.right() + 1 - e, e, side - e, e))
            ys = ((box.top(), e, 0, e), (box.top() + e, box.height() - 2 * e, e, side - 2 * e), (box.bottom() + 1 - e, e, side - e, e))
            for row, (y, h, sy, sh) in enumerate(ys):
                for column, (x, w, sx, sw) in enumerate(xs):
                    if (row, column) == (1, 1) or w <= 0 or h <= 0:
                        continue                    # the middle is the window itself
                    target = QRect(x, y, w, h)
                    if target.intersects(dirty):
                        p.drawPixmap(target, picture, QRect(sx, sy, sw, sh))


class Ghost(QWidget):
    """A window's outline in flight. It belongs to the shell's own window, so it can cross from the
    sidebar to the stage; it never takes a click."""

    def __init__(self, parent: QWidget, app_id: str):
        super().__init__(parent)
        self.app_id = app_id
        self.strength = 0.0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._flight = QVariantAnimation(self)
        self._flight.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._clear = QVariantAnimation(self)
        self._clear.setEasingCurve(QEasingCurve.Type.OutQuad)

    def fly(self, start: QRect, end: QRect, appearing: bool, arrived: Callable[[], None] | None = None) -> None:
        """Travel from `start` to `end`. `appearing`: grow solid on the way and clear once there (a
        window is about to be where it lands). Otherwise fade out on the way (one has just left)."""
        def step(value) -> None:
            k = float(value)
            self.setGeometry(QRect(
                round(start.x() + (end.x() - start.x()) * k), round(start.y() + (end.y() - start.y()) * k),
                max(round(start.width() + (end.width() - start.width()) * k), 1),
                max(round(start.height() + (end.height() - start.height()) * k), 1)))
            self.strength = min(k * 1.6, 1.0) if appearing else 1.0 - k
            self.update()

        def landed() -> None:
            if arrived is not None:
                arrived()
            if not appearing:
                self.deleteLater()
                return
            self._clear.setDuration(SETTLE_MS)
            self._clear.setStartValue(1.0)
            self._clear.setEndValue(0.0)
            self._clear.valueChanged.connect(lambda v: (setattr(self, "strength", float(v)), self.update()))
            self._clear.finished.connect(self.deleteLater)
            self._clear.start()

        self._flight.setDuration(FLY_MS)
        self._flight.setStartValue(0.0)
        self._flight.setEndValue(1.0)
        self._flight.valueChanged.connect(step)
        self._flight.finished.connect(landed)
        step(0.0)
        self.show()
        self.raise_()
        self._flight.start()

    def paintEvent(self, event) -> None:
        if self.strength <= 0.01:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(self.strength)
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = min(RADIUS, box.width() / 4, box.height() / 4)
        p.setPen(QPen(blend(theme.HAIRLINE, theme.TEXT, 0.3), 1))
        p.setBrush(colour(theme.PANEL, 0.94))
        p.drawRoundedRect(box, radius, radius)
        side = min(max(min(box.width(), box.height()) * 0.26, 16.0), 56.0)
        if self.app_id in icons.ART:
            icons.paint_art(p, self.app_id, QRectF((box.width() - side) / 2, (box.height() - side) / 2, side, side), 0.9)


class WindowManager(QObject):
    changed = pyqtSignal()    # something opened, closed, was minimised, or came to the front

    def __init__(self, layer: WindowLayer, populate: Callable[[AppWindow], None],
                 dispose: Callable[[AppWindow], None], language: str = i18n.DEFAULT_LANGUAGE,
                 anchor: Callable[[str], QRect | None] | None = None, animate: bool = True,
                 full: WindowLayer | None = None, room: Callable[[], QRect | None] | None = None):
        super().__init__(layer)
        self.layer = layer
        self.room = room                # where a new window opens, in the layer's coordinates (None: a share of it)
        # A maximised window on the main screen has the whole screen, over the rail and the top bar: it is moved
        # to `full` (a layer over the whole frame, shown only while one is there), and back when it is put back.
        self.full = full
        self.animate = animate
        self._populate = populate       # puts an app's screen into its new window
        self._dispose = dispose         # and takes it out again before the window goes
        self._anchor = anchor           # where an app's icon is, in the shell window's coordinates
        self._language = language
        self._windows: dict[str, AppWindow] = {}
        self._stack: list[str] = []     # back to front; a minimised window keeps its place
        self._opened = 0
        self.second: WindowLayer | None = None      # the sheet on a second screen, while that screen has room of its own
        layer.resized.connect(self._fit)
        if full is not None:
            full.resized.connect(self._fit)
        QApplication.instance().installEventFilter(self)

    # --- two screens ------------------------------------------------------------------------

    def set_second(self, layer: WindowLayer | None) -> None:
        """Say where windows can also live: the sheet on the second screen, or None when that screen has
        gone or is no longer room of its own. Windows that were on it come back to the main screen."""
        if layer is self.second:
            return
        if self.second is not None:
            for window in self._windows.values():
                if window.parentWidget() is self.second:
                    self._place(window, self.full if window.maximised and self.full is not None else self.layer)
            self._sync_full()
            try:
                self.second.resized.disconnect(self._fit)
            except (TypeError, RuntimeError):
                pass                                    # the sheet went with its screen
        self.second = layer
        if layer is not None:
            layer.resized.connect(self._fit)
        for window in self._windows.values():
            window.set_movable(layer is not None)
        self._sync()

    def on_second(self, app_id: str) -> bool:
        """Whether the app's window is on the second screen."""
        window = self._windows.get(app_id)
        return window is not None and self.second is not None and window.parentWidget() is self.second

    def send(self, app_id: str) -> None:
        """Move a window to the other screen (the button in its title bar)."""
        window = self._windows.get(app_id)
        if window is None or self.second is None:
            return
        here = window.parentWidget() is not self.second
        self._place(window, self.second if here else (self.full if window.maximised and self.full is not None else self.layer))
        self._sync_full()
        self.focus(app_id)

    def _dropped(self, app_id: str, where: QPoint) -> None:
        """A window was dragged by its title bar and let go at `where` on the screen: if that is the other
        screen, it goes there, under the pointer."""
        window = self._windows.get(app_id)
        if window is None or self.second is None:
            return
        target = self.layer if window.parentWidget() is self.second else self.second
        spot = target.mapFromGlobal(where)
        if target.rect().contains(spot):
            self._place(window, target, spot)
            self._sync_full()
            self.focus(app_id)

    def _place(self, window: AppWindow, layer: WindowLayer, at: QPoint | None = None) -> None:
        """Put a window on a sheet: in its middle, or with its title bar under `at`; a maximised one fills it."""
        showing = not window.minimised and window.arriving is None
        before = window.parentWidget()
        window.setParent(layer)                          # which also takes it off the screen
        if window.maximised:
            window.setGeometry(layer.rect())
        else:
            size = window.size()
            corner = QPoint((layer.width() - size.width()) // 2, (layer.height() - size.height()) // 2) if at is None \
                else QPoint(at.x() - size.width() // 2, at.y() - TITLE_HEIGHT // 2)
            window.setGeometry(self._clamped(QRect(corner, size), layer))
        if showing:
            window.show()
        for sheet in (before, layer):
            if sheet is not None:
                sheet.update()

    # --- what is open ---------------------------------------------------------------------

    def window(self, app_id: str) -> AppWindow | None:
        return self._windows.get(app_id)

    def open_apps(self) -> list[str]:
        return list(self._stack)

    def status(self, app_id: str) -> str:
        """"closed", "open" or "minimised"."""
        window = self._windows.get(app_id)
        if window is None:
            return "closed"
        return "minimised" if window.minimised else "open"

    @property
    def active(self) -> str | None:
        """The app in front, if any window is showing."""
        for app_id in reversed(self._stack):
            if not self._windows[app_id].minimised:
                return app_id
        return None

    def main_sheet(self, window: AppWindow) -> bool:
        """Whether the window is on the main screen (on the home screen's layer, or maximised over the whole frame)."""
        return window.parentWidget() is self.layer or (self.full is not None and window.parentWidget() is self.full)

    def _sync_full(self) -> None:
        """The whole-screen layer is there while a maximised window is on it, and only then."""
        if self.full is None:
            return
        busy = any(w.parentWidget() is self.full and not w.minimised for w in self._windows.values())
        if busy and not self.full.isVisible():
            self.full.setGeometry(self.full.parentWidget().rect() if self.full.parentWidget() else self.full.rect())
            self.full.show()
        elif not busy and self.full.isVisible():
            self.full.hide()
        if busy:
            self.full.raise_()
        self.full_changed()

    def full_changed(self) -> None:
        """Said to whoever lays things over the whole-screen layer (the shell: the rail, the top bar, its panels)."""
        self.changed.emit()

    def covered(self) -> bool:
        """Whether a maximised window is hiding the whole stage (one on the second screen hides nothing of it)."""
        return any(w.maximised and not w.minimised and self.main_sheet(w) for w in self._windows.values())

    # --- what the user asks for --------------------------------------------------------------

    def open(self, app_id: str) -> AppWindow:
        """Open the app's window; if it is already open, bring it back and to the front."""
        window = self._windows.get(app_id)
        if window is None:
            window = AppWindow(app_id, self._language, self.layer)
            window.setGeometry(self._first_geometry(app_id))
            window.hide()
            window.close_requested.connect(self.close)
            window.minimise_requested.connect(self.minimise)
            window.maximise_requested.connect(self.toggle_maximise)
            window.pressed.connect(self.focus)
            window.other_screen_requested.connect(self.send)
            window.dropped_outside.connect(self._dropped)
            window.set_movable(self.second is not None)
            window.installEventFilter(self)
            self._windows[app_id] = window
            self._stack.append(app_id)
            self._opened += 1
            self._populate(window)
            self._appear(window)
        elif window.minimised:
            window.minimised = False
            self._appear(window)
            self._shown_again(window)
        self.focus(app_id)
        return window

    def focus(self, app_id: str) -> None:
        window = self._windows.get(app_id)
        if window is None or window.minimised:
            return
        if self._stack[-1:] != [app_id]:
            self._stack.remove(app_id)
            self._stack.append(app_id)
        window.raise_()
        if window.isVisible() and not window.window().isActiveWindow():
            window.window().activateWindow()            # it is on the other screen: the keyboard goes there with it
        if window.focus_widget is not None and window.isVisible():
            window.focus_widget.setFocus()
        self._sync()

    def minimise(self, app_id: str) -> None:
        window = self._windows.get(app_id)
        if window is None or window.minimised:
            return
        start = self._in_shell(window.geometry())
        window.minimised = True
        window.arriving = None
        window.hide()
        if self.main_sheet(window):         # from the other screen it simply goes: nothing flies between screens
            self._leave(app_id, start, self._anchor(app_id) if self._anchor else None)
        self._sync_full()
        self._sync()

    def toggle_maximise(self, app_id: str) -> None:
        window = self._windows.get(app_id)
        if window is None:
            return
        before = self._in_shell(window.geometry())
        sheet = window.parentWidget()
        if window.maximised:
            window.set_maximised(False)
            if self.full is not None and sheet is self.full:          # off the whole screen, back into the frame
                self._place(window, self.layer)
                sheet = self.layer
            window.setGeometry(self._clamped(window.normal_geometry or self._first_geometry(app_id), sheet))
        else:
            window.normal_geometry = window.geometry()
            window.set_maximised(True)
            if self.full is not None and sheet is self.layer:         # the whole screen, over the rail and the top bar
                self._place(window, self.full)
                sheet = self.full
            window.setGeometry(sheet.rect())
        self._sync_full()
        if window.isVisible() and self.main_sheet(window):
            self._ghost(app_id, before, self._in_shell(window.geometry()), appearing=False)
        self.focus(app_id)

    def close(self, app_id: str) -> None:
        window = self._windows.pop(app_id, None)
        if window is None:
            return
        self._stack.remove(app_id)
        was_showing = window.isVisible() and self.main_sheet(window)
        start = self._in_shell(window.geometry())
        self._dispose(window)
        window.removeEventFilter(self)
        window.hide()
        window.setParent(None)
        window.deleteLater()
        self._sync_full()
        if was_showing:
            self._leave(app_id, start, start.adjusted(start.width() // 14, start.height() // 14,
                                                      -start.width() // 14, -start.height() // 14))
        self._sync()

    def close_all(self) -> None:
        for app_id in list(self._stack):
            self.close(app_id)

    def set_language(self, language: str) -> None:
        self._language = language
        for window in self._windows.values():
            window.set_language(language)

    # --- keeping it in order --------------------------------------------------------------------

    def _sync(self) -> None:
        active = self.active
        for app_id, window in self._windows.items():
            if window.active != (app_id == active):
                window.set_active(app_id == active)
                window.parentWidget().update(shadow_box(window.geometry()))    # its shadow deepens or eases with it
        self.changed.emit()

    def _first_geometry(self, app_id: str) -> QRect:
        """Where a new window opens: the room the home screen keeps for a page (above its dock, as the design
        has it), or else a good share of the stage, each one a step from the last."""
        if self.room is not None:
            page = self.room()
            if page is not None and page.width() >= MIN_WIDTH and page.height() >= MIN_HEIGHT:
                return self._clamped(page)
        room = self.layer.rect()
        share_w, share_h = SHARE.get(app_id, DEFAULT_SHARE)
        width = max(min(int(room.width() * share_w), room.width()), MIN_WIDTH)
        height = max(min(int(room.height() * share_h), room.height()), MIN_HEIGHT)
        spare_x, spare_y = max(room.width() - width, 0), max(room.height() - height, 0)
        step = (self._opened % 5) - 2                      # -2 .. 2 steps about the middle
        x = min(max(spare_x // 2 + step * CASCADE, 0), spare_x)
        y = min(max(spare_y // 2 + step * CASCADE, 0), spare_y)
        return QRect(x, y, width, height)

    def _clamped(self, geometry: QRect, sheet: QWidget | None = None) -> QRect:
        """`geometry`, made to fit the stage (or the sheet the window is on) as it is now."""
        room = (sheet if sheet is not None else self.layer).rect()
        width = max(min(geometry.width(), room.width()), MIN_WIDTH)
        height = max(min(geometry.height(), room.height()), MIN_HEIGHT)
        x = min(max(geometry.x(), 0), max(room.width() - width, 0))
        y = min(max(geometry.y(), 0), max(room.height() - height, 0))
        return QRect(x, y, width, height)

    def _fit(self) -> None:
        """The stage changed size: a maximised window follows it, the others stay within it."""
        for window in self._windows.values():
            sheet = window.parentWidget()
            if window.maximised:
                window.setGeometry(sheet.rect())
            else:
                window.setGeometry(self._clamped(window.geometry(), sheet))
        self.layer.update()
        if self.second is not None:
            self.second.update()

    # --- movement ----------------------------------------------------------------------------------

    def _in_shell(self, geometry: QRect) -> QRect:
        """A rectangle of the layer's, in the coordinates of the shell's own window."""
        return QRect(self.layer.mapTo(self.layer.window(), geometry.topLeft()), geometry.size())

    def _shown_again(self, window: AppWindow) -> None:
        if self.full is not None and window.parentWidget() is self.full:
            self._sync_full()

    def _moving(self) -> bool:
        return self.animate and self.layer.isVisible()

    def _ghost(self, app_id: str, start: QRect, end: QRect, appearing: bool,
               arrived: Callable[[], None] | None = None) -> None:
        if not self._moving() or start == end:
            if arrived is not None:
                arrived()
            return
        Ghost(self.layer.window(), app_id).fly(start, end, appearing, arrived)

    def _appear(self, window: AppWindow) -> None:
        """Bring a window on: its ghost flies out from the app's icon, and the window is there when it lands."""
        ticket = object()
        window.arriving = ticket

        def reveal() -> None:
            current = self._windows.get(window.app_id)
            if current is not window or window.minimised or window.arriving is not ticket:
                return     # it was closed or minimised again while the ghost was in the air
            window.arriving = None
            window.show()
            for app_id in self._stack:                      # the stack's order, not the order they landed in
                if not self._windows[app_id].minimised and self._windows[app_id].isVisible():
                    self._windows[app_id].raise_()
            if window.focus_widget is not None and self.active == window.app_id:
                window.focus_widget.setFocus()
            window.parentWidget().update()

        if window.parentWidget() is not self.layer:         # on the other screen, or the whole of this one: it is simply there
            reveal()
            return
        end = self._in_shell(window.geometry())
        start = self._anchor(window.app_id) if self._anchor else None
        if start is None:
            start = end.adjusted(end.width() // 10, end.height() // 10, -end.width() // 10, -end.height() // 10)
        self._ghost(window.app_id, start, end, appearing=True, arrived=reveal)

    def _leave(self, app_id: str, start: QRect, end: QRect | None) -> None:
        self._ghost(app_id, start, end if end is not None else start, appearing=False)

    def eventFilter(self, obj, event) -> bool:
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress and isinstance(obj, QWidget):
            # A press anywhere in a window brings it forward: its own frame says so itself, but the
            # app inside is a web view, which keeps its clicks.
            widget = obj
            while widget is not None and not isinstance(widget, AppWindow):
                widget = widget.parentWidget()
            if widget is not None and self._windows.get(widget.app_id) is widget and self.active != widget.app_id:
                self.focus(widget.app_id)
        elif isinstance(obj, AppWindow):
            # Its shadow goes with it: repaint where the shadow was and where it is now, and no more.
            sheet = obj.parentWidget()
            if sheet is None:
                return False                                # between two sheets
            if kind == QEvent.Type.Move:
                sheet.update(shadow_box(QRect(event.oldPos(), obj.size())))
                sheet.update(shadow_box(obj.geometry()))
            elif kind == QEvent.Type.Resize:
                sheet.update(shadow_box(QRect(obj.pos(), event.oldSize())))
                sheet.update(shadow_box(obj.geometry()))
            elif kind in (QEvent.Type.Show, QEvent.Type.Hide):
                sheet.update(shadow_box(obj.geometry()))
        return False


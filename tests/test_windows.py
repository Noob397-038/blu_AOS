"""Apps' windows: the frame itself (AppWindow), and the rules about which is open, in front,
minimised or maximised (WindowManager)."""

import unittest

import qt_support
from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

from bluaos import i18n
from bluaos.shell.app_window import BEZEL, MIN_HEIGHT, MIN_WIDTH, TITLE_HEIGHT, AppWindow
from bluaos.shell.windows import WindowLayer, WindowManager, shadow_box

LEFT = Qt.MouseButton.LeftButton


def drag(widget: QWidget, start: QPoint, by: QPoint) -> None:
    """Press at `start` (in the widget) and drag the pointer `by` across the screen. The widget may
    move under the pointer as it goes, so each step is worked out from where the pointer really is."""
    origin = widget.mapToGlobal(start)
    QTest.mousePress(widget, LEFT, pos=start)
    for step in (by / 2, by):
        QTest.mouseMove(widget, widget.mapFromGlobal(origin + step))
    QTest.mouseRelease(widget, LEFT, pos=widget.mapFromGlobal(origin + by))


class AppWindowTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.area = QWidget()
        self.area.resize(1200, 800)
        self.window = AppWindow("files", "en", self.area)
        self.window.setGeometry(100, 80, 700, 500)
        self.area.show()
        qt_support.settle()

    def tearDown(self):
        self.area.close()
        super().tearDown()

    def test_it_has_a_title_and_the_three_controls(self):
        w = self.window
        self.assertEqual(w.title, "File Manager")
        names = [b.accessibleName() for b in (w.minimise_button, w.maximise_button, w.close_button)]
        self.assertEqual(names, ["Minimise", "Maximise", "Close"])
        for button in (w.minimise_button, w.maximise_button, w.close_button):
            self.assertLess(button.geometry().bottom(), TITLE_HEIGHT)             # in the title bar
        self.assertLess(w.minimise_button.x(), w.maximise_button.x())
        self.assertLess(w.maximise_button.x(), w.close_button.x())                 # close is outermost

    def test_the_title_and_tooltips_follow_the_language(self):
        self.window.set_language("bn")
        self.assertEqual(self.window.title, i18n.tr("app.files", "bn"))
        self.assertEqual(self.window.close_button.toolTip(), i18n.tr("window.close", "bn"))

    def test_the_app_goes_beneath_the_title_bar_inside_the_frame(self):
        content = self.window.content.geometry()
        self.assertEqual(content.top(), TITLE_HEIGHT)
        self.assertEqual(content.left(), BEZEL)
        self.assertEqual(content.width(), 700 - 2 * BEZEL)
        self.assertEqual(content.bottom(), 500 - BEZEL - 1)

    def test_each_control_asks_for_its_thing(self):
        seen = []
        self.window.minimise_requested.connect(lambda a: seen.append(("min", a)))
        self.window.maximise_requested.connect(lambda a: seen.append(("max", a)))
        self.window.close_requested.connect(lambda a: seen.append(("close", a)))
        for button in (self.window.minimise_button, self.window.maximise_button, self.window.close_button):
            QTest.mouseClick(button, LEFT)
        self.assertEqual(seen, [("min", "files"), ("max", "files"), ("close", "files")])

    def test_dragging_the_title_bar_moves_it(self):
        drag(self.window, QPoint(200, 18), QPoint(150, 90))
        self.assertEqual(self.window.geometry(), QRect(250, 170, 700, 500))

    def test_it_cannot_be_dragged_out_of_reach(self):
        drag(self.window, QPoint(200, 18), QPoint(-5000, -5000))
        self.assertGreaterEqual(self.window.y(), 0)                                       # the title bar stays on the stage
        self.assertGreater(self.window.geometry().right(), 60)                            # and some of it within reach
        drag(self.window, QPoint(200, 18), QPoint(9000, 9000))
        self.assertLess(self.window.x(), self.area.width() - 60)
        self.assertLessEqual(self.window.y(), self.area.height() - TITLE_HEIGHT)

    def test_the_edges_and_corners_resize_it(self):
        w = self.window
        drag(w, QPoint(699, 250), QPoint(60, 0))                    # the right edge
        self.assertEqual(w.geometry(), QRect(100, 80, 760, 500))
        drag(w, QPoint(300, 499), QPoint(0, 40))                    # the bottom edge
        self.assertEqual(w.geometry(), QRect(100, 80, 760, 540))
        drag(w, QPoint(1, 300), QPoint(-50, 0))                     # the left edge: the right one stays put
        self.assertEqual(w.geometry(), QRect(50, 80, 810, 540))
        drag(w, QPoint(2, 1), QPoint(-20, -30))                     # the top-left corner
        self.assertEqual(w.geometry(), QRect(30, 50, 830, 570))
        drag(w, QPoint(828, 568), QPoint(40, 40))                   # the bottom-right corner
        self.assertEqual(w.geometry(), QRect(30, 50, 870, 610))

    def test_it_will_not_shrink_below_its_minimum_or_grow_past_the_stage(self):
        w = self.window
        drag(w, QPoint(699, 499), QPoint(-2000, -2000))
        self.assertEqual((w.width(), w.height()), (MIN_WIDTH, MIN_HEIGHT))
        self.assertEqual((w.x(), w.y()), (100, 80))
        drag(w, QPoint(MIN_WIDTH - 1, MIN_HEIGHT - 1), QPoint(5000, 5000))
        self.assertEqual(w.geometry().bottomRight(), self.area.rect().bottomRight())

    def test_zones(self):
        w = self.window
        self.assertEqual(w.zone(QPoint(300, 20)), "move")
        self.assertEqual(w.zone(QPoint(300, 300)), "")
        self.assertEqual(w.zone(QPoint(1, 300)), "l")
        self.assertEqual(w.zone(QPoint(698, 300)), "r")
        self.assertEqual(w.zone(QPoint(300, 498)), "b")
        self.assertEqual(w.zone(QPoint(300, 1)), "t")
        self.assertEqual(w.zone(QPoint(2, 2)), "tl")
        self.assertEqual(w.zone(QPoint(697, 497)), "br")
        self.assertEqual(w.zone(QPoint(697, 3)), "tr")
        self.assertEqual(w.zone(QPoint(3, 497)), "bl")

    def test_a_double_click_on_the_title_bar_asks_to_maximise(self):
        seen = []
        self.window.maximise_requested.connect(seen.append)
        QTest.mouseDClick(self.window, LEFT, pos=QPoint(200, 18))
        self.assertEqual(seen, ["files"])

    def test_a_maximised_window_does_not_resize_and_dragged_asks_to_come_back_to_its_size(self):
        w = self.window
        w.set_maximised(True)
        before = w.geometry()
        asked = []
        w.maximise_requested.connect(asked.append)
        drag(w, QPoint(699, 250), QPoint(60, 0))
        drag(w, QPoint(200, 18), QPoint(3, 2))                          # a nudge is not a drag
        self.assertEqual((w.geometry(), asked), (before, []))
        drag(w, QPoint(200, 18), QPoint(100, 100))
        self.assertEqual(asked, ["files"])                              # nobody put it back here: it stays as it is
        self.assertEqual(w.geometry(), before)
        self.assertEqual(w.maximise_button.icon_name, "restore")
        self.assertEqual(w.maximise_button.accessibleName(), "Restore")

    def test_a_press_on_the_frame_says_so(self):
        seen = []
        self.window.pressed.connect(seen.append)
        QTest.mousePress(self.window, LEFT, pos=QPoint(200, 18))
        QTest.mouseRelease(self.window, LEFT, pos=QPoint(200, 18))
        self.assertEqual(seen, ["files"])


class WindowManagerTests(qt_support.ConfigTestCase):
    ANIMATE = False

    def setUp(self):
        super().setUp()
        self.shell = QWidget()
        self.shell.resize(1400, 900)
        self.layer = WindowLayer(self.shell)
        self.layer.setGeometry(150, 60, 1000, 800)
        self.filled, self.emptied, self.changes = [], [], []
        self.manager = WindowManager(self.layer, self.fill, lambda w: self.emptied.append(w.app_id),
                                     anchor=lambda app_id: QRect(20, 100, 60, 60), animate=self.ANIMATE)
        self.manager.changed.connect(lambda: self.changes.append(1))
        self.shell.show()
        qt_support.settle()

    def tearDown(self):
        self.manager.close_all()
        self.shell.close()
        qt_support.settle()
        super().tearDown()

    def fill(self, window: AppWindow) -> None:
        self.filled.append(window.app_id)
        inside = QVBoxLayout(window.content)
        window.body = QLabel(window.app_id, window.content)
        inside.addWidget(window.body)

    def land(self) -> None:
        """Wait for windows on their way in. With the transitions off there is nothing to wait for."""

    def open(self, *apps: str):
        windows = [self.manager.open(app) for app in apps]
        self.land()
        return windows[0] if len(windows) == 1 else windows

    # --- opening ------------------------------------------------------------------

    def test_opening_an_app_gives_it_a_window_on_the_stage(self):
        window = self.open("files")
        self.assertTrue(window.isVisible())
        self.assertIs(window.parentWidget(), self.layer)
        self.assertEqual(self.filled, ["files"])
        self.assertEqual(self.manager.status("files"), "open")
        self.assertEqual(self.manager.active, "files")
        self.assertTrue(window.active)
        self.assertTrue(self.layer.rect().contains(window.geometry()))
        self.assertGreaterEqual(window.width(), MIN_WIDTH)

    def test_there_is_one_window_per_app(self):
        first = self.manager.open("files")
        again = self.manager.open("files")
        self.assertIs(first, again)
        self.assertEqual(self.filled, ["files"])
        self.assertEqual(self.manager.open_apps(), ["files"])

    def test_several_windows_can_be_open_at_once_and_do_not_stack_exactly(self):
        a, b, c = self.open("files", "settings", "library")
        self.assertTrue(all(w.isVisible() for w in (a, b, c)))
        self.assertEqual(len({(w.x(), w.y()) for w in (a, b, c)}), 3)

    def test_the_browser_opens_larger(self):
        self.assertGreater(self.open("browser").width(), self.open("files").width())

    def test_an_app_that_was_never_opened_is_closed(self):
        self.assertEqual(self.manager.status("files"), "closed")
        self.assertIsNone(self.manager.window("files"))
        self.assertIsNone(self.manager.active)

    # --- which is in front ---------------------------------------------------------

    def on_top(self) -> str:
        return self.layer.windows()[-1].app_id

    def test_the_one_opened_last_is_in_front(self):
        self.open("files", "settings", "library")
        self.assertEqual(self.manager.active, "library")
        self.assertEqual(self.on_top(), "library")
        self.assertEqual([w.active for w in map(self.manager.window, ("files", "settings", "library"))], [False, False, True])

    def test_opening_an_open_app_brings_it_forward(self):
        self.open("files", "settings", "library")
        self.open("files")
        self.assertEqual(self.manager.active, "files")
        self.assertEqual(self.on_top(), "files")
        self.assertEqual(self.manager.open_apps(), ["settings", "library", "files"])

    def test_pressing_a_windows_frame_brings_it_forward(self):
        files, _ = self.open("files", "settings")
        QTest.mousePress(files, LEFT, pos=QPoint(60, 18))
        QTest.mouseRelease(files, LEFT, pos=QPoint(60, 18))
        self.assertEqual(self.manager.active, "files")
        self.assertEqual(self.on_top(), "files")

    def test_pressing_inside_the_app_brings_its_window_forward_too(self):
        files, _ = self.open("files", "settings")
        QTest.mouseClick(files.body, LEFT)          # the app's own content: the frame never sees this press
        self.assertEqual(self.manager.active, "files")
        self.assertEqual(self.on_top(), "files")

    # --- minimise -----------------------------------------------------------------------

    def test_minimise_puts_it_out_of_sight_and_hands_the_front_to_the_next(self):
        self.open("files", "settings")
        self.manager.minimise("settings")
        self.assertFalse(self.manager.window("settings").isVisible())
        self.assertEqual(self.manager.status("settings"), "minimised")
        self.assertEqual(self.manager.active, "files")
        self.assertTrue(self.manager.window("files").active)
        self.assertEqual(self.emptied, [])                 # still running: nothing was taken out of it

    def test_opening_a_minimised_app_brings_the_same_window_back_where_it_was(self):
        window, _ = self.open("files", "settings")
        window.setGeometry(40, 50, 600, 400)
        self.manager.minimise("files")
        back = self.open("files")
        self.assertIs(back, window)
        self.assertTrue(back.isVisible())
        self.assertEqual(back.geometry(), QRect(40, 50, 600, 400))
        self.assertEqual(self.manager.status("files"), "open")
        self.assertEqual(self.manager.active, "files")
        self.assertEqual(self.filled, ["files", "settings"])   # not filled a second time

    def test_with_everything_minimised_nothing_is_in_front(self):
        self.open("files")
        self.manager.minimise("files")
        self.assertIsNone(self.manager.active)

    def test_the_minimise_button_minimises(self):
        window = self.open("files")
        QTest.mouseClick(window.minimise_button, LEFT)
        self.assertEqual(self.manager.status("files"), "minimised")

    # --- maximise --------------------------------------------------------------------------

    def test_maximise_fills_the_stage_and_again_puts_it_back(self):
        window = self.open("files")
        before = window.geometry()
        self.manager.toggle_maximise("files")
        self.assertTrue(window.maximised)
        self.assertEqual(window.geometry(), self.layer.rect())
        self.assertTrue(self.manager.covered())
        self.manager.toggle_maximise("files")
        self.assertFalse(window.maximised)
        self.assertEqual(window.geometry(), before)
        self.assertFalse(self.manager.covered())

    def test_a_maximised_window_follows_the_stage_as_it_changes_size(self):
        window = self.open("files")
        self.manager.toggle_maximise("files")
        self.layer.resize(700, 600)
        self.assertEqual(window.geometry(), self.layer.rect())

    def test_other_windows_are_kept_within_a_smaller_stage(self):
        window = self.open("files")
        window.setGeometry(500, 300, 480, 400)
        self.layer.resize(700, 600)
        self.assertTrue(self.layer.rect().contains(window.geometry()), window.geometry())

    def test_a_minimised_maximised_window_does_not_cover_the_stage(self):
        self.open("files")
        self.manager.toggle_maximise("files")
        self.manager.minimise("files")
        self.assertFalse(self.manager.covered())

    def test_a_maximised_window_dragged_by_its_title_bar_comes_back_under_the_pointer_and_moves(self):
        # Setup 02: a maximised window would not move at all, so it could not be taken to the second screen.
        window = self.open("files")
        normal = window.geometry()
        self.manager.toggle_maximise("files")
        grip = QPoint(window.width() // 2, 18)
        held = window.mapToGlobal(grip)
        drag(window, grip, QPoint(40, 60))
        self.assertFalse(window.maximised)
        self.assertEqual(window.size(), normal.size())
        title = window.mapToGlobal(QPoint(window.width() // 2, TITLE_HEIGHT // 2))
        self.assertLessEqual(abs(title.x() - (held.x() + 40)), 2)            # held by the middle, as it was
        self.assertLessEqual(abs(title.y() - (held.y() + 60)), TITLE_HEIGHT)

    def test_the_title_bar_double_click_and_the_button_both_maximise(self):
        window = self.open("files")
        QTest.mouseDClick(window, LEFT, pos=QPoint(100, 18))
        self.assertTrue(window.maximised)
        QTest.mouseClick(window.maximise_button, LEFT)
        self.assertFalse(window.maximised)

    # --- close ---------------------------------------------------------------------------------

    def test_close_ends_the_app_and_the_next_window_comes_forward(self):
        _, window = self.open("files", "settings")
        QTest.mouseClick(window.close_button, LEFT)
        self.assertEqual(self.emptied, ["settings"])
        self.assertEqual(self.manager.status("settings"), "closed")
        self.assertEqual(self.manager.open_apps(), ["files"])
        self.assertEqual(self.manager.active, "files")
        qt_support.settle()
        self.assertEqual([w.app_id for w in self.layer.windows()], ["files"])

    def test_opening_after_close_is_a_fresh_window(self):
        first = self.open("files")
        self.manager.close("files")
        second = self.open("files")
        self.assertIsNot(first, second)
        self.assertEqual(self.filled, ["files", "files"])

    def test_close_all(self):
        self.open("files", "settings", "library")
        self.manager.close_all()
        self.assertEqual(self.manager.open_apps(), [])
        self.assertEqual(sorted(self.emptied), ["files", "library", "settings"])

    def test_every_change_is_announced(self):
        self.manager.open("files")
        opened = len(self.changes)
        self.assertGreater(opened, 0)
        self.manager.minimise("files")
        self.manager.open("files")
        self.manager.close("files")
        self.assertGreaterEqual(len(self.changes), opened + 3)

    def test_the_language_reaches_every_window(self):
        self.manager.open("files")
        self.manager.set_language("bn")
        self.assertEqual(self.manager.window("files").title, i18n.tr("app.files", "bn"))
        self.assertEqual(self.manager.open("settings").title, i18n.tr("app.settings", "bn"))


class WindowCostTests(WindowManagerTests):
    """Blu moves behind the stage all day; a window lying over it should cost nothing, and moving one
    should repaint only what the move uncovers."""

    def test_a_windows_content_is_solid_and_says_so(self):
        from PyQt6.QtGui import QPalette
        from bluaos import theme
        window = self.open("files")
        self.assertTrue(window.content.autoFillBackground())
        self.assertEqual(window.content.palette().color(QPalette.ColorRole.Window).name().upper(), theme.PANEL)
        self.assertTrue(window.rect().contains(window.content.geometry()))

    def test_a_shadow_box_holds_the_window_and_its_shadow_and_little_else(self):
        geometry = QRect(200, 150, 600, 400)
        box = shadow_box(geometry)
        self.assertTrue(box.contains(geometry))
        for edge in (geometry.left() - box.left(), geometry.top() - box.top(), box.right() - geometry.right(),
                     box.bottom() - geometry.bottom()):
            self.assertLessEqual(edge, 20)
        self.assertGreater(box.bottom() - geometry.bottom(), geometry.top() - box.top())    # the light is above

    def test_the_layer_takes_the_pointer_only_where_a_window_and_its_shadow_are(self):
        Transparent = Qt.WidgetAttribute.WA_TransparentForMouseEvents
        self.assertTrue(self.layer.testAttribute(Transparent))             # no window: none of it
        window = self.open("files")
        window.setGeometry(300, 200, 500, 360)
        self.assertFalse(self.layer.testAttribute(Transparent))
        self.assertEqual(self.layer.mask().boundingRect(), shadow_box(window.geometry()))
        self.assertFalse(self.layer.mask().contains(QPoint(60, 60)))
        self.manager.toggle_maximise("files")
        self.assertEqual(self.layer.mask().boundingRect(), self.layer.rect())
        self.manager.minimise("files")
        self.assertTrue(self.layer.testAttribute(Transparent))             # out of sight: none of it again
        self.manager.open("files")
        self.land()
        self.assertFalse(self.layer.testAttribute(Transparent))
        self.manager.close("files")
        self.assertTrue(self.layer.testAttribute(Transparent))

    def test_the_shadow_is_drawn_once_for_each_kind_of_window(self):
        self.open("files", "settings")
        self.layer.repaint()
        front, behind = self.layer._shadow(True), self.layer._shadow(False)
        self.layer.repaint()
        self.assertIs(self.layer._shadow(True), front)
        self.assertIs(self.layer._shadow(False), behind)
        self.assertIsNot(front, behind)

    def test_a_shadow_is_painted_round_the_window_and_nowhere_else(self):
        from PyQt6.QtGui import QImage
        window = self.open("files")
        window.setGeometry(300, 200, 500, 360)
        image = QImage(self.layer.size(), QImage.Format.Format_ARGB32)
        image.fill(0)
        self.layer.clearMask()      # render() lays a masked widget's picture out from its mask's corner, not its own
        self.layer.render(image, flags=QWidget.RenderFlag(0))              # the layer's own paint: no children
        alpha = lambda x, y: (image.pixel(x, y) >> 24) & 255   # noqa: E731
        self.assertGreater(alpha(550, 200 + 360 + 4), 0)                   # just under the bottom edge
        self.assertGreater(alpha(300 - 3, 380), 0)                         # just left of it
        self.assertGreater(alpha(550, 200 + 360 + 4), alpha(550, 200 - 4))   # deeper below than above
        self.assertEqual(alpha(60, 60), 0)                                 # nothing far from it
        self.assertEqual(alpha(550, 380), 0)                               # and nothing under the window itself

    def test_the_window_in_front_casts_the_deeper_shadow(self):
        from PyQt6.QtGui import QImage

        def depth(picture):
            image = picture.toImage()
            return sum((image.pixel(x, y) >> 24) & 255 for x in range(image.width()) for y in range(image.height()))
        self.assertGreater(depth(self.layer._shadow(True)), depth(self.layer._shadow(False)))

    def watch_updates(self):
        asked = []
        original = self.layer.update
        self.layer.update = lambda *area: (asked.append(area), original(*area))
        self.addCleanup(lambda: self.layer.__dict__.pop("update", None))
        return asked

    def test_moving_a_window_repaints_where_its_shadow_was_and_is_not_the_whole_stage(self):
        window = self.open("files")
        window.setGeometry(100, 100, 500, 360)
        qt_support.settle()
        asked = self.watch_updates()
        before = window.geometry()
        window.move(160, 130)
        qt_support.settle()
        self.assertTrue(asked)
        self.assertTrue(all(len(area) == 1 for area in asked), "the whole layer was asked to repaint")
        allowed = shadow_box(before).united(shadow_box(window.geometry()))
        for (area,) in asked:
            self.assertTrue(allowed.contains(area))
        self.assertIn((shadow_box(before),), asked)                        # where it was...
        self.assertIn((shadow_box(window.geometry()),), asked)             # ...and where it is

    def test_resizing_a_window_does_the_same(self):
        window = self.open("files")
        window.setGeometry(100, 100, 500, 360)
        qt_support.settle()
        asked = self.watch_updates()
        window.resize(640, 420)
        qt_support.settle()
        self.assertTrue(asked and all(len(area) == 1 for area in asked))
        self.assertIn((shadow_box(QRect(100, 100, 500, 360)),), asked)

    def test_bringing_another_window_forward_repaints_only_the_two_shadows_that_change(self):
        first, second = self.open("files", "settings")
        qt_support.settle()
        asked = self.watch_updates()
        self.manager.focus("files")
        self.assertEqual(sorted(a[0].x() for a in asked), sorted([shadow_box(first.geometry()).x(), shadow_box(second.geometry()).x()]))


class WindowMovementTests(WindowManagerTests):
    """The same rules with the transitions on: a window's ghost flies out from its icon in the
    sidebar, and the window is there when it lands. What is open and in front is true at once;
    what is on screen follows a moment later."""

    ANIMATE = True

    def land(self) -> None:
        showing = lambda: all(w.isVisible() for w in map(self.manager.window, self.manager.open_apps()) if not w.minimised)  # noqa: E731
        self.assertTrue(qt_support.wait_until(showing, 3000), "a window never arrived")

    def test_what_is_open_is_true_at_once_and_the_window_follows(self):
        window = self.manager.open("files")
        self.assertEqual(self.manager.status("files"), "open")
        self.assertEqual(self.manager.active, "files")
        self.assertFalse(window.isVisible())               # its ghost is still in the air
        self.land()
        self.assertTrue(window.isVisible())

    def test_a_ghost_flies_from_the_apps_icon_to_where_the_window_will_be(self):
        from bluaos.shell.windows import Ghost
        window = self.manager.open("files")
        ghost = self.shell.findChildren(Ghost)[0]
        self.assertEqual(ghost.geometry(), QRect(20, 100, 60, 60))          # the icon, where the test put it
        self.land()
        self.assertEqual(ghost.geometry(), QRect(self.layer.mapTo(self.shell, window.pos()), window.size()))

    def test_minimising_while_it_is_still_arriving_leaves_it_minimised(self):
        window = self.manager.open("files")
        self.manager.minimise("files")
        qt_support.settle(500)
        self.assertFalse(window.isVisible())
        self.assertEqual(self.manager.status("files"), "minimised")

    def test_closing_while_it_is_still_arriving_is_safe(self):
        self.manager.open("files")
        self.manager.close("files")
        qt_support.settle(500)
        self.assertEqual(self.manager.open_apps(), [])

    def test_the_stack_is_right_however_the_ghosts_landed(self):
        for app in ("files", "settings", "library", "files"):
            self.manager.open(app)                       # all in the air at once
        self.land()
        qt_support.settle(100)
        self.assertEqual(self.on_top(), "files")

    def test_the_ghosts_clear_up_after_themselves(self):
        from bluaos.shell.windows import Ghost
        self.open("files")
        self.manager.minimise("files")
        self.assertTrue(qt_support.wait_until(lambda: not self.shell.findChildren(Ghost), 3000))


if __name__ == "__main__":
    unittest.main()

"""Full screen in the Browser (bluaos/shell/browser_surface.py): a video's own full-screen button fills the shell's
screen; Esc leaves it, whatever has the keyboard; and it ends when the tab, the window or the screen goes. Setup 04:
1.1.8.0 refused every page's full screen, so browser videos never filled the screen."""

import unittest

import qt_support
from browser_support import SurfaceCase
from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QWidget


PAGE = (b"<title>Video</title><style>body{margin:0}</style>"
        b"<div id=player style='width:320px;height:180px;background:#123'>a video</div>"
        b"<script>window.changes = 0; document.addEventListener('fullscreenchange', () => window.changes++);"
        b"function full(){ window.result = 'pending'; document.getElementById('player').requestFullscreen()"
        b".then(() => window.result = 'ok', e => window.result = 'no:' + e.name); return 1; }"
        b"</script>")


class FullScreenTests(SurfaceCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from browser_support import PAGES
        PAGES["/video"] = ("text/html", PAGE)

    def setUp(self):
        super().setUp()
        # The shell's window, and the Browser's window's content inside it, as the shell attaches the surface.
        self.top = QWidget()
        self.top.resize(1000, 700)
        self.content = QWidget(self.top)
        self.content.setGeometry(QRect(180, 90, 800, 560))
        self.top.show()
        self.surface.attach(self.content)
        self.surface.set_chrome_height(80)
        self.surface.set_screen_active(True)
        self.load(self.web.url("/video"))
        self.wait(lambda: self.active()["title"] == "Video", "the page")

    def tearDown(self):
        self.surface.set_screen_active(False)
        self.surface.attach(None)
        self.top.deleteLater()
        super().tearDown()

    def view(self, tab_id=None):
        return self.surface._tabs[tab_id or self.active()["id"]].view

    def press_full_screen(self, tab_id=None) -> str:
        """The site's own full-screen button: a click gives the page the person's go-ahead, as the browser asks."""
        view = self.view(tab_id)
        result = ""
        for _attempt in range(3):                   # a click is the person's only once the page has been drawn
            qt_support.settle(300)
            QTest.mouseClick(view.focusProxy() or view, Qt.MouseButton.LeftButton, pos=QPoint(60, 40))
            qt_support.eval_js(view.page(), "full()")
            qt_support.wait_until(lambda: qt_support.eval_js(view.page(), "window.result") != "pending", 6000)
            result = qt_support.eval_js(view.page(), "window.result")
            if result == "ok":
                break
        return result

    def fills_the_screen(self) -> bool:
        return (self.surface.is_full_screen() and self.surface.parentWidget() is self.top
                and self.surface.geometry() == self.top.rect() and self.surface.isVisible())

    def test_the_sites_button_fills_the_whole_screen_over_the_rail_and_the_top_bar(self):
        self.assertEqual(self.press_full_screen(), "ok")
        self.wait(self.fills_the_screen, "full screen")
        self.assertTrue(qt_support.eval_js(self.view().page(), "document.fullscreenElement !== null"))
        self.assertEqual(self.surface._stack.geometry(), self.surface.rect())

    def test_esc_leaves_it_and_the_page_goes_back_into_its_window(self):
        self.press_full_screen()
        self.wait(self.fills_the_screen, "full screen")
        QTest.keyClick(self.view().focusProxy() or self.view(), Qt.Key.Key_Escape)
        self.wait(lambda: not self.surface.is_full_screen(), "out of full screen")
        self.assertIs(self.surface.parentWidget(), self.content)
        self.assertEqual(self.surface.geometry(), QRect(0, 80, 800, 480))      # under the Browser's own chrome again
        self.wait(lambda: qt_support.eval_js(self.view().page(), "document.fullscreenElement === null"), "the page told")

    def test_esc_works_whatever_has_the_keyboard(self):
        self.press_full_screen()
        self.wait(self.fills_the_screen, "full screen")
        QTest.keyClick(self.top, Qt.Key.Key_Escape)                              # not the page: the shell's window
        self.wait(lambda: not self.surface.is_full_screen(), "out of full screen")

    def test_the_pages_own_button_leaves_it_too(self):
        self.press_full_screen()
        self.wait(self.fills_the_screen, "full screen")
        qt_support.eval_js(self.view().page(), "document.exitFullscreen().then(() => 0)")
        self.wait(lambda: not self.surface.is_full_screen() and self.surface.parentWidget() is self.content, "left")

    def test_it_says_when_it_begins_and_ends_so_the_shell_can_say_how_to_leave(self):
        said = []
        self.surface.full_screen_changed.connect(said.append)
        self.press_full_screen()
        self.wait(self.fills_the_screen, "full screen")
        self.surface.leave_full_screen()
        self.assertEqual(said, [True, False])

    def test_choosing_another_tab_closing_this_one_or_the_window_going_ends_it(self):
        first = self.active()["id"]
        second = self.surface.new_tab(self.web.url("/video"))["id"]
        self.wait(lambda: self.active()["title"] == "Video" and self.active()["id"] == second, "second tab")
        self.press_full_screen()
        self.wait(self.fills_the_screen, "full screen")
        self.surface.activate(first)
        self.assertFalse(self.surface.is_full_screen())
        self.assertIs(self.surface.parentWidget(), self.content)
        self.surface.activate(second)
        self.press_full_screen()
        self.wait(self.fills_the_screen, "full screen again")
        self.surface.close_tab(second)
        self.assertFalse(self.surface.is_full_screen())
        self.press_full_screen()
        self.wait(self.fills_the_screen, "full screen a third time")
        self.surface.set_screen_active(False)
        self.assertFalse(self.surface.is_full_screen())
        self.assertIs(self.surface.parentWidget(), self.content)

    def test_a_page_not_being_looked_at_may_not_take_the_screen(self):
        hidden = self.active()["id"]
        self.surface.new_tab(self.web.url("/other"))
        self.wait(lambda: self.active()["title"] == "Other page", "other tab")
        qt_support.eval_js(self.view(hidden).page(), "full()")
        self.wait(lambda: str(qt_support.eval_js(self.view(hidden).page(), "window.result")).startswith("no:"), "refused")
        self.assertFalse(self.surface.is_full_screen())


    def test_the_surface_itself_refuses_a_tab_that_is_not_shown_and_a_browser_not_in_front(self):
        class Request:
            def __init__(self):
                self.answer = None

            def toggleOn(self):
                return True

            def accept(self):
                self.answer = "accepted"

            def reject(self):
                self.answer = "rejected"
        shown = self.surface._tabs[self.active()["id"]]
        behind = self.surface._tabs[self.surface.new_tab(self.web.url("/other"))["id"]]
        asked = Request()
        self.surface._full_screen_requested(shown, asked)        # the first tab: no longer the one shown
        self.assertEqual((asked.answer, self.surface.is_full_screen()), ("rejected", False))
        self.surface.set_screen_active(False)
        asked = Request()
        self.surface._full_screen_requested(behind, asked)       # shown, but the Browser is not in front
        self.assertEqual((asked.answer, self.surface.is_full_screen()), ("rejected", False))
        self.surface.set_screen_active(True)
        asked = Request()
        self.surface._full_screen_requested(behind, asked)
        self.assertEqual((asked.answer, self.surface.is_full_screen()), ("accepted", True))
        self.surface.leave_full_screen()


class TheShellSaysHowToLeaveTests(qt_support.ConfigTestCase):
    def test_esc_and_what_it_does_are_said_at_the_foot_of_the_screen_and_the_lock_ends_full_screen(self):
        import inspect
        from bluaos.shell.window import FULL_HINT_MS, ShellWindow
        window = ShellWindow()
        self.addCleanup(window.leave)
        window.resize(1280, 720)
        window.show()
        window.browser_surface.full_screen_changed.emit(True)
        hint = window.level_hint
        self.assertTrue(hint.isVisible())
        self.assertEqual((hint.badge, hint.text), ("Esc", "Leave full screen"))
        self.assertEqual(FULL_HINT_MS, 3500)
        window.browser_surface.full_screen_changed.emit(False)
        self.assertFalse(hint.isVisible())
        self.assertIn("self.browser_surface.leave_full_screen()", inspect.getsource(ShellWindow.lock))


if __name__ == "__main__":
    unittest.main()

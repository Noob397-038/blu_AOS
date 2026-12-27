"""The shell window: its four regions, the apps' windows on the stage, the two panels the top bar
opens, the screen's size, and power. Runs the real ShellWindow, QtWebEngine included, on the
offscreen platform."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import qt_support  # noqa: F401  (sets up headless Qt; must come first)
from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PyQt6.QtGui import QKeyEvent, QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QWidget

from bluaos import display, i18n, microphone, repair, sensors, settings, theme
from bluaos.battery import NoBattery
from bluaos.controls import SIGN_IN_ADDRESS
from bluaos.display import Monitor
from bluaos.notifications import Notification
from bluaos.power import PowerService
from bluaos.shell import boot, nucleus, shutdown
from bluaos.shell.sidebar import APPS, WIDTH as SIDEBAR_WIDTH
from bluaos.shell.window import ShellWindow
from bluaos.state import BluState
from bluaos.stubs.controls import StubControlsSource
from bluaos.stubs.display import StubDisplaySource
from bluaos.stubs.keyboard import StubKeyboardSource
from bluaos.stubs.power import StubPowerSource
from bluaos.stubs.setup import StubSetupSource

LEFT = Qt.MouseButton.LeftButton
NOW = datetime(2026, 10, 11, 12, 0, tzinfo=timezone.utc)


class ShellCase(unittest.TestCase):
    """One shell for the class; every test starts with no windows open and nothing asked."""

    @classmethod
    def setUpClass(cls):
        cls.machine = StubPowerSource()
        cls.radios = StubControlsSource()
        cls.screen = StubDisplaySource()
        cls.window = ShellWindow(power_source=cls.machine, controls_source=cls.radios, display_source=cls.screen)
        cls.window.resize(1600, 900)
        cls.window.windows.animate = False     # the transitions have tests of their own (test_windows.py)
        for moving in (cls.window.quick, cls.window.notification_panel, cls.window.sidebar):
            moving.animate = False             # and so have the panels' (test_scroll_flyout.py)
        cls.window.show()
        qt_support.settle(200)

    @classmethod
    def tearDownClass(cls):
        cls.window.windows.close_all()
        cls.window._leaving = True  # the window vetoes close(); leave() would quit the shared app
        cls.window.close()

    def setUp(self):
        w = self.window
        w.calendar.hide()
        w.confirm.hide()
        w.confirm._shown = 0.0
        w.shutdown.dismiss()
        w.boot.finish()
        w.sidebar.power.set_expanded(False, now=True)
        w.quick.close_flyout(now=True)
        w.notification_panel.close_flyout(now=True)
        w.resize(1600, 900)
        w.preferences.set_language("en")
        w.preferences.set_accent(theme.DEFAULT_ACCENT)
        w.windows.close_all()
        self.machine.calls.clear()
        self.machine.fail = ""
        self.radios.__init__()                 # every radio back as it was
        self.screen.__init__()
        w.controls._bright = None
        w.notifications._source.__init__()     # and every notification waiting again
        w._controls_changed()
        w._refresh_notifications()
        qt_support.settle()

    def ready(self, screen: str) -> bool:
        host = self.window.host(screen)
        return host is not None and qt_support.wait_until(
            lambda: qt_support.eval_js(host.page(), "document.body?.dataset.ready === '1'"))

    def js(self, screen: str, code: str):
        return qt_support.eval_js(self.window.host(screen).page(), code)

    def tile(self, screen):
        return self.window.sidebar.tile(screen)

    def open_app(self, screen: str):
        """Click the app in the sidebar (or, for a window with no place in the rail, what opens it) and wait for its
        screen."""
        if screen == "mail":                       # Blu's Mail opens from the dashboard's Mail tile
            self.window.stage.areas["mail"].open_asked.emit()
        else:
            QTest.mouseClick(self.tile(screen), LEFT)
        self.assertTrue(self.ready(screen), f"{screen} never became ready")
        return self.window.windows.window(screen)


class ShellRegionTests(ShellCase):
    def test_fit_screen_fills_the_screen_even_without_a_window_manager(self):
        screen = self.window.screen().geometry()
        self.window.setGeometry(0, 0, 320, 200)   # what a bare virtual display leaves it at
        self.window.fit_screen()
        self.assertEqual(self.window.geometry(), screen)

    def test_regions_are_laid_out_the_rail_then_the_top_bar_over_the_home_screen(self):
        w = self.window
        qt_support.settle()
        side, top, stage = w.sidebar.geometry(), w.topbar.geometry(), w.stage.geometry()
        self.assertEqual((side.x(), side.y(), side.height()), (0, 0, w.height()))   # the rail: the whole left edge
        self.assertEqual(side.width(), int(SIDEBAR_WIDTH * w.scale))
        top_left = w.topbar.mapTo(w, QPoint(0, 0))
        self.assertEqual((top_left.x(), top_left.y()), (side.width(), 0))          # the top bar: the rest of the top
        self.assertEqual(top_left.x() + top.width(), w.width())
        here = w.stage.mapTo(w, QPoint(0, 0))
        self.assertGreaterEqual(here.y(), top.height())                              # the home screen under it
        self.assertGreaterEqual(here.x(), side.width())
        self.assertEqual(here.x() + stage.width(), w.width())
        self.assertGreater(stage.width(), side.width() * 4)

    def test_everything_is_the_designs_size_times_one_number(self):
        w = self.window
        for (width, height), scale in (((1920, 1080), 1.0), ((1600, 900), 1600 / 1920), ((1366, 768), 0.75),
                                       ((1280, 800), 0.75), ((2560, 1440), 2560 / 1920), ((3840, 2160), 1.4)):
            w.resize(width, height)
            qt_support.settle()
            self.assertAlmostEqual(w.scale, scale, places=3)
            self.assertEqual(w.topbar.height(), int(70 * w.scale))
            self.assertEqual(w.sidebar.width(), int(SIDEBAR_WIDTH * w.scale))

    def test_there_is_no_bottom_panel_or_launcher(self):
        for name in ("panel", "launcher"):
            self.assertFalse(hasattr(self.window, name), name)

    def test_the_clock_and_the_bell_are_in_the_top_bar(self):
        w = self.window
        for widget in (w.topbar.date_chip, w.topbar.time_chip, w.topbar.bell, w.topbar.search, w.topbar.status):
            self.assertTrue(w.topbar.isAncestorOf(widget))
        w._tick_clock()
        self.assertRegex(w.topbar.time_chip.main, r"^\d\d:\d\d (AM|PM)$")
        self.assertRegex(w.topbar.date_chip.main, r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun), \d+ \w+ \d{4}$")

    def test_the_home_screen_has_the_four_meters_round_the_nucleus(self):
        w = self.window
        hud = w.stage.hud
        self.assertIs(w.presence, hud.nucleus)
        self.assertEqual(list(hud.meters), ["cpu", "top_right", "ram", "storage"])
        # The corner is the graphics card's load on a machine that has one that says it (blu2's RTX 4060), else the network.
        w._sample_metrics()
        corner = "GPU" if sensors.gpu_busy() is not None else "Network"
        self.assertEqual([m.name() for m in hud.meters.values()], ["CPU", corner, "RAM", "Storage"])
        meters = {key: m.mapTo(hud, QPoint(0, 0)) for key, m in hud.meters.items()}
        middle = hud.nucleus.mapTo(hud, hud.nucleus.rect().center())
        self.assertLess(meters["cpu"].x(), middle.x())
        self.assertGreater(meters["top_right"].x(), middle.x())
        self.assertLess(meters["cpu"].y(), meters["ram"].y())

    def test_the_meters_show_a_number_and_a_sparkline(self):
        w = self.window
        w._sample_metrics()
        for meter in w.stage.hud.meters.values():
            self.assertNotIn(meter.value, ("", "—"))
            self.assertGreaterEqual(len(meter.history), 2)

    def test_the_corner_meter_is_a_graphics_cards_load_only_where_there_is_one(self):
        w = self.window
        with mock.patch("bluaos.sensors.gpu_busy", return_value=None):
            w._sample_metrics()
        self.assertEqual(w.stage.hud.meters["top_right"].key, "network")
        with mock.patch("bluaos.sensors.gpu_busy", return_value=0.25):
            w._sample_metrics()
        self.assertEqual(w.stage.hud.meters["top_right"].key, "gpu")
        self.assertEqual(w.stage.hud.meters["top_right"].value, "25%")
        with mock.patch("bluaos.sensors.gpu_busy", return_value=None):
            w._sample_metrics()

    def test_readings_the_machine_cannot_give_are_not_shown(self):
        w = self.window
        with mock.patch("bluaos.sensors.cpu_temperature", return_value=None), \
                mock.patch("bluaos.sensors.fan_rpm", return_value=None), \
                mock.patch("bluaos.sensors.power_watts", return_value=None):
            w._sample_metrics()
        for chip in (w.topbar.temperature_chip, w.topbar.fan_chip, w.topbar.power_chip):
            self.assertFalse(chip.isVisible())
        readings = w.performance()
        self.assertIsNone(readings["temperature"])
        self.assertIsNone(readings["fan"])
        with mock.patch("bluaos.sensors.cpu_temperature", return_value=48.0), \
                mock.patch("bluaos.sensors.fan_rpm", return_value=None), \
                mock.patch("bluaos.sensors.power_watts", return_value=None):
            w._sample_metrics()
        self.assertTrue(w.topbar.temperature_chip.isVisible())
        self.assertEqual(w.topbar.temperature_chip.main, "48 °C")
        self.assertFalse(w.topbar.fan_chip.isVisible())

    def test_on_a_narrow_screen_the_top_bar_gives_up_readings_and_never_widens_the_screen(self):
        w = self.window
        with mock.patch("bluaos.sensors.cpu_temperature", return_value=48.0), \
                mock.patch("bluaos.sensors.fan_rpm", return_value=1200), \
                mock.patch("bluaos.sensors.power_watts", return_value=9.0):
            w._sample_metrics()
            for width, height in ((1920, 1080), (1366, 768), (1280, 800), (1024, 768)):
                w.resize(width, height)
                qt_support.settle()
                self.assertEqual(w.width(), width)
                last = max(c.geometry().right() for c in w.topbar.findChildren(QWidget) if c.isVisible()
                           and c.parentWidget() is w.topbar)
                self.assertLess(last, w.topbar.width(), f"{width}x{height}")
            w.resize(1920, 1080)
            qt_support.settle()
            self.assertTrue(all(c.isVisible() for c in (w.topbar.temperature_chip, w.topbar.fan_chip, w.topbar.power_chip)))

    def test_system_load_reaches_the_presence(self):
        w = self.window
        w._sample_metrics()
        self.assertAlmostEqual(w.presence.load, w.metrics.latest.cpu)

    def test_the_home_screen_names_what_blu_is_doing(self):
        w = self.window
        for state, word in ((BluState.IDLE, "Idle"), (BluState.LISTENING, "Listening"),
                            (BluState.THINKING, "Thinking"), (BluState.SPEAKING, "Speaking"),
                            (BluState.WORKING, "Working")):
            w.set_state(state)
            self.assertEqual(w.stage.hud.state_text(), word)
        w.set_state(BluState.IDLE)

    def test_the_state_follows_the_language(self):
        self.window.preferences.set_language("bn")
        self.assertEqual(self.window.stage.hud.state_text(), "নিষ্ক্রিয়")

    def test_language_change_relabels_the_rail_the_meters_and_the_top_bar(self):
        w = self.window
        w.preferences.set_language("bn")
        self.assertIn("সেটিংস", w.sidebar.visible_names())
        self.assertEqual(w.stage.hud.meters["cpu"].name(), "সিপিইউ")
        self.assertEqual(w.topbar.bell.toolTip(), "বিজ্ঞপ্তি")
        self.assertEqual(w.sidebar.power.labels()[1], i18n.tr("power.power_off", "bn"))
        w._tick_clock()
        self.assertRegex(w.topbar.time_chip.main, "^[০-৯]{2}:[০-৯]{2} ")

    def test_there_is_no_admin_gate_in_a_solo_build(self):
        self.assertFalse(hasattr(self.window, "is_admin"))
        self.assertFalse(hasattr(self.window, "admin"))
        self.assertIn("System Info", self.window.sidebar.visible_names())

    # --- the calendar -----------------------------------------------------------------------

    def test_the_clock_opens_the_calendar_under_it_and_a_click_away_closes_it(self):
        w = self.window
        w.topbar.clock_clicked.emit()
        self.assertTrue(w.calendar.isVisible())
        chip = w.topbar.time_chip
        corner = chip.mapTo(w, chip.rect().bottomRight())
        self.assertGreater(w.calendar.geometry().top(), corner.y())                 # under the time
        self.assertLessEqual(w.calendar.geometry().right(), corner.x() + 1)
        QTest.mouseClick(w.stage, LEFT, pos=QPoint(20, w.stage.height() - 20))
        self.assertFalse(w.calendar.isVisible())
        w.topbar.clock_clicked.emit()
        w.topbar.clock_clicked.emit()
        self.assertFalse(w.calendar.isVisible())

    def test_opening_an_app_puts_the_calendar_away(self):
        w = self.window
        w.topbar.clock_clicked.emit()
        self.open_app("files")
        self.assertFalse(w.calendar.isVisible())

    def test_the_calendar_opens_over_a_window_not_under_it(self):
        w = self.window
        self.open_app("files")
        w.windows.toggle_maximise("files")
        w.topbar.clock_clicked.emit()
        where = w.calendar.geometry().center()
        self.assertTrue(w.calendar.isAncestorOf(w.childAt(where)) or w.childAt(where) is w.calendar)
        w.windows.toggle_maximise("files")


class AppWindowsInTheShellTests(ShellCase):
    """Apps open as windows over the centre stage; the sidebar opens, focuses and brings them back."""

    def test_every_app_is_in_the_sidebar_with_its_name(self):
        self.assertEqual(self.window.sidebar.visible_names(),      # in the design's order
                         ["Organization", "Blu Meet", "R&D", "System Info", "Performance", "Processes", "File Manager",
                          "Browser", "Music", "Voice Assistant", "App Library", "Security", "Settings"])

    def test_clicking_an_app_opens_it_in_a_window_over_the_stage(self):
        w = self.window
        window = self.open_app("settings")
        self.assertTrue(window.isVisible())
        self.assertTrue(w.stage.isAncestorOf(window))                     # on the stage
        self.assertFalse(w.sidebar.isAncestorOf(window))                  # not in the sidebar
        stage = w.stage.rect()
        corner = window.mapTo(w.stage, QPoint(0, 0))
        self.assertTrue(stage.contains(corner) and stage.contains(corner + QPoint(window.width() - 1, window.height() - 1)))
        self.assertTrue(window.isAncestorOf(w.host("settings")))          # the app is inside the window
        self.assertEqual(window.title, "Settings")

    def test_the_sidebar_stays_a_rail_and_marks_the_open_app(self):
        w = self.window
        before = (w.sidebar.width(), w.stage.geometry())
        self.open_app("settings")
        qt_support.settle()
        self.assertEqual((w.sidebar.width(), w.stage.geometry()), before)   # nothing was pushed aside
        self.assertEqual(w.sidebar.width(), int(SIDEBAR_WIDTH * w.scale))
        self.assertEqual(w.sidebar.active, "settings")
        self.assertTrue(self.tile("settings").active)
        self.assertEqual(self.tile("settings").status, "open")
        self.assertEqual(self.tile("files").status, "closed")

    def test_blu_stays_visible_behind_the_windows(self):
        w = self.window
        window = self.open_app("settings")
        self.assertTrue(w.presence.isVisible())
        self.assertTrue(w.presence._timer.isActive())                       # still moving
        self.assertLess(window.width() * window.height(), w.stage.width() * w.stage.height())   # not all of the stage
        self.assertFalse(window.autoFillBackground())
        self.assertFalse(w.stage.windows.autoFillBackground())              # the layer the windows are on is clear

    def test_several_apps_are_open_at_once_and_the_last_is_in_front(self):
        w = self.window
        files, library = self.open_app("files"), self.open_app("library")
        self.assertTrue(files.isVisible() and library.isVisible())
        self.assertEqual(w.windows.active, "library")
        self.assertEqual(w.stage.windows.windows()[-1], library)
        self.assertEqual((files.active, library.active), (False, True))
        self.assertEqual(w.sidebar.active, "library")
        self.assertEqual((self.tile("files").status, self.tile("library").status), ("open", "open"))

    def test_clicking_an_open_app_in_the_sidebar_brings_it_forward_instead_of_closing_it(self):
        w = self.window
        files = self.open_app("files")
        self.open_app("library")
        QTest.mouseClick(self.tile("files"), LEFT)
        self.assertEqual(w.windows.active, "files")
        self.assertEqual(w.stage.windows.windows()[-1], files)
        self.assertIs(w.windows.window("files"), files)                     # the same window, still open
        QTest.mouseClick(self.tile("files"), LEFT)                          # and again: it stays
        self.assertEqual(w.windows.status("files"), "open")

    def test_a_minimised_window_comes_back_from_the_sidebar(self):
        w = self.window
        window = self.open_app("task_manager")
        QTest.mouseClick(window.minimise_button, LEFT)
        self.assertFalse(window.isVisible())
        self.assertEqual(self.tile("task_manager").status, "minimised")
        self.assertIsNone(w.sidebar.active)
        QTest.mouseClick(self.tile("task_manager"), LEFT)
        self.assertTrue(window.isVisible())
        self.assertIs(w.windows.window("task_manager"), window)
        self.assertEqual(self.tile("task_manager").status, "open")
        self.assertEqual(w.sidebar.active, "task_manager")
        self.assertGreater(self.js("task_manager", "document.querySelectorAll('#processes tbody tr').length"), 0)  # it kept running

    def test_the_close_button_closes_the_app(self):
        w = self.window
        window = self.open_app("files")
        QTest.mouseClick(window.close_button, LEFT)
        self.assertEqual(w.windows.status("files"), "closed")
        self.assertIsNone(w.host("files"))
        self.assertEqual(self.tile("files").status, "closed")
        self.assertIsNone(w.sidebar.active)

    def test_maximise_is_the_whole_screen_and_the_rail_and_top_bar_come_back_at_its_edges(self):
        w = self.window
        window = self.open_app("files")
        self.assertIs(window.parentWidget(), w.stage.windows)                 # inside the frame, the rail and bar beside it
        QTest.mouseClick(window.maximise_button, LEFT)
        self.assertIs(window.parentWidget(), w.full)
        self.assertEqual(w.full.geometry(), w.rect())
        self.assertEqual(window.size(), w.size())                             # the whole screen, over everything
        self.assertIs(w.childAt(QPoint(w.width() // 2, 4)).window(), w)
        self.assertTrue(window.isAncestorOf(w.childAt(QPoint(4, w.height() // 2))))      # the rail is under it
        self.assertFalse(w.presence._timer.isActive())                      # nothing of Blu to see: it rests
        w._reveal("rail")                                                    # the pointer at the left edge
        self.assertTrue(w.sidebar.isAncestorOf(w.childAt(QPoint(20, w.height() // 2)))
                        or w.childAt(QPoint(20, w.height() // 2)) is w.sidebar)
        w._reveal("top")
        here = QPoint(w.sidebar.width() + 200, 10)
        self.assertTrue(w.topbar.isAncestorOf(w.childAt(here)) or w.childAt(here) is w.topbar)
        w._reveal("")
        self.assertTrue(window.isAncestorOf(w.childAt(here)))
        QTest.mouseClick(window.maximise_button, LEFT)
        self.assertIs(window.parentWidget(), w.stage.windows)
        self.assertFalse(w.full.isVisible())
        self.assertLess(window.width(), w.stage.windows.width())
        self.assertTrue(w.presence._timer.isActive())

    def test_the_pointer_at_an_edge_brings_the_rail_or_the_top_bar_over_a_maximised_window(self):
        w = self.window
        window = self.open_app("files")
        w.windows.toggle_maximise("files")

        def point_at(x: int, y: int) -> None:
            # Straight to the window under the pointer, as the screen would send it. (QTest's moves go through the
            # platform's queue, which drops one now and then, depending on what earlier tests left behind.)
            here = QPointF(window.mapFrom(w, QPoint(x, y)))
            QApplication.sendEvent(window, QMouseEvent(QEvent.Type.MouseMove, here, QPointF(window.mapToGlobal(here)),
                                                       Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                                                       Qt.KeyboardModifier.NoModifier))

        point_at(1, w.height() // 2)
        self.assertEqual(w._revealed, "rail")
        point_at(w.width() // 2, w.height() // 2)
        self.assertEqual(w._revealed, "")
        point_at(w.width() // 2, 1)
        self.assertEqual(w._revealed, "top")
        w.windows.toggle_maximise("files")

    def test_a_window_can_be_dragged_by_its_title_bar(self):
        window = self.open_app("files")
        before = window.pos()
        start = QPoint(120, 18)
        origin = window.mapToGlobal(start)
        QTest.mousePress(window, LEFT, pos=start)
        QTest.mouseMove(window, window.mapFromGlobal(origin + QPoint(40, 30)))
        QTest.mouseRelease(window, LEFT, pos=window.mapFromGlobal(origin + QPoint(40, 30)))
        self.assertEqual(window.pos(), before + QPoint(40, 30))

    def test_the_stage_never_shrinks_whatever_is_open(self):
        w = self.window
        w.resize(1280, 720)                    # the smallest screen the shell is offered on
        qt_support.settle()
        before = w.stage.width()
        self.open_app("browser")
        qt_support.settle()
        self.assertEqual(w.stage.width(), before)
        self.assertGreaterEqual(w.stage.width(), 600)
        self.assertEqual(w.width(), 1280)
        self.assertTrue(w.stage.windows.rect().contains(w.windows.window("browser").geometry()))

    # --- each app, in its window ---------------------------------------------------------------

    def test_each_window_sees_only_its_own_bridge(self):
        w = self.window
        expected = {"settings": {"bluaos"}, "files": {"files"}, "task_manager": {"tasks"}, "library": {"library"},
                    "control_panel": {"control"}, "browser": {"browser"}, "organization": {"area"},
                    "performance": {"performance"}, "music": {"music"}, "meet": {"meet"}, "rnd": {"rnd"},
                    "security": {"security"}}
        self.assertEqual(set(expected), {a.screen for a in APPS} - {"voice", "vault"})   # (no window: a panel, a card)
        for screen, names in expected.items():
            w.launch(screen)
            self.assertEqual(w.host(screen).exposed_names(), names, screen)
        for screen, names in expected.items():      # and all open together, still only its own
            self.assertEqual(w.host(screen).exposed_names(), names, screen)
        for screen in expected:                     # in a view of its own, so nothing is shared by accident
            self.assertEqual(len({id(w.host(s)) for s in expected}), len(expected))
            self.assertIsNot(w.host(screen)._channel, w.host("files" if screen != "files" else "settings")._channel)

    def test_settings_opens_and_gets_its_bridge(self):
        self.open_app("settings")
        self.assertEqual(self.js("settings", "document.getElementById('title').textContent"), "Settings")

    def test_files_opens_from_the_sidebar(self):
        self.open_app("files")
        self.assertTrue(qt_support.wait_until(lambda: self.js("files", "document.querySelectorAll('#list [data-id]').length") > 0))

    def test_task_manager_opens_from_the_sidebar(self):
        self.open_app("task_manager")
        self.assertTrue(qt_support.wait_until(
            lambda: self.js("task_manager", "document.querySelectorAll('#processes tbody tr').length") > 0))

    def test_control_panel_opens_for_everyone(self):
        self.open_app("control_panel")
        self.assertEqual(self.js("control_panel", "document.querySelectorAll('#tabs button').length"), 9)

    def test_app_library_opens_from_the_sidebar(self):
        self.open_app("library")
        self.assertEqual(self.window.sidebar.active, "library")

    def test_every_screen_gets_the_shells_icons_and_typeface(self):
        self.open_app("files")
        self.assertTrue(self.js("files", "typeof BLU_ICONS === 'object' && 'download' in BLU_ICONS"))
        self.assertTrue(self.js("files", "typeof BLU_ART === 'object' && BLU_ART.files.includes('<svg') && 'wifi' in BLU_ART"))
        self.assertGreater(self.js("files", "document.querySelectorAll('#storage svg.icon path[d]').length"), 0)
        self.assertIn("Inter", self.js("files", "getComputedStyle(document.body).fontFamily"))
        self.assertTrue(qt_support.wait_until(lambda: self.js("files", "document.fonts.check('500 13px Inter')")))

    def test_accent_change_restyles_and_reaches_every_open_window(self):
        w = self.window
        self.open_app("settings")
        self.open_app("files")
        w.preferences.set_accent("#FFB020")
        self.assertEqual(theme.ACCENT, "#FFB020")
        for screen in ("settings", "files"):
            self.assertTrue(qt_support.wait_until(lambda: self.js(
                screen, "getComputedStyle(document.documentElement).getPropertyValue('--blu-accent') === '#FFB020'")), screen)

    def test_window_titles_follow_the_language(self):
        w = self.window
        window = self.open_app("files")
        w.preferences.set_language("bn")
        self.assertEqual(window.title, i18n.tr("app.files", "bn"))

    # --- the Browser -------------------------------------------------------------------------------------

    def test_the_browsers_pages_live_in_its_window(self):
        w = self.window
        window = self.open_app("browser")
        self.assertTrue(window.content.isAncestorOf(w.browser_surface))
        self.assertTrue(w.stage.isAncestorOf(w.browser_surface))

    def test_closing_the_browser_ends_it_every_tab_and_a_private_window_too(self):
        """Siam's ASUS: a YouTube video went on playing (and streaming) after its window closed. Closing ends it."""
        from PyQt6 import sip
        w = self.window
        self.open_app("browser")
        w.browser_surface.new_tab("")
        w.browser_surface.open_private()
        views = [tab.view for tab in w.browser_surface._tabs.values()]
        self.assertEqual(len(views), 3)
        w.windows.close("browser")
        qt_support.settle(100)
        self.assertFalse(w.browser_surface.running() or w.browser_surface.in_use())
        self.assertTrue(all(sip.isdeleted(view) for view in views))       # each page goes with its view
        w.preferences.set_language("bn")                                  # what every app's bridge says: nothing opens
        w.preferences.set_language("en")
        self.assertFalse(w.browser_surface.running())
        window = self.open_app("browser")                                 # and the next window starts afresh
        self.assertTrue(window.content.isAncestorOf(w.browser_surface))
        state = w.browser_surface.state()
        self.assertFalse(state["private"])
        self.assertEqual(len(state["tabs"]), 1)

    def test_a_minimised_browser_keeps_a_private_window(self):
        w = self.window
        window = self.open_app("browser")
        w.browser_surface.open_private()
        QTest.mouseClick(window.minimise_button, LEFT)
        QTest.mouseClick(self.tile("browser"), LEFT)
        self.assertTrue(w.browser_surface.state()["private"])
        w.browser_surface.close_private()


def web_processes() -> list[str]:
    """The web engine's processes under this one (each app's page has a renderer of its own), by their client ids."""
    children: dict[int, list[int]] = {}
    for entry in os.listdir("/proc"):
        if entry.isdigit():
            try:
                parent = int(Path(f"/proc/{entry}/stat").read_text().rsplit(")", 1)[1].split()[1])
            except (OSError, IndexError, ValueError):
                continue
            children.setdefault(parent, []).append(int(entry))
    found, todo = [], [os.getpid()]
    while todo:
        for child in children.get(todo.pop(), []):
            try:
                command = Path(f"/proc/{child}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
            except OSError:
                continue
            if "--type=renderer" in command:
                found.append(command.split("--renderer-client-id=")[1].split()[0] if "--renderer-client-id=" in command
                             else str(child))
            todo.append(child)
    return sorted(found)


def engine_processes() -> list[str]:
    """Every process of the web engine's under this one, by its kind (renderer, zygote, utility:its service)."""
    found = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            command = Path(f"/proc/{entry}/cmdline").read_bytes().split(b"\0")
            parents, at = [], int(entry)
            while at > 1 and len(parents) < 12:
                at = int(Path(f"/proc/{at}/stat").read_text().rsplit(")", 1)[1].split()[1])
                parents.append(at)
        except (OSError, IndexError, ValueError):
            continue
        if os.getpid() not in parents or not command or not command[0].endswith(b"QtWebEngineProcess"):
            continue
        words = [w.decode(errors="replace") for w in command]
        kind = next((w.split("=", 1)[1] for w in words if w.startswith("--type=")), "?")
        service = next((w.split("=", 1)[1] for w in words if w.startswith("--utility-sub-type=")), "")
        found.append(f"{kind}:{service}" if service else kind)
    return sorted(found)


class ClosingAnAppEndsItTests(ShellCase):
    """Closing an app's window ends the app, its web process included: nothing of it is left running (Siam's ASUS
    test of 1.1.11.0). Music is the one that goes on, on purpose: its sound process is the shell's."""

    def test_every_apps_web_process_ends_with_its_window(self):
        w = self.window
        for entry in w.apps:
            if entry.id == "voice":                           # the dashboard's talk panel: kept, not a window
                continue
            before = set(web_processes())
            self.open_app(entry.id)
            if entry.id == "browser":
                w.browser_surface.new_tab("")                 # a second tab: a second page, a second process
            qt_support.settle(300)
            running = set(web_processes())
            self.assertTrue(running - before, f"{entry.id} has no web process of its own")
            w.windows.close(entry.id)
            self.assertTrue(qt_support.wait_until(lambda: not (set(web_processes()) & (running - before)), 15000),
                            f"{entry.id}'s web process is still running after its window closed")

    def test_a_page_that_played_sound_leaves_nothing_of_it_behind(self):
        """In the VM: closing the Browser after a page had played left the engine's audio process (70 MiB). Sound now
        plays in the shell's own process (bluaos/webengine.py): nothing of the engine's is left but its two zygotes."""
        from browser_support import WebServer
        web = WebServer()
        self.addCleanup(web.stop)
        w = self.window
        self.open_app("browser")
        w.browser_surface.navigate(web.url("/sound"))
        self.assertTrue(qt_support.wait_until(lambda: w.browser_surface.state()["tabs"][0]["title"] == "Sound", 10000))
        tab = w.browser_surface._tabs[w.browser_surface._active[False]]
        tab.view.page().runJavaScript("document.getElementById('a').play()")
        qt_support.settle(2500)
        w.windows.close("browser")
        self.assertTrue(qt_support.wait_until(lambda: not [k for k in engine_processes() if k not in ("zygote",)], 15000),
                        engine_processes())

    def test_settings_stops_watching_the_updater_when_it_closes(self):
        w = self.window
        self.open_app("settings")
        w.updates.watch(True)
        w.windows.close("settings")
        self.assertFalse(w.updates._watched)


class ThroughTheWindowLayerTests(ShellCase):
    """The layer app windows open on covers the whole dashboard; it takes the pointer only where a window is. Siam's
    ASUS: the dock's Music buttons did nothing (the layer had every click). These press through the shell's own
    window, as a real pointer does, not into a widget."""

    def press(self, widget: QWidget, at: QPointF) -> None:
        QTest.mouseClick(self.window.windowHandle(), LEFT, Qt.KeyboardModifier.NoModifier,
                         widget.mapTo(self.window, at.toPoint()))
        qt_support.settle(30)

    def test_the_docks_music_buttons_and_the_rest_of_it(self):
        w = self.window
        area = w.stage.areas["music"]
        asked, opened = [], []
        area.control.connect(asked.append)
        area.open_asked.connect(lambda: opened.append(1))
        playing = {"status": "playing", "track": {"title": "A song", "artist": "", "folder_name": "Music"},
                   "position": 10.0, "duration": 100.0}
        try:
            area.set_music(playing)
            area.repaint()
            for name in ("toggle", "next", "previous"):
                self.press(area, area._buttons[name].center())
            self.assertEqual(asked, ["toggle", "next", "previous"])
            self.press(area, QPointF(area._layout()[1].center()))           # its words: the Music app
            self.assertEqual(opened, [1])
            self.open_app("files")                                         # a window open above the dock: still pressed
            area.set_music(playing)                                        # (the shell said its own state meanwhile)
            self.press(area, area._buttons["toggle"].center())
            self.assertEqual(asked[-1], "toggle")
            files = w.windows.window("files")
            files.setGeometry(QRect(0, 0, w.stage.width(), w.stage.height()))  # one dragged over it: the window has it
            qt_support.settle(30)
            self.press(area, area._buttons["next"].center())
            self.assertEqual(asked[-1], "toggle")
        finally:
            area.control.disconnect(asked.append)
            area.set_music({"status": "stopped", "track": None})

    def test_the_dock_plays_and_pauses_what_the_music_app_plays(self):
        w = self.window
        area = w.stage.areas["music"]
        with mock.patch.object(w.music, "toggle", return_value={"ok": True}) as toggle, \
                mock.patch.object(w.music, "next", return_value={"ok": True}) as forward:
            area.set_music({"status": "playing", "track": {"title": "A song", "artist": "", "folder_name": "Music"}})
            area.repaint()
            self.press(area, area._buttons["toggle"].center())
            self.press(area, area._buttons["next"].center())
        area.set_music(w.music.state())
        self.assertEqual((toggle.call_count, forward.call_count), (1, 1))

    def test_pointing_at_the_nucleus_through_the_layer(self):
        w = self.window
        hud = w.stage.hud
        core = w.presence
        qt_support.settle(100)
        c, r = core.centre(), core.radius()
        nx, ny, _ = core._nucleolus(r)
        spot = core.mapTo(w, QPointF(c.x() + nx, c.y() + ny).toPoint())
        QTest.mouseMove(w.windowHandle(), spot)
        qt_support.settle(60)
        self.assertEqual(core.hovered, "nucleolus")
        QTest.mouseMove(w.windowHandle(), hud.mapTo(w, QPoint(4, hud.height() // 2)))
        qt_support.settle(60)
        self.assertIsNone(core.hovered)


class NotificationsInTheShellTests(ShellCase):
    """Notifications is not an app: the bell opens a panel, and a notification stays until it is acted on."""

    def test_it_is_not_in_the_app_list_and_has_no_window(self):
        w = self.window
        self.assertNotIn("notifications", [a.id for a in APPS])
        self.assertNotIn("Notifications", w.sidebar.visible_names())
        w.launch("notifications")
        self.assertEqual(w.windows.open_apps(), [])
        from bluaos.shell.screen_host import SCREENS_DIR
        self.assertFalse((SCREENS_DIR / "notifications").exists())

    def test_the_bell_shows_how_many_are_waiting(self):
        w = self.window
        summary = w.notifications.summary()
        self.assertEqual((w.topbar.bell.unread, w.topbar.bell.security), (summary["count"], summary["security"]))
        self.assertEqual(w.topbar.bell.unread, 5)

    def test_the_bell_opens_the_panel_under_itself_and_closes_it_again(self):
        w = self.window
        QTest.mouseClick(w.topbar.bell, LEFT)
        panel = w.notification_panel
        self.assertTrue(panel.is_open() and panel.isVisible())
        self.assertEqual(w.windows.open_apps(), [])                                # a panel, not an app's window
        bell = w.topbar.bell.mapTo(w, QPoint(0, 0))
        top_left = panel.mapTo(w, panel.panel_rect().topLeft())
        self.assertGreaterEqual(top_left.y(), bell.y() + w.topbar.bell.height())
        self.assertLessEqual(top_left.x() + panel.panel_rect().width(), w.width())
        self.assertLess(abs(top_left.x() - bell.x()), 24)                          # under the bell, its left edge with it
        self.assertTrue(w.topbar.bell.lit)
        QTest.mouseClick(w.topbar.bell, LEFT)
        self.assertFalse(panel.is_open())
        self.assertFalse(w.topbar.bell.lit)

    def test_the_panel_fits_the_screen(self):
        w = self.window
        for i in range(14):
            w.notifications._source.push(Notification(f"x{i}", "system", f"Thing {i}", "It happened.",
                                                      next(iter(w.notifications._source.items())).when))
        w.toggle_notifications()
        panel = w.notification_panel
        bottom = panel.mapTo(w, panel.panel_rect().bottomLeft()).y()
        self.assertLessEqual(bottom, w.height())
        self.assertTrue(panel.scroll.overflows())

    def test_looking_at_them_clears_nothing(self):
        w = self.window
        w.toggle_notifications()
        qt_support.settle(150)
        w.toggle_notifications()
        w.toggle_notifications()
        self.assertEqual(w.topbar.bell.unread, 5)
        self.assertEqual(w.notifications.summary()["count"], 5)

    def test_a_notifications_button_acts_clears_it_and_lowers_the_count(self):
        w = self.window
        w.toggle_notifications()
        card = w.notification_panel.card("n1")
        self.assertEqual(card.labels(), ["Approve", "Decline"])
        QTest.mouseClick(card.buttons[0], LEFT)
        self.assertEqual(next(n for n in w.notifications._source.items() if n.id == "n1").approval, "approved")
        self.assertIsNone(w.notification_panel.card("n1"))
        self.assertEqual(w.topbar.bell.unread, 4)
        self.assertTrue(w.notification_panel.is_open())                            # there is more to deal with

    def test_acknowledging_the_security_event_takes_the_alarm_off_the_bell(self):
        w = self.window
        self.assertEqual(w.topbar.bell.security, 1)
        w.toggle_notifications()
        QTest.mouseClick(w.notification_panel.card("n7").buttons[0], LEFT)
        self.assertEqual((w.topbar.bell.unread, w.topbar.bell.security), (4, 0))

    def test_pressing_a_notification_opens_its_app_clears_it_and_puts_the_panel_away(self):
        w = self.window
        w.toggle_notifications()
        card = w.notification_panel.card("n3")
        QTest.mouseClick(card, LEFT, pos=QPoint(card.width() - 20, 12))
        self.assertTrue(qt_support.wait_until(lambda: w.windows.active == "task_manager"))
        self.assertFalse(w.notification_panel.is_open())
        self.assertEqual(w.topbar.bell.unread, 4)
        self.assertNotIn("n3", [i["id"] for i in w.notifications.snapshot()["items"]])

    def test_a_notification_that_arrives_by_itself_reaches_the_bell_and_the_open_panel(self):
        w = self.window
        w.toggle_notifications()
        newest = max(n.when for n in w.notifications._source.items())
        w.notifications._source.push(Notification("fresh", "tasks", "Report ready", "Quarterly numbers", newest))
        w._watch()
        self.assertEqual(w.topbar.bell.unread, 6)
        self.assertIsNotNone(w.notification_panel.card("fresh"))

    def test_the_panel_follows_the_language(self):
        w = self.window
        w.toggle_notifications()
        w.preferences.set_language("bn")
        self.assertEqual(w.notification_panel.caption.text, i18n.tr("notifications.title", "bn"))


class StatusAndQuickSettingsTests(ShellCase):
    """The status area at the top left, the panel it opens, and the road from there into Settings."""

    def test_the_status_area_is_at_the_top_right_and_shows_what_is_on(self):
        w = self.window
        area = w.topbar.status
        corner = area.mapTo(w, QPoint(0, 0))
        self.assertTrue(area.isVisible())
        self.assertGreater(corner.x(), w.width() * 2 / 3)
        self.assertLess(corner.y() + area.height(), w.topbar.height())
        self.assertEqual(area.shown, ["wifi", "bluetooth", "sound", "brightness", "cellular"])

    def test_an_icon_goes_when_its_control_goes_off_and_airplane_mode_shows_only_when_on(self):
        w = self.window
        w.controls.set_on("bluetooth", False)
        self.assertNotIn("bluetooth", w.topbar.status.shown)
        w.controls.set_on("airplane", True)
        self.assertEqual(w.topbar.status.shown, ["sound", "airplane", "brightness"])
        w.controls.set_on("airplane", False)
        self.assertEqual(w.topbar.status.shown, ["wifi", "sound", "brightness", "cellular"])

    def test_clicking_it_opens_quick_settings_beneath_it_and_again_closes_it(self):
        w = self.window
        QTest.mouseClick(w.topbar.status, LEFT)
        self.assertTrue(w.quick.is_open() and w.quick.isVisible())
        top_left = w.quick.mapTo(w, w.quick.panel_rect().topLeft())
        area = w.topbar.status.mapTo(w, QPoint(0, 0))
        self.assertGreaterEqual(top_left.y(), area.y() + w.topbar.status.height())
        self.assertGreater(top_left.x(), w.width() / 2)                            # on the right, under it
        self.assertLessEqual(top_left.x() + w.quick.panel_rect().width(), w.width())
        self.assertTrue(w.topbar.status.lit)
        QTest.mouseClick(w.topbar.status, LEFT)
        self.assertFalse(w.quick.is_open())

    def test_a_tile_switches_its_control_and_the_status_area_follows(self):
        w = self.window
        w.toggle_quick_settings()
        tile = w.quick.tiles["wifi"]
        QTest.mouseClick(tile, LEFT, pos=QPoint(30, 30))
        self.assertIn(("set_on", "wifi", False), self.radios.calls)
        self.assertFalse(tile.on)
        self.assertNotIn("wifi", w.topbar.status.shown)
        self.assertTrue(w.quick.is_open())                                         # more than one thing can be set

    def test_a_slider_sets_the_level(self):
        w = self.window
        w.toggle_quick_settings()
        slider = w.quick.sliders["brightness"]
        track = slider.track()
        QTest.mouseClick(slider, LEFT, pos=QPoint(int(track.left() + track.width() * 0.5), int(track.center().y())))
        self.assertAlmostEqual(w.controls.control("brightness").level, 0.5, delta=0.03)

    def test_what_cannot_be_switched_says_why(self):
        w = self.window
        w.controls.set_on("airplane", True)
        w.toggle_quick_settings()
        QTest.mouseClick(w.quick.tiles["cellular"], LEFT, pos=QPoint(30, 30))
        self.assertEqual(w.quick.note(), i18n.tr("quick.error.airplane_mode", "en"))
        self.assertFalse(w.controls.control("cellular").on)

    def test_a_tiles_arrow_opens_settings_at_that_part(self):
        w = self.window
        w.toggle_quick_settings()
        tile = w.quick.tiles["sound"]
        QTest.mouseClick(tile, LEFT, pos=QPoint(tile.width() - 12, tile.height() // 2))
        self.assertFalse(w.quick.is_open())
        self.assertTrue(self.ready("settings"))
        self.assertEqual(w.windows.active, "settings")
        self.assertTrue(qt_support.wait_until(lambda: self.js("settings", "document.querySelector('section.on').id") == "sound"))

    def test_the_arrow_also_turns_a_settings_window_that_is_already_open(self):
        w = self.window
        self.open_app("settings")
        self.assertEqual(self.js("settings", "document.querySelector('section.on').id"), "network")
        w.open_settings("display")
        self.assertTrue(qt_support.wait_until(lambda: self.js("settings", "document.querySelector('section.on').id") == "display"))

    def test_settings_and_quick_settings_are_two_views_of_one_thing(self):
        w = self.window
        self.open_app("settings")
        w.toggle_quick_settings()
        QTest.mouseClick(w.quick.tiles["bluetooth"], LEFT, pos=QPoint(30, 30))                 # in the panel...
        self.assertTrue(qt_support.wait_until(
            lambda: self.js("settings", "document.getElementById('sw-bluetooth').getAttribute('aria-checked')") == "false"))
        self.js("settings", "document.getElementById('sw-bluetooth').click()")                 # ...and back, in Settings
        self.assertTrue(qt_support.wait_until(lambda: w.quick.tiles["bluetooth"].on))
        self.assertIn("bluetooth", w.topbar.status.shown)

    def test_a_change_the_machine_makes_by_itself_is_noticed(self):
        w = self.window
        self.radios._on["wifi"] = False                    # the network dropped; nobody here did it
        w._watch()
        self.assertNotIn("wifi", w.topbar.status.shown)

    def test_only_one_of_the_two_panels_is_open_at_a_time_and_an_app_puts_both_away(self):
        w = self.window
        w.toggle_quick_settings()
        w.toggle_notifications()
        self.assertFalse(w.quick.is_open())
        self.assertTrue(w.notification_panel.is_open())
        w.toggle_quick_settings()
        self.assertFalse(w.notification_panel.is_open())
        w.launch("files")
        self.assertFalse(w.quick.is_open())

    def test_a_click_elsewhere_puts_a_panel_away(self):
        w = self.window
        w.toggle_quick_settings()
        QTest.mouseClick(w.stage, LEFT, pos=QPoint(w.stage.width() - 60, w.stage.height() - 60))
        self.assertFalse(w.quick.is_open())

    def test_the_battery_reaches_the_status_area_and_the_panel_and_a_desktop_shows_none(self):
        from bluaos.battery import Battery
        w = self.window
        self.assertIsNone(w.topbar.status.battery)                 # the shell under test has no battery
        w.battery = type("Laptop", (), {"battery": lambda self: Battery(True, 0.37, False, False, 3000)})()
        self.addCleanup(lambda: (setattr(w, "battery", NoBattery()), w._battery_changed()))
        w._watch()
        self.assertEqual(w.topbar.status.battery_text(), "37%")
        w.toggle_quick_settings()
        self.assertTrue(w.quick.battery.isVisible())
        self.assertEqual(w.quick.battery.text, "50 min left")

    def test_the_machine_speaking_up_from_another_thread_is_heard_on_this_one(self):
        import threading
        w = self.window
        self.radios._on["bluetooth"] = False
        threading.Thread(target=w.machine_changed.emit).start()
        self.assertTrue(qt_support.wait_until(lambda: "bluetooth" not in w.topbar.status.shown))

    def test_a_shell_is_given_stand_in_radios_unless_it_is_handed_the_machine(self):
        self.assertIs(self.window.controls._source, self.radios)
        other = ShellWindow(power_source=StubPowerSource())
        self.assertIsInstance(other.controls._source, StubControlsSource)
        other._leaving = True
        other.close()
        other.deleteLater()



class KeyboardOnlyTests(ShellCase):
    """The final test's keyboard check (28 Oct 2026): the shell around the apps took no keyboard at all. Now every app
    and every window can be reached and handled without a mouse."""

    def key(self, key, modifiers=Qt.KeyboardModifier.NoModifier, target=None) -> None:
        QTest.keyClick(target or self.window, key, modifiers)
        qt_support.settle()

    def test_the_window_keys_switch_close_minimise_maximise_and_show_the_dashboard(self):
        w = self.window
        meta, alt = Qt.KeyboardModifier.MetaModifier, Qt.KeyboardModifier.AltModifier
        self.open_app("files")
        self.open_app("task_manager")
        self.assertEqual(w.windows.active, "task_manager")
        self.key(Qt.Key.Key_Tab, alt)                                   # Alt+Tab: the other window to the front
        self.assertEqual(w.windows.active, "files")
        self.key(Qt.Key.Key_Tab, alt)
        self.assertEqual(w.windows.active, "task_manager")
        self.key(Qt.Key.Key_Up, meta)                                   # Super+Up: maximised, and back
        self.assertTrue(w.windows.window("task_manager").maximised)
        self.key(Qt.Key.Key_Up, meta)
        self.assertFalse(w.windows.window("task_manager").maximised)
        self.key(Qt.Key.Key_Down, meta)                                 # Super+Down: minimised
        self.assertEqual(w.windows.status("task_manager"), "minimised")
        self.assertEqual(w.windows.active, "files")
        self.key(Qt.Key.Key_F4, alt)                                    # Alt+F4: closed, and its app ended
        self.assertEqual(w.windows.status("files"), "closed")
        self.assertIsNone(w.host("files"))
        self.key(Qt.Key.Key_Tab, alt)                                   # a minimised one comes back with Alt+Tab
        self.assertEqual(w.windows.status("task_manager"), "open")
        self.key(Qt.Key.Key_D, meta)                                    # Super+D: the dashboard
        self.assertIsNone(w.windows.active)

    def test_the_rail_and_the_top_bar_take_the_keyboard_and_enter_presses_them(self):
        w = self.window
        tile = self.tile("files")
        self.assertEqual(tile.focusPolicy(), Qt.FocusPolicy.TabFocus)
        tile.setFocus()
        self.key(Qt.Key.Key_Return, target=tile)
        self.assertEqual(w.windows.status("files"), "open")
        self.assertNotEqual(w.topbar.launcher.focusPolicy(), Qt.FocusPolicy.NoFocus)

    def test_search_results_go_by_arrow_keys_enter_opens_one_and_esc_puts_them_away(self):
        w = self.window
        field = w.topbar.search
        field.setFocus()
        QTest.keyClicks(field, "s")
        qt_support.settle(300)
        menu = w.search_menu
        self.assertTrue(menu.is_open())
        self.key(Qt.Key.Key_Down, target=field)
        self.key(Qt.Key.Key_Down, target=field)
        chosen = menu.current_key()
        self.assertEqual(chosen, [row.item.key for row in menu.rows if row.item.key][1])
        self.key(Qt.Key.Key_Escape, target=field)
        self.assertFalse(menu.is_open())
        self.assertEqual(field.text(), "")
        QTest.keyClicks(field, "s")
        qt_support.settle(300)
        self.key(Qt.Key.Key_Down, target=field)
        first = menu.current_key()
        self.key(Qt.Key.Key_Return, target=field)
        kind, _, name = first.partition(":")
        if kind == "app":
            self.assertEqual(w.windows.status(name), "open")
        else:
            self.assertEqual(w.windows.status("control_panel"), "open")


class MicrophoneInTheShellTests(ShellCase):
    """Siam (1.1.18.0): Blu AOS must not listen all the time. The microphone is off unless turned on; one press of the top
    bar's microphone button turns it on or off; while it is on the button is lit and marked; and the choice is kept."""

    def test_it_is_off_as_the_shell_starts_and_its_button_stands_by_the_status_area(self):
        w = self.window
        self.assertFalse(w.controls.control("microphone").on)
        self.assertFalse(w.music.microphone)                                 # the sound process may not hear it
        button, area = w.topbar.microphone, w.topbar.status
        self.assertTrue(button.isVisible())
        self.assertEqual(button.state, "off")
        right = button.mapTo(w, QPoint(button.width(), 0)).x()
        self.assertTrue(0 <= area.mapTo(w, QPoint(0, 0)).x() - right <= 16)  # beside the quick shortcuts
        self.assertIn("off", button.accessibleName().lower())

    def test_one_press_turns_it_on_lit_and_marked_and_another_turns_it_off(self):
        w = self.window
        self.addCleanup(w.controls.set_on, "microphone", False)
        QTest.mouseClick(w.topbar.microphone, LEFT)
        self.assertTrue(w.controls.control("microphone").on)
        self.assertEqual((w.topbar.microphone.state, microphone.chosen(), w.music.microphone), ("on", True, True))
        self.assertIn(" on", w.topbar.microphone.accessibleName().lower())
        qt_support.settle(300)
        lit = w.topbar.microphone.grab().toImage()
        warm = sum(1 for x in range(lit.width()) for y in range(lit.height())
                   if (lambda c: c.red() > 200 and 120 < c.green() < 200 and c.blue() < 120)(lit.pixelColor(x, y)))
        self.assertGreater(warm, 8)                                           # its warm light, while it is on
        QTest.mouseClick(w.topbar.microphone, LEFT)
        self.assertEqual((w.controls.control("microphone").on, w.topbar.microphone.state, w.music.microphone),
                         (False, "off", False))
        qt_support.settle(300)
        dark = w.topbar.microphone.grab().toImage()
        self.assertEqual(sum(1 for x in range(dark.width()) for y in range(dark.height())
                             if (lambda c: c.red() > 200 and 120 < c.green() < 200 and c.blue() < 120)(dark.pixelColor(x, y))), 0)

    def test_quick_settings_and_settings_turn_the_same_switch(self):
        w = self.window
        self.addCleanup(w.controls.set_on, "microphone", False)
        w.toggle_quick_settings()
        QTest.mouseClick(w.quick.tiles["microphone"], LEFT, pos=QPoint(30, 30))
        self.assertEqual((w.topbar.microphone.state, w.quick.tiles["microphone"].state), ("on", "On"))
        w.quick.close_flyout(now=True)
        w.bridge.setControl("microphone", False)
        self.assertEqual(w.topbar.microphone.state, "off")

    def test_a_machine_that_turned_its_input_on_by_itself_is_put_right(self):
        w = self.window
        self.radios.set_on("microphone", True)                                # a microphone plugged in comes unmuted
        w._watch()
        self.assertFalse(w.controls.control("microphone").on)
        self.assertEqual(w.topbar.microphone.state, "off")


class LevelKeyTests(ShellCase):
    """The keyboard's own volume, mute and brightness keys. There is no desktop underneath to act on them."""

    def press(self, key) -> None:
        QTest.keyClick(self.window, key)
        qt_support.settle()

    def test_the_volume_keys_step_the_volume_and_say_so_on_the_screen(self):
        w = self.window
        self.press(Qt.Key.Key_VolumeUp)
        self.assertAlmostEqual(w.controls.control("sound").level, 0.67)
        self.assertTrue(w.level_hint.isVisible())
        self.assertEqual((w.level_hint.control_id, w.level_hint.text), ("sound", "67%"))
        self.press(Qt.Key.Key_VolumeDown)
        self.press(Qt.Key.Key_VolumeDown)
        self.assertAlmostEqual(w.controls.control("sound").level, 0.57)
        self.assertEqual(w.level_hint.text, "57%")

    def test_the_mute_key_mutes_and_unmutes(self):
        w = self.window
        self.press(Qt.Key.Key_VolumeMute)
        self.assertFalse(w.controls.control("sound").on)
        self.assertEqual(w.level_hint.text, "Muted")
        self.assertNotIn("sound", w.topbar.status.shown)
        self.press(Qt.Key.Key_VolumeMute)
        self.assertTrue(w.controls.control("sound").on)

    def test_the_brightness_keys_step_the_backlight(self):
        w = self.window
        self.press(Qt.Key.Key_MonBrightnessDown)
        self.assertAlmostEqual(w.controls.control("brightness").level, 0.75)
        self.assertEqual((w.level_hint.control_id, w.level_hint.text), ("brightness", "75%"))
        self.press(Qt.Key.Key_MonBrightnessUp)
        self.assertAlmostEqual(w.controls.control("brightness").level, 0.8)

    def test_the_microphone_key_turns_it_on_and_off_and_the_top_bar_says_which(self):
        w = self.window
        self.addCleanup(w.controls.set_on, "microphone", False)
        self.press(Qt.Key.Key_MicMute)
        self.assertTrue(w.controls.control("microphone").on)                # off as it starts: the key turns it on
        self.assertEqual(w.topbar.microphone.state, "on")
        self.assertEqual(w.level_hint.control_id, "microphone")
        self.press(Qt.Key.Key_MicMute)
        self.assertFalse(w.controls.control("microphone").on)
        self.assertEqual(w.topbar.microphone.state, "off")

    def test_they_work_whatever_has_the_keyboard(self):
        w = self.window
        self.open_app("settings")
        QTest.keyClick(w.windows.window("settings").host, Qt.Key.Key_VolumeUp)
        qt_support.settle()
        self.assertAlmostEqual(w.controls.control("sound").level, 0.67)

    def test_the_hint_goes_by_itself_and_takes_no_clicks(self):
        w = self.window
        self.press(Qt.Key.Key_VolumeUp)
        self.assertTrue(w.level_hint.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        self.assertTrue(qt_support.wait_until(lambda: not w.level_hint.isVisible(), 4000))

    def test_a_mute_key_held_down_is_one_press(self):
        from PyQt6.QtCore import QEvent
        from PyQt6.QtGui import QKeyEvent
        from PyQt6.QtWidgets import QApplication
        w = self.window
        self.press(Qt.Key.Key_VolumeMute)
        for _ in range(3):                           # the keyboard repeating it while it is held
            QApplication.sendEvent(w, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_VolumeMute, Qt.KeyboardModifier.NoModifier, "", True))
        self.assertFalse(w.controls.control("sound").on)
        QApplication.sendEvent(w, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_VolumeUp, Qt.KeyboardModifier.NoModifier, "", True))
        self.assertAlmostEqual(w.controls.control("sound").level, 0.67)     # a volume key held down keeps going

    def test_an_ordinary_key_is_left_alone(self):
        w = self.window
        before = w.controls.snapshot()
        self.press(Qt.Key.Key_A)
        self.assertEqual(w.controls.snapshot(), before)
        w.level_hint.hide()


class ScreenSizeTests(ShellCase):
    """Nothing may overflow the screen at any size, and the shell goes where the screen goes."""

    SIZES = [(1280, 720), (1366, 768), (1440, 900), (1536, 793), (1600, 900), (1680, 1050), (1920, 1080), (2560, 1440)]

    def inside(self, widget) -> bool:
        w = self.window
        return w.rect().contains(QRect(widget.mapTo(w, QPoint(0, 0)), widget.size()))

    def place(self, widget) -> QRect:
        return QRect(widget.mapTo(self.window, QPoint(0, 0)), widget.size())

    def test_every_region_is_inside_the_screen_at_every_size(self):
        w = self.window
        for width, height in self.SIZES:
            w.resize(width, height)
            qt_support.settle(60)
            for name in ("topbar", "sidebar", "stage"):
                self.assertTrue(self.inside(getattr(w, name)), f"{name} at {width}x{height}")
            for widget in (w.topbar.search, w.topbar.bell, w.topbar.time_chip, w.topbar.status, w.sidebar.power,
                           *w.stage.hud.meters.values(), *w.stage.areas.values()):
                self.assertTrue(self.inside(widget), f"{type(widget).__name__} at {width}x{height}")
            stage = self.place(w.stage)                                           # no bars: the frame fills the screen
            self.assertEqual((stage.right(), stage.bottom()), (w.width() - 1, w.height() - 1), f"{width}x{height}")
            self.assertGreaterEqual(w.stage.width(), 600, f"{width}x{height}")

    def test_on_monitors_of_other_shapes_the_regions_still_fit_and_do_not_overlap(self):
        """Small and old (1024x768, 5:4), ultra-wide, and very large: outside the sizes the shell is
        drawn for, it must still be whole and usable."""
        w = self.window
        for width, height in [(1024, 768), (1280, 1024), (2560, 1080), (3440, 1440), (3840, 2160)]:
            w.resize(width, height)
            qt_support.settle(60)
            for name in ("topbar", "sidebar", "stage"):
                self.assertTrue(self.inside(getattr(w, name)), f"{name} at {width}x{height}")
            for widget in (w.topbar.bell, w.topbar.status, w.topbar.time_chip, w.sidebar.power):
                self.assertTrue(self.inside(widget), f"{type(widget).__name__} at {width}x{height}")
            sidebar, top, stage = self.place(w.sidebar), self.place(w.topbar), self.place(w.stage)
            self.assertFalse(sidebar.intersects(stage) or sidebar.intersects(top) or top.intersects(stage),
                             f"{width}x{height}")
            self.assertGreaterEqual(stage.width(), 360, f"{width}x{height}")

    def test_the_home_screen_shows_every_panel_whole_and_apart_at_the_supported_sizes(self):
        w = self.window
        for width, height in self.SIZES:
            w.resize(width, height)
            qt_support.settle(60)
            panels = [w.stage.hud, *w.stage.areas.values()]
            for panel in panels:
                self.assertTrue(w.stage.rect().contains(panel.geometry()), f"{panel} at {width}x{height}")
            for i, one in enumerate(panels):
                for other in panels[i + 1:]:
                    self.assertFalse(one.geometry().intersects(other.geometry()), f"{width}x{height}")
            self.assertLessEqual(w.presence.radius() * 2, 350)                   # the nucleus never past its own size

    def test_on_a_screen_too_short_for_it_the_rail_scrolls_and_power_is_never_cut_off(self):
        w = self.window
        w.resize(1280, 520)
        qt_support.settle(60)
        self.assertTrue(w.sidebar.scroll.overflows() or w.sidebar.scroll.height() >= w.sidebar.list.minimumHeight())
        self.assertTrue(self.inside(w.sidebar.power))                                        # power is never scrolled away
        self.assertEqual(w.sidebar.scroll.offset(), 0)

    def test_windows_stay_on_the_stage_when_the_screen_shrinks(self):
        w = self.window
        self.open_app("files")
        w.resize(1280, 720)
        qt_support.settle(60)
        self.assertTrue(w.stage.windows.rect().contains(w.windows.window("files").geometry()))

    def test_the_shell_follows_the_screen_when_it_changes_size(self):
        w = self.window
        screen = w.screen().geometry()
        w.setGeometry(0, 0, 640, 400)
        w._screen_changed()
        self.assertEqual(w.geometry(), screen)

    def test_settings_lists_the_sizes_and_choosing_one_sets_the_screen(self):
        w = self.window
        self.open_app("settings")
        self.js("settings", "show('display')")
        ids = self.js("settings", "[...document.querySelectorAll('#resolutions button')].map(b => b.dataset.id)")
        self.assertEqual(ids, ["1280x720", "1366x768", "1600x900", "1920x1080"])
        self.assertEqual(self.js("settings", "document.querySelector('#resolutions [aria-pressed=true]').dataset.id"), "1920x1080")
        self.js("settings", "document.querySelector('#resolutions [data-id=\"1600x900\"]').click()")
        self.assertTrue(qt_support.wait_until(lambda: self.screen.current() == (1600, 900)))
        self.assertTrue(qt_support.wait_until(
            lambda: self.js("settings", "document.querySelector('#resolutions [aria-pressed=true]').dataset.id") == "1600x900"))
        self.assertEqual(self.js("settings", "document.getElementById('resolution-current').textContent"), "1600 × 900")
        self.assertEqual(settings.get(display.SETTING), "1600x900")

    def test_a_shell_is_given_a_screen_it_cannot_change_unless_it_is_handed_the_real_one(self):
        other = ShellWindow(power_source=StubPowerSource())
        self.assertIsInstance(other.display._source, display.FixedDisplaySource)
        self.assertFalse(other.display.can_change())
        self.assertEqual(other.display.current(), other._screen_size())
        other._leaving = True
        other.close()
        other.deleteLater()

    def test_a_screen_watched_over_a_network_is_sent_fewer_frames_of_blu(self):
        w = self.window
        self.assertFalse(w.remote)
        self.assertEqual(w.presence.frame_interval(), nucleus.FRAME_MS)
        w.presence.set_remote(True)
        self.addCleanup(lambda: w.presence.set_remote(False))
        self.assertEqual(w.presence.frame_interval(), nucleus.FRAME_MS * 2)


class PowerInTheShellTests(ShellCase):
    """Sleep, Power off, Reboot: each asks first; the machine is only touched after a yes."""

    def choose(self, action: str) -> None:
        power = self.window.sidebar.power
        QTest.mouseClick(power.toggle, LEFT)
        row = next(r for r in power.options if r.key == action)
        self.assertTrue(qt_support.wait_until(row.isVisible))
        QTest.mouseClick(row, LEFT)

    def play_shutdown_through(self) -> None:
        self.window.shutdown._elapsed = lambda: shutdown.DURATION + 1
        self.addCleanup(lambda: self.window.shutdown.__dict__.pop("_elapsed", None))

    def test_a_shell_is_given_a_stand_in_unless_it_is_handed_the_real_machine(self):
        self.assertIsInstance(PowerService(StubPowerSource())._source, StubPowerSource)
        # No source is the machine's own unless it is handed in, and nor does the shell listen to the machine's sleep.
        self.assertTrue(all(default is None or default is False for default in ShellWindow.__init__.__defaults__))
        self.assertIs(self.window.power._source, self.machine)

    def test_each_option_asks_before_anything_happens(self):
        w = self.window
        for action in ("sleep", "power_off", "reboot"):
            self.choose(action)
            self.assertTrue(w.confirm.is_open(), action)
            self.assertEqual(w.confirm.subject, action)
            self.assertEqual(w.confirm.title, i18n.tr(f"power.confirm.{action}.title", "en"))
            self.assertEqual(w.confirm.confirm_button.text(), i18n.tr(f"power.{action}", "en"))
            self.assertEqual(w.confirm.geometry(), w.rect())               # over the whole shell
            self.assertEqual(self.machine.calls, [], action)
            self.assertFalse(w.shutdown.isVisible())
            QTest.mouseClick(w.confirm.cancel_button, LEFT)
            self.assertFalse(w.confirm.is_open())
        qt_support.settle(300)
        self.assertEqual(self.machine.calls, [])                            # three questions, three "no"s
        self.assertFalse(w.shutdown.running)

    def test_the_question_is_in_the_users_language(self):
        w = self.window
        w.preferences.set_language("bn")
        w.ask_power("reboot")
        self.assertEqual(w.confirm.title, i18n.tr("power.confirm.reboot.title", "bn"))
        self.assertEqual(w.confirm.cancel_button.text(), i18n.tr("power.cancel", "bn"))

    def test_only_the_three_actions_can_be_asked_for(self):
        self.window.ask_power("format_disk")
        self.assertFalse(self.window.confirm.is_open())

    def test_confirming_sleep_puts_the_machine_to_sleep_with_no_shutdown_screen(self):
        w = self.window
        done = []
        w.power_done.connect(done.append)
        self.addCleanup(lambda: w.power_done.disconnect(done.append))
        self.choose("sleep")
        QTest.mouseClick(w.confirm.confirm_button, LEFT)
        self.assertEqual(self.machine.calls, ["sleep"])
        self.assertEqual(done, ["sleep"])
        self.assertFalse(w.shutdown.isVisible())

    def test_confirming_power_off_plays_the_shutdown_screen_first_then_switches_off(self):
        w = self.window
        self.open_app("files")
        self.choose("power_off")
        QTest.mouseClick(w.confirm.confirm_button, LEFT)
        self.assertTrue(w.shutdown.isVisible())
        self.assertEqual(w.shutdown.kind, "power_off")
        self.assertEqual(w.shutdown.geometry(), w.rect())                   # the whole screen
        where = w.windows.window("files").mapTo(w, QPoint(200, 200))
        self.assertIs(w.childAt(where), w.shutdown)                         # nothing else is on top of it
        self.assertEqual(self.machine.calls, [])                            # not yet: the picture is playing
        self.play_shutdown_through()
        self.assertTrue(qt_support.wait_until(lambda: self.machine.calls == ["power_off"]))
        self.assertTrue(w.shutdown.isVisible())                             # dark until the machine goes

    def test_confirming_reboot_restarts(self):
        w = self.window
        self.choose("reboot")
        QTest.mouseClick(w.confirm.confirm_button, LEFT)
        self.assertEqual(w.shutdown.kind, "reboot")
        self.assertEqual(w.shutdown.status_text(), i18n.tr("power.status.reboot", "en"))
        self.play_shutdown_through()
        self.assertTrue(qt_support.wait_until(lambda: self.machine.calls == ["reboot"]))

    def test_a_machine_that_refuses_brings_the_shell_back_and_says_so(self):
        w = self.window
        self.machine.fail = "Interactive authentication required."
        w.ask_power("power_off")
        w.confirm.confirm()
        self.play_shutdown_through()
        self.assertTrue(qt_support.wait_until(lambda: not w.shutdown.isVisible()))
        self.assertTrue(w.confirm.is_open())
        self.assertEqual(w.confirm.title, i18n.tr("power.error.title", "en"))
        self.assertIn("Interactive authentication required.", w.confirm.body)
        self.assertTrue(w.confirm.confirm_button.isHidden())                # nothing to confirm: one button
        self.assertEqual(self.machine.calls, [])
        QTest.mouseClick(w.confirm.cancel_button, LEFT)
        self.assertFalse(w.confirm.is_open())

    def test_a_click_elsewhere_closes_the_power_block(self):
        w = self.window
        QTest.mouseClick(w.sidebar.power.toggle, LEFT)
        self.assertTrue(w.sidebar.power.expanded)
        QTest.mouseClick(w.stage, LEFT, pos=QPoint(50, 50))
        self.assertFalse(w.sidebar.power.expanded)
        self.assertEqual(self.machine.calls, [])



class SecondScreenTests(ShellCase):
    """A second screen with room of its own: a sheet for app windows, which are sent there and come back."""

    THERE = QRect(1600, 0, 1280, 720)        # where the second screen is, to the right of the shell's own

    def setUp(self):
        super().setUp()
        self.where = [self.THERE]
        patcher = mock.patch.object(self.window, "_other_screen", side_effect=lambda: self.where[0])
        patcher.start()
        self.addCleanup(self.fold, patcher)
        self.window._sync_second_screen()
        self.stage = self.window.second_stage

    def fold(self, patcher) -> None:
        w = self.window
        w.lock_screen.hide()
        w.lock_screen._tick.stop()
        w.locking.unlock("correct horse battery")
        w.locking._source.owner = None
        self.where[0] = None
        w._sync_second_screen()
        patcher.stop()
        w.windows.close_all()

    def test_it_gets_a_sheet_of_its_own_that_fills_it(self):
        w = self.window
        self.assertIsNotNone(self.stage)
        self.assertTrue(self.stage.isVisible())
        self.assertEqual(self.stage.geometry(), self.THERE)
        self.assertEqual(self.stage.layer.geometry(), self.stage.rect())
        self.assertIs(w.windows.second, self.stage.layer)
        self.assertIn("title bar", self.stage.note())             # an empty sheet says how a window gets there

    def test_its_background_is_blus_stream_as_on_the_home_screen(self):
        # Setup 02: a bare sheet with one line on it looked like a screen that did not work.
        stage = self.stage
        self.assertEqual(stage.presence.geometry(), stage.rect())
        self.assertTrue(stage.presence.isVisible())
        self.assertTrue(stage.presence._timer.isActive())
        self.window.set_state("thinking")
        self.addCleanup(self.window.set_state, "idle")
        self.assertEqual(stage.presence.state.value, "thinking")              # it follows Blu, as the home screen's does
        qt_support.settle(50)
        self.assertIn("title bar", stage.hint.text)                           # the quiet line, over the stream
        self.assertLess(stage.hint.geometry().top(), stage.height())
        self.assertGreater(stage.hint.geometry().top(), stage.height() / 2)    # at its foot, not in the middle
        stage.set_covered(True)
        self.addCleanup(stage.set_covered, False)
        self.assertFalse(stage.presence._timer.isActive())                    # nothing moves under the locked face
        self.assertFalse(stage.presence.isVisible())

    def test_a_second_screen_showing_the_same_picture_gets_no_sheet(self):
        self.where[0] = None                                       # the same picture, or switched off: no room of its own
        self.window._sync_second_screen()
        self.assertIsNone(self.window.second_stage)
        self.assertIsNone(self.window.windows.second)

    def test_a_window_has_the_button_for_it_only_while_there_is_somewhere_to_send_it(self):
        w = self.window
        w.launch("files")
        window = w.windows.window("files")
        self.assertTrue(window.screen_button.isVisibleTo(window))
        self.assertEqual(window.screen_button.toolTip(), "Move to the other screen")
        self.where[0] = None
        w._sync_second_screen()
        self.assertFalse(window.screen_button.isVisibleTo(window))

    def test_the_button_sends_a_window_across_and_brings_it_back(self):
        w = self.window
        w.launch("files")
        window = w.windows.window("files")
        host = window.host
        QTest.mouseClick(window.screen_button, LEFT)
        self.assertIs(window.parentWidget(), self.stage.layer)
        self.assertTrue(w.windows.on_second("files"))
        self.assertTrue(window.isVisible())
        self.assertTrue(self.stage.layer.rect().contains(window.geometry()))
        self.assertIs(window.host, host)                           # the same app, still running: it was moved, not opened again
        self.assertEqual(self.stage.note(), "")
        QTest.mouseClick(window.screen_button, LEFT)
        self.assertIs(window.parentWidget(), w.stage.windows)
        self.assertFalse(w.windows.on_second("files"))
        self.assertTrue(window.isVisible())

    def test_a_window_dragged_off_the_screen_and_let_go_on_the_other_goes_there(self):
        w = self.window
        w.launch("files")
        window = w.windows.window("files")
        window.dropped_outside.emit("files", QPoint(self.THERE.x() + 500, 300))
        self.assertTrue(w.windows.on_second("files"))
        self.assertTrue(window.geometry().contains(QPoint(500, 300 + 10)))            # under where it was let go
        window.dropped_outside.emit("files", QPoint(-4000, -4000))                   # let go nowhere: it stays
        self.assertTrue(w.windows.on_second("files"))

    def test_a_window_over_there_is_used_as_it_is_here(self):
        w = self.window
        w.launch("files")
        w.windows.send("files")
        window = w.windows.window("files")
        w.windows.toggle_maximise("files")
        self.assertEqual(window.geometry(), self.stage.layer.rect())                 # it fills that screen, not this one
        self.assertFalse(w.windows.covered())                                        # and hides nothing of Blu
        self.assertTrue(w.presence._timer.isActive())
        w.windows.toggle_maximise("files")
        w.windows.minimise("files")
        self.assertFalse(window.isVisible())
        w.launch("files")                                                            # from the sidebar: it comes back where it was
        self.assertTrue(window.isVisible())
        self.assertTrue(w.windows.on_second("files"))
        w.windows.close("files")
        self.assertEqual(w.windows.open_apps(), [])

    def test_when_the_second_screen_goes_its_windows_come_back(self):
        w = self.window
        w.launch("files")
        w.launch("settings")
        w.windows.send("files")
        w.windows.toggle_maximise("files")
        self.where[0] = None                                       # unplugged, or made to show the same picture
        w._sync_second_screen()
        window = w.windows.window("files")
        self.assertIs(window.parentWidget(), w.full)                                 # still maximised, on the screen that is left
        self.assertTrue(window.isVisible() and w.full.isVisible())
        self.assertEqual(window.geometry(), w.full.rect())
        self.assertEqual(w.full.geometry(), w.rect())
        self.assertEqual(sorted(w.windows.open_apps()), ["files", "settings"])

    def test_a_second_screen_is_no_way_round_the_lock(self):
        w = self.window
        w.launch("files")
        w.windows.send("files")
        w.locking._source.owner = ("Ayesha", "correct horse battery")
        self.assertTrue(w.lock())
        self.assertTrue(self.stage.covered)
        self.assertFalse(self.stage.layer.isVisible())
        self.assertFalse(w.windows.window("files").isVisible())
        self.assertEqual(self.stage.note(), "Locked")
        QTest.keyClicks(w.lock_screen.field, "correct horse battery")
        QTest.keyClick(w.lock_screen.field, Qt.Key.Key_Return)
        self.assertFalse(self.stage.covered)
        self.assertTrue(w.windows.window("files").isVisible())

    def test_the_repair_screen_covers_it_too(self):
        w = self.window
        w.open_repair()
        self.addCleanup(w.repair_screen.hide)
        self.addCleanup(w.repair_screen._tick.stop)
        self.assertTrue(self.stage.covered)
        w.repair_screen.leave()
        self.assertFalse(self.stage.covered)

    def test_a_sheet_put_up_while_the_machine_is_locked_starts_covered(self):
        w = self.window
        self.where[0] = None
        w._sync_second_screen()
        w.locking._source.owner = ("Ayesha", "correct horse battery")
        w.lock()
        self.where[0] = self.THERE
        w._sync_second_screen()
        self.assertTrue(w.second_stage.covered)

    def test_nothing_closes_the_sheet_but_the_shell(self):
        self.stage.close()
        self.assertTrue(self.stage.isVisible())

    def test_super_p_goes_through_what_the_second_screen_is_for(self):
        w = self.window
        self.screen.plug(Monitor("HDMI-1", (1920, 1080), (1920, 1080), ((1920, 1080),), (527, 296)))
        self.addCleanup(setattr, self.screen, "others", [])
        self.addCleanup(settings.put, display.SECOND_SETTING, None)
        self.addCleanup(w.level_hint.hide)
        QTest.keyClick(w, Qt.Key.Key_P, Qt.KeyboardModifier.MetaModifier)
        self.assertEqual(w.display.second_mode(), "extend")
        self.assertEqual(self.screen.arranged[-1][-1], "extend")
        self.assertTrue(w.level_hint.isVisible())
        self.assertEqual((w.level_hint.badge, w.level_hint.text), ("1 2", "Extend"))
        QTest.keyClick(w, Qt.Key.Key_P, Qt.KeyboardModifier.MetaModifier)
        self.assertEqual((w.display.second_mode(), w.level_hint.badge, w.level_hint.text), ("second", "2", "Second screen only"))

    def test_super_p_does_nothing_with_one_screen(self):
        w = self.window
        before = len(self.screen.arranged)
        QTest.keyClick(w, Qt.Key.Key_P, Qt.KeyboardModifier.MetaModifier)
        self.assertEqual(len(self.screen.arranged), before)
        self.assertFalse(w.level_hint.isVisible())


class TwoRealScreensTests(unittest.TestCase):
    """The same, on two screens Qt itself reports (its off-screen platform, told to have two): the shell finds the
    second by itself, puts its sheet there, and a window goes across and is drawn there."""

    PROBE = '''
import json, os, sys, tempfile
os.environ["BLUAOS_CONFIG_DIR"] = tempfile.mkdtemp(prefix="bluaos-two-")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--no-sandbox --disable-gpu")
from PyQt6 import QtWebEngineWidgets  # noqa
from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QApplication
app = QApplication(["two"])
from bluaos.shell.window import ShellWindow
def wait(ms):
    loop = QEventLoop(); QTimer.singleShot(ms, loop.quit); loop.exec()
w = ShellWindow()
w.show(); wait(150); w.fit_screen(); wait(200)       # shown, and then made to fill the main screen, as at a real start
main = QGuiApplication.primaryScreen().geometry()
other = next(s.geometry() for s in QGuiApplication.screens() if s is not QGuiApplication.primaryScreen())
stage = w.second_stage
facts = {"screens": len(QGuiApplication.screens()), "shell": w.geometry() == main, "sheet": stage is not None and stage.geometry() == other}
w.launch("files"); wait(1200)
w.windows.send("files"); wait(600)
window = w.windows.window("files")
facts["sent"] = w.windows.on_second("files") and window.isVisible()
picture = stage.grab().toImage()
inside = window.geometry().adjusted(40, 80, -40, -40)       # the app's page, away from the window's own frame
seen = {picture.pixelColor(x, y).name() for x in range(inside.left(), inside.right(), 9) for y in range(inside.top(), inside.bottom(), 9)}
facts["drawn"] = len(seen) > 8                               # the page itself is drawn there: words and icons, not a bare panel
w.windows.send("files"); wait(300)
facts["back"] = not w.windows.on_second("files") and window.isVisible()
print("FACTS " + json.dumps(facts)); sys.stdout.flush(); os._exit(0)
'''

    def test_the_shell_finds_the_second_screen_and_a_window_goes_across(self):
        repo = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as scratch:
            config = Path(scratch) / "two.json"
            config.write_text(json.dumps({"screens": [
                {"name": "eDP-1", "x": 0, "y": 0, "width": 1600, "height": 900, "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1},
                {"name": "HDMI-1", "x": 1600, "y": 0, "width": 1280, "height": 720, "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}]}))
            done = subprocess.run([sys.executable, "-c", self.PROBE], cwd=repo, capture_output=True, text=True, timeout=120,
                                  env={**os.environ, "QT_QPA_PLATFORM": f"offscreen:configfile={config}", "PYTHONPATH": str(repo)})
        said = next((line for line in done.stdout.splitlines() if line.startswith("FACTS ")), None)
        self.assertIsNotNone(said, done.stderr[-2000:])
        self.assertEqual(json.loads(said[6:]), {"screens": 2, "shell": True, "sheet": True, "sent": True, "drawn": True, "back": True})


class SecondScreenConnectsTests(ShellCase):
    """Task 56: a second screen connected is arranged as its mode says, said in a notice, given a tile in quick
    settings, and looked at again a moment later; pulled out, the main screen is lit again."""

    AOC = Monitor("HDMI-1", None, (1920, 1080), ((1920, 1080), (1280, 720)), (477, 268), "AOC 22V2WG5")

    def setUp(self):
        super().setUp()
        w = self.window
        w._second_seen = False
        self.addCleanup(self.unplug)
        for key in (display.SECOND_SETTING, display.CONNECT_SETTING, display.SIDE_SETTING):
            self.addCleanup(settings.put, key, None)
            settings.put(key, None)

    def unplug(self):
        w = self.window
        self.screen.others = []
        w._second_seen = False
        w._settle_check.stop()
        w.notice.dismiss()
        w.level_hint.hide()
        if w.screens_menu is not None:
            w.screens_menu.close_flyout(now=True)
        w.quick.close_flyout(now=True)

    def connect(self):
        self.screen.plug(self.AOC)
        self.window._screens_changed()

    def test_the_first_one_shows_the_same_picture_and_is_said_by_name_and_mode(self):
        w = self.window
        self.connect()
        self.assertEqual(self.screen.arranged[-1], ("eDP-1", (1920, 1080), "HDMI-1", ()))
        self.assertTrue(w.notice.is_up())
        self.assertEqual(w.notice.title, "AOC 22V2WG5 connected")
        self.assertEqual(w.notice.body, "In use: Duplicate")
        self.assertTrue(w._settle_check.isActive())               # and it is looked at again in a moment

    def test_after_that_the_last_used_mode_or_the_one_settings_says(self):
        w = self.window
        settings.put(display.SECOND_SETTING, "extend")
        self.connect()
        self.assertEqual(self.screen.arranged[-1][-1], "extend")
        self.unplug()
        settings.put(display.CONNECT_SETTING, "main")
        self.connect()
        self.assertEqual(self.screen.arranged[-1], ("eDP-1", (1920, 1080), None, ("HDMI-1",)))
        self.assertEqual(w.notice.body, "In use: Main screen only")

    def test_an_arrangement_that_did_not_take_is_made_again(self):
        w = self.window
        self.connect()
        asked = len(self.screen.arranged)
        with mock.patch.object(w.display, "holds", return_value=False):
            w._check_screens()
            self.assertEqual(len(self.screen.arranged), asked + 1)
            for _ in range(5):
                w._check_screens()
            self.assertEqual(len(self.screen.arranged), asked + display_tries())      # a few tries, then it is left
        w._settle_tries = 0
        w._check_screens()                                                           # as it should be: nothing to do
        self.assertEqual(len(self.screen.arranged), asked + display_tries())

    def test_the_tile_is_there_only_with_a_second_screen_and_goes_through_the_four(self):
        w = self.window
        w.toggle_quick_settings()
        self.assertNotIn("screens", w.quick.shown)
        w.quick.close_flyout(now=True)
        self.connect()
        w.toggle_quick_settings()
        shown = w.quick.shown
        self.assertIn("screens", shown)
        radios = [c for c in shown if c in ("wifi", "wired", "bluetooth")]
        self.assertEqual(shown.index("screens"), shown.index(radios[-1]) + 1)       # beside Wi-Fi and Bluetooth
        self.assertEqual(w.quick.tiles["screens"].state, "Duplicate")
        w._quick_toggled("screens")
        self.assertEqual(w.display.second_mode(), "extend")
        self.assertEqual(w.quick.tiles["screens"].state, "Extend")
        w._quick_more("screens-menu")
        self.assertTrue(w.screens_menu.is_open())
        self.assertEqual(w.screens_menu.labels(), ["Main screen only", "Duplicate", "Extend", "Second screen only"])
        self.assertEqual(w.screens_menu.checked(), "extend")
        w.choose_screen_mode("second")
        self.assertEqual(self.screen.arranged[-1], ("HDMI-1", (1920, 1080), None, ("eDP-1",)))

    def test_pulled_out_while_it_was_the_only_one_in_use_the_main_screen_comes_back(self):
        settings.put(display.SECOND_SETTING, "second")
        self.connect()
        self.assertIsNone(self.screen.monitors()[0].current)                         # the built-in one is dark
        self.screen.unplug("HDMI-1")
        self.window._screens_changed()
        main, _size, second, off = self.screen.arranged[-1]
        self.assertEqual((main, second, off), ("eDP-1", None, ()))
        self.assertIsNotNone(self.screen.monitors()[0].current)                      # never black
        self.assertTrue(self.window.display.holds())

    def test_a_locked_machine_says_nothing_of_it(self):
        w = self.window
        w.locking._source.owner = ("Ayesha", "correct horse battery")
        self.addCleanup(setattr, w.locking._source, "owner", None)
        self.addCleanup(w.lock_screen.hide)
        self.addCleanup(w.lock_screen._tick.stop)
        self.addCleanup(w.locking.unlock, "correct horse battery")
        self.assertTrue(w.lock())
        self.connect()
        self.assertFalse(w.notice.is_up())


def display_tries() -> int:
    from bluaos.shell import window as shell_window
    return shell_window.SETTLE_TRIES


class RepairInTheShellTests(ShellCase):
    """The repair screen: over everything, reached from the locked screen or by three keys, and no way round the lock."""

    PASSWORD = "correct horse battery"
    KEYS = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ShiftModifier

    def setUp(self):
        super().setUp()
        self.addCleanup(self.put_away)

    def put_away(self):
        w = self.window
        w.repairing.close()
        w.repairing._wrong, w.repairing._wait_until = 0, 0.0
        w.repair_screen._tick.stop()
        w.repair_screen.hide()
        w.locking.unlock(self.PASSWORD)
        w.lock_screen.hide()
        w.lock_screen._tick.stop()
        w.locking._source.owner = None
        w._rest_or_wake_presence()

    def lock(self):
        self.window.locking._source.owner = ("Ayesha", self.PASSWORD)
        self.assertTrue(self.window.lock())

    def on_top(self):
        found = self.window.childAt(self.window.rect().center())
        while found is not None and found.parentWidget() is not self.window:
            found = found.parentWidget()
        return found

    def test_three_keys_put_it_up_from_anywhere(self):
        w = self.window
        QTest.keyClick(w, Qt.Key.Key_R, self.KEYS)
        qt_support.settle()
        self.assertTrue(w.repair_screen.is_up())
        self.assertIs(self.on_top(), w.repair_screen)
        self.assertEqual(w.repair_screen.geometry(), w.rect())
        QTest.keyClick(w, Qt.Key.Key_R, Qt.KeyboardModifier.ControlModifier)           # not it
        QTest.keyClick(w.repair_screen, Qt.Key.Key_Escape)
        self.assertFalse(w.repair_screen.is_up())

    def test_the_locked_screen_has_the_way_to_it(self):
        w = self.window
        self.lock()
        self.assertEqual(w.lock_screen.repair_button.text(), "Repair")
        QTest.mouseClick(w.lock_screen.repair_button, LEFT)
        qt_support.settle()
        self.assertTrue(w.repair_screen.is_up())
        self.assertIs(self.on_top(), w.repair_screen)

    def test_the_keyboard_is_the_repair_screens_while_it_is_up_over_the_lock(self):
        w = self.window
        self.lock()
        w.open_repair()
        qt_support.settle(150)                           # long enough for the two screens to fight over it, if they did
        self.assertIs(QApplication.focusWidget(), w.repair_screen.key)
        QTest.keyClicks(QApplication.focusWidget(), "123")
        self.assertEqual((w.repair_screen.key.text(), w.lock_screen.field.text()), ("123", ""))

    def test_leaving_it_leaves_a_locked_machine_locked(self):
        w = self.window
        self.lock()
        w.open_repair()
        QTest.mouseClick(w.repair_screen.back_button, LEFT)
        qt_support.settle(100)
        self.assertTrue(w.lock_screen.is_locked())
        self.assertIs(self.on_top(), w.lock_screen)
        self.assertIs(QApplication.focusWidget(), w.lock_screen.field)

    def test_a_repair_session_does_not_open_the_machine(self):
        w = self.window
        self.lock()
        w.open_repair()
        self.assertTrue(w.repairing.unlock(repair.DEV_PLACEHOLDER_DEVICE_SECURITY_KEY__NEVER_SHIP,
                                           repair.DEV_PLACEHOLDER_REPAIR_CODE__NEVER_SHIP)["ok"])
        w.repair_screen.leave()
        self.assertTrue(w.lock_screen.is_locked() and w.locking.locked)             # the device password is still what opens it

    def test_locking_ends_a_repair_session_and_puts_the_screen_away(self):
        w = self.window
        w.open_repair()
        w.repairing.unlock(repair.DEV_PLACEHOLDER_DEVICE_SECURITY_KEY__NEVER_SHIP, repair.DEV_PLACEHOLDER_REPAIR_CODE__NEVER_SHIP)
        self.assertTrue(w.repairing.is_open())
        self.lock()
        self.assertFalse(w.repairing.is_open())
        self.assertFalse(w.repair_screen.is_up())
        self.assertIs(self.on_top(), w.lock_screen)

    def with_a_terminal(self):
        """Give this shell the machine's repair tools, with a scripted shell where the real one would start."""
        from bluaos.system.repair import MachineTools
        from test_terminal import Scripted
        w, shells = self.window, []

        def start():
            shells.append(Scripted())
            self.addCleanup(shells[-1].end)
            return shells[-1]
        self.addCleanup(setattr, w.repairing, "_tools", w.repairing._tools)
        self.addCleanup(w.repairing.close)
        w.repairing._tools = MachineTools(start=start, usable=lambda: True, say=lambda line: None)
        w.open_repair()
        w.repairing.unlock(repair.DEV_PLACEHOLDER_DEVICE_SECURITY_KEY__NEVER_SHIP, repair.DEV_PLACEHOLDER_REPAIR_CODE__NEVER_SHIP)
        w.repair_screen._arrange()
        QTest.mouseClick(w.repair_screen.terminal_button, LEFT)
        qt_support.settle(50)
        return shells[-1]

    def test_a_shell_built_in_a_test_can_put_no_terminal_on_the_machine(self):
        w = self.window
        self.assertIsInstance(w.repairing._tools, repair.NoTools)
        w.open_repair()
        w.repairing.unlock(repair.DEV_PLACEHOLDER_DEVICE_SECURITY_KEY__NEVER_SHIP, repair.DEV_PLACEHOLDER_REPAIR_CODE__NEVER_SHIP)
        w.repair_screen._arrange()
        self.assertFalse(w.repair_screen.terminal_button.isVisible())
        w.repair_screen.open_terminal()
        self.assertIsNone(w.repair_screen.terminal)

    def test_the_terminal_has_the_keyboard_and_the_shells_own_keys_still_work(self):
        w = self.window
        shell = self.with_a_terminal()
        self.assertIs(QApplication.focusWidget(), w.repair_screen.terminal)
        self.assertIs(self.on_top(), w.repair_screen)
        QTest.keyClicks(w.repair_screen.terminal, "12345 q")
        self.assertEqual(bytes(shell.typed), b"12345 q")
        w.locking._source.owner = ("Ayesha", self.PASSWORD)
        QTest.keyClick(w.repair_screen.terminal, Qt.Key.Key_L, Qt.KeyboardModifier.MetaModifier)     # Super+L is the shell's own
        qt_support.settle(50)
        self.assertEqual(bytes(shell.typed), b"12345 q")
        self.assertTrue(w.lock_screen.is_locked())                  # and it locks from inside the terminal too
        self.assertTrue(shell.closed)

    def test_locking_ends_the_developers_terminal(self):
        w = self.window
        shell = self.with_a_terminal()
        self.lock()
        self.assertTrue(shell.closed)
        self.assertIsNone(w.repair_screen.terminal)
        self.assertFalse(w.repairing.is_open())
        self.assertIs(self.on_top(), w.lock_screen)

    def test_the_terminal_does_not_outlast_the_shell(self):
        w = self.window
        shell = self.with_a_terminal()
        with mock.patch.object(QApplication, "quit"):
            w.leave()
        w._leaving = False
        self.assertTrue(shell.closed)

    def test_nothing_beneath_answers_while_it_is_up(self):
        w = self.window
        w.open_repair()
        spot = w.sidebar.geometry().center()
        under = w.childAt(spot)
        QTest.mouseClick(under, LEFT, pos=under.mapFrom(w, spot))
        self.assertEqual(w.windows.open_apps(), [])
        self.assertFalse(w.presence._timer.isActive())                                # Blu rests behind it

    def test_it_follows_the_shells_language(self):
        w = self.window
        w.preferences.set_language("bn")
        self.addCleanup(w.preferences.set_language, "en")
        self.assertEqual(w.repair_screen.open_button.text(), i18n.tr("repair.open", "bn"))
        self.assertEqual(w.lock_screen.repair_button.text(), i18n.tr("repair.title", "bn"))


class SignInPageTests(ShellCase):
    """A network that wants signing in to: its page opens in the Browser, from Settings or from the notification."""

    def test_the_page_is_opened_in_the_browser(self):
        w = self.window
        with mock.patch.object(w.browser_surface, "new_tab") as opened:
            w.bridge.signInRequested.emit(SIGN_IN_ADDRESS)
        opened.assert_called_once_with(SIGN_IN_ADDRESS)
        self.assertEqual(w.windows.active, "browser")

    def test_the_notification_opens_it_too(self):
        w = self.window
        held = Notification("sign_in", "system", "Sign in to Hotel Guest", "…", NOW, target="browser", address=SIGN_IN_ADDRESS)
        source = w.notifications._source
        with mock.patch.object(source, "items", return_value=[held]), mock.patch.object(source, "clear"), \
                mock.patch.object(w.browser_surface, "new_tab") as opened:
            w._act_on_notification("sign_in", "open")
        opened.assert_called_once_with(SIGN_IN_ADDRESS)
        self.assertEqual(w.windows.active, "browser")

    def test_an_ordinary_notification_opens_its_app_and_no_page(self):
        w = self.window
        plain = Notification("storage", "system", "Storage is nearly full", "…", NOW, target="files")
        source = w.notifications._source
        with mock.patch.object(source, "items", return_value=[plain]), mock.patch.object(source, "clear"), \
                mock.patch.object(w.browser_surface, "new_tab") as opened:
            w._act_on_notification("storage", "open")
        opened.assert_not_called()
        self.assertEqual(w.windows.active, "files")


class MonitorsComingAndGoingTests(ShellCase):
    """A monitor plugged in or pulled out while the shell is running, and the shell stopping itself to be started again."""

    def test_a_monitor_that_is_plugged_in_is_given_the_same_picture(self):
        w = self.window
        ports = [("card0-eDP-1",)]
        self.screen.plugged = lambda: ports[0]
        self.addCleanup(delattr, self.screen, "plugged")
        self.addCleanup(setattr, self.screen, "others", [])
        w.display.plugged_changed()                       # what is plugged in now is known
        before = len(self.screen.arranged)
        w._watch()
        self.assertEqual(len(self.screen.arranged), before)
        self.screen.plug(Monitor("HDMI-1", None, (1920, 1080), ((1920, 1080),), (527, 296)))
        ports[0] = ("card0-HDMI-A-1", "card0-eDP-1")
        w._watch()
        self.assertEqual(self.screen.arranged[-1], ("eDP-1", self.screen.current(), "HDMI-1", ()))
        w._watch()
        self.assertEqual(len(self.screen.arranged), before + 1)       # once, not at every look

    def test_settings_may_stop_the_shell_to_have_it_started_again(self):
        w = self.window
        self.addCleanup(setattr, w, "_leaving", False)
        with mock.patch.object(QApplication, "quit") as quit_:      # leave() is the one way out; the real one would end the tests
            w.bridge.restartRequested.emit()
        quit_.assert_called_once()
        self.assertTrue(w._leaving)


class KeyboardLayoutTests(ShellCase):
    """The keyboard's layout: Super+Space or the top bar switches between English and the other one, and the
    shell says which it is, at the end of the status area."""

    SUPER = Qt.KeyboardModifier.MetaModifier

    def setUp(self):
        super().setUp()
        self.addCleanup(self.window.keyboard.choose, "us")
        self.addCleanup(settings.put, "keyboard.other", "bd-avro")
        self.addCleanup(self.window.keyboard.set_on, "bd-probhat", True)
        self.addCleanup(self.window.keyboard.set_on, "bd-avro", True)
        self.addCleanup(self.window.level_hint.hide)

    def press(self) -> None:
        QTest.keyClick(self.window, Qt.Key.Key_Space, self.SUPER)
        qt_support.settle()

    def test_it_starts_in_english_with_bangla_a_key_press_away(self):
        w = self.window
        self.assertEqual([l.id for l in w.keyboard.on()], ["us", "bd-avro", "bd-probhat"])
        self.assertEqual(w.keyboard.active().id, "us")
        self.assertTrue(w.topbar.layout_button.isVisible())
        self.assertEqual(w.topbar.layout_button.short, "EN")

    def test_the_layout_is_shown_at_the_end_of_the_status_area_on_the_right(self):
        bar = self.window.topbar
        button, status = bar.layout_button.geometry(), bar.status.geometry()
        self.assertGreater(button.left(), status.right())
        self.assertLess(button.left() - status.right(), 20)
        self.assertGreater(button.left(), bar.width() // 2)                 # the last thing on the bar, at the right
        self.assertLessEqual(button.right(), bar.width())

    def test_super_space_switches_to_bangla_and_back_and_says_so_on_the_screen(self):
        w = self.window
        self.press()
        self.assertEqual(w.keyboard.active().id, "bd-avro")
        self.assertEqual(w.topbar.layout_button.short, "বাং")
        self.assertFalse(w.topbar.layout_button.english)                # drawn filled: Bangla is what keys type now
        self.assertIn("Bangla (Avro Phonetic)", w.topbar.layout_button.toolTip())
        self.assertTrue(w.level_hint.isVisible())
        self.assertEqual((w.level_hint.badge, w.level_hint.text), ("বাং", "বাংলা (অভ্র)  ·  Bangla (Avro Phonetic)"))
        self.press()
        self.assertEqual(w.keyboard.active().id, "us")
        self.assertTrue(w.topbar.layout_button.english)
        self.assertEqual((w.level_hint.badge, w.level_hint.text), ("EN", "English (US)"))

    def test_super_space_goes_to_the_bangla_last_typed_in(self):
        w = self.window
        w.choose_layout("bd-probhat")
        self.press()
        self.assertEqual(w.keyboard.active().id, "us")
        self.press()
        self.assertEqual(w.keyboard.active().id, "bd-probhat")
        self.assertEqual(w.topbar.layout_button.short, "প্র")

    def test_it_works_whatever_has_the_keyboard(self):
        w = self.window
        w.launch("settings")
        qt_support.settle(300)
        target = QApplication.focusWidget() or w
        QTest.keyClick(target, Qt.Key.Key_Space, self.SUPER)
        qt_support.settle()
        self.assertEqual(w.keyboard.active().id, "bd-avro")

    def test_with_both_banglas_on_the_top_bar_lists_the_layouts_to_choose_from(self):
        w = self.window
        QTest.mouseClick(w.topbar.layout_button, LEFT)
        qt_support.settle(250)
        menu = w.layout_menu
        self.assertTrue(menu.is_open())
        self.assertEqual(menu.labels(), ["English (US)", "বাংলা (অভ্র)  ·  Bangla (Avro Phonetic)",
                                         "বাংলা (প্রভাত)  ·  Bangla (Probhat)"])
        self.assertEqual(menu.checked(), "us")
        self.assertTrue(w.topbar.layout_button.lit)
        menu.rows[2].chosen.emit("bd-probhat")
        qt_support.settle(250)
        self.assertEqual(w.keyboard.active().id, "bd-probhat")
        self.assertFalse(menu.is_open())
        self.assertEqual(w.level_hint.badge, "প্র")

    def test_with_one_bangla_on_the_top_bar_button_switches(self):
        w = self.window
        w.keyboard.set_on("bd-probhat", False)
        QTest.mouseClick(w.topbar.layout_button, LEFT)
        self.assertEqual(w.keyboard.active().id, "bd-avro")
        self.assertTrue(w.level_hint.isVisible())
        self.assertTrue(w.layout_menu is None or not w.layout_menu.is_open())

    def test_a_key_held_down_is_one_change(self):
        w = self.window
        held = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, self.SUPER, " ", True)
        QApplication.sendEvent(w, held)
        self.assertEqual(w.keyboard.active().id, "us")

    def test_a_plain_space_is_just_a_space(self):
        w = self.window
        QTest.keyClick(w, Qt.Key.Key_Space)
        QTest.keyClick(w, Qt.Key.Key_Space, self.SUPER | Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(w.keyboard.active().id, "us")

    def test_with_one_layout_on_there_is_nothing_to_switch_and_nothing_shown(self):
        w = self.window
        w.keyboard.set_on("bd-probhat", False)
        w.keyboard.set_on("bd-avro", False)
        self.assertFalse(w.topbar.layout_button.isVisible())
        self.press()
        self.assertEqual(w.keyboard.active().id, "us")
        self.assertFalse(w.level_hint.isVisible())

    def test_the_plate_after_a_layout_is_the_volume_again_when_a_volume_key_is_pressed(self):
        w = self.window
        self.press()
        QTest.keyClick(w, Qt.Key.Key_VolumeUp)
        self.assertEqual((w.level_hint.badge, w.level_hint.control_id), ("", "sound"))

    def test_the_locked_screen_says_the_password_is_typed_in_english_while_bangla_is_in_use(self):
        w = self.window
        owners = w.locking._source
        owners.owner = ("Ayesha", "correct horse battery")
        self.addCleanup(setattr, owners, "owner", None)
        self.addCleanup(w.lock_screen._tick.stop)
        self.addCleanup(w.lock_screen.hide)
        self.assertTrue(w.lock())
        self.assertEqual(w.lock_screen.keyboard_text(), "")                  # English: nothing to say
        QTest.keyClick(w.lock_screen.field, Qt.Key.Key_Space, self.SUPER)
        qt_support.settle()
        self.assertEqual(w.keyboard.active().id, "bd-avro")
        self.assertEqual(w.lock_screen.keyboard_text(), "The password is typed in English.")
        self.assertEqual(w.lock_screen.field.text(), "")           # the key that changes the layout types nothing

    def test_settings_is_told_when_the_layout_changes(self):
        w = self.window
        heard = []
        w.bridge.stateChanged.connect(heard.append)
        self.addCleanup(w.bridge.stateChanged.disconnect, heard.append)
        self.press()
        self.assertTrue(heard)
        self.assertEqual(json.loads(heard[-1])["keyboard"]["active"], "bd-avro")

    def test_a_shell_shown_without_the_keyboard_asks_for_it_until_it_has_it(self):
        # On the machine's own screen nothing gives it the keyboard (no window manager), and Qt then counts no
        # window as active: Avro could not reach a web page. It asks itself, and stops once it has it.
        w = self.window
        from bluaos.shell import window as shell_window
        with mock.patch.object(ShellWindow, "isActiveWindow", return_value=False), \
                mock.patch.object(ShellWindow, "activateWindow") as ask:
            w._claims = 0
            for _ in range(shell_window.CLAIM_TRIES + 5):
                w._claim_keyboard()
        self.assertEqual(ask.call_count, shell_window.CLAIM_TRIES)
        self.assertFalse(w._claim_timer.isActive())
        with mock.patch.object(ShellWindow, "activateWindow") as ask:
            w._claims = 0
            w._claim_keyboard()                                      # it has the keyboard: nothing to ask
        ask.assert_not_called()

    def test_during_setup_the_layout_is_still_shown_and_switched(self):
        w = ShellWindow(power_source=StubPowerSource(), controls_source=StubControlsSource(),
                        display_source=StubDisplaySource(), first_boot=True)
        self.addCleanup(w.deleteLater)
        w.resize(1600, 900)
        w.show()
        qt_support.settle(100)
        self.assertFalse(w.topbar.status.isVisible())                    # the wizard has the screen
        self.assertTrue(w.topbar.layout_button.isVisible())
        QTest.keyClick(w, Qt.Key.Key_Space, self.SUPER)
        self.assertEqual(w.keyboard.active().id, "bd-avro")
        w.hide()


class KeyboardPluggedInTests(unittest.TestCase):
    """A keyboard plugged in later arrives with the machine's plain layout: the shell hands the layouts over again."""

    def test_a_new_keyboard_is_given_the_layouts_and_the_one_in_use(self):
        with tempfile.TemporaryDirectory() as devices:
            keys = StubKeyboardSource()
            keys.devices = Path(devices)                        # where the machine lists what is plugged in
            w = ShellWindow(power_source=StubPowerSource(), controls_source=StubControlsSource(),
                            display_source=StubDisplaySource(), keyboard_source=keys)
            self.addCleanup(w.deleteLater)
            w._keyboards_settle.setInterval(20)
            w.keyboard.choose("bd-probhat")
            keys.layouts, keys.at = [], 0                       # what the server falls back to when the new one is typed on
            (Path(devices) / "event7").write_text("")
            self.assertTrue(qt_support.wait_until(lambda: [l.id for l in keys.layouts] == ["us", "bd-probhat"]))
            self.assertEqual(keys.at, 1)
            w._keyboards.removePaths(w._keyboards.directories())      # the folder goes with this test: stop watching it first

    def test_the_watcher_reaches_the_window_through_a_slot_of_its_own(self):
        # A plain function holding the window can outlive it on the Python side and be called by the kernel's
        # next word about the folder: that crashed the whole shell once. The connection has to be to a slot.
        source = (Path(__file__).resolve().parent.parent / "bluaos" / "shell" / "window.py").read_text()
        self.assertIn("self._keyboards.directoryChanged.connect(self._keyboard_plugged)", source)
        self.assertIn("@pyqtSlot(str)\n    def _keyboard_plugged", source)

    def test_a_shell_with_no_real_keyboard_behind_it_watches_nothing(self):
        w = ShellWindow(power_source=StubPowerSource(), controls_source=StubControlsSource(),
                        display_source=StubDisplaySource())
        self.addCleanup(w.deleteLater)
        self.assertIsNone(w._keyboards)


class ColdStartTests(unittest.TestCase):
    """A machine that has an owner never starts open: it asks for the device password before anything else."""

    PASSWORD = "correct horse battery"

    def start(self, owner: bool = True, **how) -> ShellWindow:
        owners = StubSetupSource()
        if owner:
            owners.owner = ("Ayesha", self.PASSWORD)
        window = ShellWindow(power_source=StubPowerSource(), controls_source=StubControlsSource(),
                             display_source=StubDisplaySource(), setup_source=owners, **how)
        window.resize(1600, 900)
        self.addCleanup(self.put_away, window)
        return window

    def put_away(self, window: ShellWindow) -> None:
        window.boot.finish()
        window.lock_screen.hide()
        window.lock_screen._tick.stop()
        window._leaving = True
        window.close()
        window.deleteLater()

    def on_top(self, window: ShellWindow):
        """Which of the shell's own layers is at the middle of the screen."""
        found = window.childAt(window.rect().center())
        while found is not None and found.parentWidget() is not window:
            found = found.parentWidget()
        return found

    def test_it_is_locked_before_it_is_ever_shown(self):
        w = self.start(lock_at_start=True)
        self.assertTrue(w.lock_screen.is_locked())
        self.assertTrue(w.locking.locked)
        w.show()
        qt_support.settle(100)
        self.assertIs(self.on_top(w), w.lock_screen)
        self.assertEqual(w.lock_screen.geometry(), w.rect())           # all of it, not a corner

    def test_the_boot_animation_plays_over_the_locked_screen_and_ends_on_it(self):
        w = self.start(lock_at_start=True)
        w.play_boot()
        w.show()
        qt_support.settle(100)
        self.assertIs(self.on_top(w), w.boot)
        w.boot.finish()
        qt_support.settle(50)
        self.assertIs(self.on_top(w), w.lock_screen)
        self.assertTrue(w.lock_screen.is_locked())
        self.assertFalse(w.presence._timer.isActive())                 # Blu rests behind a locked screen

    def test_the_device_password_opens_it_and_a_wrong_one_does_not(self):
        w = self.start(lock_at_start=True)
        w.show()
        qt_support.settle(100)
        QTest.keyClicks(w.lock_screen.field, "not the password")
        QTest.keyClick(w.lock_screen.field, Qt.Key.Key_Return)
        self.assertTrue(w.lock_screen.is_locked())
        QTest.keyClicks(w.lock_screen.field, self.PASSWORD)
        QTest.keyClick(w.lock_screen.field, Qt.Key.Key_Return)
        self.assertFalse(w.lock_screen.is_locked())
        self.assertIsNot(self.on_top(w), w.lock_screen)

    def test_nothing_beneath_answers_while_it_waits(self):
        w = self.start(lock_at_start=True)
        w.show()
        qt_support.settle(100)
        for y in range(w.sidebar.geometry().top() + 20, w.sidebar.geometry().bottom(), 40):     # down every app's icon
            spot = QPoint(w.sidebar.geometry().center().x(), y)
            under = w.childAt(spot)                                     # whatever a real click there would land on
            QTest.mouseClick(under, LEFT, pos=under.mapFrom(w, spot))
        QTest.keyClick(w, Qt.Key.Key_Escape)
        qt_support.settle(50)
        self.assertEqual(w.windows.open_apps(), [])
        self.assertIs(self.on_top(w), w.lock_screen)

    def test_a_machine_with_no_owner_yet_starts_open(self):
        w = self.start(owner=False, lock_at_start=True)
        self.assertFalse(w.lock_screen.is_locked())
        self.assertFalse(w.locking.locked)

    def test_an_owner_is_asked_even_when_setup_is_to_run_again(self):
        w = self.start(lock_at_start=True, first_boot=True)
        self.assertTrue(w.lock_screen.is_locked())                     # nobody gets to make a new owner over the old one
        w.show()
        qt_support.settle(100)
        self.assertIs(self.on_top(w), w.lock_screen)

    def test_first_boot_with_no_owner_goes_straight_to_the_wizard(self):
        w = self.start(owner=False, lock_at_start=True, first_boot=True)
        self.assertFalse(w.lock_screen.is_locked())
        self.assertIsNotNone(w.wizard)

    def test_a_shell_started_for_real_always_starts_locked_the_developer_way_too(self):
        self.assertFalse(self.start().lock_screen.is_locked())          # only one built in a test or a script starts open
        source = (Path(__file__).resolve().parent.parent / "bluaos" / "__main__.py").read_text()
        self.assertIn("lock_at_start=True", source)                     # --dev too: a developer's machine holds company data as well
        self.assertNotIn("lock_at_start=not", source)


class LockInTheShellTests(ShellCase):
    """A machine that has been asleep wakes locked, and only the device password opens it."""

    PASSWORD = "correct horse battery"

    def setUp(self):
        super().setUp()
        self.owners = self.window.locking._source
        self.owners.owner = ("Ayesha", self.PASSWORD)          # setup has been done: there is a device password
        self.addCleanup(self.open_up)

    def open_up(self):
        w = self.window
        w.locking.unlock(self.PASSWORD)
        w.locking._wrong, w.locking._until = 0, 0.0
        w.lock_screen.hide()
        w.lock_screen._tick.stop()
        self.owners.owner = None
        w._rest_or_wake_presence()

    def unlock(self, password: str) -> None:
        field = self.window.lock_screen.field
        QTest.keyClicks(field, password)
        QTest.keyClick(field, Qt.Key.Key_Return)
        qt_support.settle()

    def test_sleep_from_the_power_menu_locks_before_the_machine_sleeps(self):
        w = self.window
        seen = []
        asleep = self.machine.sleep
        self.machine.sleep = lambda: (seen.append(w.lock_screen.is_locked()), asleep())[1]
        self.addCleanup(lambda: delattr(self.machine, "sleep"))
        w.ask_power("sleep")
        QTest.mouseClick(w.confirm.confirm_button, LEFT)
        self.assertEqual(seen, [True])                         # the locked screen was up when it went to sleep
        self.assertEqual(self.machine.calls, ["sleep"])
        self.assertTrue(w.lock_screen.isVisible())
        self.assertEqual(w.lock_screen.geometry(), w.rect())

    def test_a_sleep_the_shell_did_not_ask_for_locks_too(self):
        w = self.window
        w.sleep_watch.sleeping.emit()                          # logind: a closed lid, an idle timer
        self.assertTrue(w.lock_screen.is_locked())
        self.unlock(self.PASSWORD)
        self.assertFalse(w.lock_screen.is_locked())
        w.sleep_watch.woke.emit()                              # and one only noticed afterwards, by the clocks
        self.assertTrue(w.lock_screen.is_locked())

    def test_locked_nothing_of_the_shell_shows_or_answers(self):
        w = self.window
        self.open_app("settings")
        w.toggle_quick_settings()
        w.lock()
        qt_support.settle()
        self.assertFalse(w.quick.is_open())
        self.assertFalse(w.confirm.isVisible())
        for point in (QPoint(60, 130), QPoint(800, 450), QPoint(1500, 100), QPoint(200, 28)):     # sidebar, a window, a card, the top bar
            under = w.childAt(point)
            self.assertTrue(under is w.lock_screen or w.lock_screen.isAncestorOf(under), point)
        picture, alone = w.grab().toImage(), w.lock_screen.grab().toImage()
        for x, y in ((60, 130), (800, 450), (1500, 100)):          # the lock screen's own picture, nothing of the shell
            self.assertEqual(picture.pixelColor(x, y).name(), alone.pixelColor(x, y).name(), (x, y))
        self.assertFalse(w.presence._timer.isActive())         # and nothing is drawn underneath for nobody

    def test_the_device_password_opens_it_and_the_shell_is_as_it_was(self):
        w = self.window
        self.open_app("files")
        w.lock()
        self.unlock("not the password")
        self.assertTrue(w.lock_screen.is_locked())
        self.assertEqual(w.lock_screen.message, "That password didn't match.")
        self.unlock(self.PASSWORD)
        self.assertFalse(w.lock_screen.isVisible())
        self.assertIsNotNone(w.windows.window("files"))        # what was open is still open
        self.assertTrue(w.presence._timer.isActive())

    def test_it_names_the_owner_and_speaks_the_shells_language(self):
        w = self.window
        w.lock()
        self.assertEqual(w.lock_screen.owner, w.sidebar.profile.owner)       # the name the rail shows
        w.preferences.set_language("bn")
        self.assertEqual(w.lock_screen.button.text(), i18n.tr("lock.unlock", "bn"))

    def test_a_machine_with_no_owner_yet_sleeps_unlocked(self):
        w = self.window
        self.owners.owner = None
        self.assertFalse(w.lock())
        w.sleep_watch.woke.emit()
        self.assertFalse(w.lock_screen.isVisible())

    def test_first_boot_is_not_interrupted_by_a_lock(self):
        w = self.window
        w._in_setup = True
        self.addCleanup(lambda: setattr(w, "_in_setup", False))
        self.assertFalse(w.lock())
        self.assertFalse(w.lock_screen.isVisible())

    def test_a_shell_not_started_for_real_does_not_start_locked(self):
        self.assertFalse(self.window.lock_screen.isVisible())

    def test_a_shell_not_started_for_real_does_not_listen_to_the_machine(self):
        self.assertFalse(self.window.sleep_watch.listening())
        self.assertIsNone(self.window.sleep_watch._held)

    def test_the_volume_keys_still_work_while_it_is_locked(self):
        w = self.window
        w.lock()
        QTest.keyClick(w.lock_screen.field, Qt.Key.Key_VolumeUp)
        self.assertAlmostEqual(w.controls.control("sound").level, 0.67)
        self.assertEqual(w.lock_screen.field.text(), "")


class BootInTheShellTests(ShellCase):
    def test_the_boot_animation_covers_the_whole_shell_and_then_shows_it(self):
        w = self.window
        self.open_app("files")
        w.play_boot()
        self.assertTrue(w.boot.isVisible())
        self.assertEqual(w.boot.geometry(), w.rect())
        for point in (QPoint(w.width() - 10, 10), w.sidebar.geometry().center(),
                      w.stage.mapTo(w, w.stage.rect().center()), w.stage.hud.mapTo(w, QPoint(10, 10))):
            self.assertIs(w.childAt(point), w.boot, point)                  # top bar, rail, windows, home: all under it
        QTest.mouseClick(w.boot, LEFT)
        self.assertTrue(w.boot.running)                                     # not skippable on a real start
        w.boot._elapsed = lambda: boot.DURATION + 1
        self.addCleanup(lambda: w.boot.__dict__.pop("_elapsed", None))
        self.assertTrue(qt_support.wait_until(lambda: not w.boot.isVisible()))
        self.assertTrue(w.windows.window("files").isVisible())              # the shell is as it was underneath

    def test_blu_rests_while_the_boot_animation_has_the_screen(self):
        w = self.window
        self.assertTrue(w.presence._timer.isActive())
        w.play_boot(skippable=True)
        self.assertFalse(w.presence._timer.isActive())
        QTest.mouseClick(w.boot, LEFT)
        self.assertTrue(w.presence._timer.isActive())

    def test_blu_rests_under_the_shutdown_screen_and_wakes_if_the_machine_stays_up(self):
        w = self.window
        self.machine.fail = "no"
        w._power_confirmed("power_off")
        self.assertFalse(w.presence._timer.isActive())
        w.shutdown._elapsed = lambda: shutdown.DURATION + 1
        self.addCleanup(lambda: w.shutdown.__dict__.pop("_elapsed", None))
        self.assertTrue(qt_support.wait_until(lambda: not w.shutdown.isVisible()))
        self.assertTrue(w.presence._timer.isActive())

    def test_under_dev_a_click_skips_it(self):
        w = self.window
        w.play_boot(skippable=True)
        QTest.mouseClick(w.boot, LEFT)
        self.assertFalse(w.boot.isVisible())


class UptimeTests(unittest.TestCase):
    def test_past_a_day_the_day_is_said_in_the_screen_s_language(self):
        from bluaos.shell.window import uptime_text
        proc = Path(tempfile.mkdtemp())
        (proc / "uptime").write_text("187456.12 300000.00\n")              # 2 days, 4:04:16
        sampler = type("Sampler", (), {"_proc": str(proc)})()
        self.assertEqual(uptime_text(sampler), "2 d 04:04")
        self.assertEqual(uptime_text(sampler, i18n.tr("home.uptime.day", "bn")), "2 দিন 04:04")
        (proc / "uptime").write_text("3725.5 1.0\n")
        self.assertEqual(uptime_text(sampler, "দিন"), "01:02:05")


if __name__ == "__main__":
    unittest.main()


class InstalledAppWindowTests(ShellCase):
    """An installed app opens in a Blu AOS window of its own, named as the app; closing the window ends the app; an app
    that ends takes its window with it (the VM test of 1.2.37.10, 7 Nov: Blu Docs opened bare, behind the shell)."""

    def test_open_close_and_an_app_that_ends(self):
        from unittest import mock
        from bluaos.shell.window import APP_WINDOW
        w = self.window

        class Process:
            def __init__(self):
                self.code = None
            def poll(self):
                return self.code

        process = Process()
        stopped = []

        def launch(app_id):
            w.app_host.running[app_id] = (process, mock.Mock(), mock.Mock())
            return {"ok": True}
        with mock.patch.object(w.app_host, "launch", launch), \
                mock.patch.object(w.app_host, "name", lambda app_id, language="en": "Blu Docs"), \
                mock.patch.object(w.app_host, "stop", lambda app_id: stopped.append(app_id)), \
                mock.patch("bluaos.system.xwindows.find", lambda name: []):
            self.assertEqual(w.open_installed_app("com.oceanblu.docs"), {"ok": True})
            key = APP_WINDOW + "com.oceanblu.docs"
            self.assertEqual(w.windows.status(key), "open")
            self.assertEqual(w.windows.window(key).title, "Blu Docs")
            w.windows.close(key)
            self.assertTrue(qt_support.wait_until(lambda: stopped == ["com.oceanblu.docs"], 3000))
            w.open_installed_app("com.oceanblu.docs")
            process.code = 0                                    # the app ended by itself
            self.assertTrue(qt_support.wait_until(lambda: w.windows.status(key) == "closed", 5000))
            w.app_host.running.pop("com.oceanblu.docs", None)

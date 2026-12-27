"""The rail (its one list of apps, its views and orders, its power block), the top bar (the search, the bell, the
clock, the readings and the status area) and the home screen's meters, as widgets on their own."""

import unittest

import qt_support
from PyQt6.QtCore import QPoint, QRectF, Qt
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtTest import QTest

from bluaos import i18n, icons, settings
from bluaos.shell import sidebar
from bluaos.shell.home import Home, Meter
from bluaos.shell.sidebar import APPS, GRID_HEIGHT, ROW_HEIGHT, WIDTH, PowerBlock, Sidebar, draw_icon, ordered
from bluaos.shell.topbar import NotificationButton, StatusArea, TopBar

ALPHABETICAL = ["App Library", "Blu Meet", "Browser", "File Manager", "Music", "Organization", "Performance", "Processes",
                "R&D", "Security", "Settings", "System Info", "Voice Assistant"]
STANDARD = ["Organization", "Blu Meet", "R&D", "System Info", "Performance", "Processes", "File Manager", "Browser", "Music",
            "Voice Assistant", "App Library", "Security", "Settings"]   # the design's order (Blu_AOS_Implementation: the rail),
                                                                        # Music after the Browser; Blu's apps by Organization


class SidebarCase(qt_support.ConfigTestCase):
    HEIGHT = 1080           # the design's screen, at which the rail is drawn at its own size

    def setUp(self):
        super().setUp()
        self.side = Sidebar(language="en")
        self.side.animate = False
        self.side.resize(WIDTH, self.HEIGHT)
        self.side.show()
        qt_support.settle()

    def tearDown(self):
        for menu in (self.side.view_menu, self.side.sort_menu):
            if menu is not None:
                menu.close_flyout(now=True)
        self.side.close()
        super().tearDown()

    def tile(self, app_id):
        return next(t for t in self.side.tiles if t.entry.id == app_id)

    def y(self, widget) -> int:
        return widget.mapTo(self.side, QPoint(0, 0)).y()


class SidebarTests(SidebarCase):
    def test_the_apps_and_notifications_is_not_one_of_them(self):
        self.assertEqual(sorted(a.id for a in APPS),
                         ["browser", "control_panel", "files", "library", "meet", "music", "organization", "performance",
                          "rnd", "security", "settings", "task_manager", "voice"])
        self.assertNotIn("notifications", [a.id for a in APPS])
        self.assertNotIn("Notifications", self.side.visible_names())

    def test_one_list_in_the_designs_order(self):
        self.assertEqual(self.side.sort, "standard")
        self.assertEqual(self.side.visible_names(), STANDARD)
        tops = [self.y(self.tile(entry.id)) for entry in self.side.list.order()]
        self.assertEqual(tops, sorted(tops))
        self.assertEqual(len(set(tops)), len(APPS))                     # one under another: a list
        self.assertFalse(any(h.isVisible() for h in self.side.list.headings.values()))   # and no sections in it

    def test_the_designs_order_holds_in_either_language(self):
        self.side.set_language("bn")
        self.assertEqual(self.side.visible_names(), [i18n.tr(f"app.{a}", "bn") for a in sidebar.STANDARD])

    def test_alphabetical_means_as_the_names_read_in_the_language(self):
        self.side.set_sort("name")
        self.side.set_language("bn")
        names = self.side.visible_names()
        self.assertEqual(names, sorted(names, key=str.casefold))
        self.assertEqual(sorted(names), sorted(i18n.tr(f"app.{a.id}", "bn") for a in APPS))

    def test_every_app_has_a_screen_that_exists(self):
        from bluaos.shell.screen_host import SCREENS_DIR
        for app in APPS:
            self.assertTrue((SCREENS_DIR / app.screen / "index.html").is_file(), app.screen)

    def test_every_app_has_a_name_in_both_languages_and_a_category(self):
        for app in APPS:
            self.assertIn(f"app.{app.id}", i18n.STRINGS)
            self.assertIn(app.category, sidebar.CATEGORIES)
            self.assertIn(f"apps.category.{app.category}", i18n.STRINGS)

    def test_each_app_draws_its_own_icon_from_the_icon_set(self):
        drawings = []
        for app in APPS:
            self.assertIn(sidebar.APP_ICONS.get(app.id, app.id), icons.ICONS)     # a Lucide icon, as the design has
            image = QImage(40, 40, QImage.Format.Format_ARGB32)
            image.fill(0)
            painter = QPainter(image)
            draw_icon(painter, app.id, QRectF(0, 0, 40, 40))
            painter.end()
            drawn = bytes(image.constBits().asarray(40 * 40 * 4))
            self.assertTrue(any(drawn), app.id)         # something was drawn
            drawings.append(drawn)
        self.assertEqual(len(set(drawings)), len(APPS))  # and no two are the same picture

    def test_clicking_an_app_announces_its_screen(self):
        seen = []
        self.side.app_selected.connect(seen.append)
        QTest.mouseClick(self.tile("control_panel"), Qt.MouseButton.LeftButton)
        self.assertEqual(seen, ["control_panel"])

    def test_a_press_that_ends_off_the_app_is_not_a_click(self):
        seen = []
        self.side.app_selected.connect(seen.append)
        tile = self.tile("files")
        QTest.mousePress(tile, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
        QTest.mouseRelease(tile, Qt.MouseButton.LeftButton, pos=QPoint(20, 500))
        self.assertEqual(seen, [])

    def test_it_marks_what_is_open_and_highlights_the_one_in_front(self):
        self.side.set_states({"files": "open", "library": "open", "browser": "minimised"}, active="library")
        self.assertEqual(self.side.active, "library")
        self.assertEqual({t.entry.id for t in self.side.tiles if t.active}, {"library"})
        self.assertEqual({t.entry.id: t.status for t in self.side.tiles if t.status != "closed"},
                         {"files": "open", "library": "open", "browser": "minimised"})

    def test_apps_never_open_inside_it_so_it_never_changes_shape(self):
        before = [t.geometry() for t in self.side.tiles]
        self.side.set_states({"files": "open", "settings": "open"}, active="files")
        qt_support.settle()
        self.assertEqual(self.side.width(), WIDTH)
        self.assertEqual([t.geometry() for t in self.side.tiles], before)

    def test_nothing_open_means_nothing_marked(self):
        self.side.set_states({"files": "open"}, active="files")
        self.side.set_states({}, active=None)
        self.assertIsNone(self.side.active)
        self.assertTrue(all(t.status == "closed" and not t.active for t in self.side.tiles))

    def test_an_unknown_screen_highlights_nothing(self):
        self.side.set_states({"nonsense": "open"}, active="nonsense")
        self.assertIsNone(self.side.active)

    def test_the_language_changes_the_names(self):
        self.side.set_language("bn")
        self.assertIn("ফাইল ম্যানেজার", self.side.visible_names())
        self.assertEqual(self.side.power.toggle.label_text, i18n.tr("power.title", "bn"))
        self.assertEqual(self.side.header.title, i18n.tr("apps.title", "bn"))


class ViewTests(SidebarCase):
    def test_two_icons_at_the_top_change_the_view_and_the_order(self):
        header = self.side.header
        for button in (header.view_button, header.sort_button):
            self.assertTrue(button.isVisible())
            self.assertLess(self.y(button) + button.height(), self.y(self.side.tiles[0]) + 60)
            self.assertLess(self.y(button), min(self.y(t) for t in self.side.tiles))     # above every app
        self.assertLess(header.view_button.x(), header.sort_button.x())                 # view first, then sort
        self.assertEqual(header.view_button.toolTip(), "View")
        self.assertEqual(header.sort_button.toolTip(), "Sort by")

    def test_the_view_menu_offers_category_grid_and_list_and_ticks_the_one_in_force(self):
        QTest.mouseClick(self.side.header.view_button, Qt.MouseButton.LeftButton)
        menu = self.side.view_menu
        self.assertTrue(menu.is_open())
        self.assertEqual(sorted(menu.labels()), ["Categories", "Grid", "List"])
        self.assertEqual(menu.checked(), "list")
        self.assertTrue(self.side.header.view_button.lit)

    def test_choosing_from_the_menu_changes_the_view_and_closes_it(self):
        self.side.open_view_menu()
        menu = self.side.view_menu
        QTest.mouseClick(next(r for r in menu.rows if r.item.key == "grid"), Qt.MouseButton.LeftButton)
        self.assertEqual(self.side.view, "grid")
        self.assertFalse(menu.is_open())
        self.assertFalse(self.side.header.view_button.lit)

    def test_pressing_the_button_again_closes_its_menu(self):
        self.side.open_view_menu()
        self.side.open_view_menu()
        self.assertFalse(self.side.view_menu.is_open())

    def test_the_grid_puts_the_apps_two_to_a_row(self):
        self.side.set_view("grid")
        qt_support.settle()
        tiles = [self.tile(entry.id) for entry in self.side.list.order()]
        self.assertTrue(all(t.grid for t in tiles))
        self.assertEqual(self.y(tiles[0]), self.y(tiles[1]))                 # side by side
        self.assertLess(tiles[0].x(), tiles[1].x())
        self.assertEqual(self.y(tiles[2]), self.y(tiles[0]) + GRID_HEIGHT)   # then the next row
        self.assertEqual(self.side.visible_names(), STANDARD)                # still in order
        for tile in tiles:                                                   # and every one inside the panel
            self.assertGreaterEqual(tile.x(), 0)
            self.assertLessEqual(tile.x() + tile.width(), WIDTH)

    def test_categories_put_each_app_under_its_heading(self):
        self.side.set_view("category")
        qt_support.settle()
        headings = self.side.list.headings
        self.assertEqual([headings[c].text for c in sidebar.CATEGORIES], ["Work", "System"])
        self.assertTrue(all(h.isVisible() for h in headings.values()))
        self.assertEqual(self.side.visible_names(), ["Organization", "Blu Meet", "R&D", "File Manager", "Browser", "Music",
                                                     "Voice Assistant", "App Library", "System Info", "Performance",
                                                     "Processes", "Security", "Settings"])
        for app in APPS:
            own, other = headings[app.category], headings["system" if app.category == "work" else "work"]
            top = self.y(self.tile(app.id))
            self.assertGreater(top, self.y(own))
            self.assertEqual(top > self.y(other), self.y(own) > self.y(other), app.id)   # on its own heading's side of the other

    def test_the_list_view_is_a_row_an_app(self):
        self.side.set_view("grid")
        self.side.set_view("list")
        qt_support.settle()
        tiles = [self.tile(entry.id) for entry in self.side.list.order()]
        self.assertFalse(any(t.grid for t in tiles))
        self.assertEqual([self.y(t) - self.y(tiles[0]) for t in tiles], [i * ROW_HEIGHT for i in range(len(tiles))])

    def test_the_view_buttons_icon_shows_the_view_in_force(self):
        for view in sidebar.VIEWS:
            self.side.set_view(view)
            self.assertEqual(self.side.header.view_button.icon_name, sidebar.VIEW_ICONS[view])

    def test_the_view_is_remembered(self):
        self.side.set_view("grid")
        self.assertEqual(settings.get(sidebar.VIEW_SETTING), "grid")
        again = Sidebar(language="en")
        self.assertEqual(again.view, "grid")
        again.deleteLater()

    def test_a_view_nobody_knows_is_ignored(self):
        self.side.set_view("carousel")
        self.assertEqual(self.side.view, "list")
        settings.put(sidebar.VIEW_SETTING, "carousel")
        again = Sidebar(language="en")
        self.assertEqual(again.view, "list")
        again.deleteLater()

    def test_a_window_flies_from_where_the_icon_is_in_any_view(self):
        for view in sidebar.VIEWS:
            self.side.set_view(view)
            qt_support.settle()
            for tile in self.side.tiles:
                self.assertTrue(QRectF(tile.rect()).contains(tile.icon_rect()), (view, tile.entry.id))


class SortTests(SidebarCase):
    def test_the_sort_menu_offers_the_usual_orders_and_ticks_the_one_in_force(self):
        QTest.mouseClick(self.side.header.sort_button, Qt.MouseButton.LeftButton)
        menu = self.side.sort_menu
        self.assertTrue(menu.is_open())
        self.assertEqual(menu.labels(), ["As Blu AOS sets them out", "Name (A to Z)", "Name (Z to A)", "Recently used",
                                         "Most used"])
        self.assertEqual(menu.checked(), "standard")

    def test_name_ascending(self):
        self.side.set_sort("name")
        self.assertEqual(self.side.visible_names(), ALPHABETICAL)

    def test_name_descending(self):
        self.side.set_sort("name_desc")
        self.assertEqual(self.side.visible_names(), ALPHABETICAL[::-1])

    def test_recently_used_puts_the_last_opened_first(self):
        self.side.note_use("settings", now=100)
        self.side.note_use("files", now=200)
        self.side.set_sort("recent")
        self.assertEqual(self.side.visible_names(), ["File Manager", "Settings", "App Library", "Blu Meet", "Browser", "Music",
                                                     "Organization", "Performance", "Processes", "R&D", "Security",
                                                     "System Info", "Voice Assistant"])
        self.side.note_use("task_manager", now=300)                      # and it follows as apps are opened
        self.assertEqual(self.side.visible_names()[0], "Processes")

    def test_most_used_counts_openings(self):
        for _ in range(3):
            self.side.note_use("browser")
        self.side.note_use("files")
        self.side.set_sort("most")
        self.assertEqual(self.side.visible_names()[:2], ["Browser", "File Manager"])
        self.assertEqual(self.side.visible_names()[2:], ["App Library", "Blu Meet", "Music", "Organization", "Performance",
                                                         "Processes", "R&D", "Security", "Settings", "System Info",
                                                         "Voice Assistant"])

    def test_apps_never_opened_stay_in_alphabetical_order(self):
        self.assertEqual([a.id for a in ordered(list(APPS), "recent", "en", {})],
                         [a.id for a in ordered(list(APPS), "name", "en", {})])

    def test_the_order_and_the_use_are_remembered(self):
        self.side.note_use("library", now=50)
        self.side.set_sort("recent")
        again = Sidebar(language="en")
        self.assertEqual(again.sort, "recent")
        self.assertEqual(again.visible_names()[0], "App Library")
        again.deleteLater()

    def test_choosing_from_the_menu_reorders_the_list(self):
        self.side.open_sort_menu()
        QTest.mouseClick(next(r for r in self.side.sort_menu.rows if r.item.key == "name_desc"), Qt.MouseButton.LeftButton)
        self.assertEqual(self.side.sort, "name_desc")
        tops = [self.y(self.tile(entry.id)) for entry in self.side.list.order()]
        self.assertEqual(tops, sorted(tops))
        self.assertEqual(self.side.visible_names()[0], "Voice Assistant")

    def test_the_order_holds_within_each_category(self):
        self.side.set_view("category")
        self.side.set_sort("name_desc")
        self.assertEqual(self.side.visible_names(), ["Voice Assistant", "R&D", "Organization", "Music", "File Manager",
                                                     "Browser", "Blu Meet", "App Library", "System Info", "Settings",
                                                     "Security", "Processes", "Performance"])


class SidebarScrollTests(SidebarCase):
    HEIGHT = 300          # far too short for six apps and the power block

    def test_a_short_screen_scrolls_the_apps_instead_of_squeezing_or_hiding_them(self):
        pane = self.side.scroll
        self.assertTrue(pane.overflows())
        self.assertTrue(all(t.height() == ROW_HEIGHT for t in self.side.tiles))      # nobody was squeezed
        last = self.tile(self.side.list.order()[-1].id)
        self.assertGreater(last.mapTo(pane, QPoint(0, 0)).y() + last.height(), pane.height())   # the last is below the fold
        pane.scroll_to(pane.max_offset(), now=True)
        self.assertLessEqual(last.mapTo(pane, QPoint(0, 0)).y() + last.height(), pane.height())  # and can be reached

    def test_power_stays_where_it_is_while_the_apps_scroll(self):
        before = self.y(self.side.power)
        self.side.scroll.scroll_to(self.side.scroll.max_offset(), now=True)
        self.assertEqual(self.y(self.side.power), before)
        self.assertEqual(self.y(self.side.power) + self.side.power.height(), self.side.height())

    def test_a_tall_screen_has_nothing_to_scroll(self):
        self.side.resize(WIDTH, 1200)
        qt_support.settle()
        self.assertFalse(self.side.scroll.overflows())
        self.assertFalse(self.side.scroll.bar().isVisible())


class PowerBlockTests(SidebarCase):
    def setUp(self):
        super().setUp()
        self.power = self.side.power
        self.chosen = []
        self.side.power_chosen.connect(self.chosen.append)

    def open(self) -> None:
        QTest.mouseClick(self.power.toggle, Qt.MouseButton.LeftButton)
        self.assertTrue(qt_support.wait_until(lambda: self.power.height() == PowerBlock.height_for(1.0)))

    def test_it_is_in_the_sidebar_below_the_apps_and_apart_from_them(self):
        self.assertTrue(self.side.isAncestorOf(self.power))
        self.assertFalse(self.side.scroll.isAncestorOf(self.power))                      # not part of the list that scrolls
        last = max(self.side.tiles, key=self.y)
        self.assertGreater(self.y(self.power), self.y(last) + last.height() + 40)       # a clear gap, not the next app
        self.assertEqual(self.y(self.power) + self.power.height(), self.side.height())  # at the foot
        self.assertNotIn(self.power.toggle.label_text, self.side.visible_names())       # not one of the apps

    def test_closed_it_is_one_control_named_power(self):
        self.assertFalse(self.power.expanded)
        self.assertEqual(self.power.toggle.label_text, "Power")
        self.assertFalse(any(row.isVisible() for row in self.power.options))
        self.assertEqual(self.power.height(), PowerBlock.height_for(0.0))

    def test_clicking_it_expands_to_sleep_power_off_and_reboot(self):
        self.open()
        self.assertTrue(self.power.expanded)
        self.assertEqual(self.power.labels(), ["Sleep", "Power off", "Reboot"])
        self.assertEqual([row.key for row in self.power.options], ["sleep", "power_off", "reboot"])
        self.assertTrue(all(row.isVisible() for row in self.power.options))
        ys = [self.y(row) for row in self.power.options] + [self.y(self.power.toggle)]
        self.assertEqual(ys, sorted(ys))                                # the options, then the control beneath them
        self.assertEqual(self.chosen, [])                               # opening it does nothing by itself

    def test_the_options_fit_inside_the_block_and_the_sidebar(self):
        self.open()
        qt_support.settle()                    # the sidebar lays itself out again a moment after the block has grown
        for row in self.power.options:
            top = row.mapTo(self.power, QPoint(0, 0)).y()
            self.assertGreaterEqual(top, 0)
            self.assertLessEqual(top + row.height(), self.power.toggle.y())
        self.assertLessEqual(self.y(self.power) + self.power.height(), self.side.height())

    def test_clicking_it_again_closes_it(self):
        self.open()
        QTest.mouseClick(self.power.toggle, Qt.MouseButton.LeftButton)
        self.assertFalse(self.power.expanded)
        self.assertTrue(qt_support.wait_until(lambda: self.power.height() == PowerBlock.height_for(0.0)))
        self.assertFalse(any(row.isVisible() for row in self.power.options))

    def test_choosing_an_option_asks_for_it_and_closes_the_block(self):
        for index, action in enumerate(("sleep", "power_off", "reboot")):
            self.open()
            QTest.mouseClick(self.power.options[index], Qt.MouseButton.LeftButton)
            self.assertEqual(self.chosen[-1], action)
            self.assertFalse(self.power.expanded)
            self.assertTrue(qt_support.wait_until(lambda: self.power.height() == PowerBlock.height_for(0.0)))
        self.assertEqual(self.chosen, ["sleep", "power_off", "reboot"])

    def test_on_a_short_screen_the_open_block_takes_room_from_the_list_which_scrolls(self):
        height = 420
        while True:                           # just tall enough for every app with the block closed
            self.side.resize(WIDTH, height)
            qt_support.settle()
            if not self.side.scroll.overflows():
                break
            height += 10
        self.assertFalse(self.side.scroll.overflows())
        self.open()
        qt_support.settle()
        pane = self.side.scroll
        self.assertTrue(pane.overflows())                                                # the apps are all still there
        self.assertLessEqual(self.y(pane) + pane.height(), self.y(self.side.profile))    # and none is under the owner
        self.assertLessEqual(self.y(self.side.profile) + self.side.profile.height(), self.y(self.power))   # or the block
        self.assertEqual(self.y(self.power) + self.power.height(), self.side.height())

    def test_its_icon_is_the_drawn_power_icon_and_its_options_are_in_powers_colour(self):
        from bluaos import theme
        self.assertEqual(self.power.toggle.icon_name, "power")
        self.assertIn("power", icons.ART)
        self.assertEqual(icons.tone("power"), theme.POWER)
        self.open()
        image = QImage(self.power.options[0].size(), QImage.Format.Format_ARGB32)
        image.fill(0)
        self.power.options[0].render(image, flags=self.power.options[0].RenderFlag.DrawChildren)
        reddest = max(((image.pixel(x, y) >> 16) & 255) - (image.pixel(x, y) & 255)
                      for x in range(10, 34) for y in range(8, 32))
        self.assertGreater(reddest, 60)                                                  # the option's icon is power's red


class TopBarTests(qt_support.ConfigTestCase):
    def test_the_owner_is_named_in_the_rail_not_the_top_bar(self):
        bar = TopBar("amina rahman")
        self.assertEqual(bar.owner, "amina rahman")
        side = Sidebar(language="en")
        side.set_owner("Sultana")
        self.assertEqual((side.profile.owner, side.profile.detail), ("Sultana", "This computer"))
        side.deleteLater()

    def test_search_and_buttons_left_then_the_clock_readings_status_and_layout_right(self):
        bar = TopBar("Sam")
        bar.resize(1688, bar.height())
        bar.show()
        bar.set_readings("1.0 KiB/s", "0 B/s", 48.0, None, None)
        qt_support.settle()
        order = [bar.search, bar.launcher, bar.bell, bar.settings_button, bar.date_chip, bar.time_chip,
                 bar.network_chip, bar.temperature_chip, bar.status]
        lefts = [widget.geometry().left() for widget in order]
        self.assertEqual(lefts, sorted(lefts))
        self.assertLess(bar.settings_button.geometry().right(), bar.width() / 2)       # the search and its buttons left
        self.assertGreater(bar.date_chip.geometry().left(), bar.width() / 2)          # the rest at the right
        self.assertEqual(bar.search.width(), 410)                                     # the design's sizes at 1920 x 1080
        self.assertEqual(bar.height(), 70)
        self.assertFalse(bar.fan_chip.isVisible() or bar.power_chip.isVisible())     # nothing the machine cannot say
        bar.close()

    def test_the_clock_reads_as_the_design_has_it_in_either_language(self):
        from datetime import datetime
        bar = TopBar("Sam")
        bar.set_clock(datetime(2026, 10, 21, 9, 6))
        self.assertEqual((bar.date_chip.main, bar.time_chip.main, bar.time_chip.under),
                         ("Wed, 21 Oct 2026", "09:06 AM", "LOCAL TIME"))
        bar.set_language("bn")
        bar.set_clock(datetime(2026, 10, 21, 21, 6))
        self.assertIn("২০২৬", bar.date_chip.main)
        self.assertTrue(bar.time_chip.main.startswith("০৯:০৬"))

    def test_ctrl_k_reaches_the_search(self):
        bar = TopBar("Sam")
        bar.show()
        bar.activateWindow()
        qt_support.settle()
        bar.focus_search()
        self.assertTrue(bar.search.hasFocus())
        bar.close()

    def test_the_bell_counts_and_marks_security(self):
        bell = NotificationButton()
        bell.set_counts(3, 1)
        self.assertEqual((bell.unread, bell.security), (3, 1))
        bell.set_counts(0, 0)
        self.assertEqual(bell.unread, 0)

    def test_the_bell_is_named_for_screen_readers_with_its_count(self):
        bar = TopBar("Sam")
        bar.set_notification_counts(4, 0)
        self.assertEqual(bar.bell.accessibleName(), "Notifications: 4")

    def test_the_bell_is_the_drawn_notifications_icon_with_the_count_on_it(self):
        bell = NotificationButton()

        def picture():
            image = QImage(bell.size(), QImage.Format.Format_ARGB32)
            image.fill(0)
            bell.render(image)
            return bytes(image.constBits().asarray(image.width() * image.height() * 4))
        empty = picture()
        self.assertTrue(any(empty))
        bell.set_counts(3, 0)
        self.assertNotEqual(picture(), empty)


class StatusAreaTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.area = StatusArea()

    def tearDown(self):
        self.area.deleteLater()
        super().tearDown()

    def picture(self) -> QImage:
        image = QImage(self.area.size(), QImage.Format.Format_ARGB32)
        image.fill(0)
        self.area.render(image)
        return image

    def test_it_shows_only_the_icons_it_is_given(self):
        self.area.set_status(["wifi", "sound"])
        self.assertEqual(self.area.shown, ["wifi", "sound"])
        two = self.area.width()
        self.area.set_status(["wifi", "bluetooth", "sound", "brightness", "cellular"])
        self.assertGreater(self.area.width(), two)                 # more icons, more room
        self.area.set_status([])
        self.assertLess(self.area.width(), two)                    # none: only the arrow is left

    def test_icons_keep_the_set_order_whatever_order_they_are_given_in(self):
        self.area.set_status(["cellular", "sound", "wifi"])
        self.assertEqual(self.area.shown, ["wifi", "sound", "cellular"])

    def test_the_icons_are_drawn_in_the_designs_soft_blue(self):
        from bluaos import theme
        self.area.set_status(["airplane"])
        image = self.picture()
        tone = theme.ACCENT_SOFT
        want = (int(tone[1:3], 16), int(tone[3:5], 16), int(tone[5:7], 16))
        found = any(all(abs(((image.pixel(x, y) >> shift) & 255) - channel) < 24 for shift, channel in zip((16, 8, 0), want))
                    for x in range(image.width()) for y in range(image.height()))
        self.assertTrue(found)

    def test_with_nothing_to_show_there_is_still_something_to_press(self):
        self.area.set_status([])
        self.assertGreaterEqual(self.area.width(), 30)
        self.area.resize(self.area.width(), self.area.height())
        seen = []
        self.area.clicked.connect(lambda: seen.append(1))
        QTest.mouseClick(self.area, Qt.MouseButton.LeftButton)
        self.assertEqual(seen, [1])

    def test_the_battery_is_shown_with_its_charge_and_not_at_all_without_one(self):
        from bluaos.battery import Battery
        self.area.set_status(["wifi"])
        without = self.area.width()
        self.area.set_battery(Battery(True, 0.64, False, False, 4000).as_dict())
        self.assertEqual(self.area.battery_text(), "64%")
        self.assertGreater(self.area.width(), without + 40)
        self.area.set_battery(Battery().as_dict())                 # a desktop
        self.assertIsNone(self.area.battery)
        self.assertEqual(self.area.width(), without)
        self.area.set_battery(None)
        self.assertEqual(self.area.battery_text(), "")

    def test_a_low_battery_is_drawn_in_the_failure_colour(self):
        from bluaos import theme
        from bluaos.battery import Battery

        def reds(battery) -> int:
            """How many dots are plainly red (the failure colour and its softened edges), not white, grey or green."""
            self.area.set_battery(battery.as_dict())
            image = self.picture()
            count = 0
            for x in range(image.width()):
                for y in range(image.height()):
                    c = image.pixel(x, y)
                    red, green, blue = (c >> 16) & 255, (c >> 8) & 255, c & 255
                    count += red > 150 and red - green > 60 and red - blue > 60
            return count
        self.assertGreater(reds(Battery(True, 0.08, False, False, 600)), 6)
        self.assertEqual(reds(Battery(True, 0.80, False, False, 6000)), 0)

    def test_the_top_bar_names_the_battery_too(self):
        from bluaos.battery import Battery
        bar = TopBar("Sam")
        bar.set_status(["wifi"])
        bar.set_battery(Battery(True, 0.5, False, True, None).as_dict())
        self.assertEqual(bar.status.accessibleName(), "Wi-Fi, Battery 50%")

    def test_the_top_bar_names_what_is_shown_for_screen_readers(self):
        bar = TopBar("Sam")
        bar.set_status(["wifi", "bluetooth"])
        self.assertEqual(bar.status.accessibleName(), "Wi-Fi, Bluetooth")
        bar.set_status([])
        self.assertEqual(bar.status.accessibleName(), "Status and quick settings")
        bar.set_language("bn")
        self.assertEqual(bar.status.toolTip(), i18n.tr("quick.open", "bn"))


class MeterTests(qt_support.ConfigTestCase):
    """The home screen's four meters: a ring, the name, the figure and the last two minutes."""

    def test_a_meter_draws_its_ring_its_figure_and_its_sparkline(self):
        meter = Meter("ram")
        meter.resize(340, 120)
        empty = QImage(meter.size(), QImage.Format.Format_ARGB32)
        empty.fill(0)
        meter.render(empty)
        meter.set_reading(0.53, "53%", "1.7 GiB of 3.2 GiB", [0.1, 0.5, 0.2, 0.8, 0.4])
        image = QImage(meter.size(), QImage.Format.Format_ARGB32)
        image.fill(0)
        meter.render(image)
        self.assertNotEqual(bytes(image.constBits().asarray(image.sizeInBytes())),
                            bytes(empty.constBits().asarray(empty.sizeInBytes())))
        self.assertEqual(meter.accessibleName(), "RAM: 53% 1.7 GiB of 3.2 GiB")

    def test_a_meter_with_no_share_of_its_own_has_no_ring_filled(self):
        meter = Meter("network")
        meter.set_reading(None, "1.2 KiB/s", "", [0, 10, 5], ceiling=64 * 1024)
        self.assertIsNone(meter.share)
        self.assertEqual(meter.ceiling, 64 * 1024)

    def test_the_names_follow_the_language(self):
        meter = Meter("cpu")
        self.assertEqual(meter.name(), "CPU")
        meter.language = "bn"
        self.assertEqual(meter.name(), i18n.tr("home.cpu", "bn"))

    def test_the_blu_areas_are_there_and_say_they_are_to_be_connected(self):
        home = Home("en")
        home.resize(1688, 1010)
        self.assertEqual(sorted(home.areas), ["mail", "meeting", "music", "news", "organization", "schedule"])
        for name, area in home.areas.items():
            if name not in ("music", "meeting", "mail"):  # connected: bluaos/music.py, meeting.py, mailbox.py
                self.assertEqual(area.texts(), ("Not connected yet", "Connect later"))   # never a made-up sample
        home.deleteLater()

    def test_the_mail_tile_says_what_blus_mail_really_is(self):
        # 6 Nov: it said "Not connected yet" whatever was true. Now it is what Blu's messenger says.
        from bluaos.mailbox import MailService
        replies = {"ok": False, "error": "no_messenger"}
        mail = MailService(ask=lambda request: dict(replies), every_ms=3600000)
        home = Home("en")
        area = home.areas["mail"]
        show = lambda: area.show_status(mail.tile(), mail.status["address"], mail.last_sent())
        mail.read(); show()
        self.assertEqual(area.texts(), ("Blu is not running", "Open Mail"))
        replies.update(ok=True, state="not-set-up", address="", sent=[], scheduled=[])
        mail.read(); show()
        self.assertEqual(area.texts(), ("Not connected yet", "Connect: Settings › Accounts"))
        replies.update(state="refused: 535 not accepted")
        mail.read(); show()
        self.assertEqual(area.texts()[0], "Can't sign in")
        replies.update(state="connected", address="blu@example.com",
                       sent=[{"ok": True, "subject": "Today's plan", "when": "2026-11-07 10:01", "to": ["x@y.z"]}])
        mail.read(); show()
        self.assertEqual(area.texts(), ("Connected: blu@example.com", "Last sent: Today's plan · 10:01"))
        home.deleteLater()


if __name__ == "__main__":
    unittest.main()

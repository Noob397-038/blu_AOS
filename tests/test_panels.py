"""The two panels the top bar opens: quick settings and notifications."""

import unittest
from datetime import datetime, timedelta, timezone

import qt_support
from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QWidget

from bluaos import i18n, icons
from bluaos.controls import CONTROLS, LEVELS, ControlsService
from bluaos.notifications import Notification, NotificationService
from bluaos.shell import notification_panel, quick_panel
from bluaos.shell.notification_panel import NotificationPanel, when_text
from bluaos.shell.quick_panel import QuickPanel, state_text
from bluaos.stubs.controls import StubControlsSource
from bluaos.stubs.notifications import StubNotificationSource

NOW = datetime(2026, 10, 10, 12, 0, tzinfo=timezone.utc)


class PanelCase(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.shell = QWidget()
        self.shell.resize(1000, 800)
        self.shell.show()

    def tearDown(self):
        self.shell.close()
        super().tearDown()


class QuickPanelTests(PanelCase):
    def setUp(self):
        super().setUp()
        self.source = StubControlsSource()
        self.service = ControlsService(self.source)
        self.panel = QuickPanel(self.shell, animate=False)
        self.panel.toggled.connect(self.service.toggle)
        self.panel.level_changed.connect(self.service.set_level)
        self.service.subscribe(self.refresh)
        self.refresh()
        self.panel.place(QRect(20, 10, 100, 30))
        self.panel.open()
        qt_support.settle()

    def refresh(self):
        self.panel.show_snapshot(self.service.snapshot(), "en")

    def test_a_tile_for_each_control_with_its_icon_and_its_name(self):
        self.assertEqual(list(self.panel.tiles), [*CONTROLS, "screens"])        # and the second screen's, while there is one
        self.assertNotIn("screens", self.panel.shown)
        names = [self.panel.tiles[c].name for c in CONTROLS]
        self.assertEqual(names, ["Wi-Fi", "Wired network", "Bluetooth", "Sound", "Microphone", "Airplane mode", "Brightness",
                                 "Mobile data"])
        for control in CONTROLS:
            self.assertIn(control, icons.ART)                         # each is drawn from the icon set
            self.assertTrue(self.panel.tiles[control].isVisible())

    def test_tiles_say_what_each_control_is_doing(self):
        states = {c: self.panel.tiles[c].state for c in CONTROLS}
        self.assertEqual(states, {"wifi": "Blu Office", "wired": "No cable", "bluetooth": "Desk Keyboard", "sound": "62%",
                                  "microphone": "Off", "airplane": "Off", "brightness": "80%", "cellular": "Meghna Mobile"})

    def test_a_cable_and_a_microphone_turned_on_say_so_on_their_tiles(self):
        self.source.plug(True)
        self.service.toggle("microphone")
        self.assertEqual((self.panel.tiles["wired"].state, self.panel.tiles["microphone"].state), ("Connected", "On"))
        self.assertTrue(self.panel.tiles["microphone"].on)

    def test_pressing_the_wired_tile_switches_nothing(self):
        QTest.mouseClick(self.panel.tiles["wired"], Qt.MouseButton.LeftButton, pos=QPoint(30, 30))
        self.assertFalse(self.service.control("wired").on)
        self.assertEqual(self.source.calls, [])

    def test_a_machine_with_no_microphone_still_has_the_tile_and_it_says_so(self):
        service = ControlsService(StubControlsSource(microphone=False))
        self.panel.show_snapshot(service.snapshot(), "en")
        tile = self.panel.tiles["microphone"]
        self.assertTrue(tile.isVisible())
        self.assertEqual((tile.state, tile.art, tile.on), ("None found", "microphone-none", False))
        seen = []
        self.panel.toggled.connect(seen.append)
        QTest.mouseClick(tile, Qt.MouseButton.LeftButton, pos=QPoint(30, 30))
        self.assertEqual(seen, ["microphone"])                         # pressing it is how the shell gets to say why

    def test_pressing_a_tile_switches_its_control(self):
        tile = self.panel.tiles["wifi"]
        QTest.mouseClick(tile, Qt.MouseButton.LeftButton, pos=QPoint(30, 30))
        self.assertFalse(self.service.control("wifi").on)
        self.assertFalse(tile.on)                                      # and the tile shows it at once
        self.assertEqual(tile.state, "Off")
        QTest.mouseClick(tile, Qt.MouseButton.LeftButton, pos=QPoint(30, 30))
        self.assertTrue(self.service.control("wifi").on)

    def test_airplane_mode_is_seen_on_every_tile_it_touches(self):
        QTest.mouseClick(self.panel.tiles["airplane"], Qt.MouseButton.LeftButton, pos=QPoint(30, 30))
        self.assertTrue(self.panel.tiles["airplane"].on)
        self.assertEqual([self.panel.tiles[c].on for c in ("wifi", "bluetooth", "cellular")], [False, False, False])

    def test_a_tiles_arrow_asks_for_the_rest_in_settings_and_switches_nothing(self):
        asked = []
        self.panel.more.connect(asked.append)
        for control, section in (("wifi", "network"), ("bluetooth", "bluetooth"), ("sound", "sound"),
                                 ("airplane", "network"), ("brightness", "display"), ("cellular", "network")):
            tile = self.panel.tiles[control]
            QTest.mouseClick(tile, Qt.MouseButton.LeftButton, pos=QPoint(tile.width() - 12, tile.height() // 2))
            self.assertEqual(asked[-1], section)
        self.assertEqual(self.source.calls, [])                        # nothing was switched

    def test_sound_and_brightness_have_sliders(self):
        self.assertEqual(list(self.panel.sliders), ["sound", "brightness"])     # the microphone's level is in Settings
        self.assertTrue(set(self.panel.sliders) <= set(LEVELS))
        self.assertAlmostEqual(self.panel.sliders["sound"].level, 0.62)
        self.assertAlmostEqual(self.panel.sliders["brightness"].level, 0.8)

    def test_dragging_a_slider_sets_the_level(self):
        slider = self.panel.sliders["sound"]
        track = slider.track()
        y = int(track.center().y())
        QTest.mousePress(slider, Qt.MouseButton.LeftButton, pos=QPoint(int(track.left() + track.width() * 0.25), y))
        self.assertAlmostEqual(self.service.control("sound").level, 0.25, delta=0.02)
        QTest.mouseMove(slider, QPoint(int(track.left() + track.width() * 0.9), y))
        QTest.mouseRelease(slider, Qt.MouseButton.LeftButton, pos=QPoint(int(track.left() + track.width() * 0.9), y))
        self.assertAlmostEqual(self.service.control("sound").level, 0.9, delta=0.02)
        self.assertEqual(self.panel.tiles["sound"].state, f"{round(self.service.control('sound').level * 100)}%")

    def test_a_slider_dragged_to_nothing_mutes(self):
        slider = self.panel.sliders["sound"]
        QTest.mouseClick(slider, Qt.MouseButton.LeftButton, pos=QPoint(int(slider.track().left()) - 5, slider.height() // 2))
        self.assertFalse(self.service.control("sound").on)
        self.assertEqual(self.panel.tiles["sound"].state, "Muted")

    def test_a_control_the_machine_lacks_is_shown_as_such_and_cannot_be_pressed(self):
        service = ControlsService(StubControlsSource(cellular=False))
        self.panel.show_snapshot(service.snapshot(), "en")
        tile = self.panel.tiles["cellular"]
        self.assertFalse(tile.available)
        self.assertEqual(tile.state, "Not available")
        seen = []
        self.panel.toggled.connect(seen.append)
        QTest.mouseClick(tile, Qt.MouseButton.LeftButton, pos=QPoint(30, 30))
        self.assertEqual(seen, [])

    def test_a_control_the_machine_lacks_has_no_tile_and_the_panel_is_smaller_for_it(self):
        full = self.panel.panel_rect().height()
        service = ControlsService(StubControlsSource(cellular=False))
        self.panel.show_snapshot(service.snapshot(), "en")
        self.assertEqual(self.panel.shown, ["wifi", "wired", "bluetooth", "sound", "microphone", "airplane", "brightness"])
        self.assertFalse(self.panel.tiles["cellular"].isVisible())
        self.assertEqual(self.panel.panel_rect().height(), full)                 # seven tiles still make four rows
        bare = {"controls": [{**c, "available": c["id"] == "brightness"} for c in service.snapshot()["controls"]], "status": []}
        self.panel.show_snapshot(bare, "en")
        self.assertEqual(self.panel.shown, ["brightness"])
        self.assertLess(self.panel.panel_rect().height(), full - 150)
        self.assertFalse(self.panel.sliders["sound"].isVisible())
        self.assertTrue(self.panel.sliders["brightness"].isVisible())

    def test_a_machine_with_nothing_to_switch_says_so(self):
        nothing = {"controls": [{**c, "available": False} for c in self.service.snapshot()["controls"]], "status": []}
        self.panel.show_snapshot(nothing, "en")
        self.assertEqual(self.panel.shown, [])
        self.assertTrue(self.panel.nothing.isVisible())
        self.assertEqual(self.panel.nothing.text, "This device has nothing to switch here.")

    def test_the_battery_is_shown_with_what_it_is_doing_and_only_where_there_is_one(self):
        from bluaos.battery import Battery
        self.assertFalse(self.panel.battery.isVisible())                         # a desktop: no row at all
        without = self.panel.panel_rect().height()
        self.panel.show_snapshot(self.service.snapshot(), "en", Battery(True, 0.42, False, False, 5400).as_dict())
        self.assertTrue(self.panel.battery.isVisible())
        self.assertGreater(self.panel.panel_rect().height(), without)
        self.assertEqual((self.panel.battery.percent(), self.panel.battery.text), ("42%", "1 h 30 min left"))
        self.assertTrue(self.panel.body.rect().contains(self.panel.battery.geometry()))
        self.panel.show_snapshot(self.service.snapshot(), "en", Battery().as_dict())
        self.assertFalse(self.panel.battery.isVisible())

    def test_battery_text(self):
        from bluaos.battery import Battery
        from bluaos.shell.quick_panel import battery_text, duration_text
        say = lambda *a: battery_text(Battery(True, *a).as_dict(), "en")   # noqa: E731
        self.assertEqual(say(0.5, False, False, 2400), "40 min left")
        self.assertEqual(say(0.5, False, False, None), "On battery")
        self.assertEqual(say(0.5, True, True, 3700), "1 h 1 min until full")
        self.assertEqual(say(0.5, True, True, None), "Charging")
        self.assertEqual(say(1.0, False, True, None), "Plugged in, full")
        self.assertEqual(say(0.96, False, True, None), "Plugged in")
        self.assertEqual(duration_text(20, "en"), "1 min")
        self.assertEqual(battery_text(Battery(True, 0.5, False, False, 2400).as_dict(), "bn"),      # Bangla's own digits
                         i18n.tr("quick.battery.left", "bn").format(time=i18n.tr("quick.time.minutes", "bn").format(m="৪০")))

    def test_it_says_why_something_would_not_switch(self):
        self.panel.set_note("Turn off airplane mode to use mobile data.")
        self.assertEqual(self.panel.caption.text, "Turn off airplane mode to use mobile data.")
        self.panel.set_note("")
        self.assertEqual(self.panel.caption.text, "Quick settings")

    def test_everything_fits_inside_the_panel(self):
        body = self.panel.body.rect()
        for widget in [*self.panel.tiles.values(), *self.panel.sliders.values()]:
            self.assertTrue(body.contains(widget.geometry()), widget.control_id)
        tiles = list(self.panel.tiles.values())
        for i, a in enumerate(tiles):
            for b in tiles[i + 1:]:
                self.assertFalse(a.geometry().intersects(b.geometry()))

    def test_it_follows_the_language(self):
        self.panel.show_snapshot(self.service.snapshot(), "bn")
        self.assertEqual(self.panel.tiles["wifi"].name, i18n.tr("quick.wifi", "bn"))
        self.assertEqual(self.panel.caption.text, i18n.tr("quick.title", "bn"))

    def test_state_text(self):
        base = {"available": True, "on": True, "level": None, "detail": ""}
        self.assertEqual(state_text({**base, "id": "bluetooth"}, "en"), "On")
        self.assertEqual(state_text({**base, "id": "wifi"}, "en"), "Not connected")
        self.assertEqual(state_text({**base, "id": "wifi", "can_change": False}, "en"), "On")       # not ours to run, nor to say
        self.assertEqual(state_text({**base, "id": "wifi", "can_change": False, "detail": "Blu Office"}, "en"), "Blu Office")
        self.assertEqual(state_text({**base, "id": "brightness", "on": False, "level": 0.3}, "en"), "Dimmed")
        self.assertEqual(state_text({**base, "id": "sound", "level": 0.5}, "en"), "50%")


class NotificationPanelTests(PanelCase):
    def setUp(self):
        super().setUp()
        self.source = StubNotificationSource(now=NOW)
        self.service = NotificationService(self.source)
        self.panel = NotificationPanel(self.shell, animate=False)
        self.acted = []
        self.panel.acted.connect(self.act)
        self.show()
        self.panel.place(QRect(900, 10, 40, 30), align="right")
        self.panel.open()
        qt_support.settle()

    def show(self):
        self.panel.show_snapshot(self.service.snapshot(), "en", now=NOW)

    def act(self, notification_id, action):
        self.acted.append((notification_id, action))
        self.service.act(notification_id, action)
        self.show()

    def test_everything_waiting_is_listed_newest_first(self):
        self.assertEqual(self.panel.labels(), ["Access request", "Disk is 82% full", "Leave request",
                                               "New sign-in from an unknown device", "Nightly backup failed"])
        tops = [card.y() for card in self.panel.cards]
        self.assertEqual(tops, sorted(tops))
        self.assertEqual(self.panel.count.text, "5 waiting")

    def test_each_notification_carries_its_own_action(self):
        self.assertEqual(self.panel.card("n1").labels(), ["Approve", "Decline"])
        self.assertEqual(self.panel.card("n3").labels(), ["Open Processes"])
        self.assertEqual(self.panel.card("n5").labels(), ["Open Settings"])
        self.assertEqual(self.panel.card("n7").labels(), ["Got it"])
        for card in self.panel.cards:
            self.assertGreaterEqual(len(card.buttons), 1)
            self.assertTrue(all(b.isVisible() for b in card.buttons))

    def test_opening_and_looking_clears_nothing(self):
        qt_support.settle(200)
        self.panel.close_flyout()
        self.panel.open()
        self.assertEqual(self.service.summary()["count"], 5)
        self.assertEqual(self.acted, [])

    def test_a_button_acts_and_clears(self):
        QTest.mouseClick(self.panel.card("n1").buttons[0], Qt.MouseButton.LeftButton)
        self.assertEqual(self.acted, [("n1", "approve")])
        self.assertIsNone(self.panel.card("n1"))
        self.assertEqual(self.panel.count.text, "4 waiting")
        self.assertEqual(next(n for n in self.source.items() if n.id == "n1").approval, "approved")

    def test_declining_is_the_second_button(self):
        QTest.mouseClick(self.panel.card("n2").buttons[1], Qt.MouseButton.LeftButton)
        self.assertEqual(self.acted, [("n2", "decline")])
        self.assertEqual(next(n for n in self.source.items() if n.id == "n2").approval, "declined")

    def test_pressing_a_notification_that_leads_somewhere_opens_it(self):
        card = self.panel.card("n3")
        self.assertTrue(card.pressable)
        QTest.mouseClick(card, Qt.MouseButton.LeftButton, pos=QPoint(card.width() - 20, 12))
        self.assertEqual(self.acted, [("n3", "open")])
        self.assertIsNone(self.panel.card("n3"))

    def test_pressing_one_that_needs_a_decision_does_nothing(self):
        for ident in ("n1", "n7"):                                       # an approval; a security event
            card = self.panel.card(ident)
            self.assertFalse(card.pressable)
            QTest.mouseClick(card, Qt.MouseButton.LeftButton, pos=QPoint(card.width() - 20, 12))
        self.assertEqual(self.acted, [])
        self.assertEqual(self.service.summary()["count"], 5)

    def test_a_security_event_is_marked_and_cleared_only_by_its_button(self):
        card = self.panel.card("n7")
        self.assertEqual(card.source, "Security")
        QTest.mouseClick(card.buttons[0], Qt.MouseButton.LeftButton)
        self.assertEqual(self.acted, [("n7", "acknowledge")])
        self.assertEqual(self.service.summary(), {"count": 4, "security": 0})

    def test_what_is_left_moves_up_into_the_room(self):
        below = self.panel.card("n5").y()
        QTest.mouseClick(self.panel.card("n1").buttons[0], Qt.MouseButton.LeftButton)
        self.assertEqual(self.panel.card("n5").y(), 0)
        self.assertGreater(below, 0)

    def test_with_nothing_waiting_it_says_so_on_purpose(self):
        for ident, action in (("n1", "approve"), ("n2", "decline"), ("n3", "open"), ("n5", "open"), ("n7", "acknowledge")):
            self.service.act(ident, action)
        self.show()
        self.assertEqual(self.panel.cards, [])
        self.assertTrue(self.panel.empty.isVisible())
        self.assertFalse(self.panel.scroll.isVisible())
        self.assertEqual(self.panel.empty.title, "You're all caught up")
        self.assertTrue(self.panel.empty.hint)
        self.assertEqual(self.panel.count.text, "")
        self.assertGreater(self.panel.panel_rect().height(), 200)        # room around it: not a sliver

    def test_a_long_list_scrolls_inside_the_room_it_is_given(self):
        for i in range(12):
            self.source.push(Notification(f"x{i}", "system", f"Thing {i}", "It happened.", NOW - timedelta(minutes=i + 1)))
        self.panel.limit = 500
        self.show()
        self.assertLessEqual(self.panel.panel_rect().height(), 500)
        self.assertTrue(self.panel.scroll.overflows())
        self.assertEqual(len(self.panel.cards), 17)

    def test_cards_are_as_tall_as_their_words_need(self):
        self.source.push(Notification("long", "system", "A notification with a good deal to say for itself",
                                      "Its body runs on for several lines, because some things take that many words "
                                      "to explain properly, and the card has to make room for all of them.", NOW))
        self.show()
        self.assertGreater(self.panel.card("long").height(), self.panel.card("n7").height())
        last = self.panel.card("long").buttons[0]
        self.assertLessEqual(last.y() + last.height(), self.panel.card("long").height())

    def test_cards_do_not_overlap(self):
        cards = self.panel.cards
        for above, below in zip(cards, cards[1:]):
            self.assertGreaterEqual(below.y(), above.y() + above.height() + notification_panel.CARD_GAP)

    def test_it_follows_the_language(self):
        self.panel.show_snapshot(self.service.snapshot(), "bn", now=NOW)
        self.assertEqual(self.panel.card("n7").labels(), [i18n.tr("notifications.action.acknowledge", "bn")])
        self.assertIn(i18n.tr("app.settings", "bn"), self.panel.card("n5").labels()[0])

    def test_when_text(self):
        ago = lambda **kw: (NOW - timedelta(**kw)).isoformat()   # noqa: E731
        self.assertEqual(when_text(ago(seconds=20), "en", NOW), "Just now")
        self.assertEqual(when_text(ago(minutes=20), "en", NOW), "20 min ago")
        self.assertEqual(when_text(ago(hours=5), "en", NOW), "5 h ago")
        self.assertEqual(when_text(ago(hours=30), "en", NOW), "Yesterday")
        self.assertEqual(when_text(ago(days=4), "en", NOW), "4 days ago")
        self.assertEqual(when_text("not a time", "en", NOW), "")
        self.assertEqual(when_text(ago(minutes=20), "bn", NOW),                                     # Bangla's own digits
                         i18n.tr("notifications.when.minutes", "bn").format(n="২০"))


if __name__ == "__main__":
    unittest.main()

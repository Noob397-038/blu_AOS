"""ScreenHost: which bridge objects each screen can reach."""

import unittest

import qt_support  # noqa: F401
from PyQt6.QtCore import QObject

from bluaos.shell.screen_host import BOOT_SCREEN, ScreenHost


class ScreenHostTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.host = ScreenHost()
        self.a, self.b = QObject(), QObject()

    def tearDown(self):
        self.host.close()
        super().tearDown()

    def test_nothing_is_exposed_until_a_matching_screen_loads(self):
        self.host.expose("a", self.a, {"files"})
        self.assertEqual(self.host.exposed_names(), set())
        self.host.load_screen("files")
        self.assertEqual(self.host.exposed_names(), {"a"})

    def test_objects_are_withdrawn_when_the_screen_changes(self):
        self.host.expose("a", self.a, {"files"})
        self.host.expose("b", self.b, {"settings"})
        self.host.load_screen("files")
        self.assertEqual(self.host.exposed_names(), {"a"})
        self.host.load_screen("settings")
        self.assertEqual(self.host.exposed_names(), {"b"})
        self.host.load_screen(BOOT_SCREEN)
        self.assertEqual(self.host.exposed_names(), set())

    def test_one_object_can_serve_several_screens(self):
        self.host.expose("a", self.a, {"files", "settings"})
        for screen in ("files", "settings"):
            self.host.load_screen(screen)
            self.assertEqual(self.host.exposed_names(), {"a"})

    def test_exposing_for_the_screen_already_showing_takes_effect_at_once(self):
        self.host.load_screen("files")
        self.host.expose("a", self.a, {"files"})
        self.assertEqual(self.host.exposed_names(), {"a"})

    def test_the_web_channel_agrees_with_the_bookkeeping(self):
        self.host.expose("a", self.a, {"files"})
        self.host.expose("b", self.b, {"settings"})
        self.host.load_screen("files")
        self.assertEqual(set(self.host._channel.registeredObjects()), {"a"})


if __name__ == "__main__":
    unittest.main()

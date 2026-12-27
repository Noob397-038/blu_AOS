"""A TEST-key build comes set to OceanBlu's own test servers (bluaos/testchannel.py; Siam, 7 Nov: the ASUS's 1.2.33.7
had neither the update server nor the app server set). Names first; the office's last address where a name does not
resolve; nothing typed is changed; a build without the test key is left alone."""

import unittest
from types import SimpleNamespace

from bluaos import testchannel


class Store:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def get(self, key, default=None):
        return self.data.get(key, default)

    def put(self, key, value):
        self.data[key] = value
        return True


class TestChannelTests(unittest.TestCase):
    def test_a_test_build_comes_set_to_the_offices_test_servers(self):
        store = Store()
        self.assertEqual(testchannel.apply_defaults(store, SimpleNamespace(key="test")), ["updates.server", "apps.server"])
        self.assertEqual(store.data, {"updates.server": "http://blu.local:8471", "apps.server": "appserver.local:8480"})

    def test_what_the_admin_typed_is_kept_and_a_customers_build_gets_nothing(self):
        store = Store({"updates.server": "http://192.168.1.32:8470"})
        testchannel.apply_defaults(store, SimpleNamespace(key="test"))
        self.assertEqual(store.data["updates.server"], "http://192.168.1.32:8470")
        empty = Store()
        self.assertEqual(testchannel.apply_defaults(empty, SimpleNamespace(key="")), [])
        self.assertEqual(empty.data, {})

    def test_a_name_that_does_not_resolve_is_reached_at_its_last_address(self):
        self.assertEqual(testchannel.reachable_host("blu.local", resolver=lambda h: False), "192.168.1.31")
        self.assertEqual(testchannel.reachable_host("appserver.local", resolver=lambda h: False), "192.168.1.30")
        self.assertEqual(testchannel.reachable_host("appserver.local", resolver=lambda h: True), "appserver.local")
        self.assertEqual(testchannel.reachable_host("other.local", resolver=lambda h: False), "other.local")


class AppLibraryOnTheMachineTests(unittest.TestCase):
    def test_a_machine_that_can_install_apps_gets_the_app_library(self):
        # 1.2.31.7-1.2.33.7 handed the shell NoCatalogue on every machine: the App Library never showed (VM, 7 Nov).
        import tempfile
        from pathlib import Path
        from unittest import mock
        import bluaos.__main__ as entry
        from bluaos import appinstall
        from bluaos.library import NoCatalogue
        with mock.patch.object(appinstall, "APPS", Path(tempfile.mkdtemp())):
            self.assertIsNone(entry.machine()["library_source"])          # the shell makes its AppLibrarySource
        with mock.patch.object(appinstall, "APPS", Path("/nonexistent/bluaos/apps")):
            self.assertIsInstance(entry.machine()["library_source"], NoCatalogue)

"""Settings > Updates, the shell's side (bluaos/updates.py, SettingsBridge, screens/settings): what the page shows at
every step, what its buttons ask the updater, the update server's address, and the shell saying it is up. The updater is
the stand-in here (the real one is root's: tests/test_update.py)."""

import json
import tempfile
import unittest
from pathlib import Path

import qt_support
from bluaos import i18n, settings
from bluaos.bridge import SettingsBridge
from bluaos.preferences import Preferences
from bluaos.shell.screen_host import ScreenHost
from bluaos.timekeeper import TimeKeeper
from bluaos.updates import StubUpdateSource, SystemUpdateSource, UpdateService, mark_ready, normal_server

js = qt_support.eval_js


class ServiceTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.stub = StubUpdateSource(step_ms=5)
        self.service = UpdateService(self.stub)

    def test_the_update_server_is_an_address_on_the_local_network_written_plainly(self):
        self.assertEqual(normal_server(" 192.168.1.20 "), "http://192.168.1.20:8470")
        self.assertEqual(normal_server("blu.local:9000"), "http://blu.local:9000")
        for wrong in ("", "https://192.168.1.20", "http://me@192.168.1.20", "192.168.1.20/updates", "ftp://x"):
            self.assertIsNone(normal_server(wrong), wrong)
        self.assertEqual(self.service.set_server("nonsense here"), {"ok": False, "error": "server"})
        self.assertEqual(self.service.set_server("10.0.2.2"), {"ok": True, "server": "http://10.0.2.2:8470"})
        self.assertEqual(settings.get("updates.server"), "http://10.0.2.2:8470")

    def test_nothing_is_asked_without_a_server(self):
        self.assertEqual(self.service.check(), {"ok": False, "error": "no-server"})

    def test_check_install_and_ready_for_the_next_start(self):
        self.service.set_server("192.168.1.20")
        self.assertEqual(self.service.check(), {"ok": True})
        self.assertEqual(self.service.state()["job"]["offer"]["version"], "1.1.13.0")
        self.assertEqual(self.service.install("1.1.13.0"), {"ok": True})
        self.assertTrue(self.service.state()["busy"])
        self.assertEqual(self.service.check(), {"ok": False, "error": "busy"})      # one thing at a time
        self.assertTrue(qt_support.wait_until(lambda: (self.service.refresh(), self.service.state()["ready"])[1], 5000))
        self.assertEqual(self.service.state()["ready"], {"version": "1.1.13.0"})
        self.assertFalse(self.service.state()["busy"])

    def test_an_install_can_be_cancelled_and_a_version_must_look_like_one(self):
        self.service.set_server("192.168.1.20")
        self.service.check()
        self.assertEqual(self.service.install("../../etc"), {"ok": False, "error": "gone"})
        self.stub._timer.setInterval(100000)
        self.service.install("1.1.13.0")
        self.assertEqual(self.service.cancel(), {"ok": True})
        self.assertEqual(self.service.state()["job"]["result"], "cancelled")

    def test_the_machines_source_asks_in_one_file_and_reads_the_answer_from_another(self):
        folder = Path(tempfile.mkdtemp())
        source = SystemUpdateSource(folder / "request.json", folder / "status.json")
        self.assertEqual(source.status(), {})
        self.assertTrue(source.ask({"id": 3, "do": "check", "server": "http://10.0.2.2:8470"}))
        self.assertEqual(json.loads((folder / "request.json").read_text())["id"], 3)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["request.json"])      # written whole, then named
        (folder / "status.json").write_text(json.dumps({"slot": "b", "version": "1.1.13.0"}))
        self.assertEqual(source.status()["slot"], "b")
        service = UpdateService(source)
        settings.put("updates.server", "http://10.0.2.2:8470")
        service.check()
        self.assertEqual(json.loads((folder / "request.json").read_text())["id"], 4)       # after the last it asked

    def test_the_shell_says_it_is_up_only_where_the_machine_listens(self):
        folder = Path(tempfile.mkdtemp())
        self.assertFalse(mark_ready(folder / "no-such-folder" / "ready"))
        self.assertTrue(mark_ready(folder / "ready"))
        self.assertTrue((folder / "ready").read_text().strip())


class PageTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.keeper = TimeKeeper()
        self.keeper.set_timezone("UTC")
        self.prefs = Preferences()
        self.stub = StubUpdateSource(step_ms=100000)
        self.service = UpdateService(self.stub)
        self.bridge = SettingsBridge(self.keeper, self.prefs, None, updates=self.service)
        self.restarts = []
        self.bridge.updateRestartRequested.connect(lambda: self.restarts.append(1))
        self.host = ScreenHost()
        self.host.resize(1100, 760)
        self.host.expose("bluaos", self.bridge, {"settings"})
        self.host.show()
        self.host.load_screen("settings")
        self.page = self.host.page()
        self.assertTrue(qt_support.wait_until(lambda: js(self.page, "document.body?.dataset.ready === '1'")))
        self.q("document.querySelector('nav button[data-section=\"updates\"]').click()")

    def tearDown(self):
        self.host.close()
        super().tearDown()

    def q(self, expression: str):
        return js(self.page, expression)

    def text(self, element: str) -> str:
        return self.q(f"document.getElementById('{element}').textContent")

    def until(self, expression: str) -> bool:
        return qt_support.wait_until(lambda: self.q(expression), 5000)

    def test_with_no_server_it_says_where_updates_come_from_and_asks_for_the_address(self):
        """Siam types the address himself (the build laptop's changes with the network): an empty box, an example in it,
        no address built in or filled in by itself; the one saved is kept, shown as it was typed, and can be changed."""
        self.assertEqual(self.q("document.getElementById('upd-server').value"), "")
        self.assertEqual(self.q("document.getElementById('upd-server').placeholder"), "e.g. 192.168.1.33")
        self.assertEqual(settings.get("updates.server"), None)
        self.assertEqual(self.text("h-updates"), "Updates")
        self.assertEqual(self.text("upd-installed"), "Blu AOS 1.1.12.0")
        self.assertEqual(self.text("upd-title"), "No update server yet")
        self.assertTrue(self.q("document.getElementById('upd-go').hidden"))
        self.q("document.getElementById('upd-server').value = 'not a server/'; document.getElementById('upd-server-save').click()")
        self.assertTrue(self.until("document.getElementById('upd-server-error').textContent.length > 0"))
        self.q("document.getElementById('upd-server').value = '192.168.1.20'; document.getElementById('upd-server-save').click()")
        self.assertTrue(self.until("document.getElementById('upd-title').textContent === 'Check for a newer Blu AOS'"))
        self.assertEqual(settings.get("updates.server"), "http://192.168.1.20:8470")
        self.assertEqual(self.q("document.getElementById('upd-server').value"), "192.168.1.20")       # as it was typed
        self.q("document.getElementById('upd-server').value = '192.168.1.33'; document.getElementById('upd-server-save').click()")
        self.assertTrue(self.until("document.getElementById('upd-server').value === '192.168.1.33'"))
        self.assertEqual(settings.get("updates.server"), "http://192.168.1.33:8470")              # changed any time
        self.q("document.getElementById('upd-server').value = '192.168.1.33:9000'; document.getElementById('upd-server-save').click()")
        self.assertTrue(self.until("document.getElementById('upd-server').value === '192.168.1.33:9000'"))  # another port: shown

    def test_a_server_that_cannot_be_reached_is_named_and_what_to_check_is_said(self):
        self.service.set_server("192.168.1.33")
        self.stub._status["job"] = {"id": 1, "do": "check", "phase": "failed", "error": "unreachable"}
        self.service.refresh()
        self.assertTrue(self.until("document.getElementById('upd-title').textContent === 'Could not check for updates'"))
        self.assertEqual(self.text("upd-body"),
                         "Can't reach 192.168.1.33: check the address and that the update server is running.")

    def test_check_download_and_restart(self):
        self.service.set_server("192.168.1.20")
        self.q("document.getElementById('upd-go').click()")
        self.assertTrue(self.until("document.getElementById('upd-title').textContent === 'Blu AOS 1.1.13.0 is available'"))
        self.assertIn("1.8 GiB", self.text("upd-body"))
        self.q("document.getElementById('upd-go').click()")                             # Download and install
        self.assertTrue(self.until("document.getElementById('upd-title').textContent === 'Downloading Blu AOS 1.1.13.0'"))
        self.assertFalse(self.q("document.getElementById('upd-bar').hidden"))
        self.assertFalse(self.q("document.getElementById('upd-cancel').hidden"))
        for _ in range(8):
            self.stub._step()
        self.service.refresh()
        self.assertTrue(self.until("document.getElementById('upd-title').textContent === 'Blu AOS 1.1.13.0 is ready'"))
        self.assertEqual(self.text("upd-go"), "Restart now")
        self.q("document.getElementById('upd-go').click()")
        self.assertTrue(qt_support.wait_until(lambda: self.restarts == [1]))

    def test_a_refused_update_says_why_and_the_last_outcome_is_shown(self):
        self.service.set_server("192.168.1.20")
        self.stub._status["job"] = {"id": 1, "do": "install", "phase": "failed", "error": "signature"}
        self.stub._status["last"] = {"result": "fell-back", "version": "1.1.13.0", "back_on": "1.1.12.0"}
        self.service.refresh()
        self.assertTrue(self.until("document.getElementById('upd-title').textContent === 'The update was not installed'"))
        self.assertEqual(self.text("upd-body"), i18n.tr("settings.updates.error.signature", "en"))
        self.assertEqual(self.q("document.getElementById('upd-step').dataset.tone"), "warn")
        self.assertFalse(self.q("document.getElementById('upd-last').hidden"))
        self.assertIn("went back to 1.1.12.0", self.text("upd-last-text"))
        self.assertEqual(self.text("upd-last-badge"), "Went back")

    def test_bangla_with_its_own_digits(self):
        self.service.set_server("192.168.1.20")
        self.service.check()
        self.prefs.set_language("bn")
        self.assertTrue(self.until(f"document.getElementById('h-updates').textContent === {json.dumps(i18n.tr('settings.updates', 'bn'))}"))
        self.assertEqual(self.text("upd-installed"), "Blu AOS ১.১.১২.০")
        self.assertIn("১.১.১৩.০", self.text("upd-title"))


if __name__ == "__main__":
    unittest.main()

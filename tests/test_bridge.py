import json
import unittest

import qt_support
from bluaos import i18n, regions, theme
from bluaos.bridge import (
    ControlBridge, FilesBridge, LibraryBridge, SettingsBridge, SetupBridge, TasksBridge,
)
from bluaos.controls import CONTROLS, ControlsService
from bluaos.display import DisplayService
from bluaos.stubs.controls import StubControlsSource
from bluaos.stubs.display import StubDisplaySource
from bluaos.library import LibraryService
from bluaos.setup import SetupService
from bluaos.stubs.library import StubLibrarySource
from bluaos.stubs.setup import GiB, KEY_OK, StubSetupSource
from bluaos.control import ControlService
from bluaos.stubs.control import StubMachineSource
from bluaos.filesystem import DownloadSink, FileService
from bluaos.stubs.files import StubStorage, sample_home
from pathlib import Path
from bluaos.stubs.tasks import StubTaskSource
from bluaos.tasks import TaskService
import tempfile
from bluaos.preferences import ACCENT_PRESETS, Preferences
from bluaos.timekeeper import TimeKeeper


class BridgeTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.keeper = TimeKeeper()
        self.prefs = Preferences()
        self.bridge = SettingsBridge(self.keeper, self.prefs)
        self.announced = []
        self.bridge.stateChanged.connect(lambda payload: self.announced.append(json.loads(payload)))

    def test_state(self):
        state = json.loads(self.bridge.state())
        self.assertEqual(state["language"], "en")
        self.assertEqual(state["timezone"], self.keeper.tz_id)
        self.assertEqual(state["accent"], theme.DEFAULT_ACCENT)
        self.assertEqual(state["accents"], list(ACCENT_PRESETS))
        self.assertEqual([l["id"] for l in state["languages"]], ["en", "bn"])
        self.assertEqual(state["strings"]["title"], "Settings")

    def test_state_strings_follow_the_language(self):
        self.prefs.set_language("bn")
        self.assertEqual(json.loads(self.bridge.state())["strings"]["title"], i18n.tr("settings.title", "bn"))

    def test_zones_lists_every_timezone_with_a_label(self):
        zones = json.loads(self.bridge.zones())
        self.assertEqual(len(zones), len(regions.zones()))
        dhaka = next(z for z in zones if z["id"] == "Asia/Dhaka")
        self.assertIn("Dhaka", dhaka["label"])
        self.assertIn("UTC+06:00", dhaka["label"])

    def test_set_timezone_drives_the_keeper(self):
        self.assertTrue(self.bridge.setTimezone("Asia/Dhaka"))
        self.assertEqual(self.keeper.tz_id, "Asia/Dhaka")

    def test_set_timezone_rejects_junk(self):
        before = self.keeper.tz_id
        for bad in ("", "Mars/Olympus", "../../etc/passwd"):
            self.assertFalse(self.bridge.setTimezone(bad), bad)
        self.assertEqual(self.keeper.tz_id, before)

    def test_set_language_and_accent(self):
        self.assertTrue(self.bridge.setLanguage("bn"))
        self.assertFalse(self.bridge.setLanguage("fr"))
        self.assertTrue(self.bridge.setAccent("#ff6b8b"))
        self.assertFalse(self.bridge.setAccent("#000000"))
        self.assertEqual((self.prefs.language, self.prefs.accent), ("bn", "#FF6B8B"))

    def test_every_change_is_announced_with_fresh_state(self):
        self.bridge.setTimezone("Asia/Tokyo")
        self.bridge.setLanguage("bn")
        self.bridge.setAccent("#3DD68C")
        self.assertEqual(
            [(s["timezone"], s["language"], s["accent"]) for s in self.announced][-3:],
            [
                ("Asia/Tokyo", "en", theme.DEFAULT_ACCENT),
                ("Asia/Tokyo", "bn", theme.DEFAULT_ACCENT),
                ("Asia/Tokyo", "bn", "#3DD68C"),
            ],
        )

    def test_a_change_made_elsewhere_is_announced_too(self):
        self.keeper.set_timezone("Europe/Paris")  # e.g. from the calendar flyout
        self.assertEqual(self.announced[-1]["timezone"], "Europe/Paris")

    def test_about_is_json(self):
        info = json.loads(self.bridge.about())
        self.assertIn("version", info)


class FilesBridgeTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.keeper = TimeKeeper()
        self.prefs = Preferences()
        self.home = sample_home()
        self.storage = StubStorage(self.home)
        service = FileService(self.storage, DownloadSink(tempfile.mkdtemp()))
        self.bridge = FilesBridge(service, self.keeper, self.prefs)

    def test_state_has_strings_drives_places_and_the_reserved_area(self):
        state = json.loads(self.bridge.state())
        self.assertEqual(state["strings"]["title"], "File Manager")
        self.assertEqual([v["number"] for v in state["volumes"]], [1, 2, 3])
        self.assertEqual([p["id"] for p in state["places"]], ["home", "bin"])
        self.assertIn("installed", state["reserved"])
        self.assertEqual(state["timezone"], self.keeper.tz_id)

    def test_list_is_a_folder_of_the_real_area(self):
        listing = json.loads(self.bridge.list("home", "Documents"))
        self.assertEqual([e["name"] for e in listing["entries"]], ["Reports", "notes.txt"])
        self.assertEqual(json.loads(self.bridge.list("home", "../..")), {"ok": False, "error": "not_found"})

    def test_actions_return_json_results(self):
        self.assertEqual(json.loads(self.bridge.preview("home|Documents/notes.txt"))["kind"], "text")
        self.assertEqual(json.loads(self.bridge.preview("home|nothing.txt")), {"ok": False, "error": "not_found"})
        self.assertEqual(json.loads(self.bridge.rename("home|todo.md", "done.md"))["id"], "home|done.md")
        self.assertEqual(json.loads(self.bridge.remove("home|done.md", False))["error"], "confirmation_required")
        self.assertEqual(json.loads(self.bridge.remove("home|done.md", True)), {"ok": True, "binned": True})
        self.assertEqual(json.loads(self.bridge.restore("bin|done.md")), {"ok": True, "name": "done.md"})
        self.assertEqual(json.loads(self.bridge.emptyBin(False))["error"], "confirmation_required")
        self.assertEqual(json.loads(self.bridge.download("home|done.md"))["error"], "not_external")

    def test_storage_is_read_fresh_so_a_drive_plugged_in_shows_up(self):
        self.assertEqual(len(json.loads(self.bridge.storage())["places"]), 2)
        self.storage.plug_in(Path(tempfile.mkdtemp()))
        fresh = json.loads(self.bridge.storage())
        self.assertEqual([p["kind"] for p in fresh["places"]], ["home", "drive", "bin"])
        self.assertEqual([v["kind"] for v in fresh["volumes"]], ["computer", "own", "reserved", "usb"])

    def test_language_and_timezone_changes_are_announced(self):
        seen = []
        original = self.keeper.tz_id
        self.bridge.stateChanged.connect(lambda payload: seen.append(json.loads(payload)))
        self.prefs.set_language("bn")
        self.keeper.set_timezone("Asia/Tokyo")
        self.assertEqual([(s["language"], s["timezone"]) for s in seen], [("bn", original), ("bn", "Asia/Tokyo")])
        self.assertEqual(seen[0]["strings"]["title"], i18n.tr("files.title", "bn"))

    def test_the_bridge_offers_exactly_these_and_nothing_that_partitions_formats_or_writes_contents(self):
        own = {m for cls in (FilesBridge, FilesBridge.__mro__[1]) for m in vars(cls) if not m.startswith("_")}
        self.assertEqual(own, {"state_dict", "state", "stateChanged", "storage", "list", "preview", "download", "rename",
                               "remove", "restore", "emptyBin"})
        for name in own:
            for forbidden in ("write", "save", "put", "mkdir", "exec", "format", "partition", "mount", "resize", "wipe", "chmod"):
                self.assertNotIn(forbidden, name.lower())


class TasksBridgeTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.keeper = TimeKeeper()
        self.prefs = Preferences()
        self.bridge = TasksBridge(TaskService(StubTaskSource()), self.keeper, self.prefs)

    def test_state_strings(self):
        self.assertEqual(json.loads(self.bridge.state())["strings"]["title"], "Processes")

    def test_snapshot_and_actions(self):
        snap = json.loads(self.bridge.snapshot())
        self.assertEqual(snap["failed"], 2)
        self.assertTrue(snap["ready"])
        self.assertEqual(json.loads(self.bridge.stop("pid:201:1")), {"ok": True})
        self.assertEqual(json.loads(self.bridge.stop("pid:201:1"))["error"], "not_found")
        self.assertEqual(json.loads(self.bridge.stop("pid:100:1"))["error"], "protected")
        self.assertEqual(json.loads(self.bridge.disable("refresh")), {"ok": True})
        self.assertEqual(json.loads(self.bridge.enable("refresh")), {"ok": True})
        self.assertEqual(json.loads(self.bridge.restart("unit:cron.service")), {"ok": True})
        self.assertEqual(json.loads(self.bridge.restart("zzz"))["error"], "not_found")


class ControlBridgeTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.keeper = TimeKeeper()
        self.prefs = Preferences()
        tasks = TaskService(StubTaskSource())
        self.bridge = ControlBridge(ControlService(StubMachineSource(), tasks, "Me"), self.keeper, self.prefs)

    def test_state_strings(self):
        self.assertEqual(json.loads(self.bridge.state())["strings"]["title"], "System Information")

    def test_snapshot_has_every_section(self):
        snap = json.loads(self.bridge.snapshot())
        for key in ("device", "licence", "operations", "connections", "security", "backup", "updates", "audit"):
            self.assertIn(key, snap)

    def test_actions_return_json_results(self):
        self.assertEqual(json.loads(self.bridge.setAgentEnabled("mail", False)), {"ok": True})
        self.assertEqual(json.loads(self.bridge.setAgentEnabled("mail", False))["error"], "invalid_state")
        self.assertEqual(json.loads(self.bridge.setDepartmentEnabled("Finance", True)), {"ok": True})
        self.assertEqual(json.loads(self.bridge.setJobEnabled("refresh", False)), {"ok": True})
        self.assertEqual(json.loads(self.bridge.connect("whatsapp")), {"ok": True})
        self.assertEqual(json.loads(self.bridge.revoke("whatsapp")), {"ok": True})
        self.assertEqual(json.loads(self.bridge.runBackup()), {"ok": True})
        self.assertEqual(json.loads(self.bridge.applyUpdate("system")), {"ok": True})
        self.assertEqual(json.loads(self.bridge.rollbackUpdate("system")), {"ok": True})

    def test_a_backup_restore_through_the_bridge_still_needs_confirmation(self):
        self.assertEqual(json.loads(self.bridge.restoreBackup("b2", False))["error"], "confirmation_required")
        self.assertEqual(json.loads(self.bridge.restoreBackup("b2", True)), {"ok": True})


class SettingsConnectivityTests(qt_support.ConfigTestCase):
    """The Settings app's half of the quick controls, and of the screen's size."""

    def setUp(self):
        super().setUp()
        self.source = StubControlsSource()
        self.controls = ControlsService(self.source)
        self.screen = StubDisplaySource()
        self.bridge = SettingsBridge(TimeKeeper(), Preferences(), None, self.controls, DisplayService(self.screen))
        self.announced = []
        self.bridge.stateChanged.connect(lambda payload: self.announced.append(json.loads(payload)))

    def control(self, state, control_id):
        return next(c for c in state["connectivity"]["controls"] if c["id"] == control_id)

    def test_state_has_every_control_its_colour_and_the_lists_behind_them(self):
        state = self.bridge.state_dict()
        self.assertEqual([c["id"] for c in state["connectivity"]["controls"]], list(CONTROLS))
        self.assertEqual(set(state["tones"]), set(CONTROLS))
        for tone in state["tones"].values():
            self.assertRegex(tone, r"^#[0-9A-F]{6}$")
        self.assertEqual(len(set(state["tones"].values())), len(set(state["tones"].values())))
        for key in ("networks", "devices", "outputs", "roaming"):
            self.assertIn(key, state["connectivity"])
        self.assertEqual(state["display"]["current"], "1920 × 1080")

    def test_a_bridge_with_no_machine_behind_it_still_works(self):
        bare = SettingsBridge(TimeKeeper(), Preferences())
        state = bare.state_dict()
        self.assertIsNone(state["connectivity"])
        self.assertIsNone(state["display"])
        self.assertEqual(json.loads(bare.setControl("wifi", False)), {"ok": False, "error": "unavailable"})
        self.assertEqual(json.loads(bare.setResolution("1280x720")), {"ok": False, "error": "fixed"})

    def test_switching_a_control_reaches_the_machine_and_is_announced(self):
        self.assertEqual(json.loads(self.bridge.setControl("bluetooth", False)), {"ok": True})
        self.assertIn(("set_on", "bluetooth", False), self.source.calls)
        self.assertFalse(self.control(self.announced[-1], "bluetooth")["on"])

    def test_a_change_made_in_quick_settings_shows_up_here(self):
        self.controls.toggle("airplane")                  # not through the bridge at all
        self.assertTrue(self.control(self.announced[-1], "airplane")["on"])
        self.assertFalse(self.control(self.announced[-1], "wifi")["on"])

    def test_levels(self):
        self.assertTrue(json.loads(self.bridge.setLevel("sound", 0.3))["ok"])
        self.assertAlmostEqual(self.control(self.announced[-1], "sound")["level"], 0.3)
        self.assertEqual(json.loads(self.bridge.setLevel("wifi", 0.3))["error"], "no_level")

    def test_networks_devices_outputs_and_roaming(self):
        self.assertEqual(json.loads(self.bridge.joinNetwork("upstairs", ""))["error"], "password_required")
        self.assertTrue(json.loads(self.bridge.joinNetwork("guest", ""))["ok"])
        self.assertEqual(self.control(self.announced[-1], "wifi")["detail"], "Blu Guest")
        self.assertTrue(json.loads(self.bridge.setDevice("buds", True))["ok"])
        self.assertTrue(json.loads(self.bridge.chooseOutput("jack"))["ok"])
        self.assertTrue(json.loads(self.bridge.setRoaming(True))["ok"])
        latest = self.announced[-1]["connectivity"]
        self.assertTrue(latest["roaming"])
        self.assertEqual([o["id"] for o in latest["outputs"] if o["active"]], ["jack"])

    def test_refusals_come_back_as_results_and_announce_nothing(self):
        self.assertEqual(json.loads(self.bridge.setControl("nfc", True))["error"], "unknown_control")
        self.assertEqual(self.announced, [])

    def test_the_resolution_is_set_on_the_screen_and_announced(self):
        self.assertEqual(json.loads(self.bridge.setResolution("1600x900")), {"ok": True, "size": "1600x900"})
        self.assertEqual(self.screen.current(), (1600, 900))
        self.assertEqual(self.announced[-1]["display"]["current"], "1600 × 900")
        self.assertEqual(json.loads(self.bridge.setResolution("640x480"))["error"], "not_offered")

    def test_a_section_asked_for_is_announced_and_handed_over_once(self):
        asked = []
        self.bridge.sectionRequested.connect(asked.append)
        self.assertEqual(self.bridge.takeSection(), "")
        self.bridge.request_section("sound")
        self.assertEqual(asked, ["sound"])
        self.assertEqual(self.bridge.takeSection(), "sound")
        self.assertEqual(self.bridge.takeSection(), "")

    def test_the_shell_can_say_something_changed_outside(self):
        self.bridge.announce()
        self.assertEqual(len(self.announced), 1)


class LibraryBridgeTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.source = StubLibrarySource()
        self.bridge = LibraryBridge(LibraryService(self.source), TimeKeeper(), Preferences())

    def test_state_strings(self):
        self.assertEqual(json.loads(self.bridge.state())["strings"]["title"], "App Library")

    def test_snapshot(self):
        snap = json.loads(self.bridge.snapshot())
        self.assertTrue(snap["online"])
        self.assertEqual(snap["updates_available"], 1)

    def test_actions_return_json_results(self):
        self.assertEqual(json.loads(self.bridge.install("copy", False)), {"ok": True})
        self.assertEqual(json.loads(self.bridge.install("books", False))["error"], "confirmation_required")
        self.assertEqual(json.loads(self.bridge.install("books", True)), {"ok": True})
        self.assertEqual(json.loads(self.bridge.install("scraper", True))["error"], "unsigned")
        self.assertEqual(json.loads(self.bridge.update("mail")), {"ok": True})
        self.assertEqual(json.loads(self.bridge.rollback("mail")), {"ok": True})
        self.assertTrue(json.loads(self.bridge.updateAll())["ok"])
        self.assertTrue(json.loads(self.bridge.rollbackAll())["ok"])
        self.assertTrue(json.loads(self.bridge.remove("copy"))["ok"])

    def test_offline_comes_through_as_a_result_not_an_exception(self):
        self.source.set_online(False)
        self.assertEqual(json.loads(self.bridge.install("copy", False))["error"], "offline")
        self.assertFalse(json.loads(self.bridge.snapshot())["online"])


class SetupBridgeTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.keeper = TimeKeeper()
        self.keeper.set_timezone("UTC")
        self.prefs = Preferences()
        self.source = StubSetupSource(memory_total=16 * GiB)
        self.service = SetupService(self.source)
        self.bridge = SetupBridge(self.service, self.keeper, self.prefs)
        self.done = []
        self.bridge.completed.connect(lambda: self.done.append(True))

    def test_state_has_the_languages_and_strings(self):
        state = json.loads(self.bridge.state())
        self.assertEqual([l["id"] for l in state["languages"]], ["en", "bn"])
        self.assertEqual(state["strings"]["title"], "Set up Blu AOS")

    def test_set_region_applies_both_and_confirms_the_step(self):
        self.assertEqual(json.loads(self.bridge.setRegion("bn", "Asia/Dhaka")), {"ok": True})
        self.assertEqual((self.prefs.language, self.keeper.tz_id), ("bn", "Asia/Dhaka"))
        self.assertTrue(json.loads(self.bridge.snapshot())["steps"][0]["done"])

    def test_a_bad_value_changes_nothing_not_even_the_good_one(self):
        self.assertEqual(json.loads(self.bridge.setRegion("bn", "Mars/Olympus"))["error"], "invalid_timezone")
        self.assertEqual((self.prefs.language, self.keeper.tz_id), ("en", "UTC"))
        self.assertEqual(json.loads(self.bridge.setRegion("fr", "Asia/Dhaka"))["error"], "invalid_language")
        self.assertEqual((self.prefs.language, self.keeper.tz_id), ("en", "UTC"))
        self.assertFalse(json.loads(self.bridge.snapshot())["steps"][0]["done"])

    def test_zones_are_offered(self):
        ids = {z["id"] for z in json.loads(self.bridge.zones())}
        self.assertIn("Asia/Dhaka", ids)

    def test_slots_reach_the_service(self):
        self.bridge.setRegion("en", "UTC")
        self.assertEqual(json.loads(self.bridge.next())["current"], "network")
        self.assertEqual(json.loads(self.bridge.joinNetwork("cafe", "")), {"ok": True})
        self.assertEqual(json.loads(self.bridge.activate(KEY_OK))["plan"], "Blu AOS Solo")
        self.assertEqual(json.loads(self.bridge.setCompany("Acme", "")), {"ok": True})
        self.assertEqual(json.loads(self.bridge.createOwner("Sam", "correct horse battery", "correct horse battery")), {"ok": True})
        self.assertEqual(json.loads(self.bridge.recordPhrase(0))["accepted"], 1)
        self.assertEqual(json.loads(self.bridge.restartVoice()), {"ok": True})
        self.assertEqual(json.loads(self.bridge.skipVoice())["error"], "microphone_present")
        self.assertEqual(json.loads(self.bridge.chooseModel("default"))["preset"], "quality")  # largest that fits 16 GiB
        self.assertEqual(json.loads(self.bridge.connect("slack")), {"ok": True})
        self.assertEqual(json.loads(self.bridge.chooseBackup("usb-ro"))["error"], "not_writable")
        self.assertEqual(json.loads(self.bridge.back())["current"], "language")

    def test_finishing_is_announced_only_when_it_worked(self):
        self.assertEqual(json.loads(self.bridge.finish())["error"], "step_incomplete")
        self.assertEqual(self.done, [])
        s = self.service
        s.confirm("language"); s.join_network("cafe"); s.activate(KEY_OK); s.set_company("Acme")
        s.create_owner("Sam", "correct horse battery", "correct horse battery")
        for i in range(3):
            s.record_phrase(i)
        s.choose_model("default"); s.choose_backup("usb")
        self.assertEqual(json.loads(self.bridge.finish()), {"ok": True})
        self.assertEqual(self.done, [True])

    def test_nothing_secret_crosses_back(self):
        self.bridge.joinNetwork("cafe", "")
        self.bridge.activate(KEY_OK)
        self.bridge.createOwner("Sam", "correct horse battery", "correct horse battery")
        everything = self.bridge.snapshot() + self.bridge.state()
        self.assertNotIn("correct horse", everything)
        self.assertNotIn(KEY_OK, everything)


if __name__ == "__main__":
    unittest.main()

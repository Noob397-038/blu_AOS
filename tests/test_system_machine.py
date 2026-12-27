"""The rest of the real machine: the Control Panel's figures, the alerts the machine raises about
itself, first-boot setup, and the parts that have no service behind them yet and so show nothing.

As in the other test_system_* files, the machine is a scripted one: its tools answer from a script
and its /proc and /sys are folders (tests/machine.py). Nothing here touches this computer.
"""

import hashlib
import inspect
import json
import os
import stat
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import qt_support
from app_screen import ScreenTestCase
from machine import Tools, tree
from bluaos import __main__ as entry, i18n, library
from bluaos.battery import Battery
from bluaos.bridge import ControlBridge, SetupBridge
from bluaos.browser import BrowserService, MemoryVault, NoPolicy
from bluaos.control import SECTIONS, ControlService
from bluaos.controls import SIGN_IN_ADDRESS, Network as Radio
from bluaos.library import LibraryService, NoCatalogue
from bluaos.notifications import Notification, NotificationService
from bluaos.setup import SetupService
from bluaos.shell.window import ShellWindow
from bluaos.stubs.control import StubMachineSource
from bluaos.stubs.power import StubPowerSource
from bluaos.stubs.tasks import StubTaskSource
from bluaos.system.alerts import SystemNotificationSource
from bluaos.system.machine import SystemMachineSource, memory_used, read_temperature, read_uptime
from bluaos.system.run import Result
from bluaos.system.setup import SystemSetupSource, has_route
from bluaos.tasks import TaskService

GiB = 1024 ** 3
NOW = datetime(2026, 10, 10, 12, 0, tzinfo=timezone.utc)


class FakeBattery:
    def __init__(self, **facts):
        self.now = Battery(**facts)

    def battery(self) -> Battery:
        return self.now


class Disk:
    """Stands where os.statvfs does: a file system of `size` bytes with `free` of them free."""

    def __init__(self, size: int, free: int):
        self.f_frsize, self.f_blocks, self.f_bavail, self.f_bfree = 4096, size // 4096, free // 4096, free // 4096


# --- the Control Panel's machine -------------------------------------------------------------------------

class MachineSourceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="bluaos-machine-"))
        tree(self.root, {
            "proc/uptime": "93784.12 180000.00\n",
            "proc/meminfo": "MemTotal:        8000000 kB\nMemFree:         1000000 kB\nMemAvailable:    6000000 kB\n",
            "thermal/thermal_zone0/temp": "41000\n", "thermal/thermal_zone1/temp": "56500\n",
        })
        self.source = SystemMachineSource(disk=self.root, proc=self.root / "proc", thermal=self.root / "thermal")

    def test_the_device_figures_are_read_from_the_machine(self):
        device = self.source.device()
        self.assertEqual(device.uptime_seconds, 93784)
        self.assertEqual(device.memory_used, 2000000 * 1024)
        self.assertEqual(device.temperature_c, 56.5)                  # the hottest of them
        usage = os.statvfs(self.root)
        self.assertEqual(device.disk_total, usage.f_blocks * usage.f_frsize)
        self.assertGreater(device.memory_total, 0)

    def test_they_are_read_afresh_each_time(self):
        (self.root / "proc/uptime").write_text("93800.00 1.0\n")
        self.assertEqual(self.source.device().uptime_seconds, 93800)

    def test_no_product_number_is_made_up(self):
        self.assertEqual(self.source.device().product_number, "")

    def test_a_machine_that_tells_nothing_gives_nothing_and_does_not_fail(self):
        empty = SystemMachineSource(disk="/nowhere/at/all", proc="/nowhere/proc", thermal="/nowhere/thermal")
        device = empty.device()
        self.assertEqual((device.disk_total, device.disk_used, device.memory_used, device.uptime_seconds), (0, 0, 0, 0))
        self.assertIsNone(device.temperature_c)
        self.assertEqual(read_uptime("/nowhere"), 0)
        self.assertEqual(memory_used("/nowhere"), 0)
        self.assertIsNone(read_temperature("/nowhere"))

    def test_only_the_device_and_its_parts_have_anything_real_behind_them(self):
        self.assertEqual(self.source.sections(), ("device", "parts"))
        self.assertEqual((self.source.agents(), self.source.departments(), self.source.connections(),
                          self.source.updates(), self.source.audit()), ([], [], [], [], []))
        self.assertEqual(self.source.backup().records, ())
        self.assertEqual(self.source.security().tamper_events, ())
        self.assertEqual(self.source.licence().entitlements, ())

    def test_the_service_shows_the_device_and_its_parts_and_asks_for_no_attention(self):
        snapshot = ControlService(self.source, TaskService(StubTaskSource()), "Owner").snapshot()
        self.assertEqual(snapshot["sections"], ["device", "parts"])
        self.assertEqual(snapshot["attention"], 0)                    # an absent licence tab is not something to look at
        self.assertEqual(snapshot["connections"], [])
        self.assertEqual(snapshot["operations"]["departments"], [])

    def test_what_is_not_there_cannot_be_changed(self):
        service = ControlService(self.source, TaskService(StubTaskSource()), "Owner")
        for result in (service.set_agent_enabled("mail", False), service.connect("slack"), service.revoke("slack"),
                       service.apply_update("system"), service.restore_backup("b1", confirm=True)):
            self.assertFalse(result["ok"])

    def test_a_source_that_does_not_say_has_every_section(self):
        snapshot = ControlService(StubMachineSource(), TaskService(StubTaskSource()), "Owner").snapshot()
        self.assertEqual(snapshot["sections"], list(SECTIONS))
        self.assertGreater(snapshot["attention"], 0)


class RealControlScreenTests(ScreenTestCase):
    SCREEN = "control_panel"

    def make_bridge(self):
        root = Path(tempfile.mkdtemp(prefix="bluaos-machine-"))
        tree(root, {"proc/uptime": "7200.0 1.0\n", "proc/meminfo": "MemTotal: 4000000 kB\nMemAvailable: 1000000 kB\n"})
        source = SystemMachineSource(disk=root, proc=root / "proc", thermal=root / "thermal")
        self.service = ControlService(source, TaskService(StubTaskSource()), "Owner")
        return "control", ControlBridge(self.service, self.keeper, self.prefs)

    def test_the_device_and_its_parts_are_the_only_tabs(self):
        self.assertFalse(self.q("document.getElementById('tabs').hidden"))
        self.assertEqual(self.texts("#tabs button"), ["Device", "Parts"])
        self.assertEqual(self.q("[...document.querySelectorAll('section.on')].map(s => s.id)"), ["device"])

    def test_the_parts_tab_lists_this_machines_own_parts(self):
        """The real bluaos.parts on the real /sys of the machine running the tests."""
        self.click('[data-tab="parts"]')
        self.assertTrue(self.until("document.querySelector('section.on').id === 'parts'"))
        from bluaos import parts
        real = parts.snapshot()["parts"]
        if real:
            self.assertTrue(self.until(f"document.querySelectorAll('#parts-list [data-part]').length === {len(real)}"))
        else:
            self.assertTrue(self.until("document.getElementById('parts-list').textContent.length > 0"))

    def test_the_figures_are_the_machines_and_no_product_number_is_shown(self):
        machine = self.q("[...document.querySelectorAll('[data-card=machine] .spec-item')].map(e => e.dataset.key)")
        self.assertNotIn("product", machine)                                     # a machine that was issued none
        self.assertIn("2", self.q("document.querySelector('[data-card=machine] [data-key=uptime] b').textContent"))
        self.assertIsNone(self.q("document.querySelector('[data-card=processor] [data-key=temperature]')"))   # no sensor: not shown

    def test_nothing_invented_is_anywhere_on_the_page(self):
        shown = self.q("document.body.innerText")
        for word in ("Mail agent", "Slack", "Blu AOS Solo", "example.com", "STUB", "Needs attention: 1"):
            self.assertNotIn(word, shown)


# --- what the machine has to say about itself ----------------------------------------------------------------

class SignInAlertTests(unittest.TestCase):
    """A Wi-Fi network that wants signing in to is said, with the way to its page."""

    def setUp(self):
        self.held = [""]
        patcher = mock.patch("bluaos.system.alerts.os.statvfs", lambda _path: Disk(100 * GiB, 60 * GiB))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.source = SystemNotificationSource(None, home="/home/someone", runner=Tools({"systemctl list-units": ""}),
                                               tools=lambda _tool: True, background=False,
                                               area=lambda: {"installed": True, "protected": True}, clock=lambda: NOW,
                                               sign_in=lambda: self.held[0], blockers=lambda: [])

    def test_nothing_is_said_while_the_network_lets_things_through(self):
        self.assertEqual(self.source.items(), [])

    def test_it_is_said_with_the_networks_name_and_opens_its_page_in_the_browser(self):
        self.held[0] = "Hotel Guest"
        (alert,) = self.source.items()
        self.assertEqual((alert.id, alert.source, alert.title), ("sign_in", "system", "Sign in to Hotel Guest"))
        self.assertIn("sign in", alert.body)
        self.assertEqual((alert.target, alert.address), ("browser", SIGN_IN_ADDRESS))
        acted = NotificationService(self.source).act("sign_in", "open")
        self.assertEqual(acted, {"ok": True, "action": "open", "screen": "browser", "address": SIGN_IN_ADDRESS})

    def test_it_goes_when_someone_has_signed_in_and_is_news_again_on_the_next_such_network(self):
        self.held[0] = "Hotel Guest"
        NotificationService(self.source).act("sign_in", "open")
        self.assertTrue(self.source.items()[0].cleared)
        self.held[0] = ""
        self.assertEqual(self.source.items(), [])
        self.held[0] = "Corner Cafe"
        self.assertFalse(self.source.items()[0].cleared)
        self.assertEqual(self.source.items()[0].title, "Sign in to Corner Cafe")

    def test_it_is_said_in_bengali_too(self):
        self.held[0] = "Hotel Guest"
        self.source.language = lambda: "bn"
        self.assertEqual(self.source.items()[0].title, "Hotel Guest-এ সাইন ইন করুন")

    def test_a_source_that_cannot_say_breaks_nothing(self):
        def broken():
            raise OSError("no bus")
        self.source._sign_in = broken
        self.assertEqual(self.source.items(), [])

    def test_an_ordinary_alert_opens_no_address(self):
        self.assertIsNone(Notification("x", "system", "t", "b", NOW, target="files").address)


class AlertsTests(unittest.TestCase):
    def setUp(self):
        self.tools = Tools({"systemctl list-units": ""})
        self.battery = FakeBattery(present=True, level=0.80, charging=False, on_mains=False)   # 0..1, as UPower's
        self.area = {"installed": True, "protected": True}
        self.disk = Disk(100 * GiB, 60 * GiB)
        self.clock = [NOW]
        patcher = mock.patch("bluaos.system.alerts.os.statvfs", lambda _path: self.disk)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.source = SystemNotificationSource(self.battery, home="/home/someone", runner=self.tools, tools=self.tools.have,
                                               background=False, area=lambda: self.area, clock=lambda: self.clock[0],
                                               blockers=lambda: [])
        self.service = NotificationService(self.source)

    def ids(self) -> list[str]:
        return sorted(row["id"] for row in self.service.snapshot()["items"])

    def test_a_machine_with_nothing_wrong_has_nothing_to_say(self):
        self.assertEqual(self.service.snapshot()["items"], [])
        self.assertEqual(self.service.summary(), {"count": 0, "security": 0})

    def test_storage_nearly_full_is_said_with_the_real_figures_and_opens_files(self):
        self.disk = Disk(100 * GiB, 4 * GiB)
        row = self.service.snapshot()["items"][0]
        self.assertEqual((row["id"], row["source"], row["target"], row["actions"]), ("storage", "system", "files", ["open"]))
        self.assertEqual(row["title"], "Storage is nearly full")
        self.assertIn("4.0 GiB free of 100 GiB", row["body"])

    def test_a_low_battery_is_said_only_while_running_on_it(self):
        self.battery.now = Battery(present=True, level=0.09, charging=False, on_mains=False)
        row = self.service.snapshot()["items"][0]
        self.assertEqual((row["id"], row["title"], row["actions"]), ("battery", "Battery is low", ["acknowledge"]))
        self.assertIn("9%", row["body"])
        self.battery.now = Battery(present=True, level=0.09, charging=True, on_mains=True)
        self.assertEqual(self.ids(), [])
        self.battery.now = Battery()                                   # a desktop: no battery at all
        self.assertEqual(self.ids(), [])

    def test_a_failed_service_is_named_and_opens_task_manager(self):
        self.tools.answers["systemctl list-units"] = "cups.service loaded failed failed CUPS Scheduler\nfoo.mount loaded failed failed x\n"
        self.source._failed.poke()
        row = self.service.snapshot()["items"][0]
        self.assertEqual((row["id"], row["source"], row["target"]), ("service:cups.service", "tasks", "task_manager"))
        self.assertEqual(row["title"], "cups has failed")
        self.assertIn(("systemctl", "list-units", "--type=service", "--state=failed", "--no-legend", "--plain", "--no-pager"),
                      self.tools.calls)

    def test_an_unprotected_system_space_is_a_security_event(self):
        self.area = {"installed": True, "protected": False}
        self.assertEqual(self.service.summary(), {"count": 1, "security": 1})
        self.assertEqual(self.service.snapshot()["items"][0]["title"], "Blu AOS system space is not protected")
        self.area = {"installed": False, "protected": False}           # a development copy has no such space: nothing to say
        self.assertEqual(self.ids(), [])

    def test_one_that_was_dealt_with_stays_away_until_it_happens_again(self):
        self.disk = Disk(100 * GiB, 4 * GiB)
        self.assertTrue(self.service.act("storage", "open")["ok"])
        self.assertEqual(self.ids(), [])                               # still full, but it has been seen to
        self.disk = Disk(100 * GiB, 50 * GiB)
        self.assertEqual(self.ids(), [])
        self.disk = Disk(100 * GiB, 3 * GiB)
        self.assertEqual(self.ids(), ["storage"])                      # full again: news again

    def test_it_is_dated_from_when_it_was_first_seen(self):
        self.disk = Disk(100 * GiB, 4 * GiB)
        first = self.service.snapshot()["items"][0]["when"]
        self.clock[0] = NOW + timedelta(hours=3)
        self.assertEqual(self.service.snapshot()["items"][0]["when"], first)
        self.assertEqual(first, NOW.isoformat())

    def test_it_is_said_in_the_shells_language(self):
        self.disk = Disk(100 * GiB, 4 * GiB)
        self.source.language = lambda: "bn"
        self.assertEqual(self.service.snapshot()["items"][0]["title"], i18n.tr("alert.storage.title", "bn"))

    def test_a_machine_that_answers_nothing_raises_nothing_and_does_not_fail(self):
        def broken(_path):
            raise OSError("gone")

        class NoAnswer:
            def battery(self):
                raise RuntimeError("no such thing")

        def no_area():
            raise OSError("gone")

        with mock.patch("bluaos.system.alerts.os.statvfs", broken):
            source = SystemNotificationSource(NoAnswer(), runner=Tools(), tools=lambda _tool: False, background=False, area=no_area,
                                              blockers=lambda: [])
            self.assertEqual(source.items(), [])
            failing = Tools({"systemctl list-units": Result(False, err="Failed to connect to bus")})
            source = SystemNotificationSource(None, runner=failing, tools=failing.have, background=False, area=no_area,
                                              blockers=lambda: [])
            self.assertEqual(source.items(), [])

    def test_every_alert_has_its_words_in_both_languages(self):
        for kind in ("storage", "battery", "service", "reserved"):
            for part in ("title", "body"):
                for language in ("en", "bn"):
                    self.assertNotEqual(i18n.tr(f"alert.{kind}.{part}", language), f"alert.{kind}.{part}")


# --- first-boot setup on a real machine ------------------------------------------------------------------------

class Radios:
    """Stands where the machine's quick controls do, for the one thing setup asks of them."""

    def __init__(self):
        self.found = [Radio("Office", "Office", 0.82, secured=True), Radio("Guest", "Guest", 0.4, secured=False)]
        self.state = {"network": "", "error": ""}
        self.asked: list[tuple] = []

    def networks(self):
        return self.found

    def join(self, network_id, password):
        self.asked.append((network_id, password))
        self.state = {"network": network_id, "error": ""}

    def joining(self):
        return dict(self.state)


class SetupSourceTests(qt_support.ConfigTestCase):
    ROUTED = "Iface\tDestination\tGateway\tFlags\nenp3s0\t00000000\t0102A8C0\t0003\t0\t0\t100\t00000000\nenp3s0\t0002A8C0\t00000000\t0001\n"
    ALONE = "Iface\tDestination\tGateway\tFlags\nenp3s0\t0002A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\n"

    def setUp(self):
        super().setUp()
        self.folder = Path(tempfile.mkdtemp(prefix="bluaos-setup-"))
        self.routes = self.folder / "route"
        self.routes.write_text(self.ALONE)
        self.radios = Radios()
        self.source = SystemSetupSource(self.radios, folder=self.folder / "config", routes=self.routes)
        self.service = SetupService(self.source)

    def steps(self) -> list[str]:
        return [s["id"] for s in self.service.snapshot()["steps"]]

    def test_only_the_steps_with_something_real_to_do_are_offered(self):
        self.assertEqual(self.steps(), ["language", "network", "company", "owner", "accounts", "tour"])
        self.assertEqual(sorted(self.service.snapshot()["data"]), ["company", "network", "owner"])

    def test_being_online_is_having_a_way_out_of_the_local_network(self):
        self.assertFalse(has_route(self.routes))
        self.routes.write_text(self.ROUTED)
        self.assertTrue(has_route(self.routes))
        self.assertFalse(has_route(self.folder / "missing"))
        self.routes.write_text("Iface\tDestination\nnonsense\n\x00\x01")
        self.assertFalse(has_route(self.routes))

    def test_the_networks_are_the_ones_the_radio_finds(self):
        networks = self.service.snapshot()["data"]["network"]["networks"]
        self.assertEqual(networks, [{"id": "Office", "name": "Office", "secured": True, "signal": 82},
                                    {"id": "Guest", "name": "Guest", "secured": False, "signal": 40}])

    def test_a_machine_already_on_a_network_has_nothing_to_do_on_that_step(self):
        self.routes.write_text(self.ROUTED)
        snapshot = self.service.snapshot()
        self.assertTrue(snapshot["data"]["network"]["online"])
        self.assertTrue(next(s for s in snapshot["steps"] if s["id"] == "network")["done"])

    def test_joining_is_started_and_the_step_is_done_when_the_machine_is_on(self):
        self.service.confirm("language"), self.service.next()
        result = self.service.join_network("Office", "the password")
        self.assertEqual(result, {"ok": True, "pending": True})
        self.assertEqual(self.radios.asked, [("Office", "the password")])
        self.assertTrue(self.service.snapshot()["data"]["network"]["joining"])
        self.assertFalse(self.service.next()["ok"])                    # not until it is really on
        self.radios.state = {"network": "", "error": ""}
        self.routes.write_text(self.ROUTED)
        network = self.service.snapshot()["data"]["network"]
        self.assertEqual((network["joining"], network["outcome"], network["error"]), (False, "online", None))
        self.assertTrue(self.service.next()["ok"])

    def test_a_wrong_password_is_said_and_the_step_is_not_done(self):
        self.service.join_network("Office", "not it")
        self.radios.state = {"network": "", "error": "wrong_password"}
        network = self.service.snapshot()["data"]["network"]
        self.assertEqual((network["joining"], network["error"], network["outcome"]), (False, "wrong_password", None))
        self.assertFalse(next(s for s in self.service.snapshot()["steps"] if s["id"] == "network")["done"])
        self.service.join_network("Office", "second try")
        self.assertIsNone(self.service.snapshot()["data"]["network"]["error"])

    def test_no_radio_at_all_leaves_an_empty_list_and_a_way_on(self):
        service = SetupService(SystemSetupSource(None, folder=self.folder / "config", routes=self.routes))
        self.assertEqual(service.snapshot()["data"]["network"]["networks"], [])
        self.assertEqual(service.join_network("Office", "x")["error"], "not_found")
        self.assertTrue(service.continue_offline()["ok"])

    def test_the_company_and_its_logo_are_really_kept(self):
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        self.source.save_company("Acme Trading", png, "image/png")
        kept = json.loads((self.folder / "config/company.json").read_text())
        self.assertEqual(kept, {"name": "Acme Trading", "logo": "company-logo.png"})
        self.assertEqual((self.folder / "config/company-logo.png").read_bytes(), png)

    def test_the_owners_passphrase_is_kept_only_as_a_salted_hash_for_this_account_alone(self):
        self.source.create_owner("Farida", "correct horse battery")
        file = self.folder / "config/owner.json"
        self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o600)
        text = file.read_text()
        self.assertNotIn("correct horse", text)
        kept = json.loads(text)
        again = hashlib.scrypt(b"correct horse battery", salt=bytes.fromhex(kept["salt"]), n=kept["n"], r=kept["r"], p=kept["p"], dklen=32)
        self.assertEqual(again.hex(), kept["hash"])
        self.source.create_owner("Farida", "correct horse battery")
        self.assertNotEqual(json.loads(file.read_text())["salt"], kept["salt"])        # a new salt every time

    def test_the_owners_passphrase_is_the_device_password_and_can_only_be_checked(self):
        self.assertFalse(self.source.has_owner())                     # before setup there is nobody to lock for
        self.assertFalse(self.source.check_owner("correct horse battery"))
        self.source.create_owner("Farida", "correct horse battery")
        self.assertTrue(self.source.has_owner())
        self.assertTrue(self.source.check_owner("correct horse battery"))
        for wrong in ("correct horse batter", "Correct horse battery", "", "correct horse battery "):
            self.assertFalse(self.source.check_owner(wrong), wrong)

    def test_a_damaged_owner_record_opens_nothing_and_is_no_owner(self):
        self.source.create_owner("Farida", "correct horse battery")
        file = self.folder / "config/owner.json"
        for damaged in ("", "{not json", json.dumps({"name": "Farida"}), json.dumps({"salt": "zz", "hash": "zz", "n": 2, "r": 8, "p": 1})):
            file.write_text(damaged)
            self.assertFalse(self.source.check_owner("correct horse battery"), damaged)
            # 1.2.31.7's VM test: an empty owner.json left by a shutdown locked a machine nobody could open.
            self.assertFalse(self.source.has_owner(), damaged)
        self.source.create_owner("Farida", "correct horse battery")              # setup makes it again
        self.assertTrue(self.source.has_owner() and self.source.check_owner("correct horse battery"))

    def test_setup_records_are_on_the_disk_before_setup_goes_on(self):
        flushed = []
        real = os.fsync
        with mock.patch("bluaos.settings.os.fsync", side_effect=lambda fd: (flushed.append(os.fstat(fd).st_mode), real(fd))):
            self.source.create_owner("Farida", "correct horse battery")
        self.assertEqual([stat.S_ISREG(m) for m in flushed], [True, False])     # the file, then its folder
        self.assertEqual(sorted(p.name for p in (self.folder / "config").iterdir()), ["owner.json"])   # nothing left over

    def test_it_can_be_walked_from_the_first_step_to_the_last(self):
        self.routes.write_text(self.ROUTED)
        self.service.confirm("language")
        self.assertEqual(self.service.next()["current"], "network")
        self.assertEqual(self.service.next()["current"], "company")
        self.assertTrue(self.service.set_company("Acme Trading")["ok"])
        self.assertEqual(self.service.next()["current"], "owner")
        self.assertTrue(self.service.create_owner("Farida", "correct horse battery", "correct horse battery")["ok"])
        self.assertEqual(self.service.next()["current"], "accounts")
        self.assertEqual(self.service.next()["current"], "tour")               # Blu's accounts may be passed by
        self.assertEqual(self.service.next()["error"], "last_step")
        self.assertTrue(self.service.snapshot()["can_finish"])
        self.assertTrue(self.service.finish()["ok"])

    def test_a_folder_that_cannot_be_written_is_said_not_crashed_on(self):
        blocked = self.folder / "file"
        blocked.write_text("in the way")
        service = SetupService(SystemSetupSource(self.radios, folder=blocked / "under", routes=self.routes))
        self.assertEqual(service.set_company("Acme Trading")["error"], "not_saved")


class RealSetupScreenTests(ScreenTestCase):
    SCREEN = "setup"

    def make_bridge(self):
        self.folder = Path(tempfile.mkdtemp(prefix="bluaos-setup-"))
        (self.folder / "route").write_text(SetupSourceTests.ALONE)
        self.radios = Radios()
        self.service = SetupService(SystemSetupSource(self.radios, folder=self.folder / "config", routes=self.folder / "route"))
        return "setup", SetupBridge(self.service, self.keeper, self.prefs)

    def test_the_rail_has_the_six_real_steps_and_counts_them(self):
        self.assertEqual(self.q("[...document.querySelectorAll('#rail li')].map(e => e.dataset.step)"),
                         ["language", "network", "company", "owner", "accounts", "tour"])
        self.assertIn("1 / 6", self.text("progress"))

    def test_joining_a_network_waits_for_the_machine_and_then_moves_on(self):
        self.click("#next")
        self.assertTrue(self.until("document.getElementById('step').dataset.step === 'network'"))
        self.assertEqual(self.texts("#step .opt strong"), ["Office", "Guest"])
        self.q("document.getElementById('pw-Office').value = 'the password'")
        self.click('#step .opt[data-network="Office"] button[data-action="join"]')
        self.assertTrue(self.until("document.getElementById('network-joining') !== null"))
        self.assertEqual(self.radios.asked, [("Office", "the password")])
        self.assertTrue(self.q("document.getElementById('next').disabled"))
        self.radios.state = {"network": "", "error": ""}
        (self.folder / "route").write_text(SetupSourceTests.ROUTED)
        self.assertTrue(self.until("document.getElementById('network-online') !== null"))
        self.assertFalse(self.q("document.getElementById('next').disabled"))

    def test_a_refused_password_is_said_and_what_was_typed_is_still_there(self):
        self.click("#next")
        self.assertTrue(self.until("document.getElementById('step').dataset.step === 'network'"))
        self.q("document.getElementById('pw-Office').value = 'not it'")
        self.click('#step .opt[data-network="Office"] button[data-action="join"]')
        self.assertTrue(self.until("document.getElementById('network-joining') !== null"))
        self.radios.state = {"network": "", "error": "wrong_password"}
        self.assertTrue(self.until(f"document.getElementById('status').textContent === {i18n.tr('setup.error.wrong_password', 'en')!r}"))
        self.assertEqual(self.q("document.getElementById('pw-Office').value"), "not it")
        self.assertIsNone(self.q("document.getElementById('network-joining')"))


# --- what has no service behind it yet ---------------------------------------------------------------------------

class NothingInventedTests(unittest.TestCase):
    def test_no_catalogue_means_no_library_to_offer(self):
        service = LibraryService(NoCatalogue())
        self.assertFalse(service.available())
        snapshot = service.snapshot()
        self.assertFalse(snapshot["online"])
        self.assertEqual(snapshot.get("installed", []), [])
        self.assertFalse(service.install("mail")["ok"])

    def test_a_catalogue_that_does_not_say_is_there(self):
        from bluaos.stubs.library import StubLibrarySource
        self.assertTrue(LibraryService(StubLibrarySource()).available())

    def test_no_policy_blocks_nothing_and_logins_last_for_the_session(self):
        self.assertEqual(NoPolicy().rules(), [])
        vault = MemoryVault()
        browser = BrowserService(NoPolicy(), vault)
        self.assertIsNone(browser.check("https://facebook.com/"))                # nothing stands in the way
        vault.store("https://example.org", "me", "secret")
        self.assertEqual(vault.reveal("https://example.org", "me"), "secret")
        self.assertEqual(MemoryVault().entries(), [])                 # a new session starts with none

    def test_the_shell_is_handed_the_real_machine_for_every_part_and_no_stand_in(self):
        source = inspect.getsource(entry.machine)
        self.assertNotIn("stubs", source)
        self.assertNotIn("Stub", source)
        wanted = [name for name in inspect.signature(ShellWindow.__init__).parameters if name.endswith("_source")]
        handed_in_main = {"power_source", "display_source"}           # these two depend on how it was started
        for name in wanted:
            if name not in handed_in_main:
                self.assertIn(f'"{name}"', source, name)

    def test_only_the_developer_switch_ever_swaps_the_machine_for_a_stand_in(self):
        main = inspect.getsource(entry.main)
        self.assertEqual(main.count("Stub"), 1)
        self.assertIn("StubPowerSource() if args.dev else SystemPowerSource()", main)

    def test_nothing_invented_is_in_the_code_the_shell_runs(self):
        repo = Path(entry.__file__).resolve().parent.parent
        invented = ("Amina", "Rahim", "example.com", "BLU-0000", "Corner Caf", "Budget 2026", "BLAOS-SOLO0", "blu-team")
        files = [p for p in (repo / "bluaos").rglob("*.py") if "stubs" not in p.parts] + list((repo / "screens").rglob("*.html"))
        for file in files:
            text = file.read_text()
            for word in invented:
                self.assertFalse(word in text, f"{file.relative_to(repo)}: {word}")


class ShellWithoutACatalogueTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        from bluaos import settings
        from bluaos.setup import COMPLETE_SETTING
        settings.put(COMPLETE_SETTING, True)
        self.window = ShellWindow(power_source=StubPowerSource(), library_source=NoCatalogue())
        self.window.resize(1280, 800)
        self.window.show()
        qt_support.settle(200)

    def tearDown(self):
        self.window.leave()
        super().tearDown()

    def test_the_app_library_is_not_in_the_sidebar_and_cannot_be_opened(self):
        shown = [tile.entry.id for tile in self.window.sidebar.tiles]
        self.assertEqual(sorted(shown), ["browser", "control_panel", "files", "meet", "music", "organization", "performance",
                                         "rnd", "security", "settings", "task_manager", "voice"])
        self.window.launch("library")
        qt_support.settle(100)
        self.assertEqual(self.window.windows.open_apps(), [])


if __name__ == "__main__":
    unittest.main()

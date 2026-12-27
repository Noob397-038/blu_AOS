"""The System Info web screen (the Control Panel that was), end to end."""

import unittest
from datetime import datetime, timezone

import qt_support
from app_screen import ScreenTestCase
from bluaos import i18n
from bluaos.bridge import ControlBridge
from bluaos.control import ControlService
from bluaos.stubs.control import StubMachineSource
from bluaos.stubs.tasks import StubTaskSource
from bluaos.tasks import TaskService

NOW = datetime(2026, 10, 10, 12, 0, tzinfo=timezone.utc)
# What the machine says of itself (bluaos.hardware, as ShellWindow.machine_facts() hands it on), and what it is doing.
FACTS = {"device": {"vendor": "Lenovo", "model": "ideapad 330S-14IKB", "kind": "laptop"}, "name": "desk-7",
         "processor": {"model": "Intel Core i3-7020U @ 2.30GHz", "cores": 2, "threads": 4, "ghz": 2.3, "temperature": 55.0},
         "graphics": [{"vendor": "Intel", "name": "HD Graphics 620", "driver": "i915", "separate": False, "memory": None, "busy": None}],
         "memory": {"total": 4 * 2**30, "available": 2 * 2**30, "used": 2 * 2**30, "swap": None},
         "storage": {"model": "ST1000LM035-1RK1", "total": 100 * 2**30, "used": 25 * 2**30, "free": 75 * 2**30},
         "network": {"connected": True, "adapter": "wlp1s0", "kind": "wifi", "speed": None},
         "heat": [{"kind": "cpu", "celsius": 55}, {"kind": "chipset", "celsius": 46}],
         "display": {"resolution": "1366 × 768", "screens": 1, "refresh": 60, "scale": 100, "names": []}}
# What bluaos.parts says of blu2-like parts: one working, one Wi-Fi without its firmware, one waiting for the key.
PARTS = {"secure_boot": True, "counts": {}, "parts": [
    {"bus": "pci", "slot": "0000:01:00.0", "kind": "graphics", "name": "AD107 [GeForce RTX 4060]", "maker": "NVIDIA Corporation",
     "id": "10de:2882", "driver": "nvidia", "chosen": "nvidia (open)", "state": "working", "detail": "", "main_screen": True},
    {"bus": "pci", "slot": "0000:02:00.0", "kind": "wifi", "name": "Wi-Fi 6E AX210", "maker": "Intel Corporation",
     "id": "8086:2725", "driver": "iwlwifi", "state": "no-function", "detail": "", "main_screen": False},
    {"bus": "pci", "slot": "0000:03:00.0", "kind": "wifi", "name": "BCM4360", "maker": "Broadcom", "id": "14e4:43a0",
     "driver": "", "state": "needs-key", "detail": "", "main_screen": False}]}
LIVE = {"now": {"cpu": 0.14, "net_down": 2048, "net_up": 512}, "ghz": 1.4, "gpu": None}


class ControlScreenTests(ScreenTestCase):
    SCREEN = "control_panel"

    def make_bridge(self):
        self.source = StubMachineSource(now=NOW)
        self.tasks = TaskService(StubTaskSource(now=lambda: NOW))
        self.service = ControlService(self.source, self.tasks, "Me", now=lambda: NOW)
        return "control", ControlBridge(self.service, self.keeper, self.prefs, facts=lambda: FACTS, live=lambda: LIVE,
                                        parts=lambda: PARTS)

    def open_tab(self, name):
        self.click(f'[data-tab="{name}"]')
        self.assertTrue(self.until(f"document.querySelector('section.on').id === '{name}'"))

    def wait(self, predicate):
        self.assertTrue(qt_support.wait_until(predicate), "condition never became true")

    # --- structure ---------------------------------------------------------

    def test_has_exactly_the_nine_machine_sections_in_order(self):
        tabs = self.q("[...document.querySelectorAll('#tabs button')].map(b => b.dataset.tab)")
        self.assertEqual(tabs, ["device", "parts", "licence", "operations", "connections", "security", "backup", "updates", "audit"])

    def test_the_parts_tab_shows_each_part_its_driver_and_whether_it_works(self):
        self.open_tab("parts")
        self.assertTrue(self.until("document.querySelectorAll('#parts-list [data-part]').length === 3"))
        states = self.q("[...document.querySelectorAll('#parts-list [data-part]')].map(e => e.dataset.state)")
        self.assertEqual(states, ["working", "no-function", "needs-key"])
        text = self.q("document.getElementById('parts-list').innerText")
        self.assertIn("nvidia (open)", text)
        self.assertIn(i18n.tr("control.parts.state.no-function", "en"), text)
        self.assertEqual(self.q("[...document.querySelectorAll('.parts-kind')].map(e => e.textContent)"), ["Graphics", "Wi-Fi"])
        self.assertIn("1 of 3 parts working", self.q("document.getElementById('parts-head').innerText"))

    def test_nothing_about_people_seats_or_departments_of_staff(self):
        text = self.q("document.body.innerText").lower()
        for word in ("seat", "staff", "people"):
            self.assertNotIn(word, text)
        self.assertEqual(self.q("document.querySelectorAll('[data-tab=people], [data-tab=seats]').length"), 0)

    def test_header_counts_what_needs_attention(self):
        self.assertTrue(self.q("document.getElementById('attention').classList.contains('on')"))
        self.assertEqual(self.q("document.getElementById('attention').textContent"),
                         f"{i18n.tr('control.attention', 'en')}: 2")

    # --- device / licence --------------------------------------------------

    def fact(self, card: str, key: str):
        return self.q(f"document.querySelector('[data-card={card}] [data-key={key}] b')?.textContent ?? null")

    def test_the_device_tab_is_the_machine_at_a_glance(self):
        cards = self.q("[...document.querySelectorAll('#device .card')].map(c => c.dataset.card)")
        self.assertEqual(cards, ["machine", "processor", "graphics", "memory", "storage", "network", "display", "health", "heat", "about"])
        self.assertEqual(self.q("document.querySelector('[data-card=machine] h2').textContent"), "Lenovo ideapad 330S-14IKB")
        self.assertEqual(self.fact("machine", "product"), "BLU-0000-STUB")
        self.assertEqual(self.fact("about", "version"), __import__("bluaos").__version__)
        self.assertEqual(self.fact("processor", "cores"), "2 cores, 4 threads")
        self.assertEqual(self.fact("processor", "utilization"), "14%")
        self.assertEqual(self.fact("processor", "clock"), "1.4 GHz")                  # now, not the label's
        self.assertEqual(self.fact("graphics", "type"), "Built into the processor")
        self.assertEqual(self.fact("network", "down"), "2.0 KiB/s")
        self.assertEqual(self.q("[...document.querySelectorAll('[data-card=health] .unit')].map(u => u.dataset.ring)"),
                         ["cpu", "ram", "disk"])                                          # no GPU reading: no GPU ring
        self.assertNotIn("sample", self.q("document.body.innerText").lower())

    def test_what_the_machine_does_not_have_is_not_shown(self):
        self.assertIsNone(self.fact("graphics", "gmemory"))                              # no memory of its own
        self.assertIsNone(self.fact("graphics", "utilization"))
        self.assertIsNone(self.fact("memory", "swap"))
        self.assertIsNone(self.fact("network", "link"))

    def test_a_missing_temperature_sensor_is_left_out(self):
        from dataclasses import replace
        FACTS["processor"]["temperature"] = None
        self.addCleanup(FACTS["processor"].__setitem__, "temperature", 55.0)
        self.source._device = replace(self.source._device, temperature_c=None)
        self.q("readMachine().then(() => refresh(true)).then(() => 0)")
        self.wait(lambda: self.fact("processor", "temperature") is None)

    def test_copy_info_puts_the_page_into_words(self):
        text = self.q("summary()")
        self.assertIn("Processor\n  Model: Intel Core i3-7020U @ 2.30GHz", text)
        self.assertIn("Device Health\n  CPU: 14%", text)

    def test_licence_shows_status_and_what_is_paid_for(self):
        self.open_tab("licence")
        self.assertEqual(self.q("document.getElementById('licence-status').textContent"),
                         i18n.tr("control.licence.status.active", "en"))
        self.assertEqual(self.q("document.querySelectorAll('#entitlements [data-included=true]').length"), 6)
        self.assertEqual(self.q("document.querySelectorAll('#entitlements [data-included=false]').length"), 1)

    # --- operations --------------------------------------------------------

    def test_agents_are_grouped_by_department_with_enable_and_disable(self):
        self.open_tab("operations")
        self.assertEqual(self.q("[...document.querySelectorAll('[data-department]')].map(d => d.dataset.department)"),
                         ["Communications", "Marketing", "Finance"])
        self.click('[data-agent="mail"] [data-action="disable-agent"]')
        self.wait(lambda: not next(a for a in self.source.agents() if a.id == "mail").enabled)
        self.assertTrue(self.until("document.querySelector('[data-agent=mail]').dataset.enabled === 'false'"))
        self.click('[data-agent="mail"] [data-action="enable-agent"]')
        self.wait(lambda: next(a for a in self.source.agents() if a.id == "mail").enabled)

    def test_disabling_a_department_greys_its_agents(self):
        self.open_tab("operations")
        self.click('[data-department="Marketing"] [data-action="disable-department"]')
        self.assertTrue(self.until("document.querySelector('[data-agent=meta]').dataset.active === 'false'"))
        self.assertEqual(self.q("document.querySelector('[data-agent=meta]').dataset.enabled"), "true")

    def test_scheduled_jobs_can_be_enabled_and_disabled(self):
        self.open_tab("operations")
        self.assertEqual(self.q("document.querySelectorAll('#jobs [data-job]').length"), 4)
        self.click('#jobs [data-job="refresh"] [data-action="disable-job"]')
        self.assertTrue(self.until("document.querySelector('#jobs [data-job=refresh]').dataset.enabled === 'false'"))

    # --- connections -------------------------------------------------------

    def test_connect_and_revoke(self):
        self.open_tab("connections")
        self.assertEqual(self.texts("#connections-list .name")[0].split("\n")[0][:5], "Slack")
        self.click('[data-connection="whatsapp"] [data-action="connect"]')
        self.assertTrue(self.until("document.querySelector('[data-connection=whatsapp]').dataset.status === 'connected'"))
        self.click('[data-connection="whatsapp"] [data-action="revoke"]')
        self.assertTrue(self.until("document.querySelector('[data-connection=whatsapp]').dataset.status === 'disconnected'"))

    def test_an_errored_connection_is_marked(self):
        self.open_tab("connections")
        self.assertEqual(self.q("document.querySelector('[data-connection=meta]').dataset.status"), "error")
        self.assertEqual(self.q("document.querySelectorAll('[data-connection=meta] .badge.danger').length"), 1)

    # --- security ----------------------------------------------------------

    def test_security_shows_the_lock_and_tamper_events(self):
        self.open_tab("security")
        self.assertEqual(self.q("document.getElementById('device-lock').textContent"),
                         i18n.tr("control.security.lock.locked", "en"))
        self.assertEqual(self.q("document.querySelectorAll('#tamper [data-id]').length"), 1)
        self.assertIn("Chassis intrusion", self.q("document.getElementById('tamper').textContent"))

    # --- backup ------------------------------------------------------------

    def test_backup_status_and_run_now(self):
        self.open_tab("backup")
        self.assertEqual(self.q("document.querySelectorAll('#backup-box tbody tr').length"), 3)
        self.click('[data-action="run-backup"]')
        self.assertTrue(self.until("document.querySelectorAll('#backup-box tbody tr').length === 4"))

    def test_run_now_is_disabled_while_a_backup_runs(self):
        self.open_tab("backup")
        self.source.set_backup_running(True)
        self.q("refresh().then(() => 0)")
        self.assertTrue(self.until("document.querySelector('[data-action=run-backup]').disabled"))
        self.assertEqual(self.q("document.querySelectorAll('[data-action=restore-backup]').length"), 0)

    def test_restore_asks_first_and_only_a_confirmed_one_goes_ahead(self):
        self.open_tab("backup")
        self.click('tr[data-id="b2"] [data-action="restore-backup"]')
        self.assertTrue(self.until("document.getElementById('scrim').classList.contains('on')"))
        self.assertEqual(self.q("document.getElementById('confirm-text').textContent"),
                         i18n.tr("control.backup.confirm", "en"))
        self.click("#confirm-cancel")
        self.assertFalse([e for e in self.source.audit() if e.kind == "backup.restore"])
        self.click('tr[data-id="b2"] [data-action="restore-backup"]')
        self.click("#confirm-ok")
        self.wait(lambda: any(e.kind == "backup.restore" for e in self.source.audit()))

    def test_a_failed_backup_cannot_be_restored_and_says_why(self):
        self.open_tab("backup")
        self.assertEqual(self.q("document.querySelectorAll('tr[data-id=b3] [data-action=restore-backup]').length"), 0)
        self.assertIn("Destination full", self.q("document.querySelector('tr[data-id=b3]').textContent"))

    # --- updates -----------------------------------------------------------

    def test_updates_apply_and_roll_back(self):
        self.open_tab("updates")
        self.assertEqual(self.q("document.querySelectorAll('#updates-list tbody tr').length"), 3)
        self.assertEqual(self.q("document.querySelectorAll('tr[data-id=slack] button').length"), 0)   # up to date
        self.click('tr[data-id="system"] [data-action="apply"]')
        self.assertTrue(self.until("document.querySelector('tr[data-id=system] [data-action=rollback]') !== null"))
        self.click('tr[data-id="system"] [data-action="rollback"]')
        self.assertTrue(self.until("document.querySelector('tr[data-id=system] [data-action=apply]') !== null"))

    # --- audit -------------------------------------------------------------

    def test_audit_lists_who_what_when_with_restore_inside_seven_days(self):
        self.open_tab("audit")
        rows = self.q("[...document.querySelectorAll('#audit-list tbody tr')].map(r => [r.dataset.id, r.dataset.restorable])")
        self.assertEqual(rows, [["a6", "false"], ["a5", "true"], ["a4", "false"], ["a3", "true"], ["a2", "false"], ["a1", "false"]])
        self.assertIn("Mail agent", self.q("document.querySelector('tr[data-id=a4]').textContent"))

    def test_restore_from_the_audit_trail(self):
        self.open_tab("audit")
        self.click('tr[data-id="a5"] [data-action="restore"]')
        self.wait(lambda: next(d for d in self.source.departments() if d.name == "Finance").enabled)
        self.assertTrue(self.until("document.querySelector('tr[data-id=a5]').dataset.restorable === 'false'"))
        self.assertEqual(self.q("document.querySelectorAll('tr[data-id=a5] [data-action=restore]').length"), 0)

    def test_old_and_irreversible_entries_have_no_restore_button(self):
        self.open_tab("audit")
        for ident in ("a1", "a2", "a4", "a6"):
            self.assertEqual(self.q(f"document.querySelectorAll('tr[data-id={ident}] [data-action=restore]').length"), 0, ident)

    # --- language ----------------------------------------------------------

    def test_bangla(self):
        self.prefs.set_language("bn")
        bn = i18n.catalog("control.", "bn")
        self.assertTrue(self.until("document.documentElement.lang === 'bn'"))
        self.assertEqual(self.q("document.getElementById('title').textContent"), bn["title"])
        self.assertEqual(self.texts("#tabs button"),
                         [bn[f"tab.{k}"] for k in ("device", "parts", "licence", "operations", "connections", "security", "backup", "updates", "audit")])


if __name__ == "__main__":
    unittest.main()

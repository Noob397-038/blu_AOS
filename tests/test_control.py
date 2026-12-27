"""Control Panel service: the machine's state, and the rules on changing it."""

import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import qt_support  # noqa: F401
from bluaos import control
from bluaos.control import ControlService
from bluaos.stubs.control import StubMachineSource, read_temperature, read_uptime
from bluaos.stubs.tasks import StubTaskSource
from bluaos.tasks import TaskService

NOW = datetime(2026, 10, 10, 12, 0, tzinfo=timezone.utc)


def build(now=NOW):
    source = StubMachineSource(now=NOW)
    tasks = TaskService(StubTaskSource(now=lambda: NOW))
    return source, tasks, ControlService(source, tasks, "Me", now=lambda: now)


def newest_audit(source):
    return max(source.audit(), key=lambda e: (e.when, e.id))


def audit_row(service, entry_id):
    return next(a for a in service.snapshot()["audit"] if a["id"] == entry_id)


class NoPeopleTests(unittest.TestCase):
    """This is a solo-user build: nothing about people, seats, departments of staff or roles."""

    def test_the_snapshot_has_only_machine_sections(self):
        _, _, service = build()
        self.assertEqual(set(service.snapshot()),
                         {"ok", "sections", "device", "licence", "operations", "connections", "security", "backup",
                          "updates", "audit", "restore_days", "attention"})

    def test_there_is_no_people_seats_or_role_vocabulary_left(self):
        for module in (control, __import__("bluaos.stubs.control", fromlist=["x"])):
            text = Path(module.__file__).read_text().lower()
            for word in ("seat", "staff", "role", "is_admin"):
                self.assertNotIn(word, text, f"{word} in {module.__name__}")
        self.assertFalse((Path(control.__file__).parent / "admin.py").exists())
        self.assertFalse((Path(control.__file__).parent / "stubs" / "admin.py").exists())


class DeviceTests(unittest.TestCase):
    def test_device_has_disk_memory_uptime_temperature_version_and_product_number(self):
        _, _, service = build()
        d = service.snapshot()["device"]
        for key in ("disk_total", "disk_used", "memory_total", "memory_used", "uptime_seconds",
                    "temperature_c", "version", "product_number"):
            self.assertIn(key, d)
        self.assertGreater(d["disk_total"], 0)
        self.assertEqual(d["version"], __import__("bluaos").__version__)
        self.assertTrue(d["product_number"])

    def test_temperature_is_the_hottest_zone(self):
        root = Path(tempfile.mkdtemp())
        for n, milli in enumerate((41000, 57500, 49000)):
            (root / f"thermal_zone{n}").mkdir()
            (root / f"thermal_zone{n}" / "temp").write_text(f"{milli}\n")
        self.assertEqual(read_temperature(root), 57.5)

    def test_no_sensor_is_none_not_zero(self):
        self.assertIsNone(read_temperature(tempfile.mkdtemp()))
        self.assertIsNone(read_temperature("/nonexistent"))

    def test_nonsense_readings_are_ignored(self):
        root = Path(tempfile.mkdtemp())
        (root / "thermal_zone0").mkdir()
        (root / "thermal_zone0" / "temp").write_text("garbage")
        (root / "thermal_zone1").mkdir()
        (root / "thermal_zone1" / "temp").write_text("999000")
        self.assertIsNone(read_temperature(root))

    def test_uptime(self):
        path = Path(tempfile.mkdtemp()) / "uptime"
        path.write_text("12345.67 54321.00\n")
        self.assertEqual(read_uptime(path), 12345)
        self.assertEqual(read_uptime("/nonexistent"), 0)


class LicenceTests(unittest.TestCase):
    def test_status_plan_and_what_is_paid_for(self):
        _, _, service = build()
        licence = service.snapshot()["licence"]
        self.assertEqual((licence["status"], licence["plan"]), ("active", "Blu AOS Solo"))
        included = {e["name"]: e["included"] for e in licence["entitlements"]}
        self.assertTrue(included["Mail agent"])
        self.assertFalse(included["WhatsApp agent"])

    def test_an_inactive_licence_needs_attention(self):
        source, _, service = build()
        before = service.snapshot()["attention"]
        source._licence = replace(source._licence, status="expired")
        self.assertEqual(service.snapshot()["attention"], before + 1)


class OperationsTests(unittest.TestCase):
    def setUp(self):
        self.source, self.tasks, self.service = build()

    def ops(self):
        return self.service.snapshot()["operations"]

    def agent(self, ident):
        return next(a for d in self.ops()["departments"] for a in d["agents"] if a["id"] == ident)

    def test_departments_hold_their_agents(self):
        depts = {d["name"]: [a["id"] for a in d["agents"]] for d in self.ops()["departments"]}
        self.assertEqual(depts, {"Communications": ["mail", "slack", "whatsapp"], "Marketing": ["meta"], "Finance": ["books"]})

    def test_an_agent_is_active_only_if_it_and_its_department_are_enabled(self):
        self.assertTrue(self.agent("mail")["active"])
        self.assertFalse(self.agent("whatsapp")["active"])      # itself disabled
        self.assertEqual((self.agent("books")["enabled"], self.agent("books")["active"]), (True, False))  # department off

    def test_disable_and_enable_an_agent(self):
        self.assertEqual(self.service.set_agent_enabled("mail", False), {"ok": True})
        self.assertFalse(self.agent("mail")["enabled"])
        self.assertEqual(self.service.set_agent_enabled("mail", True), {"ok": True})
        self.assertTrue(self.agent("mail")["active"])

    def test_disabling_a_department_switches_off_its_agents_without_losing_their_setting(self):
        self.service.set_department_enabled("Communications", False)
        self.assertFalse(self.agent("mail")["active"])
        self.assertTrue(self.agent("mail")["enabled"])          # remembered
        self.service.set_department_enabled("Communications", True)
        self.assertTrue(self.agent("mail")["active"])

    def test_scheduled_jobs_are_the_task_managers_jobs(self):
        self.assertEqual([j["id"] for j in self.ops()["jobs"]], [j["id"] for j in self.tasks.snapshot()["scheduled"]])

    def test_a_job_toggled_here_changes_in_the_task_manager(self):
        self.assertEqual(self.service.set_job_enabled("refresh", False), {"ok": True})
        job = next(j for j in self.tasks.snapshot()["scheduled"] if j["id"] == "refresh")
        self.assertFalse(job["enabled"])

    def test_invalid_changes(self):
        self.assertEqual(self.service.set_agent_enabled("mail", True)["error"], "invalid_state")
        self.assertEqual(self.service.set_agent_enabled("nope", True)["error"], "not_found")
        self.assertEqual(self.service.set_department_enabled("Finance", False)["error"], "invalid_state")
        self.assertEqual(self.service.set_department_enabled("Nope", True)["error"], "not_found")
        self.assertEqual(self.service.set_job_enabled("nope", True)["error"], "not_found")
        self.assertEqual(self.service.set_job_enabled("refresh", True)["error"], "invalid_state")


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        self.source, _, self.service = build()

    def status(self, ident):
        return next(c for c in self.service.snapshot()["connections"] if c["id"] == ident)

    def test_lists_slack_mail_meta_and_whatsapp(self):
        names = [c["name"] for c in self.service.snapshot()["connections"]]
        self.assertEqual(names, ["Slack", "Mail", "Meta", "WhatsApp"])

    def test_connect_and_revoke(self):
        self.assertEqual(self.service.connect("whatsapp"), {"ok": True})
        self.assertEqual(self.status("whatsapp")["status"], "connected")
        self.assertEqual(self.service.revoke("whatsapp"), {"ok": True})
        self.assertEqual((self.status("whatsapp")["status"], self.status("whatsapp")["account"]), ("disconnected", None))

    def test_a_connection_in_error_can_be_reconnected_or_revoked(self):
        self.assertEqual(self.status("meta")["status"], "error")
        self.assertTrue(self.service.connect("meta")["ok"])
        self.assertTrue(self.service.revoke("meta")["ok"])

    def test_state_checks(self):
        self.assertEqual(self.service.connect("slack")["error"], "invalid_state")
        self.assertEqual(self.service.revoke("whatsapp")["error"], "invalid_state")
        self.assertEqual(self.service.revoke("nope")["error"], "not_found")

    def test_a_revoke_can_never_be_restored(self):
        self.service.revoke("slack")
        entry = newest_audit(self.source)
        self.assertEqual(entry.kind, "connection.revoke")
        self.assertIsNone(entry.undo)
        self.assertEqual(self.service.restore(entry.id), {"ok": False, "error": "irreversible"})
        self.assertEqual(self.status("slack")["status"], "disconnected")


class SecurityTests(unittest.TestCase):
    def test_device_lock_and_tamper_events(self):
        _, _, service = build()
        security = service.snapshot()["security"]
        self.assertEqual(security["device_lock"], "locked")
        self.assertEqual(security["tamper_events"][0]["kind"], "case_open")

    def test_tamper_events_are_counted_as_needing_attention(self):
        source, _, service = build()
        count = service.snapshot()["attention"]
        source._security = replace(source._security, tamper_events=())
        self.assertEqual(service.snapshot()["attention"], count - 1)


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.source, _, self.service = build()

    def test_status_and_history_newest_first(self):
        backup = self.service.snapshot()["backup"]
        self.assertEqual([r["id"] for r in backup["records"]], ["b3", "b2", "b1"])
        self.assertEqual(backup["destination"], "External storage")
        self.assertFalse(backup["running"])

    def test_only_good_backups_can_be_restored(self):
        rows = {r["id"]: r for r in self.service.snapshot()["backup"]["records"]}
        self.assertFalse(rows["b3"]["restorable"])   # failed
        self.assertTrue(rows["b2"]["restorable"])

    def test_a_failed_latest_backup_needs_attention(self):
        before = self.service.snapshot()["attention"]
        self.assertEqual(self.service.run_backup(), {"ok": True})  # the stub's new backup succeeds
        self.assertEqual(self.service.snapshot()["attention"], before - 1)

    def test_run_now(self):
        self.assertEqual(self.service.run_backup(), {"ok": True})
        self.assertEqual(len(self.service.snapshot()["backup"]["records"]), 4)
        self.assertEqual(newest_audit(self.source).kind, "backup.run")

    def test_cannot_start_two_at_once(self):
        self.source.set_backup_running(True)
        self.assertEqual(self.service.run_backup(), {"ok": False, "error": "busy"})
        self.assertEqual(len(self.source.backup().records), 3)

    def test_nothing_is_restorable_while_one_runs(self):
        self.source.set_backup_running(True)
        self.assertEqual(self.service.restore_backup("b2", True), {"ok": False, "error": "busy"})
        self.assertFalse(any(r["restorable"] for r in self.service.snapshot()["backup"]["records"]))

    def test_restore_needs_explicit_confirmation(self):
        self.assertEqual(self.service.restore_backup("b2"), {"ok": False, "error": "confirmation_required"})
        self.assertEqual(self.service.restore_backup("b2", False), {"ok": False, "error": "confirmation_required"})
        self.assertEqual(self.service.restore_backup("b2", "yes"), {"ok": False, "error": "confirmation_required"})
        self.assertFalse([e for e in self.source.audit() if e.kind == "backup.restore"])

    def test_confirmed_restore_is_audited_and_not_undoable(self):
        self.assertEqual(self.service.restore_backup("b2", True), {"ok": True})
        entry = newest_audit(self.source)
        self.assertEqual((entry.kind, entry.subject), ("backup.restore", "b2"))
        self.assertIsNone(entry.undo)

    def test_restore_refusals(self):
        self.assertEqual(self.service.restore_backup("b3", True)["error"], "invalid_state")
        self.assertEqual(self.service.restore_backup("zzz", True)["error"], "not_found")


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.source, _, self.service = build()

    def row(self, ident):
        return next(u for u in self.service.snapshot()["updates"] if u["id"] == ident)

    def test_system_and_agent_updates_are_listed(self):
        kinds = {u["id"]: u["kind"] for u in self.service.snapshot()["updates"]}
        self.assertEqual(kinds, {"system": "system", "mail": "agent", "slack": "agent"})

    def test_what_can_be_done(self):
        self.assertEqual((self.row("mail")["can_apply"], self.row("mail")["can_rollback"]), (True, True))
        self.assertEqual((self.row("system")["can_apply"], self.row("system")["can_rollback"]), (True, False))
        self.assertEqual((self.row("slack")["can_apply"], self.row("slack")["can_rollback"]), (False, False))

    def test_apply_then_rollback(self):
        self.assertEqual(self.service.apply_update("system"), {"ok": True})
        row = self.row("system")
        self.assertEqual((row["installed"], row["available"], row["previous"]), ("0.2.0", None, "0.1.0"))
        self.assertEqual(self.service.rollback_update("system"), {"ok": True})
        row = self.row("system")
        self.assertEqual((row["installed"], row["available"]), ("0.1.0", "0.2.0"))

    def test_checks(self):
        self.assertEqual(self.service.apply_update("slack")["error"], "invalid_state")
        self.assertEqual(self.service.rollback_update("system")["error"], "invalid_state")
        self.assertEqual(self.service.apply_update("zzz")["error"], "not_found")


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.source, _, self.service = build()

    def test_newest_first_with_who_what_when(self):
        audit = self.service.snapshot()["audit"]
        self.assertEqual(audit[0]["id"], "a6")
        for key in ("when", "actor", "kind", "subject"):
            self.assertIn(key, audit[0])
        self.assertEqual({a["actor"] for a in audit}, {"Me", "Mail agent", "System"})

    def test_every_change_made_here_is_recorded_with_the_actor_and_time(self):
        self.service.set_agent_enabled("mail", False)
        entry = newest_audit(self.source)
        self.assertEqual((entry.actor, entry.kind, entry.subject, entry.when), ("Me", "agent.disable", "Mail agent", NOW))

    def test_refused_changes_are_not_recorded(self):
        count = len(self.source.audit())
        self.service.set_agent_enabled("mail", True)
        self.service.connect("slack")
        self.service.restore_backup("b2")
        self.assertEqual(len(self.source.audit()), count)

    def test_restorable_inside_seven_days_only(self):
        self.assertTrue(audit_row(self.service, "a3")["restorable"])    # 3 days
        self.assertTrue(audit_row(self.service, "a5")["restorable"])    # 1 day
        old = audit_row(self.service, "a2")                             # 9 days
        self.assertFalse(old["restorable"])
        self.assertTrue(old["expired"])

    def test_the_boundary_is_exactly_seven_days(self):
        entry = self.source._audit["a5"]   # one day old at NOW
        at = lambda delta: ControlService(self.source, TaskService(StubTaskSource()), "Me", now=lambda: entry.when + delta)
        self.assertTrue(audit_row(at(timedelta(days=7)), "a5")["restorable"])
        self.assertFalse(audit_row(at(timedelta(days=7, seconds=1)), "a5")["restorable"])

    def test_activity_that_cannot_be_undone_says_so(self):
        row = audit_row(self.service, "a4")      # the mail agent sent replies
        self.assertEqual((row["restorable"], row["irreversible"], row["expired"]), (False, True, False))

    def test_restore_an_agent_change(self):
        self.service.set_agent_enabled("mail", False)
        entry = newest_audit(self.source)
        self.assertEqual(self.service.restore(entry.id), {"ok": True})
        agent = next(a for a in self.source.agents() if a.id == "mail")
        self.assertTrue(agent.enabled)

    def test_restore_a_department_change(self):
        self.assertTrue(self.service.restore("a5")["ok"])   # Finance was disabled yesterday
        self.assertTrue(next(d for d in self.source.departments() if d.name == "Finance").enabled)

    def test_restore_a_job_change(self):
        self.service.set_job_enabled("refresh", False)
        self.assertTrue(self.service.restore(newest_audit(self.source).id)["ok"])
        job = next(j for j in self.service.snapshot()["operations"]["jobs"] if j["id"] == "refresh")
        self.assertTrue(job["enabled"])

    def test_restore_an_update_rolls_it_back(self):
        self.service.apply_update("system")
        self.assertTrue(self.service.restore(newest_audit(self.source).id)["ok"])
        self.assertEqual(next(u for u in self.source.updates() if u.id == "system").installed, "0.1.0")

    def test_restoring_is_itself_recorded_and_marks_the_original(self):
        self.service.restore("a5")
        self.assertTrue(audit_row(self.service, "a5")["restored"])
        newest = newest_audit(self.source)
        self.assertEqual(newest.kind, "department.enable")
        self.assertIn("restoring department.disable", newest.detail)

    def test_a_change_is_restored_once(self):
        self.service.restore("a5")
        self.assertEqual(self.service.restore("a5"), {"ok": False, "error": "already_restored"})
        self.assertFalse(audit_row(self.service, "a5")["restorable"])

    def test_old_changes_are_refused(self):
        self.assertEqual(self.service.restore("a2"), {"ok": False, "error": "expired"})
        self.assertFalse(next(a for a in self.source.agents() if a.id == "whatsapp").enabled)

    def test_unknown_entry(self):
        self.assertEqual(self.service.restore("zzz"), {"ok": False, "error": "not_found"})

    def test_a_failed_restore_leaves_the_original_restorable(self):
        self.service.set_agent_enabled("mail", False)
        entry = newest_audit(self.source)
        self.source.set_agent_enabled("mail", True)     # changed behind our back: already in the target state
        self.assertEqual(self.service.restore(entry.id)["error"], "invalid_state")
        self.assertFalse(next(e for e in self.source.audit() if e.id == entry.id).restored)


class InterfaceTests(unittest.TestCase):
    def test_a_source_needs_exactly_these_methods(self):
        self.assertEqual(
            {m for m in dir(control.MachineSource) if not m.startswith("_")},
            {"device", "licence", "departments", "agents", "set_department_enabled", "set_agent_enabled",
             "connections", "connect", "revoke", "security", "backup", "run_backup", "restore_backup",
             "updates", "apply_update", "rollback_update", "audit", "add_audit", "mark_restored"},
        )


if __name__ == "__main__":
    unittest.main()

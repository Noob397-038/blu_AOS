"""Task Manager's rules: what is listed, what may be stopped or restarted, and what is left alone."""

import unittest

import qt_support  # noqa: F401
from bluaos import tasks
from bluaos.stubs.tasks import StubTaskSource
from bluaos.tasks import Task, TaskService, can_restart, can_stop


def build():
    source = StubTaskSource()
    return source, TaskService(source)


def row(snapshot, ident):
    return next(t for t in snapshot["processes"] + snapshot["services"] if t["id"] == ident)


class ListingTests(unittest.TestCase):
    def test_processes_and_services_are_listed_apart(self):
        _, service = build()
        snap = service.snapshot()
        self.assertTrue(all(t["kind"] == "process" for t in snap["processes"]))
        self.assertTrue(all(t["kind"] == "service" for t in snap["services"]))
        self.assertEqual(len(snap["processes"]), 6)
        self.assertEqual(len(snap["services"]), 4)

    def test_each_has_a_name_a_state_its_processor_share_and_its_memory(self):
        _, service = build()
        indexer = row(service.snapshot(), "pid:200:1")
        self.assertEqual((indexer["name"], indexer["state"], indexer["cpu"], indexer["memory_bytes"]),
                         ("indexer", "running", 0.41, 388 * 1024 * 1024))
        for task in service.snapshot()["processes"]:
            self.assertIn(task["state"], tasks.STATES)
            self.assertIn(task["owner"], tasks.OWNERS)

    def test_bluaos_own_come_first_then_whatever_works_hardest(self):
        _, service = build()
        names = [t["name"] for t in service.snapshot()["processes"]]
        self.assertEqual(names[:2], ["bluaos", "QtWebEngineProcess"])
        self.assertEqual(names[2], "indexer")                       # 41% of a processor: ahead of the idle ones

    def test_a_failed_service_is_counted_and_listed_first(self):
        _, service = build()
        snap = service.snapshot()
        self.assertEqual(snap["services"][0]["name"], "backup")
        self.assertEqual(snap["failed"], 2)                         # the failed service, and a scheduled job whose last run failed

    def test_a_source_that_has_not_read_the_machine_yet_says_so(self):
        source, service = build()
        self.assertTrue(service.snapshot()["ready"])
        source.ready = lambda: False
        self.assertFalse(service.snapshot()["ready"])


class WhatMayBeDoneTests(unittest.TestCase):
    def test_bluaos_own_are_marked_and_offer_nothing(self):
        _, service = build()
        snap = service.snapshot()
        for ident in ("pid:100:1", "pid:101:1", "unit:bluaos.service"):
            mine = row(snap, ident)
            self.assertEqual(mine["owner"], "bluaos")
            self.assertFalse(mine["can_stop"] or mine["can_restart"], ident)

    def test_your_own_process_can_be_stopped_and_not_restarted(self):
        _, service = build()
        notes = row(service.snapshot(), "pid:201:1")
        self.assertTrue(notes["can_stop"])
        self.assertFalse(notes["can_restart"])                      # nobody knows how a bare process was started

    def test_someone_elses_process_is_not_yours_to_end(self):
        _, service = build()
        self.assertFalse(row(service.snapshot(), "pid:300:1")["can_stop"])

    def test_a_service_can_be_stopped_and_restarted_unless_the_machine_needs_it(self):
        _, service = build()
        snap = service.snapshot()
        self.assertTrue(row(snap, "unit:cron.service")["can_stop"] and row(snap, "unit:cron.service")["can_restart"])
        self.assertFalse(row(snap, "unit:dbus.service")["can_stop"] or row(snap, "unit:dbus.service")["can_restart"])

    def test_a_failed_service_can_only_be_restarted(self):
        _, service = build()
        failed = row(service.snapshot(), "unit:backup.service")
        self.assertEqual((failed["can_stop"], failed["can_restart"]), (False, True))

    def test_the_rules_as_functions(self):
        own = Task("pid:1:1", "process", "x", "", "running", 0.0, 1, "user")
        self.assertTrue(can_stop(own))
        self.assertFalse(can_stop(Task("pid:1:1", "process", "x", "", "zombie", 0.0, 1, "user")))
        self.assertFalse(can_stop(Task("pid:1:1", "process", "x", "", "running", 0.0, 1, "user", protected=True)))
        self.assertFalse(can_restart(own))


class ActingTests(unittest.TestCase):
    def setUp(self):
        self.source, self.service = build()

    def test_stopping_a_process_ends_it(self):
        self.assertEqual(self.service.stop("pid:201:1"), {"ok": True})
        self.assertEqual(self.source.calls, [("stop", "pid:201:1")])
        self.assertNotIn("pid:201:1", [t["id"] for t in self.service.snapshot()["processes"]])

    def test_stopping_and_restarting_a_service(self):
        self.assertEqual(self.service.stop("unit:cron.service"), {"ok": True})
        self.assertEqual(row(self.service.snapshot(), "unit:cron.service")["state"], "exited")
        self.assertEqual(self.service.restart("unit:cron.service"), {"ok": True})
        self.assertEqual(row(self.service.snapshot(), "unit:cron.service")["state"], "running")

    def test_restarting_a_failed_service_clears_the_failure(self):
        self.service.restart("unit:backup.service")
        self.assertEqual(self.service.snapshot()["failed"], 1)

    def test_bluaos_own_cannot_be_stopped_or_restarted_whatever_asks(self):
        for ident in ("pid:100:1", "pid:101:1", "unit:bluaos.service"):
            self.assertEqual(self.service.stop(ident), {"ok": False, "error": "protected"}, ident)
            self.assertEqual(self.service.restart(ident), {"ok": False, "error": "protected"}, ident)
        self.assertEqual(self.source.calls, [])                     # the machine was never asked

    def test_neither_can_what_the_machine_needs(self):
        self.assertEqual(self.service.stop("pid:1:1"), {"ok": False, "error": "protected"})
        self.assertEqual(self.service.restart("unit:dbus.service"), {"ok": False, "error": "protected"})
        self.assertEqual(self.source.calls, [])

    def test_someone_elses_process_is_refused_before_the_machine_is_asked(self):
        self.assertEqual(self.service.stop("pid:300:1"), {"ok": False, "error": "not_permitted"})
        self.assertEqual(self.source.calls, [])

    def test_a_process_cannot_be_restarted(self):
        self.assertEqual(self.service.restart("pid:201:1"), {"ok": False, "error": "not_a_service"})

    def test_what_is_not_running_cannot_be_stopped(self):
        self.assertEqual(self.service.stop("unit:backup.service"), {"ok": False, "error": "invalid_state"})

    def test_the_machine_saying_no_is_reported_as_that(self):
        self.source.refuse = "not_permitted"
        self.assertEqual(self.service.stop("unit:cron.service"), {"ok": False, "error": "not_permitted"})
        self.assertEqual(self.service.restart("unit:cron.service"), {"ok": False, "error": "not_permitted"})
        self.assertEqual(row(self.service.snapshot(), "unit:cron.service")["state"], "running")

    def test_unknown_ids(self):
        for action in (self.service.stop, self.service.restart, self.service.enable, self.service.disable):
            self.assertEqual(action("nothing"), {"ok": False, "error": "not_found"})

    def test_scheduled_jobs_enable_and_disable(self):
        self.assertEqual(self.service.disable("refresh"), {"ok": True})
        self.assertEqual(self.service.disable("refresh"), {"ok": False, "error": "invalid_state"})
        self.assertEqual(self.service.enable("refresh"), {"ok": True})
        self.assertEqual(self.service.enable("refresh"), {"ok": False, "error": "invalid_state"})


if __name__ == "__main__":
    unittest.main()

"""Notifications: one list, and nothing leaves it until it has been acted on."""

import unittest
from datetime import datetime, timedelta, timezone

import qt_support  # noqa: F401
from bluaos import notifications
from bluaos.notifications import Notification, NotificationService
from bluaos.stubs.notifications import StubNotificationSource

NOW = datetime(2026, 10, 10, 12, 0, tzinfo=timezone.utc)


def build():
    source = StubNotificationSource(now=NOW)
    return source, NotificationService(source)


def item(snapshot, ident):
    return next(i for i in snapshot["items"] if i["id"] == ident)


def ids(service):
    return [i["id"] for i in service.snapshot()["items"]]


class ListTests(unittest.TestCase):
    def test_everything_waiting_is_listed_newest_first(self):
        _, service = build()
        self.assertEqual(ids(service), ["n1", "n5", "n2", "n7", "n3"])     # 20 min, 2 h, 5 h, 7 h, 9 h ago

    def test_the_count_is_what_is_waiting_and_says_how_many_are_security(self):
        _, service = build()
        self.assertEqual(service.summary(), {"count": 5, "security": 1})
        snapshot = service.snapshot()
        self.assertEqual((snapshot["count"], snapshot["security"]), (5, 1))

    def test_a_source_nobody_knows_is_not_shown(self):
        source, service = build()
        source.push(Notification("x", "marketing", "Buy now", "", NOW))
        self.assertNotIn("x", ids(service))

    def test_a_new_one_arrives_at_the_top_and_is_counted(self):
        source, service = build()
        source.push(Notification("fresh", "system", "Update ready", "", NOW + timedelta(minutes=1)))
        self.assertEqual(ids(service)[0], "fresh")
        self.assertEqual(service.summary()["count"], 6)

    def test_seeing_the_list_clears_nothing(self):
        _, service = build()
        for _ in range(3):
            service.snapshot()
        self.assertEqual(service.summary(), {"count": 5, "security": 1})

    def test_there_is_no_way_to_clear_one_without_acting_on_it(self):
        _, service = build()
        for name in ("dismiss", "mark_read", "clear", "clear_all"):
            self.assertFalse(hasattr(service, name), name)


class WhatCanBeDoneTests(unittest.TestCase):
    def test_an_approval_can_be_approved_or_declined(self):
        _, service = build()
        self.assertEqual(item(service.snapshot(), "n1")["actions"], ["approve", "decline"])

    def test_one_that_leads_somewhere_can_be_opened(self):
        _, service = build()
        row = item(service.snapshot(), "n3")
        self.assertEqual(row["actions"], ["open"])
        self.assertEqual(row["target"], "task_manager")

    def test_anything_else_can_only_be_acknowledged(self):
        _, service = build()
        self.assertEqual(item(service.snapshot(), "n7")["actions"], ["acknowledge"])

    def test_every_notification_has_exactly_one_main_thing_to_do(self):
        _, service = build()
        for row in service.snapshot()["items"]:
            self.assertGreaterEqual(len(row["actions"]), 1, row["id"])
            self.assertLessEqual(set(row["actions"]), set(notifications.ACTIONS))

    def test_pressing_one_only_ever_opens(self):
        """Pressing the notification itself acts on it, so it must never decide anything by accident."""
        _, service = build()
        snapshot = service.snapshot()
        self.assertEqual(item(snapshot, "n3")["press"], "open")
        self.assertIsNone(item(snapshot, "n1")["press"])      # approve or decline: a choice, made with a button
        self.assertIsNone(item(snapshot, "n7")["press"])      # a security event is acknowledged on purpose


class ActingTests(unittest.TestCase):
    def setUp(self):
        self.source, self.service = build()

    def stored(self, ident):
        return next(n for n in self.source.items() if n.id == ident)

    def test_approving_approves_and_clears(self):
        self.assertEqual(self.service.act("n1", "approve"), {"ok": True, "action": "approve"})
        self.assertEqual(self.stored("n1").approval, "approved")
        self.assertNotIn("n1", ids(self.service))
        self.assertEqual(self.service.summary()["count"], 4)

    def test_declining_declines_and_clears(self):
        self.assertTrue(self.service.act("n2", "decline")["ok"])
        self.assertEqual(self.stored("n2").approval, "declined")
        self.assertNotIn("n2", ids(self.service))

    def test_opening_says_where_to_go_and_clears(self):
        result = self.service.act("n3", "open")
        self.assertEqual(result, {"ok": True, "action": "open", "screen": "task_manager"})
        self.assertNotIn("n3", ids(self.service))

    def test_acknowledging_a_security_event_clears_it(self):
        self.assertTrue(self.service.act("n7", "acknowledge")["ok"])
        self.assertEqual(self.service.summary(), {"count": 4, "security": 0})

    def test_only_what_is_offered_can_be_done(self):
        self.assertEqual(self.service.act("n7", "open"), {"ok": False, "error": "not_offered"})          # leads nowhere
        self.assertEqual(self.service.act("n1", "acknowledge"), {"ok": False, "error": "not_offered"})   # needs a decision
        self.assertEqual(self.service.act("n3", "approve"), {"ok": False, "error": "not_offered"})
        self.assertEqual(self.service.summary()["count"], 5)                                             # and nothing was cleared

    def test_a_refused_action_changes_nothing(self):
        self.service.act("n1", "acknowledge")
        self.assertEqual(self.stored("n1").approval, "pending")
        self.assertFalse(self.stored("n1").cleared)

    def test_unknown_actions_and_notifications(self):
        self.assertEqual(self.service.act("n1", "delete"), {"ok": False, "error": "unknown_action"})
        self.assertEqual(self.service.act("nope", "open"), {"ok": False, "error": "not_found"})

    def test_a_cleared_notification_cannot_be_acted_on_again(self):
        self.service.act("n1", "approve")
        self.assertEqual(self.service.act("n1", "decline"), {"ok": False, "error": "not_found"})
        self.assertEqual(self.stored("n1").approval, "approved")

    def test_an_approval_already_decided_elsewhere_is_only_acknowledged(self):
        self.source.approve("n2")
        self.assertEqual(item(self.service.snapshot(), "n2")["actions"], ["acknowledge"])


if __name__ == "__main__":
    unittest.main()

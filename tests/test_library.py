"""App Library rules: signatures, offline behaviour, prices, departments, update all and rollback."""

import logging
import unittest
from dataclasses import replace

import qt_support  # noqa: F401  (keeps the test config out of the user's home)
from bluaos.library import LibraryOffline, LibraryService, Package
from bluaos.stubs.library import StubLibrarySource


class LibraryTestCase(unittest.TestCase):
    def setUp(self):
        self.source = StubLibrarySource()
        self.service = LibraryService(self.source)

    def item(self, package_id):
        return next(i for i in self.service.snapshot()["items"] if i["id"] == package_id)

    def installed_ids(self):
        return {r.id for r in self.source.installed()}


class BrowseTests(LibraryTestCase):
    def test_lists_agents_and_departments_by_category(self):
        snap = self.service.snapshot()
        self.assertTrue(snap["online"])
        self.assertEqual(snap["categories"], ["communication", "finance", "marketing", "operations"])
        kinds = {i["id"]: i["kind"] for i in snap["items"]}
        self.assertEqual(kinds["mail"], "agent")
        self.assertEqual(kinds["comms"], "department")

    def test_each_entry_says_what_it_does_what_access_it_needs_and_its_price(self):
        mail = self.item("mail")
        self.assertTrue(mail["description"])
        self.assertEqual(mail["access"], ["mail.read", "mail.send"])
        self.assertTrue(mail["included"])
        self.assertIsNone(mail["price_cents"])
        books = self.item("books")
        self.assertFalse(books["included"])
        self.assertEqual((books["price_cents"], books["currency"], books["period"]), (1900, "USD", "month"))

    def test_installed_items_are_marked_and_the_rest_are_not(self):
        self.assertTrue(self.item("slack")["installed"])
        self.assertFalse(self.item("books")["installed"])
        self.assertEqual(self.item("slack")["installed_version"], "1.4.2")
        self.assertIsNone(self.item("books")["installed_version"])

    def test_a_department_lists_the_agents_it_brings_by_name(self):
        self.assertEqual([i["name"] for i in self.item("comms")["includes"]], ["Mail", "Slack", "WhatsApp"])

    def test_counts_the_updates_that_are_available(self):
        snap = self.service.snapshot()
        self.assertEqual(snap["updates_available"], 1)  # Mail 2.0.4 -> 2.1.0
        self.assertTrue(self.item("mail")["update_available"])
        self.assertFalse(self.item("slack")["update_available"])


class SignatureTests(LibraryTestCase):
    def test_signature_state_and_signer_are_shown(self):
        self.assertEqual((self.item("mail")["signature"], self.item("mail")["signer"]), ("valid", "Blu AOS Release Key"))
        self.assertEqual((self.item("scraper")["signature"], self.item("scraper")["signer"]), ("unsigned", ""))
        self.assertEqual(self.item("tidy")["signature"], "invalid")

    def test_an_unsigned_or_badly_signed_package_cannot_be_installed(self):
        self.assertEqual(self.service.install("scraper"), {"ok": False, "error": "unsigned"})
        self.assertEqual(self.service.install("tidy"), {"ok": False, "error": "signature_invalid"})
        self.assertNotIn("scraper", self.installed_ids())
        self.assertNotIn("tidy", self.installed_ids())

    def test_the_listing_says_why_it_cannot_be_installed(self):
        self.assertFalse(self.item("tidy")["can_install"])
        self.assertEqual(self.item("tidy")["blocked"], "signature_invalid")
        self.assertEqual(self.item("scraper")["blocked"], "unsigned")
        self.assertIsNone(self.item("mail")["blocked"])

    def test_the_signature_is_checked_again_at_install_time(self):
        # The page showed a valid package; by the time the click arrives the catalogue says otherwise.
        self.assertTrue(self.item("books")["can_install"])
        self.source.publish(replace(self.source._catalogue["books"], signature="invalid"))
        self.assertEqual(self.service.install("books", confirm_price=True), {"ok": False, "error": "signature_invalid"})
        self.assertNotIn("books", self.installed_ids())

    def test_an_update_whose_signature_fails_is_refused(self):
        self.source.publish(replace(self.source._catalogue["mail"], signature="invalid"))
        self.assertEqual(self.service.update("mail"), {"ok": False, "error": "signature_invalid"})
        self.assertEqual(self.item("mail")["installed_version"], "2.0.4")
        self.assertFalse(self.item("mail")["can_update"])


class OfflineTests(LibraryTestCase):
    def setUp(self):
        super().setUp()
        self.source.set_online(False)

    def test_says_it_is_offline_and_lists_only_what_is_installed(self):
        snap = self.service.snapshot()
        self.assertFalse(snap["online"])
        self.assertEqual({i["id"] for i in snap["items"]}, {"mail", "slack"})
        self.assertTrue(all(i["installed"] for i in snap["items"]))
        self.assertEqual(snap["categories"], [])

    def test_browsing_installing_and_updating_all_say_offline(self):
        self.assertEqual(self.service.install("books", True), {"ok": False, "error": "offline"})
        self.assertEqual(self.service.update("mail"), {"ok": False, "error": "offline"})
        self.assertEqual(self.service.update_all(), {"ok": False, "error": "offline"})
        self.assertEqual(self.installed_ids(), {"mail", "slack"})

    def test_removal_is_local_and_still_works(self):
        self.assertTrue(self.service.remove("slack")["ok"])
        self.assertEqual(self.installed_ids(), {"mail"})

    def test_rollback_is_local_and_still_works(self):
        self.source.set_online(True)
        self.service.update("mail")
        self.source.set_online(False)
        self.assertTrue(self.service.rollback("mail")["ok"])
        self.assertEqual(self.source._installed["mail"].version, "2.0.4")

    def test_a_connection_that_drops_mid_request_is_reported_not_swallowed(self):
        self.source.set_online(True)

        def drop():
            raise LibraryOffline()
        self.source.catalogue = drop
        self.assertFalse(self.service.snapshot()["online"])
        self.assertEqual(self.service.install("books", True), {"ok": False, "error": "offline"})

    def test_coming_back_online_restores_the_catalogue(self):
        self.source.set_online(True)
        self.assertTrue(self.service.snapshot()["online"])
        self.assertGreater(len(self.service.snapshot()["items"]), 2)


class InstallTests(LibraryTestCase):
    def test_install_an_included_agent(self):
        self.assertEqual(self.service.install("copy"), {"ok": True})
        self.assertTrue(self.item("copy")["installed"])

    def test_installing_what_is_installed_is_refused(self):
        self.assertEqual(self.service.install("slack"), {"ok": False, "error": "already_installed"})

    def test_unknown_package(self):
        self.assertEqual(self.service.install("nope"), {"ok": False, "error": "not_found"})

    def test_a_paid_package_needs_the_price_confirmed(self):
        self.assertEqual(self.service.install("books"), {"ok": False, "error": "confirmation_required"})
        self.assertEqual(self.service.install("books", confirm_price="yes"), {"ok": False, "error": "confirmation_required"})
        self.assertNotIn("books", self.installed_ids())
        self.assertEqual(self.service.install("books", confirm_price=True), {"ok": True})

    def test_an_included_package_does_not_ask(self):
        self.assertEqual(self.service.install("copy", confirm_price=False), {"ok": True})

    def test_a_refusal_from_the_installer_comes_through_with_its_code(self):
        self.source.fail["copy"] = "disk_full"
        self.assertEqual(self.service.install("copy"), {"ok": False, "error": "disk_full"})
        self.assertNotIn("copy", self.installed_ids())

    def test_an_unexpected_crash_is_reported_as_a_failure_and_logged(self):
        self.source.broken.add("copy")
        with self.assertLogs("bluaos.library", level=logging.ERROR):
            result = self.service.install("copy")
        self.assertEqual(result, {"ok": False, "error": "failed"})


class DepartmentTests(LibraryTestCase):
    def test_a_department_brings_its_agents_and_records_that_it_did(self):
        self.assertEqual(self.service.install("comms"), {"ok": True})
        self.assertTrue({"comms", "mail", "slack", "whatsapp"} <= self.installed_ids())
        self.assertEqual(self.source._installed["whatsapp"].via, "comms")
        self.assertIsNone(self.source._installed["slack"].via)  # it was already there on its own

    def test_removing_a_department_removes_what_it_brought_and_keeps_the_rest(self):
        self.service.install("comms")
        result = self.service.remove("comms")
        self.assertEqual(set(result["removed"]), {"comms", "whatsapp"})
        self.assertEqual(self.installed_ids(), {"mail", "slack"})  # installed on their own: they stay

    def test_a_paid_department_needs_the_price_confirmed(self):
        self.assertEqual(self.service.install("marketing"), {"ok": False, "error": "confirmation_required"})

    def test_nothing_is_installed_when_one_of_its_agents_cannot_be(self):
        self.source.publish(replace(self.source._catalogue["copy"], signature="unsigned", signer=""))
        self.assertEqual(self.service.install("marketing", True), {"ok": False, "error": "unsigned"})
        self.assertNotIn("marketing", self.installed_ids())
        self.assertNotIn("meta", self.installed_ids())

    def test_half_a_department_is_never_left_behind(self):
        self.source.fail["copy"] = "download_failed"  # the second of marketing's agents
        result = self.service.install("marketing", True)
        self.assertEqual(result, {"ok": False, "error": "download_failed"})
        self.assertEqual(self.installed_ids(), {"mail", "slack"})


class UpdateTests(LibraryTestCase):
    def test_update_one(self):
        self.assertEqual(self.service.update("mail"), {"ok": True})
        row = self.item("mail")
        self.assertEqual((row["installed_version"], row["previous_version"]), ("2.1.0", "2.0.4"))
        self.assertFalse(row["update_available"])

    def test_update_refusals(self):
        self.assertEqual(self.service.update("slack"), {"ok": False, "error": "up_to_date"})
        self.assertEqual(self.service.update("books"), {"ok": False, "error": "not_installed"})
        self.assertEqual(self.service.update("nope"), {"ok": False, "error": "not_found"})

    def test_update_all_reports_each_package(self):
        self.source.publish(replace(self.source._catalogue["slack"], version="1.5.0"))
        result = self.service.update_all()
        self.assertTrue(result["ok"])
        self.assertEqual({u["id"] for u in result["updated"]}, {"mail", "slack"})
        self.assertEqual((result["skipped"], result["failed"]), ([], []))

    def test_update_all_when_there_is_nothing_to_do(self):
        self.service.update_all()
        self.assertEqual(self.service.update_all(), {"ok": False, "error": "up_to_date"})

    def test_one_that_cannot_update_does_not_stop_the_rest(self):
        self.source.publish(replace(self.source._catalogue["slack"], version="1.5.0"))
        self.source.fail["mail"] = "download_failed"
        result = self.service.update_all()
        self.assertEqual([u["id"] for u in result["updated"]], ["slack"])
        self.assertEqual(result["failed"], [{"id": "mail", "name": "Mail", "error": "download_failed"}])
        self.assertEqual(self.source._installed["mail"].version, "2.0.4")

    def test_an_unsigned_update_is_skipped_and_said_so(self):
        self.source.publish(replace(self.source._catalogue["slack"], version="1.5.0", signature="unsigned", signer=""))
        result = self.service.update_all()
        self.assertEqual([u["id"] for u in result["updated"]], ["mail"])
        self.assertEqual(result["skipped"], [{"id": "slack", "name": "Slack", "error": "unsigned"}])

    def test_losing_the_connection_part_way_stops_and_says_so(self):
        self.source.publish(replace(self.source._catalogue["slack"], version="1.5.0"))
        original = self.source.update

        def update_then_drop(package_id, batch=None):
            original(package_id, batch)
            self.source.set_online(False)
        self.source.update = update_then_drop
        result = self.service.update_all()
        self.assertEqual(len(result["updated"]), 1)
        self.assertEqual(result["failed"][0]["error"], "offline")


class RollbackTests(LibraryTestCase):
    def test_roll_back_one_update(self):
        self.service.update("mail")
        self.assertEqual(self.service.rollback("mail"), {"ok": True})
        row = self.item("mail")
        self.assertEqual((row["installed_version"], row["previous_version"]), ("2.0.4", None))
        self.assertTrue(row["update_available"])  # it can be updated again

    def test_nothing_to_roll_back(self):
        self.assertEqual(self.service.rollback("mail"), {"ok": False, "error": "nothing_to_roll_back"})
        self.assertEqual(self.service.rollback("books"), {"ok": False, "error": "not_installed"})

    def test_update_all_can_be_rolled_back_as_a_whole(self):
        self.source.publish(replace(self.source._catalogue["slack"], version="1.5.0"))
        self.service.update_all()
        self.assertTrue(self.service.snapshot()["can_rollback_all"])
        self.assertEqual(self.service.snapshot()["last_batch_size"], 2)
        result = self.service.rollback_all()
        self.assertTrue(result["ok"])
        self.assertEqual({r["id"] for r in result["rolled_back"]}, {"mail", "slack"})
        self.assertEqual(self.source._installed["mail"].version, "2.0.4")
        self.assertEqual(self.source._installed["slack"].version, "1.4.2")
        self.assertFalse(self.service.snapshot()["can_rollback_all"])

    def test_rolling_back_a_batch_leaves_an_unrelated_single_update_alone(self):
        self.service.update_all()                       # batch 1: mail
        self.source.publish(replace(self.source._catalogue["slack"], version="1.5.0"))
        self.service.update("slack")                    # on its own, not part of any batch
        self.assertEqual({r["id"] for r in self.service.rollback_all()["rolled_back"]}, {"mail"})
        self.assertEqual(self.source._installed["slack"].version, "1.5.0")

    def test_there_is_no_batch_to_roll_back_before_one_has_run(self):
        self.assertFalse(self.service.snapshot()["can_rollback_all"])
        self.assertEqual(self.service.rollback_all(), {"ok": False, "error": "nothing_to_roll_back"})

    def test_a_failed_rollback_in_a_batch_is_reported(self):
        self.service.update_all()
        original = self.source.rollback
        self.source.rollback = lambda package_id: (_ for _ in ()).throw(KeyError(package_id))
        result = self.service.rollback_all()
        self.assertFalse(result["ok"])
        self.assertEqual(result["failed"][0]["id"], "mail")
        self.source.rollback = original


class WithdrawnTests(LibraryTestCase):
    def test_an_installed_package_that_left_the_catalogue_is_still_listed_and_removable(self):
        self.source.withdraw("slack")
        row = self.item("slack")
        self.assertTrue(row["installed"])
        self.assertEqual(row["blocked"], "withdrawn")
        self.assertTrue(row["can_remove"])
        self.assertFalse(row["can_update"])
        self.assertTrue(self.service.remove("slack")["ok"])


if __name__ == "__main__":
    unittest.main()

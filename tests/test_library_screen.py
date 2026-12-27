"""The App Library web screen, end to end."""

import unittest
from dataclasses import replace

import qt_support
from app_screen import ScreenTestCase
from bluaos import i18n
from bluaos.bridge import LibraryBridge
from bluaos.library import LibraryService
from bluaos.stubs.library import StubLibrarySource


def tr(key, language="en"):
    return i18n.tr("library." + key, language)


class LibraryScreenTests(ScreenTestCase):
    SCREEN = "library"

    def make_bridge(self):
        self.source = StubLibrarySource()
        self.service = LibraryService(self.source)
        return "library", LibraryBridge(self.service, self.keeper, self.prefs)

    def wait(self, predicate):
        self.assertTrue(qt_support.wait_until(predicate), "condition never became true")

    def refresh(self):
        self.q("refresh().then(() => 0)")

    def ids(self):
        return self.q("[...document.querySelectorAll('#grid .item')].map(e => e.dataset.id)")

    def item(self, package_id, expression):
        return self.q(f"(() => {{ const e = document.querySelector('.item[data-id={package_id}]'); return e ? ({expression}) : null; }})()")

    def press(self, package_id, action):
        self.click(f'.item[data-id="{package_id}"] [data-action="{action}"]')

    # --- browsing ----------------------------------------------------------

    def test_lists_everything_with_its_name_description_and_price(self):
        self.assertEqual(len(self.ids()), 11)
        self.assertEqual(self.item("mail", "e.querySelector('h3').textContent"), "Mail")
        self.assertIn("drafts replies", self.item("mail", "e.querySelector('.desc').textContent"))
        self.assertEqual(self.item("mail", "e.querySelector('[data-price]').textContent"), tr("price.included"))
        price = self.item("books", "e.querySelector('[data-price]').textContent")
        self.assertIn("19.00", price)
        self.assertTrue(price.endswith(tr("period.month")), price)
        self.assertEqual(self.item("books", "e.querySelector('[data-price]').dataset.price"), "paid")

    def test_each_entry_lists_the_access_it_needs_in_words(self):
        self.assertEqual(self.item("mail", "[...e.querySelectorAll('.access li')].map(l => l.textContent)"),
                         [tr("access.mail.read"), tr("access.mail.send")])
        self.assertEqual(self.item("slack", "e.querySelector('.access').textContent.includes('.')"), False)

    def test_installed_items_are_clearly_marked(self):
        self.assertEqual(self.item("slack", "e.dataset.installed"), "true")
        self.assertEqual(self.item("slack", "!!e.querySelector('[data-badge=installed]')"), True)
        self.assertEqual(self.item("books", "e.dataset.installed"), "false")
        self.assertEqual(self.item("books", "!!e.querySelector('[data-badge=installed]')"), False)

    def test_a_department_names_the_agents_it_brings(self):
        self.assertIn("Mail, Slack, WhatsApp", self.item("comms", "e.querySelector('.meta').textContent"))

    def test_filters_by_category_kind_installed_and_search(self):
        self.select("#category", "finance")
        self.assertEqual(self.ids(), ["books", "invoices"])
        self.select("#category", "")
        self.select("#kind", "department")
        self.assertEqual(self.ids(), ["comms", "marketing"])
        self.select("#kind", "")
        self.click("#only-installed")
        self.assertEqual(sorted(self.ids()), ["mail", "slack"])
        self.click("#only-installed")
        self.q("(() => { const s = document.getElementById('search'); s.value = 'invoice'; s.dispatchEvent(new Event('input')); })()")
        self.assertEqual(self.ids(), ["invoices"])

    def test_nothing_matching_says_so(self):
        self.q("(() => { const s = document.getElementById('search'); s.value = 'zzzz'; s.dispatchEvent(new Event('input')); })()")
        self.assertEqual(self.ids(), [])
        self.assertEqual(self.q("document.getElementById('empty').textContent"), tr("empty"))

    # --- signatures --------------------------------------------------------

    def test_shows_the_signature_state_and_who_signed(self):
        self.assertIn(tr("signature.valid"), self.item("mail", "e.querySelector('.sig').textContent"))
        self.assertIn("Blu AOS Release Key", self.item("mail", "e.querySelector('.sig').textContent"))
        self.assertEqual(self.item("scraper", "e.querySelector('.sig').dataset.signature"), "unsigned")
        self.assertIn(tr("signature.unsigned"), self.item("scraper", "e.querySelector('.sig').textContent"))
        self.assertEqual(self.item("tidy", "e.querySelector('.sig').dataset.signature"), "invalid")
        self.assertIn("Unknown publisher", self.item("tidy", "e.querySelector('.sig').textContent"))

    def test_an_unsigned_package_has_no_install_button_and_says_why(self):
        self.assertEqual(self.item("scraper", "!!e.querySelector('[data-action=install]')"), False)
        self.assertEqual(self.item("tidy", "!!e.querySelector('[data-action=install]')"), False)
        self.assertEqual(self.item("tidy", "e.querySelector('[data-blocked]').textContent"), tr("blocked.signature_invalid"))
        self.assertEqual(self.item("scraper", "e.querySelector('[data-blocked]').textContent"), tr("blocked.unsigned"))

    # --- install, update, remove -------------------------------------------

    def test_install_an_included_agent(self):
        self.press("copy", "install")
        self.wait(lambda: self.item("copy", "e.dataset.installed") == "true")
        self.assertIn("copy", {r.id for r in self.source.installed()})
        self.assertEqual(self.q("document.getElementById('status').textContent"), tr("done.installed"))

    def test_a_paid_install_asks_first_and_cancel_installs_nothing(self):
        self.press("books", "install")
        self.assertTrue(self.until("document.getElementById('scrim').classList.contains('on')"))
        self.assertIn("19.00", self.q("document.getElementById('confirm-text').textContent"))
        self.click("#confirm-cancel")
        self.assertFalse(self.q("document.getElementById('scrim').classList.contains('on')"))
        self.assertNotIn("books", {r.id for r in self.source.installed()})

    def test_confirming_the_price_installs(self):
        self.press("books", "install")
        self.assertTrue(self.until("document.getElementById('scrim').classList.contains('on')"))
        self.click("#confirm-ok")
        self.wait(lambda: "books" in {r.id for r in self.source.installed()})

    def test_a_refusal_is_shown_in_words(self):
        self.source.fail["copy"] = "disk_full"
        self.press("copy", "install")
        self.assertTrue(self.until("document.getElementById('status').textContent.length > 0"))
        self.assertEqual(self.q("document.getElementById('status').textContent"), tr("error.disk_full"))
        self.assertTrue(self.q("document.getElementById('status').classList.contains('err')"))

    def test_update_remove_and_rollback(self):
        self.press("mail", "update")
        self.wait(lambda: self.item("mail", "!!e.querySelector('[data-action=rollback]')") is True)
        self.assertEqual(self.source._installed["mail"].version, "2.1.0")
        self.press("mail", "rollback")
        self.wait(lambda: self.source._installed["mail"].version == "2.0.4")
        self.press("slack", "remove")
        self.wait(lambda: "slack" not in {r.id for r in self.source.installed()})
        self.wait(lambda: self.item("slack", "e.dataset.installed") == "false")

    def test_update_all_reports_what_it_did_and_can_be_rolled_back(self):
        self.source.publish(replace(self.source._catalogue["slack"], version="1.5.0", signature="unsigned", signer=""))
        self.assertEqual(self.q("document.getElementById('update-all').disabled"), False)
        self.click("#update-all")
        self.assertTrue(self.until("!document.getElementById('results').hidden"))
        self.assertEqual(self.texts("#results [data-result=updated] li"), ["Mail"])
        self.assertIn("Slack", self.texts("#results [data-result=skipped] li")[0])
        self.assertIn(tr("error.unsigned"), self.texts("#results [data-result=skipped] li")[0])
        self.assertEqual(self.source._installed["mail"].version, "2.1.0")
        self.assertTrue(self.until("!document.getElementById('rollback-all').hidden"))
        self.click("#rollback-all")
        self.wait(lambda: self.source._installed["mail"].version == "2.0.4")
        self.assertTrue(self.until("document.getElementById('rollback-all').hidden"))

    def test_update_all_is_off_when_everything_is_current(self):
        self.service.update_all()
        self.refresh()
        self.assertTrue(self.until("document.getElementById('update-all').disabled"))
        self.assertEqual(self.q("document.getElementById('updates-summary').textContent"), tr("updates.none"))

    # --- offline -----------------------------------------------------------

    def test_offline_is_stated_plainly_never_a_silent_empty_page(self):
        self.source.set_online(False)
        self.refresh()
        self.assertTrue(self.until("!document.getElementById('offline').hidden"))
        self.assertEqual(self.q("document.getElementById('offline-title').textContent"), tr("offline.title"))
        self.assertEqual(self.q("document.getElementById('offline-body').textContent"), tr("offline.body"))
        self.assertEqual(self.q("document.getElementById('offline').getAttribute('role')"), "alert")
        self.assertEqual(self.ids(), ["mail", "slack"])           # what is installed is still there
        self.assertTrue(self.q("document.getElementById('update-all').disabled"))
        self.assertEqual(self.item("mail", "!!e.querySelector('[data-action=install], [data-action=update]')"), False)
        self.assertEqual(self.item("mail", "!!e.querySelector('[data-action=remove]')"), True)

    def test_retry_finds_the_connection_again(self):
        self.source.set_online(False)
        self.refresh()
        self.assertTrue(self.until("!document.getElementById('offline').hidden"))
        self.source.set_online(True)
        self.click("#retry")
        self.assertTrue(self.until("document.getElementById('offline').hidden"))
        self.assertEqual(len(self.ids()), 11)

    def test_an_install_attempted_as_the_connection_drops_says_offline(self):
        self.source.set_online(False)  # the page doesn't know yet
        self.press("copy", "install")
        self.assertTrue(self.until("document.getElementById('status').textContent.length > 0"))
        self.assertEqual(self.q("document.getElementById('status').textContent"), tr("error.offline"))

    # --- language ----------------------------------------------------------

    def test_follows_the_language(self):
        self.prefs.set_language("bn")
        self.assertTrue(self.until(f"document.getElementById('title').textContent === {tr('title', 'bn')!r}"))
        self.assertEqual(self.q("document.documentElement.lang"), "bn")
        self.assertEqual(self.item("comms", "e.querySelector('.badge').textContent"), tr("kind.department", "bn"))


if __name__ == "__main__":
    unittest.main()

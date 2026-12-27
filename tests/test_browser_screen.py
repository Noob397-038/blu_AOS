"""The Browser's chrome (the web screen), driven end to end against a real surface."""

import json
import tempfile
import unittest
import unittest.mock

import qt_support
from app_screen import ScreenTestCase
from browser_support import WebServer
from bluaos import browser as browser_module, i18n
from bluaos.bridge import BrowserBridge
from bluaos.browser import BrowserService
from bluaos.filesystem import DownloadSink
from bluaos.shell import browser_surface
from bluaos.shell.browser_surface import BrowserSurface
from bluaos.stubs.browser import StubPolicySource, StubVaultSource
from PyQt6.QtWidgets import QWidget


def tr(key, language="en"):
    return i18n.tr("browser." + key, language)


class BrowserScreenTests(ScreenTestCase):
    SCREEN = "browser"

    @classmethod
    def setUpClass(cls):
        cls.web = WebServer()

    @classmethod
    def tearDownClass(cls):
        cls.web.stop()

    def make_bridge(self):
        self.vault = StubVaultSource()
        self.service = BrowserService(StubPolicySource(), self.vault)
        self.stage = QWidget()
        self.stage.resize(1100, 700)
        self.surface = BrowserSurface(self.service, DownloadSink(tempfile.mkdtemp(prefix="bluaos-dl-")), self.stage)
        self.surface.set_screen_active(True)
        self.stage.show()
        return "browser", BrowserBridge(self.service, self.surface, self.keeper, self.prefs)

    def tearDown(self):
        self.host.close()          # the screen first: it reports its height to the surface until it is gone
        qt_support.settle(30)
        self.surface.leave()
        self.stage.close()
        self.surface.deleteLater()
        qt_support.settle(50)
        super().tearDown()

    def wait(self, predicate):
        self.assertTrue(qt_support.wait_until(predicate, 8000), "condition never became true")

    def go(self, text):
        self.q("(() => { const a = document.getElementById('address'); a.focus(); a.value = %s;"
               " a.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter'})); })()" % json.dumps(text))

    def tab_titles(self):
        return self.q("[...document.querySelectorAll('#tabs .tab .label')].map(e => e.textContent.trim())")

    def cover(self):
        return self.q("document.body.dataset.cover")

    # --- the page is shown below the chrome ----------------------------------

    def test_a_new_tab_shows_the_start_card_covering_the_page_area(self):
        self.assertEqual(self.cover(), "start")
        self.assertEqual(self.texts("#start h2"), [tr("start.title")])

    def test_the_page_gets_the_space_below_the_chrome(self):
        self.go(self.web.url("/"))
        self.wait(lambda: self.cover() == "")
        chrome = self.q("Math.ceil(document.getElementById('chrome').getBoundingClientRect().height)")
        self.wait(lambda: self.surface.geometry().y() == chrome)
        self.assertEqual(self.surface.geometry().height(), self.stage.height() - chrome)
        self.assertTrue(self.surface.isVisible())

    def test_it_is_hidden_when_something_covers_the_page(self):
        self.go(self.web.url("/"))
        self.wait(lambda: self.cover() == "")
        self.click("#library")
        self.wait(lambda: self.cover() == "panel")
        self.wait(lambda: not self.surface.isVisible())
        self.click("#panel-close")
        self.wait(lambda: self.surface.isVisible())

    # --- tabs and navigation --------------------------------------------------

    def test_address_bar_loads_a_page_and_the_tab_takes_its_title(self):
        self.go(self.web.url("/"))
        self.wait(lambda: self.tab_titles() == ["Home page"])
        self.assertEqual(self.q("document.getElementById('address').value"), self.web.url("/"))

    def test_new_tab_and_closing_tabs(self):
        self.click("#new-tab")
        self.wait(lambda: len(self.tab_titles()) == 2)
        self.assertEqual(self.tab_titles(), [tr("tab.new")] * 2)
        self.click('#tabs .tab:nth-child(2) [data-action="close-tab"]')
        self.wait(lambda: len(self.tab_titles()) == 1)

    def test_back_forward_reload_and_home_are_wired(self):
        self.go(self.web.url("/"))
        self.wait(lambda: self.tab_titles() == ["Home page"])
        self.go(self.web.url("/other"))
        self.wait(lambda: self.tab_titles() == ["Other page"])
        self.wait(lambda: self.q("!document.getElementById('back').disabled"))
        self.click("#back")
        self.wait(lambda: self.tab_titles() == ["Home page"])
        self.wait(lambda: self.q("!document.getElementById('forward').disabled"))
        self.click("#forward")
        self.wait(lambda: self.tab_titles() == ["Other page"])
        self.click("#reload")
        # Home is the search engine's page; here a page of the test server stands in for it, so that the test
        # does not depend on that site being reachable from this network.
        home = self.web.url("/popup")
        with unittest.mock.patch.object(browser_surface, "HOME_URL", home):
            self.click("#home")
            self.wait(lambda: self.surface.state()["tabs"][0]["url"] == home)

    def test_a_search_goes_to_the_search_engine(self):
        # The test server stands in for the search engine (see the home test above).
        with unittest.mock.patch.object(browser_module, "SEARCH_URL", self.web.url("/?q={}")):
            self.go("how to bake bread")
            self.wait(lambda: "q=how%20to%20bake%20bread" in self.surface.state()["tabs"][0]["url"])

    # --- policy ---------------------------------------------------------------

    def test_a_blocked_site_shows_why_not_an_error_page(self):
        self.go("https://www.facebook.com/")
        self.wait(lambda: self.cover() == "blocked")
        self.assertEqual(self.texts("#blocked h2"), [tr("blocked.title")])
        self.assertEqual(self.texts("#blocked-reason"), [tr("blocked.social")])
        self.assertIn("https://www.facebook.com/", self.texts("#blocked .url")[0])
        self.click("#dismiss")
        self.wait(lambda: self.cover() == "start")

    def test_an_unsafe_address_says_so(self):
        self.go("javascript:alert(1)")
        self.wait(lambda: self.cover() == "blocked")
        self.assertEqual(self.texts("#blocked-reason"), [tr("blocked.scheme")])

    def test_a_page_that_cannot_load_says_so(self):
        self.go("http://localhost:1/")
        self.wait(lambda: self.cover() == "failed")
        self.assertEqual(self.texts("#failed h2"), [tr("failed.title")])

    # --- bookmarks and history --------------------------------------------------

    def test_bookmarking_and_the_bookmarks_panel(self):
        self.go(self.web.url("/"))
        self.wait(lambda: self.tab_titles() == ["Home page"])
        self.wait(lambda: self.q("!document.getElementById('bookmark').disabled"))
        self.click("#bookmark")
        self.wait(lambda: self.q("document.getElementById('bookmark').getAttribute('aria-pressed') === 'true'"))
        self.assertEqual([b["url"] for b in self.service.bookmarks()], [self.web.url("/")])
        self.click("#library")
        self.wait(lambda: self.cover() == "panel")
        self.wait(lambda: self.texts("#panel .row .main a") == ["Home page"])
        self.click('#panel [data-action="remove-bookmark"]')
        self.wait(lambda: self.service.bookmarks() == [])

    def test_history_lists_visits_and_searches(self):
        self.go(self.web.url("/"))
        self.wait(lambda: self.tab_titles() == ["Home page"])
        self.go(self.web.url("/other"))
        self.wait(lambda: len(self.service.history()) == 2)
        self.click("#library")
        self.wait(lambda: self.cover() == "panel")
        self.click('[data-section="history"]')
        self.wait(lambda: self.texts("#list .row .main a") == ["Other page", "Home page"])
        self.q("(() => { const s = document.getElementById('history-search'); s.value = 'home'; s.dispatchEvent(new Event('input')); })()")
        self.wait(lambda: self.texts("#list .row .main a") == ["Home page"])

    # --- permissions --------------------------------------------------------------

    def test_a_permission_request_is_a_question_in_the_chrome(self):
        self.go(self.web.url("/media"))
        self.wait(lambda: self.tab_titles() == ["Media"])
        self.surface._tabs[self.surface.state()["active"]].view.page().runJavaScript("ask()")
        self.wait(lambda: not self.q("document.getElementById('prompt').hidden"))
        text = self.texts("#prompt-text")[0]
        self.assertIn(f"http://localhost:{self.web.port}", text)
        self.assertIn(tr("permission.location"), text)
        self.assertEqual(self.texts("#prompt-allow, #prompt-block"), [tr("permission.allow"), tr("permission.block")])
        self.click("#prompt-block")
        self.wait(lambda: self.q("document.getElementById('prompt').hidden"))

    def test_remembered_answers_are_listed_and_can_be_reset(self):
        self.service.remember("https://meet.example", ("camera",), True)
        self.click("#library")
        self.wait(lambda: self.cover() == "panel")
        self.click('[data-section="permissions"]')
        self.wait(lambda: self.q("document.querySelectorAll('#panel .row[data-feature=camera]').length") == 1)
        self.click('#panel [data-action="reset-permission"]')
        self.wait(lambda: self.service.site_permissions() == [])

    # --- saved logins ------------------------------------------------------------------

    def test_saving_a_login_never_shows_the_password_anywhere(self):
        self.go(self.web.url("/login"))
        self.wait(lambda: self.tab_titles() == ["Sign in"])
        self.click("#library")
        self.wait(lambda: self.cover() == "panel")
        self.click('[data-section="logins"]')
        self.wait(lambda: self.q("!!document.getElementById('login-user')"))
        self.q("(() => { document.getElementById('login-user').value = 'amina';"
               " document.getElementById('login-pass').value = 'hunter2-secret';"
               " document.getElementById('login-form').requestSubmit(); })()")
        self.wait(lambda: self.texts("#message") == [tr("logins.saved")])
        self.assertEqual(self.vault.entries()[0].username, "amina")
        self.assertEqual(self.q("document.getElementById('login-pass').value"), "")
        self.assertNotIn("hunter2-secret", self.q("document.documentElement.outerHTML"))
        self.assertNotIn("hunter2-secret", self.bridge.state())
        self.assertNotIn("hunter2-secret", self.bridge.library())

    def test_the_bridge_has_no_way_to_read_a_password_out(self):
        slots = {name for name in dir(self.bridge) if not name.startswith("_")}
        self.assertFalse({n for n in slots if "password" in n.lower() or n.lower().startswith("reveal")
                          or n.lower() in ("getlogin", "fill", "filllogin")})
        self.service.save_login(self.web.url("/login"), "amina", "hunter2-secret")
        for call in (self.bridge.state, self.bridge.library):
            self.assertNotIn("hunter2-secret", call())
        self.assertNotIn("hunter2-secret", self.bridge.searchHistory(""))

    # --- private window --------------------------------------------------------------

    def test_private_window_is_labelled_and_discarded(self):
        self.click("#private")
        self.wait(lambda: self.q("!document.getElementById('private-note').hidden"))
        self.assertEqual(self.texts("#private-badge"), [tr("private.badge")])
        self.assertEqual(self.texts("#private-text"), [tr("private.note")])
        self.assertEqual(self.texts("#private")[0], tr("private.close"))
        self.assertTrue(self.surface.state()["private"])
        self.click("#private")
        self.wait(lambda: self.q("document.getElementById('private-note').hidden"))
        self.assertFalse(self.surface.state()["private"])

    # --- clearing -------------------------------------------------------------------

    def test_clear_browsing_data(self):
        self.go(self.web.url("/"))
        self.wait(lambda: self.service.history() != [])
        self.click("#library")
        self.wait(lambda: self.cover() == "panel")
        self.click('[data-section="clear"]')
        self.wait(lambda: self.q("!!document.getElementById('clear-go')"))
        self.q("document.querySelector('[data-kind=history]').checked = true")
        self.click("#clear-go")
        self.wait(lambda: self.texts("#message") == [tr("clear.done")])
        self.assertEqual(self.service.history(), [])

    def test_clearing_with_nothing_chosen_says_what_to_do(self):
        self.click("#library")
        self.wait(lambda: self.cover() == "panel")
        self.click('[data-section="clear"]')
        self.wait(lambda: self.q("!!document.getElementById('clear-go')"))
        self.click("#clear-go")
        self.wait(lambda: self.texts("#message") == [tr("error.invalid_kind")])

    # --- downloads ----------------------------------------------------------------------

    def test_downloads_are_listed_with_where_they_went(self):
        self.go(self.web.url("/download"))
        self.wait(lambda: any(d["state"] == "done" for d in self.surface.downloads()))
        self.click("#library")
        self.wait(lambda: self.cover() == "panel")
        self.click('[data-section="downloads"]')
        self.wait(lambda: self.q("document.querySelectorAll('#panel .row[data-state=done]').length") == 1)
        self.assertIn("report.bin", self.texts("#panel .row .main")[0])

    # --- Blu driving ----------------------------------------------------------------------

    def test_the_banner_is_visible_while_blu_drives_and_take_over_ends_it(self):
        self.assertTrue(self.q("document.getElementById('agent').hidden"))
        self.surface.agent_begin("Find opening hours")
        self.surface.agent_navigate(self.web.url("/"))
        self.wait(lambda: not self.q("document.getElementById('agent').hidden"))
        self.assertEqual(self.texts("#agent-banner"), [tr("agent.banner")])
        self.assertIn("Find opening hours", self.texts("#agent-task")[0])
        self.assertEqual(self.texts("#takeover"), [tr("agent.takeover")])
        self.assertEqual(self.q("document.querySelectorAll('#tabs .tab[data-agent=true]').length"), 1)
        self.click("#takeover")
        self.wait(lambda: self.q("document.getElementById('agent').hidden"))
        self.assertFalse(self.service.agent_driving())
        self.assertEqual(self.q("document.querySelectorAll('#tabs .tab[data-agent=true]').length"), 0)

    # --- language ----------------------------------------------------------------------------

    def test_the_chrome_follows_the_language(self):
        self.prefs.set_language("bn")
        self.wait(lambda: self.q("document.getElementById('address').placeholder") == tr("address", "bn"))
        self.assertEqual(self.texts("#private"), [tr("private.open", "bn")])
        self.assertEqual(self.texts("#start h2"), [tr("start.title", "bn")])


if __name__ == "__main__":
    unittest.main()

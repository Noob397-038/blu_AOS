"""Browser rules: addresses, policy, bookmarks, history, permissions, the vault, agent mode."""

import json
import unittest

import qt_support
from bluaos import browser, settings
from bluaos.browser import BlockRule, BrowserService, check, normalize_input, origin_of
from bluaos.stubs.browser import StubPolicySource, StubVaultSource


class ConfigCase(qt_support.ConfigTestCase):
    def make(self, rules=None):
        self.vault = StubVaultSource()
        self.service = BrowserService(StubPolicySource(rules), self.vault)
        return self.service


class AddressTests(unittest.TestCase):
    def test_a_web_address_gets_its_scheme(self):
        self.assertEqual(normalize_input("example.com"), "https://example.com")
        self.assertEqual(normalize_input("example.com/a?b=1"), "https://example.com/a?b=1")
        self.assertEqual(normalize_input("https://example.com"), "https://example.com")
        self.assertEqual(normalize_input("  http://example.com  "), "http://example.com")

    def test_local_addresses_use_http(self):
        self.assertEqual(normalize_input("localhost:8000"), "http://localhost:8000")
        self.assertEqual(normalize_input("127.0.0.1:3000/x"), "http://127.0.0.1:3000/x")
        self.assertEqual(normalize_input("localhost"), "http://localhost")

    def test_anything_else_is_a_search(self):
        url = normalize_input("how to bake bread")
        self.assertTrue(url.startswith(browser.SEARCH_URL.split("{}")[0]))
        self.assertIn("how%20to%20bake%20bread", url)
        self.assertTrue(normalize_input("weather").startswith("https://duckduckgo.com/?q=weather"))
        self.assertIn("%26%3D", normalize_input("a &= b"))  # nothing in a search can break out of the query

    def test_other_schemes_are_left_as_typed_so_policy_can_refuse_them(self):
        for text in ("file:///etc/passwd", "javascript:alert(1)", "data:text/html,hi", "chrome://settings", "ftp://x.org"):
            self.assertEqual(normalize_input(text), text)

    def test_empty_is_empty(self):
        self.assertEqual(normalize_input("   "), "")
        self.assertEqual(normalize_input(""), "")


class PolicyTests(unittest.TestCase):
    RULES = [BlockRule("facebook.com", "social"), BlockRule("malware.test", "security")]

    def blocked(self, url):
        result = check(url, self.RULES)
        return result["code"] if result else None

    def test_web_pages_pass(self):
        for url in ("https://example.com", "http://localhost:8000/x", "about:blank", ""):
            self.assertIsNone(self.blocked(url), url)

    def test_only_http_and_https_are_browsed(self):
        for url in ("file:///etc/passwd", "javascript:alert(1)", "data:text/html,hi", "ftp://a.org",
                    "chrome://gpu", "view-source:https://a.org", "blob:https://a.org/x", "FILE:///x"):
            self.assertEqual(self.blocked(url), "scheme", url)

    def test_a_rule_covers_the_host_and_everything_under_it(self):
        for url in ("https://facebook.com", "https://www.facebook.com/x", "http://m.touch.facebook.com:8080",
                    "https://FACEBOOK.COM", "https://facebook.com./"):
            self.assertEqual(self.blocked(url), "social", url)
        self.assertEqual(self.blocked("https://malware.test"), "security")

    def test_lookalikes_are_not_caught_by_accident(self):
        for url in ("https://notfacebook.com", "https://facebook.com.example.org", "https://example.com/facebook.com"):
            self.assertIsNone(self.blocked(url), url)

    def test_ways_of_spelling_a_blocked_host_differently_do_not_get_past(self):
        for url in (
            "https://face%62ook.com",                 # percent-encoded host
            "https://ｆａｃｅｂｏｏｋ.com",              # full-width letters, which Chromium folds to ASCII
            "https://facebook.com\\@example.org",      # a backslash Chromium reads as a slash
            "https://example.org\\@facebook.com",
            "https://facebook.com@example.org",        # credentials trick
            "https://example.org@facebook.com",
            "https://facebook.com%2f@example.org",
            "https://face book.com",
        ):
            self.assertIsNotNone(self.blocked(url), url)

    def test_the_stub_policy_has_a_reason_for_every_rule(self):
        from bluaos import i18n
        for rule in StubPolicySource().rules():
            self.assertIn(f"browser.blocked.{rule.reason}", i18n.STRINGS)

    def test_origin(self):
        self.assertEqual(origin_of("https://Example.com/a?b"), "https://example.com")
        self.assertEqual(origin_of("https://example.com:443/"), "https://example.com")
        self.assertEqual(origin_of("http://example.com:8080/x"), "http://example.com:8080")
        self.assertEqual(origin_of("file:///x"), "")
        self.assertEqual(origin_of("javascript:1"), "")


class BookmarkAndHistoryTests(ConfigCase):
    def test_bookmarks_are_added_once_listed_and_removed(self):
        s = self.make()
        self.assertEqual(s.bookmarks(), [])
        first = s.add_bookmark("https://example.com/a", "A page")
        self.assertTrue(first["ok"])
        self.assertTrue(s.add_bookmark("https://example.com/a", "A page")["ok"])
        self.assertEqual([b["url"] for b in s.bookmarks()], ["https://example.com/a"])
        self.assertEqual(s.bookmark_for("https://example.com/a")["id"], first["id"])
        self.assertTrue(s.remove_bookmark(first["id"])["ok"])
        self.assertEqual(s.bookmarks(), [])
        self.assertEqual(s.remove_bookmark("nope"), {"ok": False, "error": "not_found"})

    def test_only_web_pages_can_be_bookmarked(self):
        for url in ("file:///x", "javascript:1", ""):
            self.assertEqual(self.make().add_bookmark(url, "x"), {"ok": False, "error": "invalid_url"})

    def test_bookmarks_survive_a_restart(self):
        self.make().add_bookmark("https://example.com", "Example")
        self.assertEqual(len(self.make().bookmarks()), 1)

    def test_history_is_newest_first_and_searchable(self):
        s = self.make()
        s.record_visit("https://a.example", "Alpha", private=False)
        s.record_visit("https://b.example", "Beta", private=False, by="blu")
        self.assertEqual([h["title"] for h in s.history()], ["Beta", "Alpha"])
        self.assertEqual(s.history()[0]["by"], "blu")
        self.assertEqual([h["title"] for h in s.history("alp")], ["Alpha"])
        self.assertEqual(s.history("zzz"), [])

    def test_a_reload_updates_the_entry_instead_of_adding_one(self):
        s = self.make()
        s.record_visit("https://a.example", "", private=False)
        s.record_visit("https://a.example", "Alpha", private=False)
        self.assertEqual([h["title"] for h in s.history()], ["Alpha"])

    def test_a_private_window_leaves_no_history(self):
        s = self.make()
        s.record_visit("https://a.example", "Alpha", private=True)
        self.assertEqual(s.history(), [])

    def test_only_web_pages_are_recorded(self):
        s = self.make()
        s.record_visit("file:///x", "x", private=False)
        s.record_visit("about:blank", "", private=False)
        self.assertEqual(s.history(), [])

    def test_history_is_capped(self):
        s = self.make()
        for n in range(browser.HISTORY_LIMIT + 5):
            s.record_visit(f"https://e.example/{n}", str(n), private=False)
        self.assertEqual(len(s.history()), browser.HISTORY_LIMIT)
        self.assertEqual(s.history()[0]["title"], str(browser.HISTORY_LIMIT + 4))

    def test_one_history_entry_can_be_removed(self):
        s = self.make()
        s.record_visit("https://a.example", "Alpha", private=False)
        entry = s.history()[0]["id"]
        self.assertTrue(s.remove_history(entry)["ok"])
        self.assertEqual(s.history(), [])
        self.assertEqual(s.remove_history(entry)["error"], "not_found")

    def test_a_damaged_file_is_survived(self):
        settings.path().with_name("browser.json").write_text("{not json")
        self.assertEqual(self.make().bookmarks(), [])


class PermissionTests(ConfigCase):
    SITE = "https://meet.example"

    def test_the_default_is_to_ask_for_every_feature(self):
        s = self.make()
        for features in (("camera",), ("microphone",), ("location",), ("camera", "microphone")):
            self.assertEqual(s.decide(self.SITE, features), "ask")

    def test_only_the_users_own_stored_answer_ever_allows(self):
        s = self.make()
        s.remember(self.SITE, ("camera",), True)
        self.assertEqual(s.decide(self.SITE, ("camera",)), "allow")
        self.assertEqual(s.decide(self.SITE, ("microphone",)), "ask")        # a different feature
        self.assertEqual(s.decide("https://other.example", ("camera",)), "ask")  # a different site
        self.assertEqual(s.decide(self.SITE, ("camera", "microphone")), "ask")  # one of the two never granted

    def test_a_stored_refusal_wins(self):
        s = self.make()
        s.remember(self.SITE, ("camera",), True)
        s.remember(self.SITE, ("microphone",), False)
        self.assertEqual(s.decide(self.SITE, ("camera", "microphone")), "deny")

    def test_a_stored_allow_is_not_honoured_while_blu_is_driving(self):
        s = self.make()
        s.remember(self.SITE, ("location",), True)
        s.agent_start("task")
        self.assertEqual(s.decide(self.SITE, ("location",)), "ask")
        s.remember(self.SITE, ("location",), False)
        self.assertEqual(s.decide(self.SITE, ("location",)), "deny")  # a refusal still holds

    def test_stored_decisions_are_listed_and_can_be_reset(self):
        s = self.make()
        s.remember(self.SITE, ("camera", "microphone"), True)
        self.assertEqual(s.site_permissions(), [
            {"origin": self.SITE, "feature": "camera", "decision": "allow"},
            {"origin": self.SITE, "feature": "microphone", "decision": "allow"}])
        self.assertTrue(s.reset_permission(self.SITE, "camera")["ok"])
        self.assertEqual(s.decide(self.SITE, ("camera",)), "ask")
        self.assertEqual(s.reset_permission(self.SITE, "camera")["error"], "not_found")

    def test_unknown_features_are_not_stored(self):
        s = self.make()
        s.remember(self.SITE, ("notifications", "clipboard"), True)
        self.assertEqual(s.site_permissions(), [])


class VaultTests(ConfigCase):
    URL = "https://bank.example/login"

    def test_saving_and_listing_never_returns_the_password(self):
        s = self.make()
        self.assertEqual(s.save_login(self.URL, " amina ", "hunter2-secret"), {"ok": True})
        self.assertEqual(s.logins(), [{"origin": "https://bank.example", "username": "amina"}])
        self.assertNotIn("hunter2-secret", json.dumps(s.logins()))

    def test_the_password_is_not_written_to_disk_by_the_browser(self):
        s = self.make()
        s.save_login(self.URL, "amina", "hunter2-secret")
        s.add_bookmark(self.URL, "Bank")
        for path in settings.path().parent.rglob("*"):
            if path.is_file():
                self.assertNotIn("hunter2-secret", path.read_text(errors="ignore"), str(path))

    def test_filling_hands_the_password_to_the_page_and_returns_only_ok(self):
        s = self.make()
        s.save_login(self.URL, "amina", "hunter2-secret")
        seen = []
        result = s.fill_login("https://bank.example/account", lambda u, p: seen.append((u, p)) or True)
        self.assertEqual(result, {"ok": True})
        self.assertEqual(seen, [("amina", "hunter2-secret")])

    def test_a_login_is_only_ever_given_to_the_site_it_was_saved_for(self):
        s = self.make()
        s.save_login(self.URL, "amina", "hunter2-secret")
        for url in ("https://bank.example.evil.test/", "https://evil.test/https://bank.example", "https://bank.example:8443/",
                    "http://bank.example/", "https://sub.bank.example/"):
            seen = []
            result = s.fill_login(url, lambda u, p: seen.append(p) or True)
            self.assertFalse(result["ok"], url)
            self.assertEqual(seen, [], url)

    def test_logins_are_only_saved_and_used_over_https_or_localhost(self):
        s = self.make()
        self.assertEqual(s.save_login("http://shop.example/", "a", "b"), {"ok": False, "error": "insecure"})
        self.assertEqual(s.save_login("http://localhost:8000/", "a", "b"), {"ok": True})
        self.assertTrue(s.fill_login("http://localhost:8000/x", lambda u, p: True)["ok"])

    def test_bad_input_is_refused(self):
        s = self.make()
        self.assertEqual(s.save_login(self.URL, "", "x")["error"], "empty")
        self.assertEqual(s.save_login(self.URL, "a", "")["error"], "empty")
        self.assertEqual(s.save_login("file:///x", "a", "b")["error"], "invalid_url")
        self.assertEqual(s.fill_login("https://none.example/", lambda u, p: True)["error"], "no_login")
        self.assertEqual(s.fill_login("file:///x", lambda u, p: True)["error"], "wrong_site")

    def test_a_failed_fill_says_so(self):
        s = self.make()
        s.save_login(self.URL, "amina", "x")
        self.assertEqual(s.fill_login(self.URL, lambda u, p: False), {"ok": False, "error": "fill_failed"})

    def test_a_login_can_be_forgotten(self):
        s = self.make()
        s.save_login(self.URL, "amina", "x")
        self.assertTrue(s.forget_login("https://bank.example", "amina")["ok"])
        self.assertEqual(s.logins(), [])
        self.assertEqual(s.forget_login("https://bank.example", "amina")["error"], "not_found")


class AgentModeTests(ConfigCase):
    def test_modes(self):
        s = self.make()
        self.assertIsNone(s.agent_state())
        self.assertFalse(s.agent_driving())
        self.assertEqual(s.take_over(), {"ok": False, "error": "not_driving"})
        self.assertEqual(s.agent_start("book a table"), {"ok": True})
        self.assertEqual(s.agent_state(), {"task": "book a table"})
        self.assertTrue(s.agent_driving())
        self.assertEqual(s.agent_start("another")["error"], "agent_busy")
        self.assertEqual(s.take_over(), {"ok": True})
        self.assertFalse(s.agent_driving())
        self.assertEqual(s.agent_start("again"), {"ok": True})  # a new session can begin


class ClearTests(ConfigCase):
    def test_clearing_history_and_permissions_leaves_bookmarks_and_logins(self):
        s = self.make()
        s.record_visit("https://a.example", "A", private=False)
        s.remember("https://a.example", ("camera",), True)
        s.add_bookmark("https://a.example", "A")
        s.save_login("https://a.example", "u", "p")
        self.assertEqual(s.clear(["history", "permissions"]), {"ok": True, "cleared": ["history", "permissions"]})
        self.assertEqual(s.history(), [])
        self.assertEqual(s.site_permissions(), [])
        self.assertEqual(len(s.bookmarks()), 1)
        self.assertEqual(len(s.logins()), 1)

    def test_unknown_kinds_are_refused(self):
        s = self.make()
        for bad in ([], ["bookmarks"], ["history", "passwords"], None, "history"):
            self.assertEqual(s.clear(bad)["error"], "invalid_kind", bad)


if __name__ == "__main__":
    unittest.main()

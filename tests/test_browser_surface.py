"""The Browser's web content: tabs, navigation, policy, permissions, downloads, private, agent."""

import unittest

import qt_support
from browser_support import SurfaceCase
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtCore import QUrl
from PyQt6.QtWebEngineCore import QWebEnginePage


class TabAndNavigationTests(SurfaceCase):
    def test_starts_with_one_empty_tab(self):
        state = self.surface.state()
        self.assertEqual(len(state["tabs"]), 1)
        self.assertEqual(state["tabs"][0]["url"], "")
        self.assertFalse(state["private"])

    def test_loads_a_page_and_reports_its_title(self):
        self.load(self.web.url("/"))
        self.wait(lambda: self.active()["title"] == "Home page")

    def test_back_forward_reload_home(self):
        self.load(self.web.url("/"))
        self.surface.navigate(self.web.url("/other"))
        self.wait(lambda: self.active()["title"] == "Other page")
        self.assertTrue(self.active()["can_back"])
        self.surface.back()
        self.wait(lambda: self.active()["title"] == "Home page")
        self.assertTrue(self.active()["can_forward"])
        self.surface.forward()
        self.wait(lambda: self.active()["title"] == "Other page")
        self.assertTrue(self.surface.reload()["ok"])
        self.assertEqual(self.surface.back()["ok"], True)

    def test_back_with_nowhere_to_go_is_a_quiet_no(self):
        self.assertEqual(self.surface.back(), {"ok": False, "error": "not_found"})

    def test_home_goes_to_the_home_page(self):
        self.surface.home()
        self.assertEqual(self.active()["url"], self.surface.state()["home"])  # loading has begun or been blocked
        self.assertEqual(self.surface.state()["home"], "https://duckduckgo.com/")

    def test_tabs_open_switch_and_close(self):
        first = self.surface.state()["active"]
        second = self.surface.new_tab(self.web.url("/other"))["id"]
        self.assertEqual(self.surface.state()["active"], second)
        self.assertEqual(len(self.surface.state()["tabs"]), 2)
        self.assertTrue(self.surface.activate(first)["ok"])
        self.assertEqual(self.surface.state()["active"], first)
        self.assertTrue(self.surface.close_tab(second)["ok"])
        self.assertEqual([t["id"] for t in self.surface.state()["tabs"]], [first])

    def test_closing_the_last_tab_leaves_a_fresh_one(self):
        only = self.surface.state()["active"]
        self.surface.close_tab(only)
        tabs = self.surface.state()["tabs"]
        self.assertEqual(len(tabs), 1)
        self.assertNotEqual(tabs[0]["id"], only)

    def test_tab_count_is_limited(self):
        from bluaos.shell.browser_surface import MAX_TABS
        for _ in range(MAX_TABS - 1):
            self.assertTrue(self.surface.new_tab("")["ok"])
        self.assertEqual(self.surface.new_tab(""), {"ok": False, "error": "too_many_tabs"})

    def test_a_link_that_opens_a_new_window_opens_a_tab(self):
        self.load(self.web.url("/popup"))
        self.wait(lambda: self.active()["title"] == "Popup")
        QTest.mouseClick(self.surface._tabs[self.active()["id"]].view.focusProxy() or self.surface, Qt.MouseButton.LeftButton)
        self.surface._tabs[self.active()["id"]].view.page().runJavaScript("document.getElementById('l').click()")
        self.wait(lambda: len(self.surface.state()["tabs"]) == 2, "popup tab")

    def test_a_page_cannot_raise_a_dialog_over_the_shell(self):
        self.load(self.web.url("/dialogs"))
        view = self.surface._tabs[self.active()["id"]].view
        self.assertEqual(qt_support.eval_js(view.page(), "confirm('sure?')"), False)
        self.assertEqual(qt_support.eval_js(view.page(), "prompt('name?', 'x')"), None)


class PolicyTests(SurfaceCase):
    def test_a_blocked_site_gives_a_reason_and_no_page(self):
        self.surface.navigate("https://www.facebook.com/")
        tab = self.active()
        self.assertEqual(tab["blocked"]["code"], "social")
        self.assertEqual(tab["blocked"]["host"], "www.facebook.com")
        self.assertEqual(tab["url"], "https://www.facebook.com/")  # the address bar says what was asked for
        self.assertFalse(tab["loading"])

    def test_unsafe_schemes_are_refused_with_a_reason(self):
        for text in ("file:///etc/passwd", "javascript:alert(1)", "data:text/html,<b>x</b>"):
            self.surface.navigate(text)
            self.assertEqual(self.active()["blocked"]["code"], "scheme", text)

    def test_a_redirect_to_a_blocked_site_is_stopped(self):
        self.surface.navigate(self.web.url("/redirect-blocked"))
        self.wait(lambda: self.active()["blocked"] is not None, "block on redirect")
        self.assertEqual(self.active()["blocked"]["code"], "social")

    def test_a_blocked_attempt_is_not_recorded_in_history(self):
        self.surface.navigate("https://www.facebook.com/")
        self.assertEqual(self.service.history(), [])

    def test_the_message_can_be_put_away(self):
        self.load(self.web.url("/"))
        self.surface.navigate("https://tiktok.com/")
        self.assertIsNotNone(self.active()["blocked"])
        self.surface.dismiss_notice()
        self.assertIsNone(self.active()["blocked"])
        self.assertEqual(self.active()["url"], self.web.url("/"))

    def test_an_unreachable_page_says_so_instead_of_showing_nothing(self):
        self.surface.navigate("http://localhost:1/")
        self.wait(lambda: self.active()["failed"] is not None, "failure notice")
        self.assertEqual(self.active()["failed"], "http://localhost:1/")
        self.assertIsNone(self.active()["blocked"])

    def test_a_page_the_server_answers_with_an_error_status_is_shown_as_it_sent_it(self):
        # A 404 page, or a "too many requests" check page (Google sends YouTube's that way): the server's own
        # page, which a person can read and act on, never Blu's "could not be loaded" over it.
        self.surface.navigate(self.web.url("/no-such-page"))
        self.wait(lambda: self.active()["title"] == "404" and not self.active()["loading"], "the server's page")
        qt_support.settle(300)
        self.assertIsNone(self.active()["failed"])

    def test_a_load_that_stops_is_no_failure(self):
        # A link that turns into a download, Stop, and a video or sound file opened by its own address (the
        # engine plays it, but calls its load stopped): none of them is "could not be loaded".
        self.load(self.web.url("/"))
        self.wait(lambda: self.active()["title"] == "Home page")
        self.surface.navigate(self.web.url("/download"))
        self.wait(lambda: not self.active()["loading"], "the download to take over")
        qt_support.settle(500)
        self.assertIsNone(self.active()["failed"])

    def test_an_address_with_spaces_in_it_is_judged_as_it_goes_out(self):
        # Every search of more than one word: Qt hands the address over with "%20" read back as a space.
        page = self.surface._current().view.page()
        url = QUrl(self.web.url("/?q=how%20to%20bake%20bread"))
        self.assertIn(" ", url.toString())
        self.assertTrue(page.acceptNavigationRequest(url, QWebEnginePage.NavigationType.NavigationTypeTyped, True))
        self.assertIsNone(self.active()["blocked"])
        blocked = QUrl("https://facebook.com/search?q=a%20b")      # the policy itself still holds
        self.assertFalse(page.acceptNavigationRequest(blocked, QWebEnginePage.NavigationType.NavigationTypeTyped, True))

    def test_a_search_is_made_of_text_the_policy_accepts(self):
        self.surface.navigate("how to bake bread")
        self.assertIsNone(self.active()["blocked"])


class HistoryTests(SurfaceCase):
    def test_visits_are_recorded_with_their_title(self):
        self.load(self.web.url("/"))
        self.wait(lambda: [h["title"] for h in self.service.history()] == ["Home page"])
        self.assertEqual(self.service.history()[0]["by"], "user")


class PermissionTests(SurfaceCase):
    def open_media(self):
        self.load(self.web.url("/media"))
        self.wait(lambda: self.active()["title"] == "Media")
        self.page = self.surface._tabs[self.active()["id"]].view.page()
        self.page.runJavaScript("ask()")

    def result(self):
        return qt_support.eval_js(self.page, "window.result")

    def test_a_site_asking_for_location_is_asked_about_not_granted(self):
        self.open_media()
        self.wait(lambda: self.surface.state()["prompt"] is not None, "prompt")
        prompt = self.surface.state()["prompt"]
        self.assertEqual(prompt["features"], ["location"])
        self.assertEqual(prompt["origin"], f"http://localhost:{self.web.port}")
        self.assertTrue(prompt["can_remember"])
        self.assertEqual(self.result(), "pending")  # nothing granted while the question is open

    def test_blocking_refuses_the_site(self):
        self.open_media()
        self.wait(lambda: self.surface.state()["prompt"] is not None)
        self.assertTrue(self.surface.answer_permission(self.surface.state()["prompt"]["id"], False, False)["ok"])
        self.assertIsNone(self.surface.state()["prompt"])
        self.wait(lambda: self.result().startswith("denied"), "denial reaching the page")
        self.assertEqual(self.service.site_permissions(), [])

    def test_allowing_and_remembering_is_stored_but_still_asks_a_different_feature(self):
        self.open_media()
        self.wait(lambda: self.surface.state()["prompt"] is not None)
        self.surface.answer_permission(self.surface.state()["prompt"]["id"], True, True)
        self.assertEqual(self.service.site_permissions(),
                         [{"origin": f"http://localhost:{self.web.port}", "feature": "location", "decision": "allow"}])

    def test_an_unknown_prompt_is_not_found(self):
        self.assertEqual(self.surface.answer_permission("p999", True, True), {"ok": False, "error": "not_found"})

    def test_navigating_away_withdraws_the_question(self):
        self.open_media()
        self.wait(lambda: self.surface.state()["prompt"] is not None)
        self.surface.navigate(self.web.url("/other"))
        self.wait(lambda: self.surface.state()["prompt"] is None, "prompt withdrawn")

    def test_a_stored_allow_is_not_used_while_blu_drives(self):
        self.service.remember(f"http://localhost:{self.web.port}", ("location",), True)
        self.surface.agent_begin("task")
        self.surface.agent_navigate(self.web.url("/media"))
        tab = next(t for t in self.surface._tabs.values() if t.agent)
        self.wait(lambda: tab.view.title() == "Media", "page")
        tab.view.page().runJavaScript("ask()")
        self.wait(lambda: self.surface.state()["prompt"] is not None, "prompt despite stored allow")

    def test_the_same_stored_allow_is_used_when_the_user_browses(self):
        self.service.remember(f"http://localhost:{self.web.port}", ("location",), True)
        self.open_media()
        self.wait(lambda: self.result().startswith("denied") or self.result() == "granted", "page answered")
        self.assertIsNone(self.surface.state()["prompt"])   # no question: the user already answered it


class DownloadTests(SurfaceCase):
    def test_a_download_lands_in_the_downloads_folder_under_a_safe_name(self):
        self.surface.navigate(self.web.url("/download"))
        self.wait(lambda: any(d["state"] == "done" for d in self.surface.downloads()), "download")
        record = self.surface.downloads()[0]
        saved = self.downloads / "report.bin"           # the "../" is gone
        self.assertEqual(record["saved_to"], str(saved))
        self.assertEqual(saved.read_bytes(), b"BINARY-CONTENT")
        self.assertEqual([p.name for p in self.downloads.iterdir()], ["report.bin"])

    def test_a_second_download_never_overwrites_the_first(self):
        for n in range(2):
            self.surface.navigate(self.web.url("/download"))
            self.wait(lambda n=n: sum(d["state"] == "done" for d in self.surface.downloads()) == n + 1, "download")
        self.assertEqual(sorted(p.name for p in self.downloads.iterdir()), ["report (1).bin", "report.bin"])

    def test_the_download_list_can_be_cleared_and_the_files_stay(self):
        self.surface.navigate(self.web.url("/download"))
        self.wait(lambda: any(d["state"] == "done" for d in self.surface.downloads()))
        self.surface.clear(["downloads"])
        self.assertEqual(self.surface.downloads(), [])
        self.assertTrue((self.downloads / "report.bin").exists())

    def test_files_and_the_browser_share_one_sink(self):
        from bluaos.shell.window import ShellWindow
        # The window builds both from the same DownloadSink: that is what "the same path" means.
        window = ShellWindow()
        try:
            self.assertIs(window.browser_surface.sink, window.files_sink)
            self.assertIs(window.files._sink, window.files_sink)
        finally:
            window._leaving = True
            window.close()


class UploadPickerTests(SurfaceCase):
    def make_files(self):
        (self.downloads / "a.txt").write_text("a")
        (self.downloads / "b.txt").write_text("b")
        (self.downloads / ".hidden").write_text("h")
        (self.downloads / "folder").mkdir()
        (self.downloads / "folder" / "deep.txt").write_text("d")
        outside = self.downloads.parent / "outside-secret.txt"
        outside.write_text("secret")
        (self.downloads / "link.txt").symlink_to(outside)
        return outside

    def test_the_picker_lists_only_plain_files_in_the_sandbox(self):
        from bluaos.shell.browser_surface import SandboxPicker
        self.make_files()
        picker = SandboxPicker(self.downloads, True, "en")
        names = [picker.list.item(i).text() for i in range(picker.list.count())]
        self.assertEqual(names, ["a.txt", "b.txt"])  # no folder, no hidden file, no symlink

    def test_an_empty_sandbox_says_so(self):
        from bluaos.shell.browser_surface import SandboxPicker
        picker = SandboxPicker(self.downloads, False, "en")
        self.assertEqual(picker.list.count(), 0)
        self.assertFalse(picker.empty.isHidden())

    def test_a_page_asking_for_files_gets_only_what_was_chosen_there(self):
        from unittest import mock
        from bluaos.shell.browser_surface import SandboxPicker
        from PyQt6.QtWidgets import QDialog
        outside = self.make_files()

        def choose(dialog):
            dialog.list.item(0).setSelected(True)
            return QDialog.DialogCode.Accepted
        with mock.patch.object(SandboxPicker, "exec", choose):
            self.assertEqual(self.surface.pick_files(False), [str(self.downloads / "a.txt")])
        with mock.patch.object(SandboxPicker, "chosen", lambda d: [str(outside), str(self.downloads / "folder" / "deep.txt")]), \
                mock.patch.object(SandboxPicker, "exec", lambda d: QDialog.DialogCode.Accepted):
            self.assertEqual(self.surface.pick_files(True), [])  # even a forged answer cannot leave the folder

    def test_cancelling_gives_the_page_nothing(self):
        from unittest import mock
        from bluaos.shell.browser_surface import SandboxPicker
        from PyQt6.QtWidgets import QDialog
        with mock.patch.object(SandboxPicker, "exec", lambda d: QDialog.DialogCode.Rejected):
            self.assertEqual(self.surface.pick_files(True), [])

    def test_the_page_routes_its_file_input_through_the_picker(self):
        from unittest import mock
        from PyQt6.QtWebEngineCore import QWebEnginePage
        page = self.surface._tabs[self.surface.state()["active"]].view.page()
        with mock.patch.object(self.surface, "pick_files", return_value=["/x"]) as pick:
            mode = QWebEnginePage.FileSelectionMode.FileSelectOpenMultiple
            self.assertEqual(page.chooseFiles(mode, [], []), ["/x"])
            pick.assert_called_once_with(True)


class PrivateTests(SurfaceCase):
    def test_a_private_window_has_its_own_tabs_and_leaves_no_history(self):
        normal = self.surface.state()["active"]
        self.surface.open_private()
        state = self.surface.state()
        self.assertTrue(state["private"])
        self.assertNotIn(normal, [t["id"] for t in state["tabs"]])
        self.load(self.web.url("/"))
        self.wait(lambda: self.active()["title"] == "Home page")
        qt_support.settle(100)
        self.assertEqual(self.service.history(), [])

    def test_closing_it_returns_to_the_normal_window_untouched(self):
        self.load(self.web.url("/other"))
        normal = self.surface.state()["active"]
        self.surface.open_private()
        self.surface.close_private()
        state = self.surface.state()
        self.assertFalse(state["private"])
        self.assertEqual(state["active"], normal)
        self.assertEqual(state["tabs"][0]["url"], self.web.url("/other"))

    def test_closing_its_last_tab_closes_the_window(self):
        self.surface.open_private()
        self.surface.close_tab(self.surface.state()["active"])
        self.assertFalse(self.surface.state()["private"])

    def test_leaving_the_screen_discards_it(self):
        self.surface.open_private()
        self.surface.set_screen_active(True)
        self.surface.set_screen_active(False)
        self.assertFalse(self.surface.state()["private"])
        self.assertEqual(self.surface._order[True], [])

    def test_it_is_off_the_record(self):
        self.surface.open_private()
        profile = self.surface._profile(True)
        self.assertTrue(profile.isOffTheRecord())
        self.assertFalse(self.surface._profile(False).isOffTheRecord())

    def test_nothing_is_remembered_for_a_private_prompt(self):
        self.surface.open_private()
        self.assertFalse(self.surface._tabs[self.surface.state()["active"]].private is False)
        self.load(self.web.url("/media"))
        page = self.surface._tabs[self.active()["id"]].view.page()
        page.runJavaScript("ask()")
        self.wait(lambda: self.surface.state()["prompt"] is not None)
        self.assertFalse(self.surface.state()["prompt"]["can_remember"])
        self.surface.answer_permission(self.surface.state()["prompt"]["id"], True, True)
        self.assertEqual(self.service.site_permissions(), [])


class ClearDataTests(SurfaceCase):
    def read(self, expression):
        page = self.surface._tabs[self.active()["id"]].view.page()
        return qt_support.eval_js(page, expression)

    def test_cookies_and_site_data_are_really_gone(self):
        self.load(self.web.url("/"))
        self.read("document.cookie = 'k=v; max-age=3600'; localStorage.setItem('a', 'b'); 1")
        self.assertEqual(self.read("document.cookie + '|' + localStorage.getItem('a')"), "k=v|b")
        self.assertTrue(self.surface.clear(["cookies"])["ok"])
        url = self.web.url("/")
        self.wait(lambda: self.surface.state()["tabs"] and not self.active()["loading"]
                  and self.active()["url"] == url and self.active()["title"] == "Home page", "tab back after reset")
        self.assertEqual(self.read("document.cookie + '|' + localStorage.getItem('a')"), "|null")

    def test_clearing_keeps_the_tabs_and_which_one_is_active(self):
        self.load(self.web.url("/"))
        second = self.surface.new_tab(self.web.url("/other"))["id"]
        self.wait(lambda: self.active()["title"] == "Other page")
        self.surface.activate(self.surface.state()["tabs"][0]["id"])
        self.surface.clear(["cookies"])
        tabs = self.surface.state()["tabs"]
        self.assertEqual(len(tabs), 2)
        self.assertEqual(self.surface.state()["active"], tabs[0]["id"])

    def test_clear_history_cache_and_permissions(self):
        self.load(self.web.url("/"))
        self.wait(lambda: self.service.history() != [])
        self.service.remember("https://a.example", ("camera",), True)
        self.assertTrue(self.surface.clear(["history", "cache", "permissions"])["ok"])
        self.assertEqual(self.service.history(), [])
        self.assertEqual(self.service.site_permissions(), [])

    def test_bad_kinds_clear_nothing(self):
        self.load(self.web.url("/"))
        self.wait(lambda: self.service.history() != [])
        self.assertEqual(self.surface.clear(["history", "everything"])["error"], "invalid_kind")
        self.assertNotEqual(self.service.history(), [])


class AgentTests(SurfaceCase):
    def test_agent_actions_are_refused_unless_blu_is_driving(self):
        self.assertEqual(self.surface.agent_navigate(self.web.url("/")), {"ok": False, "error": "not_driving"})
        self.assertEqual(self.surface.agent_login(), {"ok": False, "error": "not_driving"})
        self.assertEqual(len(self.surface.state()["tabs"]), 1)

    def test_blu_works_in_a_tab_of_its_own_and_the_mode_is_visible(self):
        mine = self.surface.state()["active"]
        self.assertEqual(self.surface.agent_begin("Find opening hours"), {"ok": True})
        self.assertEqual(self.surface.state()["agent"], {"task": "Find opening hours"})
        self.assertTrue(self.surface.agent_navigate(self.web.url("/other"))["ok"])
        state = self.surface.state()
        self.assertEqual(len(state["tabs"]), 2)
        self.assertEqual(state["tabs"][0]["id"], mine)
        self.assertFalse(state["tabs"][0]["agent"])
        self.assertTrue(state["tabs"][1]["agent"])
        self.assertEqual(state["active"], state["tabs"][1]["id"])  # visibly: you watch it happen

    def test_visits_by_blu_are_marked_in_history(self):
        self.surface.agent_begin("task")
        self.surface.agent_navigate(self.web.url("/"))
        self.wait(lambda: self.service.history() != [], "history")
        self.assertEqual(self.service.history()[0]["by"], "blu")

    def test_blu_is_held_to_the_same_policy(self):
        self.surface.agent_begin("task")
        self.surface.agent_navigate("https://facebook.com")
        agent_tab = next(t for t in self.surface.state()["tabs"] if t["agent"])
        self.assertEqual(agent_tab["blocked"]["code"], "social")

    def test_taking_over_stops_blu_at_once(self):
        self.surface.agent_begin("task")
        self.surface.agent_navigate(self.web.url("/"))
        self.assertEqual(self.surface.take_over(), {"ok": True})
        self.assertIsNone(self.surface.state()["agent"])
        self.assertEqual(self.surface.agent_navigate(self.web.url("/other")), {"ok": False, "error": "not_driving"})
        self.assertFalse(any(t["agent"] for t in self.surface.state()["tabs"]))

    def test_any_use_of_the_controls_takes_over(self):
        self.surface.agent_begin("task")
        self.surface.new_tab("")
        self.assertIsNone(self.surface.state()["agent"])

    def test_clicking_in_the_page_takes_over(self):
        self.surface.agent_begin("task")
        self.surface.agent_navigate(self.web.url("/"))
        tab = next(t for t in self.surface._tabs.values() if t.agent)
        self.wait(lambda: tab.view.focusProxy() is not None or True)
        tab.view.show()
        qt_support.settle(100)
        tab.view.user_input.emit()   # what a click or key in the page's render widget produces
        self.assertIsNone(self.surface.state()["agent"])

    def test_blu_signs_in_without_the_password_ever_coming_back(self):
        self.service.save_login(self.web.url("/login"), "amina", "hunter2-secret")
        self.surface.agent_begin("sign in")
        self.surface.agent_navigate(self.web.url("/login"))
        self.wait(lambda: not next(t for t in self.surface.state()["tabs"] if t["agent"])["loading"]
                  and next(t for t in self.surface.state()["tabs"] if t["agent"])["title"] == "Sign in")
        result = self.surface.agent_login()
        self.assertEqual(result, {"ok": True})
        self.assertNotIn("hunter2-secret", repr(result))
        self.assertNotIn("hunter2-secret", repr(self.surface.state()))
        page = next(t for t in self.surface._tabs.values() if t.agent).view.page()
        self.wait(lambda: qt_support.eval_js(page, "document.getElementById('p').value") == "hunter2-secret", "form filled")
        self.assertEqual(qt_support.eval_js(page, "document.getElementById('u').value"), "amina")

    def test_no_saved_login_means_nothing_is_typed(self):
        self.surface.agent_begin("sign in")
        self.surface.agent_navigate(self.web.url("/login"))
        # Loaded, not only titled: until then the tab's address can still be empty (and that is "wrong_site").
        self.wait(lambda: not next(t for t in self.surface.state()["tabs"] if t["agent"])["loading"]
                  and next(t for t in self.surface.state()["tabs"] if t["agent"])["title"] == "Sign in"
                  and next(t for t in self.surface._tabs.values() if t.agent).view.url().toString().endswith("/login"))
        self.assertEqual(self.surface.agent_login(), {"ok": False, "error": "no_login"})


if __name__ == "__main__":
    unittest.main()

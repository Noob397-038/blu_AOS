"""Google Chrome in Blu AOS (Siam, 8 Nov 2026): the Browser, and Blu's own Chrome for its meetings, driven over the
DevTools pipe. The real Chrome is used where it is on this machine (BLUAOS_TEST_CHROME: its program), headless."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import qt_support  # noqa: F401  (sets up headless Qt; must come first)
from bluaos import chrome
from bluaos.accounts import AccountsService

REAL = os.environ.get("BLUAOS_TEST_CHROME") or str(Path.home() / "bluaos-build/chrome/root/opt/google/chrome/chrome")


class ChromeTests(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.mkdtemp(prefix="blu-chrome-")
        self.env = mock.patch.dict(os.environ, {"XDG_DATA_HOME": self.data, "BLUAOS_CHROME": "/bin/true",
                                                "BLUAOS_CHROME_FLAGS": ""})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_each_profile_its_own_folder_and_window_class_and_only_blus_has_the_pipe(self):
        admin = chrome.command("admin", "https://example.org")
        blu = chrome.command("blu", "https://meet.google.com/abc-defg-hij", agent=True)
        self.assertIn(f"--user-data-dir={self.data}/bluaos/chrome/admin", admin)
        self.assertIn("--class=bluchrome-admin", admin)
        self.assertNotIn("--remote-debugging-pipe", admin)            # nothing drives the admin's Chrome
        self.assertIn("--remote-debugging-pipe", blu)
        self.assertFalse(any(a.startswith("--remote-debugging-port") for a in admin + blu))   # never on the network
        self.assertEqual(blu[-1], "https://meet.google.com/abc-defg-hij")
        with self.assertRaises(ValueError):
            chrome.profile_dir("../x")

    def test_no_chrome_is_said_so(self):
        with mock.patch.dict(os.environ, {"BLUAOS_CHROME": ""}):
            self.assertFalse(chrome.present())
            self.assertEqual(chrome.ChromeAgent().open("https://x")["error"], "no_chrome")

    def test_settings_shows_the_sign_in_only_with_chrome(self):
        class Vault:
            def ask(self, request):
                return {"ok": True, "names": [], "set_up": True, "unlocked": True}
        accounts = AccountsService(vault=Vault().ask)
        self.assertEqual(accounts.sign_in_google()["error"], "no_chrome")
        accounts.use_google_sign_in(lambda: {"ok": True})
        self.assertTrue(accounts.sign_in_google()["ok"])


@unittest.skipUnless(os.access(REAL, os.X_OK), "no Chrome on this machine")
class RealChromeTests(unittest.TestCase):
    """Blu's steps run in the real Chrome: a page's button found by its label, and a second page after navigating."""

    def test_blus_steps_run_in_its_own_chrome(self):
        data = tempfile.mkdtemp(prefix="blu-chrome-")
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": data, "BLUAOS_CHROME": REAL,
                                          "BLUAOS_CHROME_FLAGS": "--no-sandbox --headless=new"}):
            agent = chrome.ChromeAgent()
            try:
                self.assertTrue(agent.open("data:text/html,<button aria-label='Ask to join'>Ask</button>")["ok"])
                got = []
                qt_support.wait_until(lambda: False, 3000)
                agent.run("JSON.stringify({label: document.querySelector('button').getAttribute('aria-label')})",
                          got.append)
                self.assertTrue(qt_support.wait_until(lambda: got, 20000))
                self.assertEqual(json.loads(got[0]), {"label": "Ask to join"})
                self.assertTrue(agent.open("data:text/html,<h1>in</h1>")["ok"])
                qt_support.wait_until(lambda: False, 1500)
                agent.run("document.querySelector('h1').textContent", got.append)
                self.assertTrue(qt_support.wait_until(lambda: len(got) == 2, 20000))
                self.assertEqual(got[1], "in")
            finally:
                agent.stop()


if __name__ == "__main__":
    unittest.main()

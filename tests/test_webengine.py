"""The web engine's flags (bluaos/webengine.py): sound in the shell's own process, merged into flags already given."""

import unittest

from bluaos import webengine


class FlagTests(unittest.TestCase):
    def test_the_audio_process_is_turned_off_whatever_was_given(self):
        self.assertEqual(webengine.with_features_off(""), "--disable-features=AudioServiceOutOfProcess")
        self.assertEqual(webengine.with_features_off("--disable-gpu"),
                         "--disable-gpu --disable-features=AudioServiceOutOfProcess")
        self.assertEqual(webengine.with_features_off("--disable-features=Foo,Bar --no-sandbox"),     # one switch, merged
                         "--disable-features=Foo,Bar,AudioServiceOutOfProcess --no-sandbox")
        once = webengine.with_features_off("--disable-gpu")
        self.assertEqual(webengine.with_features_off(once), once)                                 # never twice

    def test_prepare_sets_the_environment_the_engine_reads(self):
        environ = {"QTWEBENGINE_CHROMIUM_FLAGS": "--disable-gpu"}
        webengine.prepare(environ)
        self.assertIn("AudioServiceOutOfProcess", environ["QTWEBENGINE_CHROMIUM_FLAGS"])


if __name__ == "__main__":
    unittest.main()


class PresentAsChromeTests(unittest.TestCase):
    def test_the_browser_is_seen_as_current_chrome(self):
        # 6 Nov, the ASUS: "WhatsApp works with Google Chrome 100+" in Blu AOS's Browser (Chromium 134 underneath).
        import qt_support  # noqa: F401
        from PyQt6.QtWebEngineCore import QWebEngineProfile
        from bluaos.webengine import present_as_chrome
        profile = QWebEngineProfile()
        present_as_chrome(profile)
        agent = profile.httpUserAgent()
        self.assertNotIn("QtWebEngine", agent)
        self.assertRegex(agent, r"Chrome/1\d\d\.")
        self.assertIn("Google Chrome", profile.clientHints().fullVersionList())

import json
import unittest

import qt_support
from bluaos import settings, theme
from bluaos.preferences import Preferences, normalise_accent


class NormaliseAccentTests(unittest.TestCase):
    def test_uppercases_valid_colours(self):
        self.assertEqual(normalise_accent("#4c8dff"), "#4C8DFF")

    def test_rejects_malformed(self):
        for bad in ("4C8DFF", "#4C8DF", "#4C8DFFAA", "#GGGGGG", "blue", "", None, 5):
            self.assertIsNone(normalise_accent(bad), bad)

    def test_rejects_colours_that_vanish_on_the_background(self):
        for dark in ("#000000", "#0B0D12", "#10131A", "#222222"):
            self.assertIsNone(normalise_accent(dark), dark)


class PreferencesTests(qt_support.ConfigTestCase):
    def test_defaults(self):
        prefs = Preferences()
        self.assertEqual(prefs.language, "en")
        self.assertEqual(prefs.accent, theme.DEFAULT_ACCENT)

    def test_choices_survive_a_restart(self):
        first = Preferences()
        self.assertTrue(first.set_language("bn"))
        self.assertTrue(first.set_accent("#ffb020"))
        theme.set_accent(theme.DEFAULT_ACCENT)
        second = Preferences()
        self.assertEqual((second.language, second.accent), ("bn", "#FFB020"))
        self.assertEqual(theme.ACCENT, "#FFB020")  # applied on load, before any widget paints

    def test_bad_saved_values_fall_back_to_defaults(self):
        settings.path().parent.mkdir(parents=True, exist_ok=True)
        settings.path().write_text(json.dumps({"language": "klingon", "accent": "#000000"}))
        prefs = Preferences()
        self.assertEqual((prefs.language, prefs.accent), ("en", theme.DEFAULT_ACCENT))

    def test_set_language_rejects_unknown(self):
        prefs = Preferences()
        self.assertFalse(prefs.set_language("fr"))
        self.assertEqual(prefs.language, "en")
        self.assertIsNone(settings.get("language"))

    def test_set_accent_rejects_unusable(self):
        prefs = Preferences()
        self.assertFalse(prefs.set_accent("#000000"))
        self.assertFalse(prefs.set_accent("red"))
        self.assertEqual(prefs.accent, theme.DEFAULT_ACCENT)

    def test_signals_fire_on_change_only(self):
        prefs = Preferences()
        languages, accents = [], []
        prefs.language_changed.connect(languages.append)
        prefs.accent_changed.connect(accents.append)
        prefs.set_language("en")           # already English
        prefs.set_language("bn")
        prefs.set_language("bn")
        prefs.set_accent(theme.DEFAULT_ACCENT)
        prefs.set_accent("#2ec4d6")
        prefs.set_accent("#2EC4D6")
        self.assertEqual(languages, ["bn"])
        self.assertEqual(accents, ["#2EC4D6"])

    def test_accent_updates_the_theme(self):
        Preferences().set_accent("#9B7BFF")
        self.assertEqual(theme.ACCENT, "#9B7BFF")


if __name__ == "__main__":
    unittest.main()

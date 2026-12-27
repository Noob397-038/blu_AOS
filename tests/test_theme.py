import unittest

import qt_support
from bluaos import theme
from bluaos.preferences import ACCENT_PRESETS, MIN_CONTRAST


class ThemeTests(qt_support.ConfigTestCase):
    def test_default_accent_is_blu_blue(self):
        self.assertEqual(theme.DEFAULT_ACCENT, "#139BFF")              # the design's electric blue (design/tokens.json)
        self.assertEqual(theme.ACCENT, theme.DEFAULT_ACCENT)

    def test_set_accent_changes_what_widgets_read_and_the_css(self):
        theme.set_accent("#3DD68C")
        self.assertEqual(theme.ACCENT, "#3DD68C")
        self.assertIn("--blu-accent:#3DD68C", theme.css())

    def test_contrast_extremes(self):
        self.assertAlmostEqual(theme.contrast_with_background(theme.BACKGROUND), 1.0, places=3)
        self.assertGreater(theme.contrast_with_background("#FFFFFF"), 15)

    def test_every_preset_is_visible_on_the_background(self):
        for colour in ACCENT_PRESETS:
            self.assertGreaterEqual(theme.contrast_with_background(colour), MIN_CONTRAST, colour)

    def test_failure_colour_is_in_the_palette_and_visible(self):
        self.assertIn(f"--blu-danger:{theme.DANGER}", theme.css())
        self.assertGreaterEqual(theme.contrast_with_background(theme.DANGER), 4.5)
        self.assertNotEqual(theme.DANGER, theme.ACCENT)  # a failure must never look like Blu

    def test_default_accent_is_the_first_preset(self):
        self.assertEqual(ACCENT_PRESETS[0], theme.DEFAULT_ACCENT)


if __name__ == "__main__":
    unittest.main()

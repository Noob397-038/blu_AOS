"""The bundled typeface: present, licensed, and what native widgets get by name."""

import unittest

import qt_support  # noqa: F401
from PyQt6.QtGui import QFont, QFontDatabase, QFontInfo, QRawFont

from bluaos import fonts, i18n, theme
from bluaos.shell.cards import font


class FontTests(unittest.TestCase):
    def test_every_weight_is_bundled_with_its_licence(self):
        self.assertEqual(len(fonts.files()), 11)            # the shell's own and Bangla's, four weights each; three of Plex Mono
        for path in fonts.files():
            self.assertTrue(path.is_file(), path.name)
        for family in ("Inter", "NotoSansBengali", "IBMPlexMono"):
            self.assertIn("SIL Open Font License", (fonts.FONTS_DIR / f"{family}-LICENSE.txt").read_text())

    def test_bangla_is_drawn_in_the_bundled_face_whatever_the_machine_has(self):
        self.assertTrue(fonts.load())
        self.assertIn(fonts.BANGLA, QFontDatabase.families())
        self.assertIn(fonts.BANGLA.lower(), [name.lower() for name in QFont.substitutes(theme.FONT)])
        # Every Bangla letter the shell's own words use has a shape in it: none comes out as a box.
        raw = QRawFont(str(fonts.FONTS_DIR / "NotoSansBengali-Regular.ttf"), 16)
        used = {letter for words in i18n.STRINGS.values() for letter in words["bn"] if "\u0980" <= letter <= "\u09ff"}
        self.assertGreater(len(used), 40)
        self.assertEqual([letter for letter in sorted(used) if not raw.supportsCharacter(letter)], [])

    def test_loading_makes_the_family_available_in_each_weight(self):
        self.assertTrue(fonts.load())
        self.assertTrue(fonts.load())      # and again is harmless
        self.assertIn(theme.FONT, QFontDatabase.families())
        for weight in fonts.WEIGHTS.values():
            face = QFont(theme.FONT)
            face.setWeight(QFont.Weight(weight))
            self.assertEqual(QFontInfo(face).family(), theme.FONT)
            self.assertEqual(QFontInfo(face).weight(), weight)

    def test_native_widgets_ask_for_it(self):
        self.assertEqual(font(13).family(), theme.FONT)

    def test_the_web_screens_load_the_same_files(self):
        css = (fonts.FONTS_DIR.parents[2] / "screens" / "_shared" / "app.css").read_text()
        for path in fonts.files():
            self.assertIn(f"bluaos/data/fonts/{path.name}", css)


if __name__ == "__main__":
    unittest.main()

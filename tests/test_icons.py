"""The shell's icons: the drawn set (the apps, power, notifications, the status area) and the line set
(the working marks inside the apps). Every icon draws, no two are the same, and the web screens get the same data."""

import json
import unittest

import qt_support  # noqa: F401
from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QColor, QImage, QPainter

from bluaos import icons, svg
from bluaos.shell.sidebar import APPS

# Pairs that are one drawing on purpose: the same Lucide icon under the name of each place it is used.
SAME_ON_PURPOSE = [{a, b} for a in icons.LUCIDE for b in icons.LUCIDE if a < b and icons.LUCIDE[a] == icons.LUCIDE[b]]


def drawn(name: str, size: int = 48, filled: bool = False) -> bytes:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    icons.paint(painter, name, QRectF(0, 0, size, size), QColor("white"), filled=filled)
    painter.end()
    return bytes(image.constBits().asarray(size * size * 4))


class IconSetTests(unittest.TestCase):
    def test_every_icon_draws_something_inside_its_box(self):
        for name in icons.ICONS:
            path = icons.path(name)
            self.assertFalse(path.isEmpty(), name)
            box = path.boundingRect()
            self.assertGreaterEqual(box.left(), 0.5, name)
            self.assertGreaterEqual(box.top(), 0.5, name)
            self.assertLessEqual(box.right(), icons.GRID - 0.5, name)
            self.assertLessEqual(box.bottom(), icons.GRID - 0.5, name)
            self.assertTrue(any(drawn(name)), name)

    def test_no_two_icons_are_the_same_drawing_unless_meant_to_be(self):
        seen: dict[bytes, str] = {}
        for name in icons.ICONS:
            picture = drawn(name)
            if picture in seen:
                self.assertIn({name, seen[picture]}, SAME_ON_PURPOSE, f"{name} looks like {seen[picture]}")
            seen.setdefault(picture, name)

    def test_every_window_control_and_power_option_has_one(self):
        for name in ["setup", "power", "sleep", "reboot", "close", "minimise", "maximise", "restore",
                     "view-list", "view-grid", "view-category", "sort"]:
            self.assertIn(name, icons.ICONS, name)

    def test_they_are_lucides_own_files_unchanged_with_its_licence(self):
        import hashlib
        sums = dict(reversed(line.split()) for line in (icons.LUCIDE_DIR / "SHA256SUMS").read_text().splitlines())
        for name in set(icons.LUCIDE.values()):
            file = icons.LUCIDE_DIR / f"{name}.svg"
            self.assertTrue(file.is_file(), name)
            self.assertEqual(hashlib.sha256(file.read_bytes()).hexdigest(), sums[file.name], name)
        self.assertIn("ISC License", (icons.LUCIDE_DIR / "LICENSE").read_text())
        names = (icons.LUCIDE_DIR / "NAMES").read_text().split()
        self.assertEqual(sorted(names), sorted(p.stem for p in icons.LUCIDE_DIR.glob("*.svg")))

    def test_a_filled_icon_is_a_different_picture(self):
        self.assertNotEqual(drawn("star"), drawn("star", filled=True))

    def test_the_web_screens_get_the_same_path_data(self):
        self.assertEqual(json.loads(icons.as_json()), icons.ICONS)

    def test_they_are_outlines_not_glyphs(self):
        for name, data in icons.ICONS.items():
            self.assertRegex(data, r"^M", name)            # path data, starting with a moveto



def art(name: str, size: int = 64, opacity: float = 1.0) -> QImage:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    icons.paint_art(painter, name, QRectF(0, 0, size, size), opacity)
    painter.end()
    return image


def pixels(image: QImage) -> bytes:
    return bytes(image.constBits().asarray(image.width() * image.height() * 4))


class DrawnSetTests(unittest.TestCase):
    """The icon set in bluaos/data/icons: nineteen SVG drawings, one colour each (the second screen's the last)."""

    def test_the_nineteen_icons_are_all_there(self):
        self.assertEqual(len(icons.ART), 19)
        self.assertEqual(sorted(p.stem for p in icons.ART_DIR.glob("*.svg")), sorted(icons.ART.values()))
        self.assertEqual(set(icons.ART), set(icons.APP_ART) | set(icons.STATUS_ART))

    def test_power_notifications_and_every_status_control_has_one(self):
        from bluaos.controls import CONTROLS
        from bluaos.controls import STATUS
        for name in ["power", "notifications", *CONTROLS, *STATUS]:
            self.assertIn(name, icons.ART, name)

    def test_every_app_has_a_lucide_icon_in_the_rail(self):
        from bluaos.shell.sidebar import APP_ICONS
        for app in APPS:
            self.assertIn(APP_ICONS.get(app.id, app.id), icons.ICONS, app.id)

    def test_they_are_svg_files_not_pictures_of_them(self):
        self.assertEqual([p.suffix for p in icons.ART_DIR.iterdir() if p.is_file()], [".svg"] * 19)
        for name in icons.ART:
            self.assertIn("<svg", icons.art_source(name))

    def test_every_one_draws_and_no_two_are_alike(self):
        seen = {}
        for name in icons.ART:
            picture = pixels(art(name))
            self.assertTrue(any(picture), name)
            self.assertNotIn(picture, seen, f"{name} looks like {seen.get(picture)}")
            seen[picture] = name

    def test_they_stay_sharp_at_any_size(self):
        """Drawn from the shapes each time, not stretched from a picture: a big one has edges as crisp as a small one."""
        for size in (16, 48, 256):
            image = art("files", size)
            row = [(image.pixel(x, size * 5 // 8) >> 24) & 255 for x in range(size)]
            soft = sum(1 for alpha in row if 0 < alpha < 255)      # the half-covered dots at edges
            self.assertLessEqual(soft, 6, size)
            self.assertGreater(sum(1 for alpha in row if alpha == 255), size // 2, size)

    def test_each_has_a_colour_of_its_own(self):
        tones = {name: icons.tone(name) for name in icons.ART}
        for name, tone in tones.items():
            self.assertRegex(tone, r"^#[0-9A-F]{6}$", name)
        self.assertEqual(tones["power"], "#FF6378")
        self.assertEqual(tones["wifi"], "#5CC8FF")
        self.assertEqual(tones["files"], "#FFB84D")
        apps = [name for name in icons.APP_ART if name not in ("notifications", "power")]
        self.assertEqual(len({tones[name] for name in apps}), len(apps))      # one colour per app that has one

    def test_an_icon_is_drawn_in_its_colour(self):
        tone = QColor(icons.tone("bluetooth"))
        image = art("bluetooth", 64)
        found = any(QColor(image.pixel(x, y)).rgb() == tone.rgb() for x in range(64) for y in range(64))
        self.assertTrue(found)

    def test_app_icons_have_a_plate_and_status_icons_do_not(self):
        for name in icons.APP_ART:
            self.assertEqual((art(name).pixel(32, 5) >> 24) & 255, 255, name)      # the plate fills the square
        for name in icons.STATUS_ART:
            self.assertEqual((art(name).pixel(3, 3) >> 24) & 255, 0, name)         # nothing in the corner

    def test_opacity_fades_the_whole_icon(self):
        full, faint = art("sound"), art("sound", opacity=0.4)
        strongest = lambda image: max((image.pixel(x, y) >> 24) & 255 for x in range(64) for y in range(64))   # noqa: E731
        self.assertEqual(strongest(full), 255)
        self.assertLess(strongest(faint), 120)

    def test_the_web_screens_get_the_drawings_themselves(self):
        sent = json.loads(icons.art_json())
        self.assertEqual(set(sent), set(icons.ART))
        self.assertEqual(sent["wifi"], icons.art_source("wifi"))


class SvgTests(unittest.TestCase):
    """bluaos/svg.py: just enough SVG for the icon set."""

    def picture(self, body: str, size: int = 40) -> QImage:
        drawing = svg.Drawing(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40">{body}</svg>')
        image = QImage(size, size, QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        drawing.paint(painter, QRectF(0, 0, size, size))
        painter.end()
        return image

    def colour(self, image: QImage, x: int, y: int) -> str:
        return QColor(image.pixel(x, y)).name().upper() if (image.pixel(x, y) >> 24) & 255 else ""

    def test_shapes(self):
        image = self.picture('<rect x="2" y="2" width="10" height="10" fill="#FF0000"/>'
                             '<circle cx="30" cy="8" r="6" fill="#00FF00"/>'
                             '<ellipse cx="8" cy="30" rx="6" ry="3" fill="#0000FF"/>'
                             '<polygon points="24,24 38,24 38,38 24,38" fill="#FFFF00"/>')
        self.assertEqual(self.colour(image, 6, 6), "#FF0000")
        self.assertEqual(self.colour(image, 30, 8), "#00FF00")
        self.assertEqual(self.colour(image, 8, 30), "#0000FF")
        self.assertEqual(self.colour(image, 31, 31), "#FFFF00")
        self.assertEqual(self.colour(image, 20, 20), "")

    def test_fill_none_and_stroke(self):
        image = self.picture('<rect x="8" y="8" width="24" height="24" fill="none" stroke="#FF0000" stroke-width="4"/>')
        self.assertEqual(self.colour(image, 20, 20), "")              # hollow
        self.assertEqual(self.colour(image, 20, 8), "#FF0000")        # with an edge

    def test_a_line_is_stroked_and_never_filled(self):
        image = self.picture('<line x1="4" y1="20" x2="36" y2="20" stroke="#00FF00" stroke-width="4" fill="#FF0000"/>')
        self.assertEqual(self.colour(image, 20, 20), "#00FF00")

    def test_a_group_hands_its_look_down(self):
        image = self.picture('<g fill="none" stroke="#0000FF" stroke-width="4"><path d="M4 20h32"/><circle cx="20" cy="8" r="1"/></g>')
        self.assertEqual(self.colour(image, 20, 20), "#0000FF")

    def test_a_shapes_own_look_wins_over_its_groups(self):
        image = self.picture('<g fill="#FF0000"><rect x="0" y="0" width="20" height="40"/><rect x="20" y="0" width="20" height="40" fill="#00FF00"/></g>')
        self.assertEqual((self.colour(image, 10, 20), self.colour(image, 30, 20)), ("#FF0000", "#00FF00"))

    def test_opacity(self):
        image = self.picture('<rect x="0" y="0" width="40" height="40" fill="#FFFFFF" opacity=".5"/>')
        self.assertAlmostEqual((image.pixel(20, 20) >> 24) & 255, 128, delta=2)

    def test_rotate_about_a_point(self):
        upright = self.picture('<line x1="20" y1="4" x2="20" y2="12" stroke="#FF0000" stroke-width="4"/>')
        turned = self.picture('<line x1="20" y1="4" x2="20" y2="12" stroke="#FF0000" stroke-width="4" transform="rotate(90 20 20)"/>')
        self.assertEqual(self.colour(upright, 20, 8), "#FF0000")
        self.assertEqual(self.colour(turned, 20, 8), "")
        self.assertEqual(self.colour(turned, 32, 20), "#FF0000")      # a quarter turn clockwise about the middle

    def test_a_gradient_runs_the_way_it_is_drawn(self):
        image = self.picture('<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FFFFFF"/>'
                             '<stop offset="1" stop-color="#000000"/></linearGradient></defs>'
                             '<rect x="0" y="0" width="40" height="40" fill="url(#g)"/>')
        top, bottom = QColor(image.pixel(20, 2)).red(), QColor(image.pixel(20, 37)).red()
        self.assertGreater(top, 220)
        self.assertLess(bottom, 40)
        self.assertEqual(QColor(image.pixel(2, 20)).red(), QColor(image.pixel(37, 20)).red())   # top to bottom, not across

    def test_it_scales_to_the_box_it_is_given(self):
        small = self.picture('<rect x="0" y="0" width="20" height="40" fill="#FF0000"/>', size=10)
        large = self.picture('<rect x="0" y="0" width="20" height="40" fill="#FF0000"/>', size=200)
        self.assertEqual((self.colour(small, 2, 5), self.colour(small, 8, 5)), ("#FF0000", ""))
        self.assertEqual((self.colour(large, 50, 100), self.colour(large, 150, 100)), ("#FF0000", ""))

    def test_what_it_does_not_know_is_left_out_not_fatal(self):
        image = self.picture('<text x="2" y="20">hello</text><rect x="20" y="0" width="20" height="40" fill="#00FF00"/>')
        self.assertEqual(self.colour(image, 30, 20), "#00FF00")

    def test_the_colours_a_drawing_uses(self):
        drawing = svg.Drawing('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 4 4"><rect width="4" height="4" fill="#ff0000" stroke="#00ff00"/></svg>')
        self.assertEqual(drawing.colours(), {"#FF0000", "#00FF00"})

class PathParserTests(unittest.TestCase):
    def test_lines_absolute_and_relative(self):
        box = icons.parse("M2 3L10 3l0 5H2v-5Z").boundingRect()
        self.assertEqual((box.left(), box.top(), box.right(), box.bottom()), (2, 3, 10, 8))

    def test_an_arc_is_a_real_arc(self):
        # Two half-circles of radius 5 about (12, 12): the classic way to write a circle.
        box = icons.parse("M7 12a5 5 0 1 0 10 0a5 5 0 1 0 -10 0Z").boundingRect()
        for got, want in zip((box.left(), box.top(), box.right(), box.bottom()), (7, 7, 17, 17)):
            self.assertAlmostEqual(got, want, places=3)

    def test_arc_sweep_direction(self):
        upper = icons.parse("M7 12a5 5 0 0 1 10 0").boundingRect()     # sweeping clockwise: over the top
        lower = icons.parse("M7 12a5 5 0 0 0 10 0").boundingRect()
        self.assertAlmostEqual(upper.top(), 7, places=3)
        self.assertAlmostEqual(lower.bottom(), 17, places=3)

    def test_smooth_curves_reflect_the_last_control_point(self):
        path = icons.parse("M0 0C0 10 10 10 10 0S20 -10 20 0")
        self.assertAlmostEqual(path.currentPosition().x(), 20)
        self.assertAlmostEqual(path.boundingRect().top(), -7.5, places=3)

    def test_numbers_run_together_are_told_apart(self):
        self.assertAlmostEqual(icons.parse("M1.5.5l2-1.5").currentPosition().x(), 3.5)
        self.assertAlmostEqual(icons.parse("M1.5.5l2-1.5").currentPosition().y(), -1.0)


if __name__ == "__main__":
    unittest.main()

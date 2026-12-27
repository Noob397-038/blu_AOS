"""The two full-screen pictures: the boot animation and the shutdown screen.

Their timelines are pure functions, so the order things happen in is checked without waiting for
it; the widgets are checked for what they cover, what they paint, and when they say they are done.
"""

import unittest

import qt_support
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QWidget

from bluaos import i18n, theme
from bluaos.shell import boot, shutdown
from bluaos.shell.boot import BootAnimation
from bluaos.shell.shutdown import ShutdownAnimation


def picture(widget: QWidget, backdrop: str = "#FF00FF") -> QImage:
    image = QImage(widget.size(), QImage.Format.Format_ARGB32)
    image.fill(QColor(backdrop))
    widget.render(image)
    return image


def near(a: QColor, b: str, by: int = 14) -> bool:
    b = QColor(b)
    return abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue()) <= by


class BootTimelineTests(unittest.TestCase):
    """The order of the reference video: big ring, card and wordmark, small ring; out the same way."""

    def test_it_opens_on_the_sky_alone(self):
        f = boot.timeline(0.0)
        self.assertEqual((f.sky, f.card, f.ink, f.plate, f.big, f.small), (1.0, 0.0, 0.0, 0.0, 0.0, 0.0))

    def test_the_big_ring_comes_first_then_the_card_then_the_small_ring(self):
        early = boot.timeline(0.3)
        self.assertGreater(early.big, 0.8)
        self.assertLess(early.card, 0.3)
        self.assertEqual(early.small, 0.0)
        self.assertEqual(boot.timeline(0.8).small, 0.0)
        self.assertGreater(boot.timeline(1.0).small, 0.3)

    def test_everything_is_there_and_still_through_the_middle(self):
        for t in (1.6, 2.5, 3.9):
            f = boot.timeline(t)
            self.assertEqual((f.card, f.ink, f.plate, f.big, f.small), (1.0, 1.0, 1.0, 1.0, 1.0), t)
            self.assertEqual((f.big_rise, f.small_rise), (0.0, 0.0), t)
        self.assertEqual(boot.timeline(1.6), boot.timeline(3.9))     # a hold: nothing to repaint

    def test_they_leave_in_the_order_they_came(self):
        f = boot.timeline(4.45)
        self.assertEqual(f.big, 0.0)             # the big ring has gone
        self.assertGreater(f.card, 0.5)          # the card is going
        self.assertEqual(f.small, 1.0)           # the small ring has not started
        late = boot.timeline(4.9)
        self.assertLess(late.ink, 0.05)          # "blu" goes before the plate with "AOS"
        self.assertGreater(late.plate, late.ink)
        self.assertGreater(late.small, 0.0)

    def test_the_rings_rise_as_they_arrive_and_again_as_they_leave(self):
        self.assertLess(boot.timeline(0.05).big_rise, 0.0)        # below its place on the way in
        self.assertGreater(boot.timeline(4.3).big_rise, 0.0)      # above it on the way out
        self.assertLess(boot.timeline(0.9).small_rise, 0.0)

    def test_the_picture_lasts_five_seconds_and_then_the_sky_goes_too(self):
        end = boot.timeline(boot.PICTURE_SECONDS)
        self.assertEqual((end.sky, end.big, end.ink), (1.0, 0.0, 0.0))
        self.assertLess(end.card, 0.15)          # the video cuts with the last of the card and the small
        self.assertLess(end.small, 0.25)         # ring still fading; they go with the sky
        self.assertLess(boot.timeline(boot.PICTURE_SECONDS + boot.HANDOVER_SECONDS / 2).sky, 1.0)
        last = boot.timeline(boot.DURATION)
        self.assertEqual((last.sky, last.card, last.small), (0.0, 0.0, 0.0))
        self.assertEqual(boot.timeline(99), last)

    def test_opacities_never_leave_their_range(self):
        for i in range(0, int(boot.DURATION * 100) + 1):
            f = boot.timeline(i / 100)
            for value in (f.sky, f.card, f.ink, f.plate, f.big, f.small):
                self.assertTrue(0.0 <= value <= 1.0, (i / 100, f))


class BootWidgetTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.parent = QWidget()
        self.parent.resize(960, 540)
        self.under = QWidget(self.parent)       # stands for the shell: it must not be reachable or visible
        self.under.setGeometry(0, 0, 960, 540)
        self.anim = BootAnimation(self.parent)
        self.parent.show()

    def tearDown(self):
        self.parent.close()
        super().tearDown()

    def test_it_is_out_of_the_way_until_it_is_started(self):
        self.assertFalse(self.anim.isVisible())
        self.assertFalse(self.anim.running)

    def test_it_covers_everything_and_follows_the_window(self):
        self.anim.start()
        self.assertTrue(self.anim.isVisible())
        self.assertEqual(self.anim.geometry(), self.parent.rect())
        self.assertIs(self.parent.childAt(480, 270), self.anim)      # on top of the shell
        self.parent.resize(1200, 700)
        qt_support.settle()
        self.assertEqual(self.anim.geometry(), self.parent.rect())

    def test_the_picture_is_opaque_so_nothing_else_is_on_screen(self):
        self.anim.start()
        self.anim.set_time(2.5)
        image = picture(self.anim)
        for x, y in ((5, 5), (480, 270), (955, 535), (100, 400), (800, 100)):
            self.assertFalse(near(image.pixelColor(x, y), "#FF00FF", 60), (x, y))

    def test_it_paints_the_reference_sky_to_night_and_the_blue_plate(self):
        self.anim.resize(960, 540)
        self.anim.set_time(2.5)
        image = picture(self.anim)
        self.assertTrue(near(image.pixelColor(20, 1), theme.BOOT_SKY[0][1]), image.pixelColor(20, 1).name())
        self.assertTrue(near(image.pixelColor(20, 180), "#195CC2", 24), image.pixelColor(20, 180).name())   # a third down
        self.assertTrue(near(image.pixelColor(20, 500), "#000000"))
        self.assertTrue(near(image.pixelColor(455, 265), theme.BOOT_PLATE), image.pixelColor(455, 265).name())  # behind "AOS"

    def test_nothing_but_sky_at_the_start(self):
        self.anim.resize(960, 540)
        self.anim.set_time(0.0)
        image = picture(self.anim)
        self.assertEqual(image.pixelColor(480, 300), image.pixelColor(20, 300))    # no card yet: the row is one colour

    def test_it_finishes_once_when_its_time_is_up_and_gets_out_of_the_way(self):
        seen = []
        self.anim.finished.connect(lambda: seen.append(1))
        self.anim.start()
        self.anim._elapsed = lambda: boot.DURATION + 1     # as if it had played through
        self.assertTrue(qt_support.wait_until(lambda: seen == [1]))
        self.assertFalse(self.anim.isVisible())
        self.assertFalse(self.anim.running)
        self.anim.finish()
        self.assertEqual(seen, [1])

    def test_it_cannot_be_skipped_unless_told_it_can(self):
        self.anim.start()
        QTest.keyClick(self.anim, Qt.Key.Key_Escape)
        QTest.mouseClick(self.anim, Qt.MouseButton.LeftButton)
        self.assertTrue(self.anim.running)
        self.anim.skippable = True
        QTest.mouseClick(self.anim, Qt.MouseButton.LeftButton)
        self.assertFalse(self.anim.running)
        self.assertFalse(self.anim.isVisible())


class ShutdownTimelineTests(unittest.TestCase):
    def test_it_starts_clear_and_ends_black(self):
        self.assertEqual(shutdown.timeline(0.0).veil, 0.0)
        end = shutdown.timeline(shutdown.DURATION)
        self.assertEqual((end.veil, end.squash, end.pinch, end.flash), (1.0, 1.0, 1.0, 0.0))

    def test_the_screen_is_covered_before_the_ring_is_up(self):
        f = shutdown.timeline(0.36)
        self.assertEqual(f.veil, 1.0)
        self.assertLess(f.ring, 1.0)

    def test_the_charge_runs_down_while_the_arcs_turn(self):
        a, b, c = (shutdown.timeline(t) for t in (0.8, 1.8, shutdown.HOLD_END))
        self.assertGreater(a.charge, b.charge)
        self.assertGreater(b.charge, c.charge)
        self.assertEqual(c.charge, 0.0)
        self.assertLess(a.spin, b.spin)
        self.assertLess(b.spin, c.spin)

    def test_the_arcs_slow_to_a_stop(self):
        speed = lambda t: shutdown.timeline(t + 0.01).spin - shutdown.timeline(t).spin  # noqa: E731
        self.assertGreater(speed(1.0), speed(shutdown.HOLD_END + 0.4))
        self.assertAlmostEqual(speed(shutdown.WIND_END + 0.1), 0.0)

    def test_it_closes_to_a_line_then_a_point(self):
        mid = shutdown.timeline((shutdown.WIND_END + shutdown.COLLAPSE_END) / 2)
        self.assertGreater(mid.squash, mid.pinch)
        self.assertGreater(mid.flash, 0.5)
        self.assertEqual(shutdown.timeline(shutdown.WIND_END).squash, 0.0)
        self.assertEqual(shutdown.timeline(shutdown.COLLAPSE_END).pinch, 1.0)

    def test_the_word_is_there_through_the_hold(self):
        for t in (0.8, 1.5, 2.8):
            self.assertEqual(shutdown.timeline(t).word, 1.0, t)
        self.assertEqual(shutdown.timeline(shutdown.WIND_END).word, 0.0)


class ShutdownWidgetTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.parent = QWidget()
        self.parent.resize(960, 540)
        self.anim = ShutdownAnimation(self.parent)
        self.parent.show()

    def tearDown(self):
        self.parent.close()
        super().tearDown()

    def test_it_is_out_of_the_way_until_it_is_started(self):
        self.assertFalse(self.anim.isVisible())

    def test_it_covers_everything_and_says_what_is_happening(self):
        self.anim.start("reboot")
        self.assertEqual(self.anim.geometry(), self.parent.rect())
        self.assertEqual(self.anim.status_text(), i18n.tr("power.status.reboot", "en"))
        self.anim.kind = "power_off"
        self.anim.language = "bn"
        self.assertEqual(self.anim.status_text(), i18n.tr("power.status.power_off", "bn"))

    def test_an_unknown_kind_is_a_power_off(self):
        self.anim.start("nonsense")
        self.assertEqual(self.anim.kind, "power_off")

    def test_the_panel_has_a_lit_ring_with_blu_at_the_centre_on_a_dark_grid(self):
        self.anim.start("power_off")
        self.anim.set_time(1.5)
        image = picture(self.anim)
        self.assertTrue(near(image.pixelColor(470, 60), theme.HUD_BACKGROUND, 40), image.pixelColor(470, 60).name())   # between grid lines
        self.assertFalse(near(image.pixelColor(480, 60), theme.HUD_BACKGROUND, 12))                                      # and on one
        ring = [image.pixelColor(x, 270) for x in range(480, 620)]          # out from the centre: it crosses the ring
        self.assertTrue(any(c.blue() > 200 and c.lightness() > 150 for c in ring))
        word = [image.pixelColor(x, y) for x in range(455, 506) for y in range(258, 283)]   # "Blu", in the ring
        self.assertTrue(any(c.lightness() > 200 for c in word))
        frame = [image.pixelColor(22, y).blue() for y in range(100, 440)]    # the frame's left edge
        self.assertGreater(max(frame), 120)

    def test_it_ends_black_and_stays_up(self):
        seen = []
        self.anim.finished.connect(seen.append)
        self.anim.start("reboot")
        self.anim._elapsed = lambda: shutdown.DURATION + 1
        self.assertTrue(qt_support.wait_until(lambda: seen == ["reboot"]))
        self.assertTrue(self.anim.isVisible())            # dark until the machine goes
        image = picture(self.anim)
        for x, y in ((5, 5), (480, 270), (900, 500)):
            self.assertEqual(image.pixelColor(x, y).name(), "#000000")
        qt_support.settle(80)
        self.assertEqual(seen, ["reboot"])                # said once

    def test_it_can_be_taken_away_if_the_machine_did_not_go(self):
        self.anim.start("power_off")
        self.anim.dismiss()
        self.assertFalse(self.anim.isVisible())
        self.assertFalse(self.anim.running)


if __name__ == "__main__":
    unittest.main()

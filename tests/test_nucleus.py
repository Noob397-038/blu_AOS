"""The home screen's nucleus (bluaos/shell/nucleus.py), drawn as a textbook draws one (Siam's reference, 28 Oct 2026): a
double membrane with pores through both and dots on the outer one, a dotted reticulum with nodes, one granular nucleolus
off the middle, and nothing round it. The nucleolus is Blu, the membranes the security wall, every other part "function:
connect later"; pointing at a part lights it, dims the rest and names it in a note outside the nucleus, clear of the
meters. It moves as liquid light (Siam, 28 Oct: "fluid, flexible, splashy"): it follows sound within a few hundredths of
a second, the nucleolus swelling and bursting on every beat and throwing a splash of sparks, a strong beat sending a shock
ring out to the membranes and a ripple round them that lights the pores, the reticulum swaying and its nodes flashing, a
voice moving the nucleolus; still in silence (and drawn less often then), alive with quiet sound, dramatic with loud; and
it is light to draw."""

import math
import time
import unittest

import qt_support
from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QColor, QImage, QMouseEvent
from PyQt6.QtWidgets import QApplication, QWidget

from bluaos import i18n
from bluaos.shell import nucleus
from bluaos.shell.home import Hud
from bluaos.shell.nucleus import PARTS, Nucleus
from bluaos.state import BluState


def where(n: Nucleus, part: str) -> QPointF:
    """A point on `part`, found in the nucleus's own picture of its parts (its middle-most pixel)."""
    n._build()
    target = 10 + 20 * PARTS.index(part)
    image, points = n._hits, []
    for y in range(image.height()):
        for x in range(image.width()):
            if QColor(image.pixel(x, y)).red() == target:
                points.append((x, y))
    x, y = points[len(points) // 2]
    c, r = n.centre(), n.radius()
    reach = r * nucleus.REACH
    return QPointF(c.x() - reach + (x + 0.5) / nucleus.HIT_SCALE, c.y() - reach + (y + 0.5) / nucleus.HIT_SCALE)


class Clock:
    """The nucleus's clock, as the tests turn it: frames at exactly the pace they are asked for."""

    def __init__(self):
        self.ns = 1_000_000_000

    def nsecsElapsed(self) -> int:        # noqa: N802 (QElapsedTimer's name)
        return self.ns

    def advance(self, seconds: float) -> None:
        self.ns += int(seconds * 1e9)


class NucleusCase(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.n = Nucleus()
        self.n.resize(1013, 817)
        self.n.lift = 0.08
        self.clock = Clock()
        self.n._clock = self.clock
        self.n._last = self.clock.nsecsElapsed() / 1e9

    def tearDown(self):
        self.n.hide()                     # gone from the screen now, not when deleted: no later test's pointer meets it
        self.n.deleteLater()
        super().tearDown()

    def frames(self, count: int, fps: int = 60) -> None:
        for _ in range(count):
            self.clock.advance(1 / fps)
            self.n._tick()

    def picture(self) -> QImage:
        image = QImage(self.n.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor("#030A12"))                                              # the HUD's, not a window's
        self.n.render(image, flags=QWidget.RenderFlag.DrawChildren)
        return image

    @staticmethod
    def brightness(image: QImage, x: float, y: float) -> int:
        colour = image.pixelColor(int(round(x)), int(round(y)))
        return colour.red() + colour.green() + colour.blue()


class AnatomyTests(NucleusCase):
    def test_every_part_of_the_textbook_nucleus_is_there_and_named_in_both_languages(self):
        self.assertEqual(set(PARTS), {"nucleolus", "outer_membrane", "inner_membrane", "pores", "nucleoplasm", "reticulum"})
        for part in PARTS:
            for language in ("en", "bn"):
                self.assertNotEqual(i18n.tr(f"nucleus.{part}", language), f"nucleus.{part}", (part, language))
            self.assertEqual(self.n.part_at(where(self.n, part)), part)     # and it is drawn where it can be pointed at
        names = {part: i18n.tr(f"nucleus.{part}", "en") for part in PARTS}
        self.assertEqual(names, {"nucleolus": "Nucleolus", "outer_membrane": "Outer membrane",
                                 "inner_membrane": "Inner membrane", "pores": "Nuclear pore",
                                 "nucleoplasm": "Nucleoplasm", "reticulum": "Nuclear reticulum"})

    def test_the_nucleolus_is_blu_and_says_what_blu_is_doing(self):
        self.n.set_state(BluState.LISTENING)
        name, function, status = self.n.describe("nucleolus")
        self.assertEqual((name, function, status), ("Nucleolus", "Blu, the agent", [(i18n.tr("presence.listening", "en"), "blu")]))

    def test_both_membranes_are_the_security_wall_and_say_whether_the_firewall_is_on(self):
        for membrane in ("outer_membrane", "inner_membrane"):
            self.assertEqual(self.n.describe(membrane)[1], "Security wall")
            for wall, said, tone in (("on", "Firewall: on", "good"), ("off", "Firewall: off", "warn"),
                                     ("nonsense", "Firewall: not known", "muted")):
                self.n.set_security(wall)
                self.assertEqual(self.n.describe(membrane)[2], [(said, tone)])

    def test_every_other_part_is_named_and_waits_for_its_function(self):
        for part in ("pores", "nucleoplasm", "reticulum"):
            self.assertEqual(self.n.describe(part)[1:], ("Function: connect later", []), part)     # said once, not twice
        self.n.set_language("bn")
        self.assertEqual(self.n.describe("reticulum")[1], i18n.tr("nucleus.function.later", "bn"))

    def test_outside_it_nothing_is_pointed_at(self):
        self.n._build()
        c, r = self.n.centre(), self.n.radius()
        for point in (QPointF(5, 5), QPointF(c.x() + r * 1.3, c.y()), QPointF(c.x(), c.y() - r * 1.25)):
            self.assertIsNone(self.n.part_at(point))


class LookTests(NucleusCase):
    """What makes it the textbook nucleus Siam asked for, measured in the picture itself."""

    def radial(self, image: QImage, angle: float, start: float, end: float) -> list[tuple[float, int]]:
        c, r = self.n.centre(), self.n.radius()
        out, d = [], start
        while d <= end:
            out.append((d, self.brightness(image, c.x() + math.cos(angle) * r * d, c.y() + math.sin(angle) * r * d)))
            d += 0.25 / r
        return out

    def between_pores(self) -> float:
        pores = self.n._geometry["pores"]
        return (pores[0] + pores[1]) / 2

    def test_two_membranes_close_together_and_a_real_gap_at_each_pore(self):
        image = self.picture()
        scan = self.radial(image, self.between_pores(), 0.92, 1.02)
        found = sorted(((b, d) for (d, b), (_d0, b0), (_d1, b1) in zip(scan[1:-1], scan[:-2], scan[2:])
                        if b >= b0 and b > b1 and b > 300), reverse=True)
        peaks = []                                        # a membrane is a fine line with a second close by: one peak
        for b, d in found:
            if all(abs(d - other) > 0.015 for _b, other in peaks):
                peaks.append((b, d))
        peaks = peaks[:2]
        self.assertEqual(len(peaks), 2, scan)
        self.assertAlmostEqual(abs(peaks[0][1] - peaks[1][1]), nucleus.GAP, delta=0.008)  # outer and inner, close together
        for pore in self.n._geometry["pores"]:
            across = self.radial(image, pore, 0.94, 1.02)
            self.assertLess(max(b for _d, b in across), max(b for _d, b in scan) * 0.65)  # open: no membrane across it

    def test_the_reticulum_is_a_fine_dotted_network_with_nodes_and_the_nucleolus_one_granular_sphere_off_the_middle(self):
        self.n._build()
        g = self.n._geometry
        self.assertGreater(g["dot_count"], 500)
        self.assertGreater(g["node_count"], 40)
        self.assertGreaterEqual(len(g["threads"]), 70)
        r = self.n.radius()
        longest = max(math.hypot(ends[-1][0] - ends[0][0], ends[-1][1] - ends[0][1]) for ends in g["threads"])
        self.assertLess(longest, r * 0.5)                         # a net of short threads: none across the whole of it
        small = nucleus.Nucleus(interactive=False)                # and the same net at a 1366 x 768 screen's size
        small.resize(700, 560)
        small._build()
        self.assertEqual(len(small._geometry["threads"]), len(g["threads"]))
        x, y, size = nucleus.NUCLEOLUS
        self.assertTrue(0.1 < math.hypot(x, y) < 0.3 and 0.12 < size < 0.22)              # slightly off-centre, one
        image = self.picture()
        c, r = self.n.centre(), self.n.radius()
        nx, ny, nr = self.n._nucleolus(r)
        inside = [self.brightness(image, c.x() + nx + dx, c.y() + ny + dy) for dx in range(-int(nr * 0.6), int(nr * 0.6), 2)
                  for dy in range(-int(nr * 0.6), int(nr * 0.6), 2)]
        self.assertGreater(sum(inside) / len(inside), self.brightness(image, c.x() + r * 0.5, c.y() - r * 0.5) + 150)
        grains = sum(1 for a, b in zip(inside, inside[1:]) if abs(a - b) > 40)
        self.assertGreater(grains, len(inside) * 0.15)                                  # granular, not a smooth ball

    def test_nothing_is_drawn_round_it_no_rings_no_crosshair_no_squares(self):
        image = self.picture()
        c, r = self.n.centre(), self.n.radius()
        background = self.brightness(image, 3, 3)
        for angle in range(0, 360, 5):
            for reach in (1.2, 1.35, 1.5, 1.62, 1.68):
                x, y = c.x() + math.cos(math.radians(angle)) * r * reach, c.y() + math.sin(math.radians(angle)) * r * reach
                if 0 <= x < image.width() and 0 <= y < image.height():
                    self.assertLessEqual(self.brightness(image, x, y), background + 6, (angle, reach))


class PointingTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.hud = Hud()
        self.hud.resize(1013, 817)
        self.hud.show()
        self.n = self.hud.nucleus

    def tearDown(self):
        self.hud.hide()
        self.hud.deleteLater()
        super().tearDown()

    def move(self, point: QPointF) -> None:
        QApplication.sendEvent(self.hud, QMouseEvent(QEvent.Type.MouseMove, point, self.hud.mapToGlobal(point),
                                                     Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))

    def tap(self, point: QPointF) -> None:
        for kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
            QApplication.sendEvent(self.hud, QMouseEvent(kind, point, self.hud.mapToGlobal(point), Qt.MouseButton.LeftButton,
                                                         Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))

    def test_pointing_at_a_part_lights_it_and_its_note_says_its_name_function_and_status(self):
        self.move(where(self.n, "nucleolus"))
        self.assertEqual(self.n.hovered, "nucleolus")
        tip = self.n.tip
        self.assertTrue(tip.isVisible())
        self.assertEqual(tip.lines, ("Nucleolus", "Blu, the agent", [(i18n.tr("presence.idle", "en"), "blu")]))
        self.assertEqual(tip.parentWidget(), self.hud)                  # over the meters, not under them
        self.assertTrue(self.hud.rect().contains(tip.geometry()))
        self.assertClear(where(self.n, "nucleolus"))
        self.move(where(self.n, "pores"))
        self.assertEqual(tip.lines[0], "Nuclear pore")
        self.assertClear(where(self.n, "pores"))
        self.move(where(self.n, "outer_membrane"))
        self.assertEqual(tip.lines[:2], ("Outer membrane", "Security wall"))
        QApplication.sendEvent(self.hud, QEvent(QEvent.Type.Leave))
        self.assertFalse(tip.isVisible())

    def assertClear(self, pointed: QPointF) -> None:
        """The note is outside the nucleus, not over what is pointed at, and clear of the meters and the lines of state."""
        panel, c, r = self.n.tip.panel(), self.n.centre(), self.n.radius()
        dx = max(panel.left() - c.x(), 0.0, c.x() - panel.right())
        dy = max(panel.top() - c.y(), 0.0, c.y() - panel.bottom())
        self.assertGreaterEqual((dx * dx + dy * dy) ** 0.5, r * 1.05)
        self.assertFalse(panel.contains(pointed))
        for other in self.hud._keep_clear():
            self.assertFalse(panel.intersects(other), (panel, other))

    def test_every_part_s_note_stands_clear_at_both_screen_sizes(self):
        for width, height, scale in ((1013, 817, 1.0), (721, 580, 0.75)):   # the HUD at 1920 x 1080 and 1366 x 768
            self.hud.set_scale(scale)
            self.hud.resize(width, height)
            for part in PARTS:
                self.move(where(self.n, part))
                self.assertEqual(self.n.hovered, part, (width, part))
                self.assertTrue(self.n.tip.isVisible())
                self.assertClear(where(self.n, part))
                self.assertGreaterEqual(self.n.tip.panel().width(), nucleus.NucleusTip.MIN * self.hud.scale - 1)

    def test_the_note_is_solid_and_raised_not_a_hole(self):
        self.move(where(self.n, "inner_membrane"))
        picture = self.n.tip.grab().toImage()
        middle = picture.pixelColor(picture.width() // 2, picture.height() - nucleus.NucleusTip.SHADOW - 4)
        self.assertEqual(middle.alpha(), 255)
        self.assertEqual(middle.name(), QColor("#0A1C30").name())                # the design's raised panel

    def test_a_tap_holds_the_note_up_and_another_puts_it_away(self):
        self.tap(where(self.n, "reticulum"))
        self.assertTrue(self.n.pinned and self.n.tip.isVisible())
        self.move(where(self.n, "nucleolus"))
        self.assertEqual(self.n.tip.lines[0], "Nuclear reticulum")    # held: moving does not change it
        self.tap(where(self.n, "reticulum"))
        self.assertFalse(self.n.pinned or self.n.tip.isVisible())

    def test_the_voice_line_still_opens_the_voice_assistant(self):
        asked = []
        self.hud.voice_asked.connect(lambda: asked.append(1))
        self.tap(self.hud.voice_box().center())
        self.assertEqual(asked, [1])

    def test_the_sparklines_have_the_room_the_rings_had(self):
        c, r = self.n.centre(), self.n.radius()
        meter = self.hud.meters["cpu"]
        self.assertGreater(meter.spark_room, 200 * self.hud.scale)
        self.assertLess(meter.geometry().left() + meter.spark_room, c.x() - r * nucleus.REACH)


class LightingTests(NucleusCase):
    def inside(self, image: QImage) -> float:
        """How bright the inside of the nucleus is, on the whole."""
        c, r = self.n.centre(), self.n.radius()
        total = count = 0
        for dx in range(-int(r * 0.8), int(r * 0.8), 6):
            for dy in range(-int(r * 0.8), int(r * 0.8), 6):
                if dx * dx + dy * dy < (r * 0.8) ** 2:
                    total += self.brightness(image, c.x() + dx, c.y() + dy)
                    count += 1
        return total / count

    def test_pointing_at_a_part_dims_the_rest_but_blu_stays_the_anchor(self):
        c, r = self.n.centre(), self.n.radius()
        middle = QPointF(c.x() + r * nucleus.NUCLEOLUS[0], c.y() + r * nucleus.NUCLEOLUS[1])
        rest = self.picture()
        places = self.n._geometry["still_dots"]
        dots = [places[i] for bucket in self.n._geometry["buckets"] for i in bucket[::5]]

        def reticulum(image) -> float:
            return sum(self.brightness(image, c.x() + x, c.y() + y) for x, y in dots)

        self.n.hover_at(where(self.n, "pores"))
        self.assertEqual(self.n.hovered, "pores")
        dimmed = self.picture()
        self.assertLess(reticulum(dimmed), reticulum(rest) * 0.7)                    # the rest dims
        self.assertGreater(self.brightness(dimmed, middle.x(), middle.y()), self.brightness(rest, middle.x(), middle.y()) * 0.75)
        self.n.hover_at(where(self.n, "reticulum"))
        self.assertGreater(reticulum(self.picture()), reticulum(rest) * 1.2)          # the reticulum lit: brighter


class HandRaisedTests(NucleusCase):
    def test_a_raised_hand_stands_over_the_nucleolus_and_says_so(self):
        """Called by name in a meeting, Blu raises its hand: a bead of light on a stem over the nucleolus."""
        c, r = self.n.centre(), self.n.radius()
        nx, ny, nr = self.n._nucleolus(r)
        tip = QPointF(c.x() + nx, c.y() + ny - nr - nucleus.HAND[0] * r)
        self.frames(3)
        plain = self.brightness(self.picture(), tip.x(), tip.y())
        self.n.set_state(BluState.HAND_RAISED)
        self.frames(3)
        self.assertGreater(self.brightness(self.picture(), tip.x(), tip.y()), plain + 120)
        self.assertEqual(self.n.describe("nucleolus")[2], [(i18n.tr("presence.hand-raised", "en"), "blu")])
        self.assertNotEqual(i18n.tr("presence.hand-raised", "bn"), "presence.hand-raised")


class SoundAndMotionTests(NucleusCase):
    def test_it_follows_a_sound_smoothly_up_in_a_tenth_of_a_second_and_lets_it_go_in_half_a_second(self):
        """Siam (1.1.17.0): "it looks like someone is forcing it to respond to the sound". The sound is smoothed before
        it moves anything: no jump in the first frame, most of it within a tenth of a second, let go over half a
        second, with no corner where a change starts."""
        self.n.set_sound(0.9, 1.4, 0.5, -1)
        self.frames(1)
        self.assertLess(self.n.sound()[0], 0.9 * 0.3)                  # not at once
        self.frames(5)                                                 # 100 ms at 60 frames a second
        level, low, mid, high = self.n.sound()
        self.assertGreater(level, 0.9 * 0.75)
        self.assertLessEqual(low, 1.0)                                 # never more than 1
        self.assertEqual(high, 0.0)
        self.frames(10)
        self.assertGreater(self.n.sound()[0], 0.9 * 0.97)
        self.n.set_sound(0, 0, 0, 0)
        seen = []
        for _ in range(48):
            self.frames(1)
            seen.append(self.n.sound()[0])
        self.assertGreater(seen[5], 0.6)                               # let go of gently
        self.assertTrue(0.05 < seen[29] < 0.45)                        # half a second: most of it gone
        steps = [a - b for a, b in zip([0.9] + seen, seen)]
        self.assertLess(steps[0], max(steps) * 0.6)                    # the fall starts gently: no corner
        self.frames(60)
        self.assertLess(self.n.sound()[0], 0.01)

    def test_every_beat_is_a_round_pulse_at_its_height_in_a_tenth_of_a_second_and_gone_before_the_next(self):
        self.n.set_sound(0.6, 0.6, 0.2, 0.1, 1.0)
        seen = []
        for _ in range(28):                                            # nearly half a second: a quick song's next beat
            self.frames(1)
            seen.append(self.n.beat())
        self.assertLess(seen[0], 0.5)                                  # rising, not a jolt
        self.assertGreater(seen[1], seen[0])
        self.assertGreater(max(seen), 0.9)
        self.assertTrue(2 <= seen.index(max(seen)) <= 6)               # at its height in about a tenth of a second
        self.assertLess(seen[-1], 0.1)                                 # and gone before the next

    def test_sound_moves_it_plainly_a_beat_more_and_the_highs_make_the_reticulum_shimmer(self):
        c, r = self.n.centre(), self.n.radius()
        nx, ny, nr = self.n._nucleolus(r)

        def glow_round_the_nucleolus(image) -> float:
            return sum(self.brightness(image, c.x() + nx + math.cos(math.radians(a)) * nr * k,
                                       c.y() + ny + math.sin(math.radians(a)) * nr * k)
                       for a in range(0, 360, 15) for k in (1.1, 1.3, 1.5))

        def settled(*sound):
            self.n.set_sound(*sound)
            self.frames(30)
            return self.picture()

        silent = settled(0, 0, 0, 0, 0)
        music = settled(0.8, 0.8, 0.5, 0.0, 0.0)
        self.assertGreater(glow_round_the_nucleolus(music), glow_round_the_nucleolus(silent) * 1.3)
        self.n.set_sound(0.8, 0.8, 0.5, 0.0, 1.0)
        self.frames(2)
        kicked = self.picture()
        self.assertGreater(glow_round_the_nucleolus(kicked), glow_round_the_nucleolus(music) * 1.1)
        places = self.n._geometry["still_dots"]
        dots = [places[i] for bucket in self.n._geometry["buckets"] for i in bucket[::3]]

        def reticulum(image) -> float:
            return sum(self.brightness(image, c.x() + x, c.y() + y) for x, y in dots)

        plain = settled(0.0, 0.0, 0.0, 0.0, 0.0)                     # (no level: the net stands still, the twinkle shows)
        bright = settled(0.0, 0.0, 0.0, 1.0, 0.0)
        self.assertGreater(reticulum(bright), reticulum(plain) * 1.15)

    def test_a_strong_beat_sends_a_shock_ring_out_and_a_ripple_round_the_membranes_that_lights_the_pores(self):
        self.n._build()
        c, r = self.n.centre(), self.n.radius()
        g = self.n._geometry
        middle = r * (1 - nucleus.GAP / 2)

        def pores(image) -> float:
            return sum(self.brightness(image, c.x() + math.cos(a) * middle, c.y() + math.sin(a) * middle) for a in g["pores"])

        at_rest = pores(self.picture())
        self.n.set_sound(0.5, 0.5, 0.0, 0.0, 0.3)                          # a weak beat: neither
        self.frames(3)
        self.assertEqual((self.n._rings, self.n._waves), ([], []))
        self.frames(30)
        self.n.set_sound(0.6, 0.6, 0.0, 0.0, 1.0, 0.0, 0.9)                 # a strong one, in loud music
        self.frames(1)
        self.assertEqual(len(self.n._rings), 1)
        lit, waves = 0.0, 0
        for _ in range(int((nucleus.RING_S + nucleus.WAVE_S) * 60)):
            self.frames(1)
            waves = max(waves, len(self.n._waves))
            lit = max(lit, pores(self.picture()) - at_rest)
        self.assertEqual(waves, 1)                                         # the ring reached the membrane: one ripple
        self.assertGreater(lit, 250)                                       # and the pores glowed as it passed
        self.n.set_sound(0, 0, 0, 0, 0)
        self.frames(int(nucleus.SPARK_LIFE[1] * 60) + 10)
        self.assertEqual((self.n._rings, self.n._waves, self.n._sparks), ([], [], []))      # and all of it is gone

    def test_every_beat_lets_go_a_few_slow_sparks_that_drift_out_and_fade_before_the_membrane(self):
        self.n._build()
        r = self.n.radius()
        nx, ny, nr = self.n._nucleolus(r)
        self.n.set_sound(0.8, 0.7, 0.3, 0.2, 0.9, 0.0, 0.8)
        self.frames(2)
        thrown = len(self.n._sparks)
        self.assertTrue(8 <= thrown <= 20, thrown)                         # a few (1.1.17.0 threw up to 40)
        fastest = max(math.hypot(vx, vy) for _x, _y, vx, vy, *_rest in self.n._sparks)
        self.assertLess(fastest, 1.5 * r)                                  # slow: drifting, not flung

        def spread() -> float:
            return sum(math.hypot(x - nx, y - ny) for x, y, *_rest in self.n._sparks) / max(len(self.n._sparks), 1)

        near = spread()
        self.n.set_sound(0, 0, 0, 0, 0)
        self.frames(30)
        self.assertGreater(spread(), near + nr)                            # flying out
        within = self.n._geometry["within"]
        self.assertTrue(all(math.hypot(x, y) < within for x, y, *_rest in self.n._sparks))   # never past the membrane
        self.frames(int(nucleus.SPARK_LIFE[1] * 60) + 10)
        self.assertEqual(self.n._sparks, [])                               # and faded
        quiet = Nucleus()                                                  # a quiet song's beat: a smaller splash
        quiet.resize(1013, 817)
        quiet._clock, quiet._last = self.clock, self.clock.nsecsElapsed() / 1e9
        quiet.set_sound(0.6, 0.5, 0.3, 0.2, 0.9, 0.0, 0.3)
        self.clock.advance(1 / 60)
        quiet._tick()
        self.assertLess(len(quiet._sparks), thrown)
        quiet.deleteLater()

    def test_a_voice_moves_the_nucleolus_as_it_speaks(self):
        self.n.set_sound(0.5, 0.2, 0.4, 0.1, 0.0, 0.0, 0.3)
        self.frames(20)
        plain = self.n._swell
        self.n.set_sound(0.5, 0.2, 0.4, 0.1, 0.0, 0.8, 0.3)                 # the same level, a voice in it
        self.frames(20)
        self.assertGreater(self.n._swell, plain + 0.08)                    # larger as it speaks
        before = list(self.n._phases)
        self.frames(10)
        spoken = sum(abs(a - b) for a, b in zip(self.n._phases, before))
        self.n.set_sound(0.5, 0.2, 0.4, 0.1, 0.0, 0.0, 0.3)
        self.frames(30)
        before = list(self.n._phases)
        self.frames(10)
        unspoken = sum(abs(a - b) for a, b in zip(self.n._phases, before))
        self.assertGreater(spoken, unspoken * 1.8)                         # and its edge ripples faster

    def test_still_in_silence_alive_with_quiet_sound_dramatic_with_loud(self):
        """Siam: the contrast must be big. How much of it changes from one frame to the next, over two seconds."""
        c, r = self.n.centre(), self.n.radius()

        def motion(sound: tuple, beat: float) -> float:
            self.n.set_sound(0, 0, 0, 0, 0)
            self.frames(150)
            last, changed = None, 0
            for f in range(120):
                level, low, mid, high, energy = sound
                self.n.set_sound(level, low, mid, high, beat if f % 30 == 0 else 0.0, 0.0, energy)
                self.frames(1)
                if f % 4:
                    continue
                image = self.picture()
                now = [image.pixel(int(c.x() + dx), int(c.y() + dy)) for dx in range(int(-r), int(r), 5)
                       for dy in range(int(-r), int(r), 5)]
                if last is not None:
                    changed += sum(1 for a, b in zip(now, last) if a != b)
                last = now
            return changed

        silent = motion((0, 0, 0, 0, 0), 0.0)
        quiet = motion((0.65, 0.5, 0.4, 0.3, 0.4), 0.7)
        loud = motion((0.9, 0.8, 0.6, 0.6, 0.9), 1.0)
        self.assertLess(silent, quiet * 0.1, (silent, quiet, loud))
        self.assertLess(quiet, loud, (silent, quiet, loud))

    def test_in_silence_it_is_still_but_for_a_slow_breath_and_drawn_less_often(self):
        self.n.show()
        self.n.set_running(True)
        self.n.set_sound(0, 0, 0, 0, 0)
        self.frames(30)
        self.assertEqual(self.n._timer.interval(), nucleus.CALM_MS)
        first = self.picture()
        self.frames(2, fps=15)
        changed = sum(1 for y in range(0, first.height(), 7) for x in range(0, first.width(), 7)
                      if first.pixel(x, y) != self.picture().pixel(x, y))
        self.assertLess(changed, 400)                                                 # the nucleolus's breath only
        self.n.set_sound(0.6, 0.5, 0.2, 0.2, 0.8)
        self.assertEqual(self.n._timer.interval(), nucleus.FRAME_MS)                  # a beat: full pace at once
        self.frames(1)
        self.assertEqual(self.n._timer.interval(), nucleus.FRAME_MS)

    def test_out_of_sight_it_stops_and_hears_nothing_and_with_reduced_motion_never_moves(self):
        self.n.show()
        self.n.set_running(True)
        self.assertTrue(self.n.wants_sound())
        self.n.set_sound(1, 1, 1, 1)
        self.n.set_running(False)
        self.assertFalse(self.n.wants_sound())
        self.assertEqual(self.n.sound(), (0.0, 0.0, 0.0, 0.0))
        self.n.set_still(True)
        self.n.set_running(True)
        self.assertFalse(self.n.running() or self.n.wants_sound())
        self.n.set_sound(1, 1, 1, 1, 1)
        self.assertEqual(self.n.beat(), 0.0)                                          # still: not even a kick
        self.n.set_still(False)
        self.assertTrue(self.n.running())

    def test_it_is_never_drawn_larger_than_the_designs_350_and_half_as_often_over_a_network(self):
        for size in (400, 1013, 3000):
            self.n.resize(size, size)
            self.assertLessEqual(self.n.radius() * 2, nucleus.MAX_SIZE)
        self.n.set_remote(True)
        self.assertEqual(self.n.frame_interval(), nucleus.FRAME_MS * 2)
        self.n.set_remote(False)
        self.assertEqual(self.n.frame_interval(), nucleus.FRAME_MS)

    def test_the_frames_it_really_draws_are_counted_kept_while_it_is_hidden_and_said_to_the_journal(self):
        """Siam: check it truly runs at 60 frames a second on the ASUS. Each frame drawn is counted; the last whole
        second it moved with sound is kept for Settings (open, its window is over the nucleus: nothing is drawn); and
        the journal is told once a minute while it moves."""
        import contextlib
        import io
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            for f in range(150):                                   # two and a half seconds of loud music, drawn
                self.n.set_sound(0.8, 0.7, 0.5, 0.4, 1.0 if f % 30 == 0 else 0.0, 0.0, 0.8)
                self.frames(1)
                self.picture()
        shown = self.n.frames_shown()
        self.assertTrue(55 <= shown["frames"] <= 61, shown)
        self.assertTrue(shown["moving"])
        self.assertEqual(shown["moving_frames"], shown["frames"])
        self.assertRegex(said.getvalue(), r"bluaos nucleus: \d+ frames a second, [\d.]+ ms a frame")
        for f in range(130):                                       # covered: ticking, a stray frame drawn now and then
            self.frames(1)
            if f % 45 == 0:
                self.picture()
        shown = self.n.frames_shown()
        self.assertEqual(shown["frames"], 0)                       # not "1 frame a second" (1.1.19.0 in the VM)
        self.assertTrue(55 <= shown["moving_frames"] <= 61)         # what it drew while it moved, still known

    def test_a_frame_is_light_at_sixty_a_second_and_only_its_square_is_drawn_again(self):
        image = QImage(self.n.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0)
        self.n.render(image)                                          # the parts built once, before the clock starts
        for f in range(60):                                           # loud music, a strong beat every half second
            self.n.set_sound(0.9, 0.8, 0.7, 0.7, 1.0 if f % 30 == 0 else 0.0, 0.3, 0.9)
            self.frames(1)
        # The work a frame costs: this thread's own CPU time, not the wall clock (with every core busy elsewhere, the
        # wall clock counts the waiting too: 7-11 ms where the frame's own work stays at 2).
        started, drawn = time.thread_time(), set()
        for f in range(60):                                           # the most it draws: a splash, rings, a ripple, highs
            self.n.set_sound(0.9, 0.8, 0.7, 0.7, 1.0 if f % 30 == 0 else 0.0, 0.3, 0.9)
            self.frames(1)
            self.n.render(image, flags=QWidget.RenderFlag(0))
            drawn |= {name for name in ("_sparks", "_rings", "_waves") if getattr(self.n, name)}
        per_frame = (time.thread_time() - started) / 60 * 1000
        self.assertEqual(drawn, {"_sparks", "_rings", "_waves"})
        self.assertLess(per_frame, 9.0, f"{per_frame:.1f} ms a frame")    # a sixtieth of a second is 16.7
        dirty = self.n._dirty()
        self.assertLess(dirty.width() * dirty.height(), self.n.width() * self.n.height() * 0.5)

    def test_a_machine_too_slow_for_sixty_frames_a_second_gets_thirty(self):
        self.n.show()
        self.n.set_running(True)
        self.n.cost = nucleus.BUSY_MS[0] + 2                          # each frame costing more than this machine can give
        self.n.set_sound(0.8, 0.6, 0.5, 0.4, 1.0)
        self.frames(2)
        self.assertTrue(self.n.slow)
        self.assertEqual(self.n._timer.interval(), nucleus.FRAME_MS * 2)
        self.n.cost = nucleus.BUSY_MS[1] - 1                          # and back, once it keeps up easily
        self.frames(1)
        self.assertFalse(self.n.slow)
        self.assertEqual(self.n._timer.interval(), nucleus.FRAME_MS)


class EnvelopeTests(NucleusCase):
    """Siam, 28 Oct: "the nuclear envelope must be as sensitive as the nucleolus": alive and flexible, not a rigid
    circle; the two membranes moving together but not alike, so the double membrane stays readable."""

    def loud(self, frames: int, beat_every: int = 0, voice: float = 0.0, energy: float = 0.9) -> None:
        for f in range(frames):
            beat = 1.0 if beat_every and f % beat_every == 0 else 0.0
            self.n.set_sound(0.85, 0.8, 0.6, 0.6, beat, voice, energy)
            self.frames(1)

    def test_it_breathes_with_the_loudness_and_a_voice_moves_it_too(self):
        self.n.set_sound(0, 0, 0, 0, 0)
        self.frames(30)
        self.assertEqual(self.n._envelope_shape(self.n.radius(), True)["scale"], 1.0)        # silence: at rest
        self.loud(30)
        self.assertGreater(self.n._breathe, 0.02)                                          # loud: breathing out
        self.n.set_sound(0.3, 0.1, 0.3, 0.1, 0.0, 0.8, 0.2)                                 # a voice, the music quiet
        self.frames(30)
        self.assertGreater(self.n._breathe, 0.012)
        self.assertGreater(self.n._waves_amp[0], 0.008)

    def test_every_beat_draws_it_out_and_its_springs_float_it_back_a_little_past_rest(self):
        """Siam asked for 5-6 % of its size on a loud beat; 1.1.18.0 carries it there on springs with weight (out in a
        fifth of a second, back a little past where it rests, settled in a second and a half), never snapped."""
        self.loud(120)
        rest = self.n._flex[0]                                                              # breathing with the music
        self.n.set_sound(0.85, 0.8, 0.6, 0.6, 1.0, 0.0, 0.9)
        seen = []
        for _ in range(90):
            self.frames(1)
            seen.append(self.n._flex[0] - rest)
            self.n.set_sound(0.85, 0.8, 0.6, 0.6, 0.0, 0.0, 0.9)
        top = max(seen)
        self.assertGreater(top, 0.045)                                                      # 5-6 % of its size
        self.assertTrue(6 <= seen.index(top) <= 15, seen.index(top))                         # carried there, not snapped
        self.assertLess(max(abs(b - a) for a, b in zip([0.0] + seen, seen)), top * 0.25)    # no frame a jump
        self.assertLess(min(seen[seen.index(top):]), -0.003)                               # and back past rest
        self.assertLess(abs(seen[-1]), 0.002)                                               # and settled
        quiet = Nucleus()
        quiet.resize(1013, 817)
        quiet._clock, quiet._last = self.clock, self.clock.nsecsElapsed() / 1e9
        quiet.set_sound(0.6, 0.5, 0.4, 0.3, 1.0, 0.0, 0.4)
        softer = []
        for _ in range(20):
            self.clock.advance(1 / 60)
            quiet._tick()
            softer.append(quiet._flex[0])
            quiet.set_sound(0.6, 0.5, 0.4, 0.3, 0.0, 0.0, 0.4)
        self.assertLess(max(softer), top * 0.75)                                            # a quiet song's, less far
        quiet.deleteLater()

    def test_every_part_hangs_on_a_spring_and_floats_rather_than_jerks(self):
        """The nucleolus swells on a beat as a round pulse (no frame more than a fifth of its rise), overshoots gently
        on the way back, and the reticulum is carried after it."""
        self.loud(120)
        steady = self.n._swell
        self.n.set_sound(0.85, 0.8, 0.6, 0.6, 1.0, 0.0, 0.9)
        swells, carried = [], []
        for _ in range(60):
            self.frames(1)
            swells.append(self.n._swell - steady)
            carried.append(self.n._carried[0])
            self.n.set_sound(0.85, 0.8, 0.6, 0.6, 0.0, 0.0, 0.9)
        top = max(swells)
        self.assertGreater(top, 0.2)                                                        # a loud beat: dramatic
        self.assertLess(max(abs(b - a) for a, b in zip([0.0] + swells, swells)), top * 0.2)
        self.assertGreater(carried.index(max(carried)), swells.index(top))                  # the net after the nucleolus

    def test_its_outline_bends_with_the_sound_the_two_membranes_together_but_not_alike(self):
        self.loud(40)
        r = self.n.radius()
        shape = self.n._envelope_shape(r, True)
        outer = [math.hypot(x, y) for arc in shape["outer"] for x, y in arc]
        inner = [math.hypot(x, y) for arc in shape["inner"] for x, y in arc]
        self.assertGreater(max(outer) - min(outer), r * 0.012)                              # not a rigid circle
        apart = [o / r - i / (r * (1 - nucleus.GAP)) for o, i in zip(outer, inner)]
        self.assertGreater(max(apart) - min(apart), 0.002)                                  # not moving alike
        self.assertGreater(min(o - i for o, i in zip(outer, inner)), r * nucleus.GAP * 0.5)  # but two, always

    def test_on_a_beat_the_pores_open_and_flare_and_the_dots_bounce(self):
        r = self.n.radius()
        self.loud(30)
        before = self.n._envelope_shape(r, True)
        self.n.set_sound(0.85, 0.8, 0.6, 0.6, 1.0, 0.0, 0.9)
        self.frames(8)
        after = self.n._envelope_shape(r, True)
        self.assertGreater(after["flare"], 0.3)
        first = after["outer"][0][0], before["outer"][0][0]
        widened = [math.atan2(y, x) for x, y in first]
        self.assertGreater(abs((widened[0] - widened[1] + math.pi) % math.tau - math.pi), 0.005)   # the pore wider
        moved = [math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(after["dots"], before["dots"])]
        self.assertGreater(sorted(moved)[len(moved) // 2], 1.0)                              # the dots bouncing
        self.assertGreater(len({round(m, 1) for m in moved}), len(moved) // 3)               # each its own way


class TheShellTests(qt_support.ConfigTestCase):
    def test_the_dashboard_hears_the_computer_only_while_the_nucleus_shows(self):
        from bluaos.shell.window import ShellWindow
        window = ShellWindow()
        self.addCleanup(window.close)            # after leave() (cleanups run last first): a shell refuses close() till then
        self.addCleanup(window.leave)
        asked = []
        window.music.listen = lambda on, who="nucleus": asked.append((on, who))
        window.resize(1280, 720)
        window.show()
        window._rest_or_wake_presence()
        self.assertEqual(asked[-1], (True, "nucleus"))                     # on the screen, moving: it listens
        window.lock_screen.is_locked = lambda: True                          # covered (the locked screen): it does not
        window._rest_or_wake_presence()
        self.assertEqual(asked[-1], (False, "nucleus"))
        self.assertFalse(window.presence.running())
        window.music.sound.emit(0.5, 0.6, 0.2, 0.1, 0.9, 0.0, 0.5)
        self.assertEqual(window.presence._sound, [0.5, 0.6, 0.2, 0.1])
        self.assertIsInstance(window.presence, Nucleus)


if __name__ == "__main__":
    unittest.main()

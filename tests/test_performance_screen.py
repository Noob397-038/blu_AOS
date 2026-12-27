"""Performance and the areas still to be connected (Organization, the Voice Assistant), end to end in their web
views: real readings only, a reading the machine does not have is not there, and the areas show nothing made up."""

import json
import unittest

import qt_support
from app_screen import ScreenTestCase
from bluaos import i18n
from bluaos.bridge import AreaBridge, PerformanceBridge, globe_dots

NOW = {"cpu": 0.14, "memory": 0.54, "memory_used": 2 * 2**30, "memory_total": 4 * 2**30, "net_down": 8 * 1024,
       "net_up": 1024, "disk": 0.67, "disk_used": 320 * 2**30, "disk_total": 476 * 2**30}


def readings(**over) -> dict:
    base = {"now": NOW, "cpu": [0.1, 0.2, 0.14], "memory": [0.5, 0.52, 0.54], "disk": [0.67] * 3,
            "net": [1024, 4096, 9216], "down": [0, 3072, 8192], "up": [1024, 1024, 1024], "temperatures": [],
            "gpu_history": [], "ghz_history": [1.2, 1.4], "cores": 4, "ghz": 1.4, "temperature": None, "fan": None, "power": None, "gpu": None}
    base.update(over)
    return base


class PerformanceScreenCase(ScreenTestCase):
    SCREEN = "performance"
    READINGS = readings()

    def make_bridge(self):
        return "performance", PerformanceBridge(lambda: self.READINGS, self.keeper, self.prefs)


class PerformanceScreenTests(PerformanceScreenCase):
    def test_the_four_meters_are_this_machines(self):
        self.assertEqual(self.q("[...document.querySelectorAll('.highlight')].map(e => e.dataset.key)"),
                         ["cpu", "network", "ram", "storage"])
        self.assertEqual(self.texts(".highlight .amount"), ["14%", "9.0 KiB/s", "54%", "67%"])
        self.assertEqual(self.texts(".highlight[data-key=cpu] .detail"), ["1.4 GHz"])

    def test_each_has_its_last_two_minutes_and_the_globe_is_drawn(self):
        self.assertEqual(self.q("[...document.querySelectorAll('.chart:not([hidden])')].map(e => e.dataset.key)"),
                         ["cpu", "corner", "memory", "disk", "history", "net"])
        self.assertEqual(self.texts(".chart[data-key=corner] .title"), ["Processor Clock"])     # no graphics card here
        titles = self.texts(".chart:not([hidden]) .title")
        self.assertEqual(len(titles), len(set(titles)))                                         # nothing shown twice

    def test_with_no_card_and_no_clock_the_network_is_shown_once_beside_the_globe(self):
        self.READINGS = readings(ghz=None)
        self.q("refresh()")
        self.assertTrue(self.until("document.querySelector('.chart[data-key=net]').hidden"))
        self.assertEqual(self.texts(".chart[data-key=corner] .title"), ["Network Performance"])
        self.assertEqual(self.texts(".chart[data-key=cpu] .span"), ["Last two minutes"])
        self.assertTrue(self.q("document.querySelector('#globe canvas').width > 0"))

    def test_what_the_machine_cannot_say_is_not_there(self):
        self.assertTrue(self.q("document.querySelector('.chart[data-key=heat]').hidden"))     # no temperature sensor
        facts = self.texts("#insights .fact span")
        self.assertEqual(facts, ["CPU Utilization", "RAM Usage", "Storage Used"])              # no fan, no power, no heat
        self.assertNotIn("GPU", self.q("document.body.innerText"))
        self.assertNotIn("Sample", self.q("document.body.innerText"))

    def test_it_says_it_is_live(self):
        self.assertEqual(self.text("live"), "Live")

    def test_the_globe_is_never_drawn_past_its_own_size(self):
        self.assertEqual(self.q("globeSize(3000, 3000)"), 350)
        self.assertEqual(self.q("globeSize(300, 400)"), 260)

    def test_the_globe_land_is_the_home_screens(self):
        self.assertEqual(len(globe_dots()), 3696)
        self.assertEqual(self.q("dots.length"), 3696)


class PerformanceWithEverySensorTests(PerformanceScreenCase):
    READINGS = readings(temperature=48.0, fan=1200, power=9.0, gpu=0.21, gpu_history=[0.2, 0.21],
                        temperatures=[47.0, 48.0])

    def test_a_graphics_cards_load_takes_the_corner_and_heat_has_its_panel(self):
        self.assertEqual(self.q("[...document.querySelectorAll('.highlight')].map(e => e.dataset.key)"),
                         ["cpu", "gpu", "ram", "storage"])
        self.assertFalse(self.q("document.querySelector('.chart[data-key=heat]').hidden"))
        facts = dict(zip(self.texts("#insights .fact span"), self.texts("#insights .fact b")))
        self.assertEqual(facts["Processor temperature"], "48 °C")
        self.assertEqual(facts["Fan"], "1200 RPM")
        self.assertEqual(facts["Power drawn"], "9 W")


class PerformanceInBanglaTests(PerformanceScreenCase):
    def setUp(self):
        super().setUp()
        self.prefs.set_language("bn")
        self.assertTrue(self.until("document.documentElement.lang === 'bn'"))

    def test_it_reads_in_bangla_with_bangla_digits(self):
        self.assertEqual(self.text("title"), i18n.tr("performance.title", "bn"))
        self.assertTrue(self.until("document.querySelector('.highlight .amount').textContent === '১৪%'"))


class ReducedMotionTests(PerformanceScreenCase):
    def test_the_globe_stops_when_motion_is_off(self):
        self.assertTrue(self.q("spinning !== null"))
        self.prefs.set_reduced_motion(True)
        self.assertTrue(self.until("spinning === null"))
        self.assertTrue(self.q("document.documentElement.classList.contains('still')"))
        self.prefs.set_reduced_motion(False)
        self.assertTrue(self.until("spinning !== null"))


class AreaScreenTests(ScreenTestCase):
    SCREEN = "organization"

    def make_bridge(self):
        return "area", AreaBridge(self.keeper, self.prefs)

    def test_it_is_empty_and_says_it_is_to_be_connected(self):
        self.assertEqual(self.text("title"), "Organization")
        self.assertEqual(self.text("empty-title"), "Not connected yet")
        self.assertEqual(self.text("later"), "Connect later")
        self.assertEqual(self.q("document.querySelectorAll('table, .card .num').length"), 0)   # nothing made up


class BridgeTests(qt_support.ConfigTestCase):
    def test_the_readings_cross_as_json(self):
        from bluaos.preferences import Preferences
        from bluaos.timekeeper import TimeKeeper
        bridge = PerformanceBridge(lambda: readings(), TimeKeeper(), Preferences())
        self.assertEqual(json.loads(bridge.readings())["now"]["cpu"], 0.14)
        self.assertIn("home.cpu", json.loads(bridge.state())["strings"])
        self.assertIs(json.loads(bridge.state())["reduced_motion"], False)


if __name__ == "__main__":
    unittest.main()

"""The screen: the sizes on offer, the one picked on first run, and asking the screen to change."""

import os
import tempfile
import unittest
from unittest import mock

import qt_support
from bluaos import display, settings
from bluaos.display import DisplayError, DisplayService, FixedDisplaySource, Monitor, XrandrDisplaySource, best_fit
from bluaos.stubs.display import StubDisplaySource

XVNC = """Screen 0: minimum 32 x 32, current 1920 x 1080, maximum 32768 x 32768
VNC-0 connected 1920x1080+0+0 0mm x 0mm
   1920x1080     59.96*+
   1920x1200     59.88
   1280x720      59.86
   1024x768      59.92
   1600x900_blu  60.00
"""
LAPTOP = """Screen 0: minimum 320 x 200, current 1366 x 768, maximum 16384 x 16384
eDP-1 connected primary 1366x768+0+0 (normal left inverted right x axis y axis) 309mm x 173mm
   1366x768      60.00*+
   1280x720      60.00    59.99
   1024x768      60.04    60.00
HDMI-1 disconnected (normal left inverted right x axis y axis)
"""


class BestFitTests(unittest.TestCase):
    def test_the_default_is_1920_by_1080(self):
        self.assertEqual(display.DEFAULT, (1920, 1080))
        self.assertEqual(best_fit(None, list(display.STANDARD)), (1920, 1080))
        self.assertEqual(best_fit(None, []), (1920, 1080))

    def test_a_monitor_gets_its_own_size(self):
        for size in ((1280, 720), (1366, 768), (1600, 900), (1920, 1080), (2560, 1440)):
            self.assertEqual(best_fit(size, list(display.STANDARD)), size)

    def test_a_4k_monitor_gets_1920_by_1080_with_every_dot_doubled(self):
        self.assertEqual(best_fit((3840, 2160), list(display.STANDARD)), (1920, 1080))

    def test_a_big_monitor_that_is_not_twice_anything_keeps_its_own_size(self):
        self.assertEqual(best_fit((3440, 1440), [(1920, 1080), (3440, 1440)]), (3440, 1440))

    def test_a_size_that_is_not_on_offer_falls_to_the_largest_that_fits_inside_it(self):
        self.assertEqual(best_fit((1536, 793), [(1280, 720), (1366, 768), (1920, 1080)]), (1366, 768))

    def test_an_odd_monitor_that_is_on_offer_keeps_its_own_size(self):
        self.assertEqual(best_fit((1536, 793), [(1280, 720), (1536, 793)]), (1536, 793))


class ServiceTests(qt_support.ConfigTestCase):
    def test_only_standard_sizes_the_monitor_can_show_are_offered(self):
        service = DisplayService(StubDisplaySource(native=(1920, 1080), modes=[(1024, 768), (1280, 720), (1600, 900), (1920, 1080), (1400, 1050)]))
        self.assertEqual(service.sizes(), [(1280, 720), (1600, 900), (1920, 1080)])

    def test_a_monitor_of_no_standard_size_is_offered_its_own(self):
        service = DisplayService(StubDisplaySource(native=(1536, 793), modes=[(1280, 720), (1536, 793)]))
        self.assertEqual(service.sizes(), [(1280, 720), (1536, 793)])

    def test_a_virtual_screen_is_offered_every_standard_size(self):
        service = DisplayService(StubDisplaySource(native=(1920, 1080), modes=[(1920, 1080)], any_size=True))
        for size in ((1280, 720), (1366, 768), (1600, 900), (1920, 1080), (2560, 1440)):
            self.assertIn(size, service.sizes())
        self.assertNotIn((3840, 2160), service.sizes())

    def test_nothing_below_the_smallest_size_is_offered(self):
        service = DisplayService(StubDisplaySource(native=(1920, 1080), modes=[(800, 600), (1024, 768), (1920, 1080)]))
        self.assertTrue(all(w >= display.SMALLEST[0] and h >= display.SMALLEST[1] for w, h in service.sizes()))

    def test_first_run_picks_the_best_fit_and_remembers_it(self):
        source = StubDisplaySource(native=(1366, 768), modes=[(1280, 720), (1366, 768)])
        self.assertIsNone(settings.get(display.SETTING))
        self.assertEqual(DisplayService(source).start(), (1366, 768))
        self.assertEqual(settings.get(display.SETTING), "1366x768")
        self.assertEqual(source.calls, [])                              # it is already that size

    def test_first_run_on_a_4k_monitor_switches_it_to_1920_by_1080(self):
        source = StubDisplaySource(native=(3840, 2160), modes=[(1920, 1080), (2560, 1440), (3840, 2160)])
        self.assertEqual(DisplayService(source).start(), (1920, 1080))
        self.assertEqual(source.current(), (1920, 1080))

    def test_later_runs_keep_to_what_was_chosen(self):
        source = StubDisplaySource()
        service = DisplayService(source)
        service.start()
        self.assertTrue(service.choose("1600x900")["ok"])
        again = StubDisplaySource()                                     # a restart: the monitor is back at its own size
        self.assertEqual(DisplayService(again).start(), (1600, 900))
        self.assertEqual(again.current(), (1600, 900))

    def test_a_remembered_size_this_monitor_cannot_show_is_replaced(self):
        settings.put(display.SETTING, "2560x1440")
        source = StubDisplaySource(native=(1366, 768), modes=[(1280, 720), (1366, 768)])
        self.assertEqual(DisplayService(source).start(), (1366, 768))
        self.assertEqual(settings.get(display.SETTING), "1366x768")

    def test_choosing_changes_the_screen_and_is_remembered(self):
        source = StubDisplaySource()
        service = DisplayService(source)
        self.assertEqual(service.choose("1280x720"), {"ok": True, "size": "1280x720"})
        self.assertEqual(source.current(), (1280, 720))
        self.assertEqual(settings.get(display.SETTING), "1280x720")

    def test_a_size_not_on_offer_is_refused(self):
        source = StubDisplaySource()
        service = DisplayService(source)
        for bad in ("640x480", "3840x2160", "huge", "", "1920"):
            self.assertEqual(service.choose(bad), {"ok": False, "error": "not_offered"}, bad)
        self.assertEqual(source.calls, [])

    def test_a_screen_that_refuses_is_reported_and_nothing_is_remembered(self):
        source = StubDisplaySource(fail="the monitor said no")
        result = DisplayService(source).choose("1600x900")
        self.assertEqual((result["ok"], result["error"], result["detail"]), (False, "failed", "the monitor said no"))
        self.assertIsNone(settings.get(display.SETTING))

    def test_a_screen_that_cannot_change_offers_only_what_it_is(self):
        service = DisplayService(FixedDisplaySource(lambda: (1536, 793)))
        self.assertEqual(service.sizes(), [(1536, 793)])
        self.assertFalse(service.can_change())
        self.assertEqual(service.start(), (1536, 793))                  # nothing to do, and nothing breaks
        self.assertEqual(service.choose("1920x1080"), {"ok": False, "error": "not_offered"})

    def test_the_snapshot_marks_the_current_and_the_monitors_own(self):
        source = StubDisplaySource()
        service = DisplayService(source)
        service.choose("1600x900")
        snapshot = service.snapshot()
        self.assertEqual(snapshot["current"], "1600 × 900")
        self.assertTrue(snapshot["can_change"])
        marks = {s["id"]: (s["current"], s["native"]) for s in snapshot["sizes"]}
        self.assertEqual(marks["1600x900"], (True, False))
        self.assertEqual(marks["1920x1080"], (False, True))

    def test_parse(self):
        self.assertEqual(display.parse("1920x1080"), (1920, 1080))
        self.assertEqual(display.parse(" 1280 × 720 "), (1280, 720))
        for junk in ("", "1920", "x1080", "1920x1080; rm -rf", None, 1920):
            self.assertIsNone(display.parse(junk))


class XrandrTests(unittest.TestCase):
    def source(self, text, log=None):
        def run(*arguments):
            if log is not None:
                log.append(arguments)
            return text
        return XrandrDisplaySource(run)

    def test_reads_a_vnc_servers_screen(self):
        source = self.source(XVNC)
        self.assertEqual(source.current(), (1920, 1080))
        self.assertEqual(source.native(), (1920, 1080))
        self.assertEqual(source.modes(), [(1920, 1080), (1920, 1200), (1280, 720), (1024, 768), (1600, 900)])
        self.assertTrue(source.any_size())

    def test_reads_a_laptops_panel_and_ignores_what_is_not_plugged_in(self):
        source = self.source(LAPTOP)
        self.assertEqual(source.current(), (1366, 768))
        self.assertEqual(source.native(), (1366, 768))
        self.assertEqual(source.modes(), [(1366, 768), (1280, 720), (1024, 768)])
        self.assertFalse(source.any_size())

    def test_switches_to_a_mode_the_monitor_lists(self):
        log = []
        self.source(LAPTOP, log).set_mode((1280, 720))
        self.assertEqual(log[-1], ("--output", "eDP-1", "--mode", "1280x720"))

    def test_uses_the_name_the_mode_goes_by(self):
        log = []
        self.source(XVNC, log).set_mode((1600, 900))
        self.assertEqual(log[-1], ("--output", "VNC-0", "--mode", "1600x900_blu"))

    def test_makes_a_mode_for_a_virtual_screen_that_does_not_list_it(self):
        log = []
        self.source(XVNC, log).set_mode((1366, 768))
        commands = [c[0] for c in log if c[0] not in READINGS]
        self.assertEqual(commands, ["--newmode", "--addmode", "--output"])
        self.assertEqual(log[-1], ("--output", "VNC-0", "--mode", "1366x768_blu"))

    def test_never_invents_a_mode_for_a_real_monitor(self):
        log = []
        with self.assertRaises(DisplayError):
            self.source(LAPTOP, log).set_mode((1920, 1080))
        self.assertEqual([c for c in log if c[0] not in READINGS], [])

    def test_a_display_that_cannot_be_asked_reads_as_nothing(self):
        def broken(*_arguments):
            raise DisplayError("cannot open display")
        source = XrandrDisplaySource(broken)
        self.assertIsNone(source.current())
        self.assertEqual(source.modes(), [])
        with self.assertRaises(DisplayError):
            source.set_mode((1920, 1080))

    def test_is_only_usable_where_there_is_an_x_display_and_xrandr(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(XrandrDisplaySource.usable())


class RemoteTests(unittest.TestCase):
    def test_the_environment_says_so(self):
        with mock.patch.dict(os.environ, {display.REMOTE_ENV: "1"}):
            self.assertTrue(display.is_remote())
        with mock.patch.dict(os.environ, {display.REMOTE_ENV: "0"}):
            self.assertFalse(display.is_remote("VNC-0"))               # told otherwise: believed

    def test_failing_that_a_vnc_servers_screen_gives_it_away(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertTrue(display.is_remote("VNC-0"))
            self.assertFalse(display.is_remote("eDP-1"))
            self.assertFalse(display.is_remote(""))



def monitor(native, others=(), name="HDMI-1"):
    """What xrandr prints for a real monitor whose own size is `native` and which can also show `others`."""
    lines = [f"Screen 0: minimum 320 x 200, current {native[0]} x {native[1]}, maximum 16384 x 16384",
             "eDP-1 disconnected (normal left inverted right x axis y axis)",
             f"{name} connected primary {native[0]}x{native[1]}+0+0 (normal left inverted right x axis y axis) 600mm x 340mm",
             f"   {native[0]}x{native[1]}     60.00*+  59.94"]
    lines += [f"   {w}x{h}     60.00" for w, h in others]
    return "\n".join(lines) + "\n"


READINGS = ("--query", "--current")       # how the screens are read: asking the monitors, or what is known of them


class RealMonitorAtAnySizeTests(unittest.TestCase):
    """First start on a monitor never seen before, for monitors from a small old panel to 5K: the
    size is found from the monitor itself, and what is asked of it is always something it lists."""

    COMMON = [(1920, 1080), (1680, 1050), (1600, 900), (1440, 900), (1366, 768), (1280, 1024), (1280, 720), (1024, 768), (800, 600)]
    MONITORS = [
        # (the monitor's own size, what the shell should settle on)
        ((800, 600), (800, 600)), ((1024, 768), (1024, 768)), ((1280, 720), (1280, 720)), ((1280, 800), (1280, 800)),
        ((1280, 1024), (1280, 1024)), ((1366, 768), (1366, 768)), ((1440, 900), (1440, 900)), ((1600, 900), (1600, 900)),
        ((1680, 1050), (1680, 1050)), ((1920, 1080), (1920, 1080)), ((1920, 1200), (1920, 1200)),
        ((2560, 1080), (2560, 1080)), ((2560, 1440), (2560, 1440)), ((2560, 1600), (2560, 1600)),
        ((3440, 1440), (3440, 1440)), ((3840, 2160), (1920, 1080)), ((5120, 2880), (2560, 1440)),
    ]

    def setUp(self):
        self._dir = tempfile.mkdtemp(prefix="bluaos-test-")
        self._previous = os.environ.get("BLUAOS_CONFIG_DIR")
        os.environ["BLUAOS_CONFIG_DIR"] = self._dir

    def tearDown(self):
        if self._previous is None:
            os.environ.pop("BLUAOS_CONFIG_DIR", None)
        else:
            os.environ["BLUAOS_CONFIG_DIR"] = self._previous

    def start(self, native):
        others = [s for s in self.COMMON if s[0] <= native[0] and s[1] <= native[1] and s != native]
        if native == (5120, 2880):
            others.insert(0, (2560, 1440))
        text = monitor(native, others)
        asked = []

        def xrandr(*arguments):
            asked.append(arguments)
            return text

        settings.put(display.SETTING, None)
        service = DisplayService(XrandrDisplaySource(run=xrandr))
        return service, service.start(), [a for a in asked if a[0] not in READINGS], [native, *others]

    def test_the_size_is_found_from_the_monitor_whatever_it_is(self):
        for native, expected in self.MONITORS:
            service, wanted, changes, listed = self.start(native)
            self.assertEqual(wanted, expected, f"a {native[0]}x{native[1]} monitor")
            self.assertEqual(service._source.native(), native, str(native))

    def test_a_monitor_is_only_ever_asked_for_a_size_it_lists(self):
        for native, expected in self.MONITORS:
            _service, _wanted, changes, listed = self.start(native)
            for change in changes:
                self.assertEqual(change[:2], ("--output", "HDMI-1"), str(native))
                self.assertIn(display.parse(change[3]), listed, str(native))
                self.assertFalse(any(word in change for word in ("--newmode", "--addmode")), str(native))

    def test_a_monitor_at_its_own_size_is_left_exactly_as_it_is(self):
        for native, expected in self.MONITORS:
            _service, _wanted, changes, _listed = self.start(native)
            self.assertEqual(changes, [] if expected == native else [("--output", "HDMI-1", "--mode", f"{expected[0]}x{expected[1]}")],
                             str(native))

    def test_the_second_start_asks_for_the_same_and_changes_nothing_more(self):
        native = (1366, 768)                              # this laptop's own panel, as /sys/class/drm reports it
        text = monitor(native, [(1280, 720), (1024, 768)], name="eDP-1")
        asked = []
        settings.put(display.SETTING, None)
        for _ in range(2):
            service = DisplayService(XrandrDisplaySource(run=lambda *a: (asked.append(a), text)[1]))
            self.assertEqual(service.start(), native)
        self.assertEqual([a for a in asked if a[0] not in READINGS], [])
        self.assertEqual(settings.get(display.SETTING), "1366x768")

    def test_a_monitor_that_says_nothing_about_itself_does_not_stop_the_shell(self):
        for text in ("", "Screen 0: minimum 320 x 200\n", "HDMI-1 connected (normal left inverted right x axis y axis)\n", "garbage \x00\n"):
            settings.put(display.SETTING, None)
            service = DisplayService(XrandrDisplaySource(run=lambda *a, text=text: text))
            self.assertIsNotNone(service.start())         # it asks for the default, and fits whatever the screen is

        def broken(*_arguments):
            raise DisplayError("Can't open display")

        settings.put(display.SETTING, None)
        self.assertEqual(DisplayService(XrandrDisplaySource(run=broken)).start(), display.DEFAULT)


TWO = """Screen 0: minimum 320 x 200, current 1920 x 1080, maximum 16384 x 16384
HDMI-1 connected 1920x1080+0+0 (normal left inverted right x axis y axis) 527mm x 296mm
   1920x1080     60.00*+  50.00    59.94
   1680x1050     59.88
   1280x720      60.00    50.00    59.94
eDP-1 connected primary 1920x1080+0+0 (normal left inverted right x axis y axis) 309mm x 174mm
   1920x1080     60.00*+  59.97
   1600x900      59.99    59.94
   1280x720      60.00    59.99
DP-1 disconnected (normal left inverted right x axis y axis)
"""
THREE = TWO + """DP-2 connected (normal left inverted right x axis y axis) 597mm x 336mm
   2560x1440     59.95 +
   1920x1080     60.00
"""
PROJECTOR = """Screen 0: minimum 320 x 200, current 1920 x 1080, maximum 16384 x 16384
eDP-1 connected primary 1920x1080+0+0 (normal left inverted right x axis y axis) 309mm x 174mm
   1920x1080     60.00*+
   1280x720      60.00
HDMI-1 connected (normal left inverted right x axis y axis)
   1024x768      60.00 +
   800x600       60.32
"""
EXTERNAL = Monitor("HDMI-1", (1920, 1080), (1920, 1080), ((1920, 1080), (1280, 720)), (527, 296))
THIRD = Monitor("DP-2", None, (2560, 1440), ((2560, 1440), (1920, 1080)), (597, 336))


class SecondMonitorTests(qt_support.ConfigTestCase):
    """Two monitors, and no more: a main one, and a second that is off, shows the same picture, has room of its
    own, or is the only one in use."""

    def two(self, **more) -> StubDisplaySource:
        return StubDisplaySource(others=[EXTERNAL], **more)

    def test_the_machines_own_panel_is_the_main_one_and_the_other_is_second(self):
        main, second, extra = DisplayService(self.two()).plan()
        self.assertEqual((main.id, second.id, extra), ("eDP-1", "HDMI-1", []))

    def test_with_no_panel_of_its_own_the_first_the_machine_lists_is_main(self):
        screen = StubDisplaySource(native=None, others=[EXTERNAL, THIRD])
        main, second, extra = DisplayService(screen).plan()
        self.assertEqual((main.id, second.id, extra), ("HDMI-1", "DP-2", []))

    def test_starting_with_two_puts_the_same_picture_on_both(self):
        screen = self.two()
        self.assertEqual(DisplayService(screen).start(), (1920, 1080))
        self.assertEqual(screen.arranged, [("eDP-1", (1920, 1080), "HDMI-1", ())])

    def test_a_third_monitor_is_left_off(self):
        screen = StubDisplaySource(others=[EXTERNAL, THIRD])
        service = DisplayService(screen)
        service.start()
        self.assertEqual(screen.arranged, [("eDP-1", (1920, 1080), "HDMI-1", ("DP-2",))])
        seen = service.snapshot()
        self.assertEqual([(s["id"], s["role"]) for s in seen["screens"]], [("eDP-1", "main"), ("HDMI-1", "duplicate"), ("DP-2", "unused")])
        self.assertEqual(seen["extra"], 1)

    def test_there_are_four_things_a_second_monitor_can_be_for(self):
        self.assertEqual(display.SECOND_MODES, ("main", "duplicate", "extend", "second"))
        service = DisplayService(self.two())
        self.assertEqual(service.second_mode(), "duplicate")                        # until it is chosen: it shows something
        self.assertEqual(service.snapshot()["modes"], ["main", "duplicate", "extend", "second"])
        self.assertEqual(service.set_second("sideways")["error"], "not_offered")

    def test_main_screen_only_switches_the_second_off_and_duplicate_brings_it_back(self):
        screen = self.two()
        service = DisplayService(screen)
        self.assertEqual(service.set_second("main"), {"ok": True})
        self.assertEqual(screen.arranged[-1], ("eDP-1", (1920, 1080), None, ("HDMI-1",)))
        self.assertIsNone(screen.monitors()[1].current)
        self.assertEqual([s["role"] for s in service.snapshot()["screens"]], ["main", "off"])
        self.assertEqual(settings.get(display.SECOND_SETTING), "main")
        service.set_second("duplicate")
        self.assertEqual(screen.arranged[-1], ("eDP-1", (1920, 1080), "HDMI-1", ()))
        self.assertEqual([s["role"] for s in service.snapshot()["screens"]], ["main", "duplicate"])

    def test_extend_gives_the_second_monitor_room_of_its_own_at_its_own_size(self):
        tall = Monitor("HDMI-1", (1920, 1080), (2560, 1440), ((2560, 1440), (1920, 1080)), (597, 336))
        screen = StubDisplaySource(others=[tall])
        service = DisplayService(screen)
        service.set_second("extend")
        self.assertEqual(screen.arranged[-1], ("eDP-1", (1920, 1080), "HDMI-1", (), "extend"))
        self.assertEqual(screen.monitors()[1].current, (2560, 1440))                # its own size, not the main one's
        self.assertEqual([s["role"] for s in service.snapshot()["screens"]], ["main", "extend"])

    def test_second_screen_only_puts_the_shell_on_it_and_switches_the_main_one_off(self):
        screen = self.two()
        service = DisplayService(screen)
        service.start()
        service.set_second("second")
        self.assertEqual(screen.arranged[-1], ("HDMI-1", (1920, 1080), None, ("eDP-1",)))
        self.assertEqual([(s["id"], s["role"]) for s in service.snapshot()["screens"]], [("eDP-1", "off"), ("HDMI-1", "only")])
        self.assertEqual(service.sizes(), [(1280, 720), (1920, 1080)])              # the sizes on offer are the lit one's
        self.assertEqual(service.plan()[0].id, "eDP-1")                             # which is the main one has not changed
        service.set_second("main")
        self.assertEqual(screen.arranged[-1], ("eDP-1", (1920, 1080), None, ("HDMI-1",)))

    def test_second_screen_only_gives_it_a_size_it_can_show(self):
        small = Monitor("HDMI-1", None, (1280, 720), ((1280, 720), (1024, 768)), (0, 0))
        screen = StubDisplaySource(others=[small])
        service = DisplayService(screen)
        service.start()                                                              # 1920x1080 is chosen for the panel
        service.set_second("second")
        self.assertEqual(screen.arranged[-1], ("HDMI-1", (1280, 720), None, ("eDP-1",)))

    def test_with_one_monitor_the_mode_changes_nothing_and_is_kept_for_later(self):
        screen = StubDisplaySource()
        service = DisplayService(screen)
        self.assertEqual(service.set_second("second"), {"ok": True})
        self.assertEqual(screen.arranged, [])
        self.assertEqual(service.snapshot()["screens"][0]["role"], "main")           # the only screen is never "off"
        self.assertIsNone(service.cycle_second())
        screen.plug(EXTERNAL)
        self.assertTrue(service.settle())
        self.assertEqual(screen.arranged[-1], ("HDMI-1", (1920, 1080), None, ("eDP-1",)))

    def test_a_second_monitor_pulled_out_brings_the_shell_back_to_the_one_that_is_left(self):
        screen = self.two()
        service = DisplayService(screen)
        service.set_second("second")
        screen.unplug("HDMI-1")
        self.assertTrue(service.settle())
        self.assertEqual(screen.arranged[-1], ("eDP-1", (1920, 1080), None, ()))
        self.assertEqual(screen.current(), (1920, 1080))

    def test_super_p_goes_through_the_four_in_order(self):
        service = DisplayService(self.two())
        self.assertEqual([service.cycle_second() for _ in range(5)], ["extend", "second", "main", "duplicate", "extend"])
        self.assertEqual(settings.get(display.SECOND_SETTING), "extend")

    def test_a_setting_from_before_the_four_is_read_as_the_same_picture(self):
        settings.put(display.SECOND_SETTING, "mirror")
        self.assertEqual(DisplayService(self.two()).second_mode(), "duplicate")

    def test_the_other_monitor_can_be_made_the_main_one(self):
        screen = self.two()
        service = DisplayService(screen)
        service.start()
        self.assertEqual(service.choose_main("HDMI-1"), {"ok": True})
        main, second, _extra = service.plan()
        self.assertEqual((main.id, second.id), ("HDMI-1", "eDP-1"))
        self.assertEqual(screen.arranged[-1], ("HDMI-1", (1920, 1080), "eDP-1", ()))
        self.assertEqual(service.sizes(), [(1280, 720), (1920, 1080)])              # the sizes on offer are the main one's
        self.assertEqual(service.choose_main("VGA-9")["error"], "not_found")

    def test_the_chosen_main_monitor_is_remembered_and_forgotten_when_it_is_pulled_out(self):
        screen = self.two()
        DisplayService(screen).choose_main("HDMI-1")
        again = DisplayService(screen)
        self.assertEqual(again.plan()[0].id, "HDMI-1")
        screen.unplug("HDMI-1")
        self.assertEqual(again.plan()[0].id, "eDP-1")

    def test_a_new_size_for_the_main_monitor_is_followed_by_the_second(self):
        screen = self.two()
        service = DisplayService(screen)
        service.start()
        self.assertTrue(service.choose("1280x720")["ok"])
        self.assertEqual(screen.arranged[-1], ("eDP-1", (1280, 720), "HDMI-1", ()))

    def test_a_monitor_plugged_in_later_is_given_the_same_picture(self):
        screen = StubDisplaySource()
        service = DisplayService(screen)
        service.start()
        self.assertEqual(screen.arranged, [])                                       # one monitor: nothing to arrange
        self.assertFalse(service.settle())
        screen.plug(EXTERNAL)
        self.assertTrue(service.settle())
        self.assertEqual(screen.arranged, [("eDP-1", (1920, 1080), "HDMI-1", ())])

    def test_a_machine_that_will_not_arrange_them_is_left_as_it_is(self):
        screen = self.two(fail="no")
        service = DisplayService(screen)
        self.assertFalse(service.settle())
        self.assertEqual(service.set_second("main"), {"ok": True})                  # remembered, for when it can

    def test_one_monitor_is_just_a_screen(self):
        seen = DisplayService(StubDisplaySource()).snapshot()
        self.assertEqual([(s["id"], s["role"], s["built_in"]) for s in seen["screens"]], [("eDP-1", "main", True)])
        self.assertEqual((seen["second"], seen["extra"]), ("duplicate", 0))

    def test_noticing_a_monitor_come_or_go(self):
        screen = self.two()
        ports = [("card0-eDP-1",)]
        screen.plugged = lambda: ports[0]
        service = DisplayService(screen)
        self.assertFalse(service.plugged_changed())
        ports[0] = ("card0-HDMI-A-1", "card0-eDP-1")
        self.assertTrue(service.plugged_changed())
        self.assertFalse(service.plugged_changed())                                  # once per change
        self.assertFalse(DisplayService(StubDisplaySource()).plugged_changed())      # a source that cannot say never changes


# Setup 02's AOC, its EDID as the display server logged it, and the Dell's own panel (which gives no name).
AOC_EDID = bytes.fromhex(
    "00ffffffffffff0005e30222840200001620010380301b782ac7b1a756539c27105054bfef00d1c0b30095008180814081c0010101010"
    "23a801871382d40582c4500dc0c1100001e2a4480a07038274030203500dc0c1100001a000000fc00323256325747350a20202020200000"
    "00fd00304c1e5512000a20202020202001d3")
PANEL_EDID = bytes.fromhex(
    "00ffffffffffff004c83484c0000000000180104951d10780aee25a3544c992926505400000001010101010101010101010101010101d23"
    "780a2703840403020250025a51000001aa62c80a2703840403020250025a51000001a000000fe00395437574d80313333484c0a20000000"
    "0000004121a4001000000a010a20200069")


class SecondScreenRulesTests(qt_support.ConfigTestCase):
    """Task 56: what a second screen is for when it connects, where it stands, and that it is as it should be."""

    def two(self) -> StubDisplaySource:
        return StubDisplaySource(others=[EXTERNAL])

    def test_the_first_one_ever_duplicates_and_after_that_the_last_used_mode(self):
        service = DisplayService(self.two())
        self.assertEqual(service.on_connect(), "last")
        self.assertEqual(service.connected(), "duplicate")              # never used: the same picture
        service.set_second("extend")
        self.assertEqual(service.connected(), "extend")                 # unplugged and back: as it was last

    def test_settings_can_say_what_a_newly_connected_one_is_for(self):
        service = DisplayService(self.two())
        service.set_second("extend")
        for choice in ("duplicate", "second", "main", "extend"):
            self.assertEqual(service.set_on_connect(choice), {"ok": True})
            self.assertEqual(service.connected(), choice)
        self.assertEqual(service.set_on_connect("upside-down")["error"], "not_offered")
        seen = service.snapshot()
        self.assertEqual(seen["connect_choices"], ["last", "duplicate", "extend", "second", "main"])
        self.assertEqual((seen["on_connect"], seen["has_second"]), ("extend", True))

    def test_one_there_as_the_shell_starts_counts_as_connected(self):
        screen = self.two()
        service = DisplayService(screen)
        service.set_on_connect("main")
        service.start()
        self.assertEqual(screen.arranged[-1], ("eDP-1", (1920, 1080), None, ("HDMI-1",)))

    def test_extended_it_stands_to_the_right_unless_it_is_put_on_the_left(self):
        screen = self.two()
        service = DisplayService(screen)
        self.assertEqual(service.extend_side(), "right")
        service.set_second("extend")
        self.assertEqual(screen.arranged[-1][-1], "extend")
        self.assertEqual(service.set_extend_side("left"), {"ok": True})
        self.assertEqual(screen.arranged[-1][-2:], ("extend", "left"))
        self.assertEqual(service.snapshot()["side"], "left")
        self.assertEqual(service.set_extend_side("above")["error"], "not_offered")

    def test_it_is_noticed_when_the_screens_are_not_as_the_mode_says(self):
        lit = Monitor("HDMI-1", (1920, 1080), (1920, 1080), ((1920, 1080),), (510, 290), "AOC 22V2WG5", (0, 0))
        dark = Monitor("HDMI-1", None, (1920, 1080), ((1920, 1080),), (510, 290), "AOC 22V2WG5")
        own = lambda current, pos: Monitor("eDP-1", current, (1920, 1080), ((1920, 1080),), (293, 165), "", pos)  # noqa: E731
        cases = [
            ("duplicate", [own((1920, 1080), (0, 0)), dark], False),       # setup 01: plugged in, and left dark
            ("duplicate", [own((1920, 1080), (0, 0)), lit], True),
            ("extend", [own((1920, 1080), (0, 0)), lit], False),            # both lit, but one picture
            ("extend", [own((1920, 1080), (0, 0)), replace_pos(lit, (1920, 0))], True),
            ("main", [own((1920, 1080), (0, 0)), dark], True),
            ("second", [own(None, None), lit], True),
            ("second", [own((1920, 1080), (0, 0)), lit], False),
        ]
        for mode, found, holds in cases:
            screen = StubDisplaySource()
            screen.monitors = lambda found=found: found
            service = DisplayService(screen)
            settings.put(display.SECOND_SETTING, mode)
            self.assertEqual(service.holds(), holds, f"{mode}: {found}")

    def test_a_monitor_says_what_it_is(self):
        self.assertEqual(display.edid_name(AOC_EDID), "AOC 22V2WG5")
        self.assertEqual(display.edid_name(PANEL_EDID), "SDC")                  # a panel gives its maker's letters only
        self.assertEqual(display.edid_name(b""), "")
        self.assertEqual(display.edid_name(b"\x00" * 128), "")
        with tempfile.TemporaryDirectory() as sys_root:
            port = qt_support.Path(sys_root) / "class/drm/card1-HDMI-A-1"
            port.mkdir(parents=True)
            (port / "edid").write_bytes(AOC_EDID)
            source = XrandrDisplaySource(run=lambda *a: TWO, sys_root=qt_support.Path(sys_root))
            self.assertEqual(source.name_of("HDMI-1"), "AOC 22V2WG5")          # xrandr's HDMI-1 is the kernel's HDMI-A-1
            self.assertEqual(source.name_of("DP-3"), "")
            self.assertEqual({m.id: m.name for m in source.monitors()}["HDMI-1"], "AOC 22V2WG5")
            service = DisplayService(source)
            self.assertEqual(service.snapshot()["second_name"], "AOC 22V2WG5")

    def test_xrandr_reads_where_each_monitor_is(self):
        source = XrandrDisplaySource(run=lambda *a: TWO)
        self.assertEqual({m.id: m.pos for m in source.monitors()}, {"HDMI-1": (0, 0), "eDP-1": (0, 0)})   # one picture
        off = XrandrDisplaySource(run=lambda *a: THREE)
        self.assertIsNone({m.id: m.pos for m in off.monitors()}["DP-2"])                                  # off: nowhere
        calls = []
        XrandrDisplaySource(run=lambda *a: (calls.append(a), TWO)[1]).arrange("eDP-1", (1920, 1080), "HDMI-1", [],
                                                                              extend=True, side="left")
        self.assertIn("--left-of", calls[-1])


def replace_pos(monitor: Monitor, pos) -> Monitor:
    from dataclasses import replace
    return replace(monitor, pos=pos)


class ScaleTests(qt_support.ConfigTestCase):
    """A dense panel is drawn larger than life, sharply; a monitor that can be read as it is, life-size."""

    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, display, "_scale_in_force", 1.0)

    def test_ordinary_monitors_are_life_size(self):
        for size, mm in (((1920, 1080), (527, 296)),        # a 24 inch desktop monitor
                         ((1920, 1080), (344, 194)),        # a 15.6 inch laptop
                         ((1920, 1080), (309, 174)),        # a 14 inch laptop
                         ((1366, 768), (309, 173)),
                         ((2560, 1440), (597, 336))):       # a 27 inch desktop monitor
            self.assertEqual(display.auto_scale(size, mm), 1.0, (size, mm))

    def test_dense_panels_are_drawn_larger(self):
        self.assertEqual(display.auto_scale((2560, 1600), (286, 179)), 1.5)        # a 13.3 inch laptop
        self.assertEqual(display.auto_scale((2880, 1800), (302, 189)), 1.5)        # a 14 inch laptop
        self.assertEqual(display.auto_scale((3840, 2160), (344, 194)), 1.75)       # a 15.6 inch 4K laptop, at its own size
        self.assertEqual(display.auto_scale((2240, 1400), (302, 189)), 1.25)

    def test_scaling_never_leaves_the_shell_less_room_than_1600_by_900(self):
        for size, mm in (((2560, 1600), (286, 179)), ((2880, 1800), (302, 189)), ((3840, 2160), (344, 194)), ((3000, 2000), (285, 190))):
            scale = display.auto_scale(size, mm)
            self.assertGreaterEqual(size[0] / scale, 1600, (size, scale))
            self.assertGreaterEqual(size[1] / scale, 900, (size, scale))

    def test_a_monitor_that_will_not_say_how_large_it_is_is_life_size(self):
        self.assertEqual(display.auto_scale((3840, 2160), (0, 0)), 1.0)
        self.assertEqual(display.auto_scale(None, (300, 200)), 1.0)

    def test_the_scale_is_worked_out_for_the_size_the_screen_is_to_be(self):
        dense = StubDisplaySource(native=(2880, 1800), modes=[(1920, 1200), (2880, 1800)], mm=(302, 189))
        service = DisplayService(dense)
        self.assertEqual(service.scale_wanted(), 1.5)
        settings.put(display.SETTING, "1920x1200")          # a lower resolution on the same glass is already larger
        self.assertEqual(service.scale_wanted(), 1.0)

    def test_a_chosen_scale_is_kept_and_auto_goes_back_to_the_monitors_own(self):
        dense = StubDisplaySource(native=(2880, 1800), modes=[(2880, 1800)], mm=(302, 189))
        service = DisplayService(dense)
        self.assertEqual(service.choose_scale("2"), {"ok": True, "pending": True})
        self.assertEqual(settings.get(display.SCALE_SETTING), "2")
        self.assertEqual(service.scale_wanted(), 2.0)
        self.assertEqual(service.scale_state()["chosen"], "2")
        service.choose_scale("auto")
        self.assertEqual(service.scale_wanted(), 1.5)
        self.assertEqual(service.scale_state()["chosen"], "auto")

    def test_only_scales_that_leave_room_to_use_the_shell_are_offered(self):
        self.assertEqual(DisplayService(StubDisplaySource()).scale_state()["choices"], ["auto", "1", "1.25", "1.5"])     # 1920x1080
        small = DisplayService(StubDisplaySource(native=(1366, 768), modes=[(1366, 768)]))
        self.assertEqual(small.scale_state()["choices"], ["auto", "1"])
        self.assertEqual(small.choose_scale("1.5")["error"], "not_offered")
        self.assertEqual(small.choose_scale("huge")["error"], "not_offered")
        big = DisplayService(StubDisplaySource(native=(3840, 2160), modes=[(3840, 2160)], mm=(344, 194)))
        settings.put(display.SETTING, "3840x2160")
        self.assertEqual(big.scale_state()["choices"], ["auto", "1", "1.25", "1.5", "1.75", "2"])

    def test_a_saved_scale_this_screen_has_no_room_for_is_not_used(self):
        settings.put(display.SCALE_SETTING, "2")
        small = DisplayService(StubDisplaySource(native=(1366, 768), modes=[(1366, 768)]))
        self.assertEqual(small.scale_wanted(), 1.0)

    def test_a_new_scale_waits_for_the_next_start_and_says_so(self):
        service = DisplayService(StubDisplaySource())
        self.assertFalse(service.scale_state()["pending"])
        service.choose_scale("1.25")
        state = service.scale_state()
        self.assertEqual((state["now"], state["pending"]), (1.0, True))
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(display.SCALE_ENV, None)
            display.apply_scale(1.25)                       # what the next start does
            self.assertFalse(service.scale_state()["pending"])

    def test_qt_is_told_the_scale_before_it_starts(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(display.SCALE_ENV, None)
            display.apply_scale(1.0)
            self.assertNotIn(display.SCALE_ENV, os.environ)         # life-size is Qt's own: nothing is said
            display.apply_scale(1.5)
            self.assertEqual(os.environ[display.SCALE_ENV], "1.5")
            self.assertEqual(display.scale_in_force(), 1.5)

    def test_a_scale_set_by_hand_in_the_environment_wins(self):
        with mock.patch.dict(os.environ, {display.SCALE_ENV: "1.75"}):
            display.apply_scale(1.25)
            self.assertEqual(os.environ[display.SCALE_ENV], "1.75")
            self.assertEqual(display.scale_in_force(), 1.75)

    def test_the_shell_can_only_restart_itself_where_something_starts_it_again(self):
        with mock.patch.dict(os.environ, {display.SESSION_ENV: "1"}):
            self.assertTrue(display.can_restart())
            self.assertTrue(DisplayService(StubDisplaySource()).scale_state()["can_restart"])
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(display.SESSION_ENV, None)
            self.assertFalse(display.can_restart())

    def test_the_installed_session_says_it_starts_the_shell_again(self):
        session = (qt_support.Path(__file__).resolve().parents[1] / "scripts" / "session.sh").read_text()
        self.assertIn("export BLUAOS_SESSION=1", session)

    def test_the_entry_point_sets_the_scale_before_the_application_exists(self):
        import inspect

        from bluaos import __main__ as entry
        main = inspect.getsource(entry.main)
        self.assertLess(main.index("display.apply_scale(startup_scale())"), main.index("QApplication("))
        with mock.patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            self.assertEqual(entry.startup_scale(), 1.0)            # nothing is asked of a screen that is not there


class TwoMonitorXrandrTests(unittest.TestCase):
    def source(self, text: str, **more):
        calls = []

        def run(*arguments):
            calls.append(arguments)
            return text
        return XrandrDisplaySource(run, **more), calls

    def test_every_plugged_in_monitor_is_read_with_its_glass(self):
        source, _calls = self.source(THREE)
        found = source.monitors()
        self.assertEqual([m.id for m in found], ["HDMI-1", "eDP-1", "DP-2"])
        self.assertEqual([m.mm for m in found], [(527, 296), (309, 174), (597, 336)])
        self.assertEqual([m.built_in for m in found], [False, True, False])
        self.assertEqual(found[0].modes, ((1920, 1080), (1680, 1050), (1280, 720)))
        self.assertEqual((found[2].current, found[2].native), (None, (2560, 1440)))      # plugged in, and off

    def test_the_main_monitor_is_the_one_it_is_told(self):
        source, _calls = self.source(TWO)
        self.assertEqual(source.modes()[1], (1680, 1050))            # with nothing said: the first the machine lists
        source.use("eDP-1")
        self.assertEqual(source.modes(), [(1920, 1080), (1600, 900), (1280, 720)])
        self.assertEqual(source.native(), (1920, 1080))
        source.use("DP-7")                                           # pulled out since: the first again
        self.assertEqual(source.modes()[1], (1680, 1050))

    def test_the_same_picture_on_both_is_one_command(self):
        source, calls = self.source(TWO)
        source.arrange("eDP-1", (1920, 1080), "HDMI-1", [])
        self.assertEqual(calls[-1], ("--output", "eDP-1", "--primary", "--pos", "0x0", "--mode", "1920x1080", "--scale", "1x1",
                                     "--output", "HDMI-1", "--same-as", "eDP-1", "--mode", "1920x1080", "--scale", "1x1"))

    def test_a_second_monitor_with_no_such_size_shows_the_picture_scaled_to_fit(self):
        source, calls = self.source(PROJECTOR)
        source.arrange("eDP-1", (1920, 1080), "HDMI-1", [])
        self.assertEqual(calls[-1][9:], ("--output", "HDMI-1", "--same-as", "eDP-1", "--auto", "--scale-from", "1920x1080"))

    def test_extending_puts_the_second_to_the_right_at_its_own_size(self):
        source, calls = self.source(TWO)
        source.arrange("eDP-1", (1920, 1080), "HDMI-1", [], extend=True)
        self.assertEqual(calls[-1], ("--output", "eDP-1", "--primary", "--pos", "0x0", "--mode", "1920x1080", "--scale", "1x1",
                                     "--output", "HDMI-1", "--auto", "--right-of", "eDP-1", "--scale", "1x1"))

    def test_the_second_alone_is_one_command_that_lights_it_and_darkens_the_other(self):
        source, calls = self.source(PROJECTOR)
        source.arrange("HDMI-1", (1024, 768), None, ["eDP-1"])
        self.assertEqual(calls[-1], ("--output", "HDMI-1", "--primary", "--pos", "0x0", "--mode", "1024x768", "--scale", "1x1",
                                     "--output", "eDP-1", "--off"))

    def test_a_second_monitor_is_switched_off_and_a_third_is_left_off(self):
        source, calls = self.source(THREE)
        source.arrange("eDP-1", (1600, 900), None, ["HDMI-1", "DP-2", "VGA-9"])
        self.assertEqual(calls[-1], ("--output", "eDP-1", "--primary", "--pos", "0x0", "--mode", "1600x900", "--scale", "1x1",
                                     "--output", "HDMI-1", "--off", "--output", "DP-2", "--off"))

    def test_a_main_monitor_that_was_off_comes_on_at_its_own_size(self):
        source, calls = self.source(THREE)
        source.arrange("DP-2", (1366, 768), None, ["HDMI-1", "eDP-1"])
        self.assertEqual(calls[-1][:7], ("--output", "DP-2", "--primary", "--pos", "0x0", "--auto", "--scale"))

    def test_a_screen_that_cannot_be_scaled_is_arranged_without_being_asked_to(self):
        calls = []

        def run(*arguments):
            calls.append(arguments)
            if "--scale" in arguments:
                raise DisplayError("BadValue (integer parameter out of range for operation)")
            return TWO
        XrandrDisplaySource(run).arrange("eDP-1", (1600, 900), "HDMI-1", [])
        self.assertEqual(calls[-1], ("--output", "eDP-1", "--primary", "--pos", "0x0", "--mode", "1600x900",
                                     "--output", "HDMI-1", "--same-as", "eDP-1", "--auto", "--scale-from", "1600x900"))

    def test_a_refusal_that_is_not_about_scaling_is_a_refusal(self):
        def run(*arguments):
            if arguments != ("--query",):
                raise DisplayError("cannot find mode")
            return THREE
        with self.assertRaises(DisplayError):
            XrandrDisplaySource(run).arrange("eDP-1", (1600, 900), None, ["HDMI-1"])

    def test_a_monitor_that_is_not_plugged_in_cannot_be_the_main_one(self):
        source, calls = self.source(TWO)
        with self.assertRaises(DisplayError):
            source.arrange("DP-1", (1920, 1080), None, [])
        self.assertEqual(calls, [("--query",)])

    def test_what_is_plugged_in_is_read_from_the_kernel_without_asking_the_screen(self):
        with tempfile.TemporaryDirectory() as sys_root:
            drm = qt_support.Path(sys_root) / "class" / "drm"
            for port, status in (("card0-eDP-1", "connected"), ("card0-HDMI-A-1", "disconnected"), ("card0-DP-1", "connected")):
                (drm / port).mkdir(parents=True)
                (drm / port / "status").write_text(status + "\n")
            (drm / "card0").mkdir()
            source, calls = self.source(TWO, sys_root=qt_support.Path(sys_root))
            self.assertEqual(source.plugged(), ("card0-DP-1", "card0-eDP-1"))
            (drm / "card0-HDMI-A-1" / "status").write_text("connected\n")
            self.assertEqual(source.plugged(), ("card0-DP-1", "card0-HDMI-A-1", "card0-eDP-1"))
            self.assertEqual(calls, [])
        self.assertEqual(self.source(TWO, sys_root=qt_support.Path("/nowhere"))[0].plugged(), ())

    def test_one_reading_serves_a_burst_of_questions_and_a_change_throws_it_away(self):
        source, calls = self.source(TWO, fresh_for=60.0)
        source.monitors(), source.current(), source.modes(), source.native()
        self.assertEqual(calls, [("--query",)])
        source.set_mode((1280, 720))
        source.current()
        # after a change, what the display server knows: the monitors themselves are asked only when one came or went
        self.assertEqual([c for c in calls if c[0] in READINGS], [("--query",), ("--current",)])
        source.probe()
        source.current()
        self.assertEqual(calls[-1], ("--query",))
        fresh, asked = self.source(TWO)
        fresh.current(), fresh.current()
        self.assertEqual(len(asked), 2)                              # with nothing said, every question is asked of the screen


if __name__ == "__main__":
    unittest.main()

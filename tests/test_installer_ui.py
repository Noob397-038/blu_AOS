"""The installer's screens (bluaos/installer/ui.py), driven with a stand-in machine, engine and pendrive."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import qt_support
from PyQt6.QtCore import QPoint
from PyQt6.QtGui import QColor, QPixmap, QRegion
from PyQt6.QtTest import QTest
from bluaos import version
from bluaos.installer import engine, layout, ui
from bluaos.installer.machine import Disk, Finding, Machine, Space

GIB = layout.GIB
SSD = Disk("/dev/nvme0n1", 512 * 10**9, "Fast SSD", "1", "nvme", False, 512, ())
HDD = Disk("/dev/sda", 1000 * 10**9, "Big HDD", "2", "sata", True, 512, ("windows",))
# The portable SSD as ssd-setup.sh leaves it: p1 the Blu AOS space, p2 and p3 exFAT, kept.
PORTABLE = Disk("/dev/sdb", 512110190592, "HIKSEMI", "0000000000000000", "usb", False, 512, ("bluaos", "files"))
RESERVED = Space(PORTABLE, layout.MIB, layout.MIB + 128 * GIB, (1,), (2, 3), ("BLU_VERSION", "BLU_FILES"), "reserved")
OLDER = Space(PORTABLE, layout.MIB, layout.MIB + 128 * GIB, (1, 4, 5, 6, 7, 8, 9, 10, 11, 12), (2, 3),
              ("BLU_VERSION", "BLU_FILES"), "bluaos")
SMALL = Space(PORTABLE, layout.MIB, 60 * GIB, (1,), (2, 3), ("BLU_VERSION",), "reserved")


class StandIn(Machine):
    def __init__(self, disks=(SSD,), installed=None, findings=None, spaces=()):
        self._disks = list(disks)
        self._installed = installed
        self._findings = findings
        self._spaces = list(spaces)

    def boot_mode(self):
        return "uefi"

    def memory(self):
        return 4 * GIB

    def disks(self):
        return self._disks

    def installed(self):
        return self._installed

    def spaces(self):
        return self._spaces

    def findings(self):
        if self._findings is not None:
            return self._findings
        return [Finding("boot", "ok", "installer.check.uefi"), Finding("disk", "ok", "Fast SSD"),
                Finding("memory", "ok", "3.8 GiB"), Finding("wifi", "ok", "wlan0"),
                Finding("graphics", "warn", "Virtual (bochs-drm)", "installer.check.graphics_basic")]


class StandInEngine:
    def __init__(self, fail_at: str = "", clean: bool = True):
        self.fail_at = fail_at
        self.cleaned = None
        self._clean = clean
        self.progress = None

    def run(self):
        for step in engine.STEPS:
            self.progress(step, 0.5)
            if step == self.fail_at:
                raise engine.InstallError(step, "on purpose")

    def clean(self):
        self.cleaned = True
        return self._clean


class StandInPlaces:
    def __init__(self, saved: str = "BLUAOS_LOGS/bluaos-logs/x.tar.xz"):
        self.saved = saved
        self.bundles: list[tuple[str, dict]] = []

    def save(self, kind, files):
        self.bundles.append((kind, files))
        return self.saved


class InstallerUiTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        run = Path(folder.name)
        patches = [mock.patch.object(ui, "RUN", run), mock.patch.object(ui, "MARK", run / "installing"),
                   mock.patch.object(ui.logs, "session", lambda **kw: {"session.txt": b"s"})]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.run_folder = run
        self.powered: list[str] = []
        self.press_power = lambda action, at_once=False: self.powered.append(f"{action} at once" if at_once else action)
        self.kept: list[str] = []
        self.engines: list[StandInEngine] = []

    def window(self, machine=None, verify_ok=True, engine_fail="", engine_clean=True, places=None, collect=None):
        self.places = places or StandInPlaces()

        def make_engine(disk, memory, boot_mode, basic, space=None):
            self.made = (disk, memory, boot_mode, basic)
            self.made_space = space
            self.engines.append(StandInEngine(engine_fail, engine_clean))
            return self.engines[-1]
        window = ui.InstallerWindow(machine=machine or StandIn(), make_engine=make_engine, places=self.places,
                                    power=self.press_power, verify=lambda report: (report("pendrive", 1.0), verify_ok)[1],
                                    collect=collect or (lambda disk: {"machine": disk is not None, "files": {"m.txt": b"m"}}),
                                    keep=lambda: (self.kept.append("kept"), 7 * 1024 * 1024)[1])
        window.resize(1366, 768)
        window.show()
        self.addCleanup(window.close)
        window.begin()
        qt_support.settle(50)
        return window

    @staticmethod
    def texts(window) -> str:
        """What the panel says (a page's new labels show one turn of the event loop after it is built)."""
        shown = lambda: [label for label in window.panel.findChildren(ui.QLabel) if label.isVisible()]  # noqa: E731
        qt_support.wait_until(lambda: bool(shown()), 3000)
        qt_support.settle(30)
        return " ".join(label.text() for label in shown())

    def settle_until(self, condition):
        self.assertTrue(qt_support.wait_until(condition, 3000))

    def test_it_starts_on_welcome_and_checks_the_machine(self):
        w = self.window()
        self.assertEqual(w.page, "welcome")
        self.assertNotIn("installer.collect", w.buttons)
        self.assertIn(version.current().name, self.texts(w))         # and so does the first (docs/VERSIONING.md)
        w.check()
        self.assertEqual(w.page, "check")
        self.settle_until(lambda: w.pendrive["state"] == "ok")
        self.assertIn("installer.continue", w.buttons)

    def test_one_disk_goes_straight_to_the_one_question(self):
        w = self.window()
        w.check()
        self.settle_until(lambda: w.pendrive["state"] == "ok")
        w.after_check()
        self.assertEqual(w.page, "confirm")
        self.assertIs(w.chosen, SSD)
        self.assertTrue(w.buttons["installer.confirm.erase"].isEnabled())
        self.assertFalse(w.buttons["installer.confirm.erase"].hasFocus())       # Enter alone never erases

    def test_with_two_disks_the_person_chooses_and_the_disk_is_named_exactly(self):
        w = self.window(machine=StandIn(disks=(HDD, SSD)))
        w.check()
        w.after_check()
        self.assertEqual(w.page, "disk")
        w.choose(HDD)
        self.assertEqual(w.page, "confirm")
        texts = self.texts(w)
        self.assertIn("/dev/sda", texts)
        self.assertIn("Big HDD", texts)
        self.assertIn("Has: another system", texts)            # what is on it, never another system's name
        self.assertNotIn("Windows", texts)

    def test_nothing_can_be_erased_until_the_pendrive_is_checked(self):
        w = self.window()
        w.verify_job = lambda report: None          # never finishes in this test
        w.pendrive = {"state": "checking", "percent": 40}
        w.findings = w.machine.findings()
        w.disks = w.machine.disks()
        w.choose(SSD)
        self.assertFalse(w.buttons["installer.confirm.erase"].isEnabled())
        w.install()
        self.assertEqual(w.page, "confirm")
        self.assertEqual(self.engines, [])

    def test_a_bad_pendrive_stops_everything(self):
        w = self.window(verify_ok=False)
        w.check()
        self.settle_until(lambda: w.pendrive["state"] == "bad")
        self.assertEqual(w.page, "check")
        self.assertNotIn("installer.continue", w.buttons)
        self.assertIn("installer.power_off", w.buttons)

    def test_what_cannot_work_stops_with_the_reason_and_touches_nothing(self):
        stop = Finding("memory", "stop", "1.0 GiB", "installer.check.memory_low", {"size": "1.0 GiB", "need": "1.5 GiB"})
        w = self.window(machine=StandIn(findings=[stop]))
        w.check()
        texts = self.texts(w)
        self.assertIn("cannot be installed", texts)
        self.assertIn("1.0 GiB is not enough", texts)
        self.assertNotIn("installer.continue", w.buttons)

    def test_when_the_medium_says_space_only_no_whole_disk_is_ever_erased(self):
        w = self.window()
        w.check()
        self.settle_until(lambda: w.pendrive["state"] == "ok")
        w.machine.space_only = lambda: True                      # as if the medium carried bluaos/space-only
        w.after_check()                                         # a disk page as before (the stand-in has no space)
        w.chosen, w.space, w.page = SSD, None, "confirm"
        w.install()
        self.assertEqual(w.page, "confirm")                      # refused: nothing made, nothing erased
        self.assertEqual(self.engines, [])                      # no engine was ever made

    def test_a_whole_installation_and_the_way_out(self):
        w = self.window()
        w.check()
        self.settle_until(lambda: w.pendrive["state"] == "ok")
        w.after_check()
        w.install()
        self.assertEqual(w.page, "install")
        self.assertEqual(self.made[0], SSD)
        self.assertTrue(self.made[3])                               # basic graphics was found, and is passed on
        self.settle_until(lambda: w.page == "done")
        self.assertIn(version.current().name, self.texts(w))         # the last screen says which Blu AOS it put there
        self.assertEqual(self.places.bundles[-1][0], "install-done")
        self.assertFalse((self.run_folder / "installing").exists())
        # What Restart needs from the pendrive was kept in memory as the installation started, and again on the done
        # page, before the pendrive comes out (VM tests of 1.2.26.5 and 1.2.27.5); once each.
        qt_support.wait_until(lambda: self.kept == ["kept", "kept"], 3000)
        w.set_language("bn")
        qt_support.settle(30)
        self.assertEqual(self.kept, ["kept", "kept"])
        w.buttons["installer.restart"].click()
        self.assertEqual(self.powered, ["reboot at once"])          # installed: the kernel, pendrive in or out

    def test_when_the_computer_must_accept_the_driver_key_the_last_page_says_how(self):
        w = self.window()
        w.check()
        self.settle_until(lambda: w.pendrive["state"] == "ok")
        w.after_check()
        with mock.patch.object(StandInEngine, "key_code", "40127733", create=True):
            w.install()
            self.settle_until(lambda: w.page == "done")
        said = self.texts(w)
        self.assertIn("4012 7733", said)
        self.assertIn("Enroll MOK", said)
        w.set_language("bn")
        self.assertIn("4012 7733", self.texts(w))

    def test_a_failed_installation_cleans_saves_the_log_and_says_where(self):
        w = self.window(engine_fail="verify")
        w.check()
        self.settle_until(lambda: w.pendrive["state"] == "ok")
        w.after_check()
        w.install()
        self.settle_until(lambda: w.page == "error")
        self.assertTrue(self.engines[-1].cleaned)
        self.assertEqual(self.places.bundles[-1][0], "install-failed")
        texts = self.texts(w)
        self.assertIn("Checking the copy", texts)
        self.assertIn("the disk was left empty", texts)
        self.assertIn("BLUAOS_LOGS/bluaos-logs/x.tar.xz", texts)

    def test_a_disk_that_could_not_be_emptied_is_said_so(self):
        w = self.window(engine_fail="boot", engine_clean=False, places=StandInPlaces(saved=""))
        w.check()
        self.settle_until(lambda: w.pendrive["state"] == "ok")
        w.after_check()
        w.install()
        self.settle_until(lambda: w.page == "error")
        texts = self.texts(w)
        self.assertIn("could not be emptied", texts)
        self.assertIn("could not be saved", texts)

    def test_an_installed_machine_offers_collect_logs(self):
        w = self.window(machine=StandIn(installed=SSD))
        self.assertIn("installer.collect", w.buttons)
        w.collect()
        self.settle_until(lambda: w.page == "collected")
        kind, files = self.places.bundles[-1]
        self.assertEqual(kind, "collected")
        self.assertEqual(files["m.txt"], b"m")

    def test_an_installation_that_was_cut_short_is_cleaned_at_the_next_start(self):
        (self.run_folder / "installing").write_text("/dev/fake0\n")
        with mock.patch.object(ui.subprocess, "run") as ran:
            ran.return_value.returncode = 0
            w = self.window()
            qt_support.settle(50)
        self.assertEqual(w.page, "error")
        self.assertIn(["sgdisk", "--zap-all", "/dev/fake0"], [c.args[0] for c in ran.call_args_list])
        self.assertFalse((self.run_folder / "installing").exists())

    @staticmethod
    def options(window) -> list:
        """The page's choices, once they show (one turn of the event loop after the page is built)."""
        shown = lambda: [o for o in window.panel.findChildren(ui.QRadioButton) if o.isVisible()]  # noqa: E731
        qt_support.wait_until(lambda: bool(shown()), 3000)
        return shown()

    def to_how(self, **machine) -> ui.InstallerWindow:
        w = self.window(machine=StandIn(**machine))
        w.check()
        self.settle_until(lambda: w.pendrive["state"] == "ok")
        w.after_check()
        return w

    def test_with_a_blu_aos_space_the_choice_comes_first_and_keeps_everything_else(self):
        w = self.to_how(spaces=[RESERVED])
        self.assertEqual(w.page, "how")
        options = self.options(w)
        self.assertEqual(len(options), 2)
        self.assertTrue(options[0].isChecked())                      # the space is the first choice, ready
        self.assertIn("Install in the Blu AOS space", options[0].text())
        self.assertIn("HIKSEMI", options[0].text())
        self.assertIn("stays: BLU_VERSION, BLU_FILES", options[0].text())
        self.assertIn("Erase and install", options[1].text())
        self.assertIn("everything else on the disk stays as it is", self.texts(w))
        w.buttons["installer.continue"].click()
        self.assertEqual(w.page, "keep")
        texts = self.texts(w)
        self.assertIn("Nothing else on the disk is touched", texts)
        self.assertNotIn("replaced", texts)
        self.assertEqual(w.buttons["installer.keep.install"].objectName(), "primary")
        self.assertTrue(w.buttons["installer.back"].hasFocus())       # never Enter by itself
        w.buttons["installer.keep.install"].click()
        self.assertEqual(w.page, "install")
        self.assertEqual(self.made[0], PORTABLE)
        self.assertEqual(self.made_space, RESERVED)
        self.assertEqual((self.run_folder / "installing").read_text(),
                         f"/dev/sdb\nspace {layout.MIB} {layout.MIB + 128 * GIB} 512\n")
        self.settle_until(lambda: w.page == "done")

    def test_the_chosen_way_and_one_that_cannot_be_chosen_look_so(self):
        # The 1.1.6.0 VM: both choices drew the same plain circle, and the unavailable one was not dimmed.
        w = self.to_how(disks=(), spaces=[RESERVED])
        keep, erase = self.options(w)
        self.assertTrue(keep.isChecked() and not erase.isEnabled())
        def picture(option):
            """The choice as it shows on the panel's dark blue."""
            image = QPixmap(option.size())
            image.fill(QColor("#071625"))
            option.render(image, QPoint(), QRegion(), ui.QWidget.RenderFlag.DrawChildren)
            return image.toImage()
        dot = lambda image: image.pixelColor(18, image.height() // 2)  # noqa: E731   the indicator's middle
        chosen, other = dot(picture(keep)), dot(picture(erase))
        self.assertGreater(chosen.blue(), 200)                          # the accent's blue
        self.assertLess(other.blue(), 120)
        text = lambda option: max(picture(option).pixelColor(x, y).lightness() for x in range(40, 200)  # noqa: E731
                                  for y in range(4, 24))
        self.assertGreater(text(keep), text(erase) + 60)                # the unavailable one is dimmed

    def test_erase_and_install_is_still_there_beside_it(self):
        w = self.to_how(spaces=[RESERVED])
        w.how_choice.button(1).setChecked(True)
        w.buttons["installer.continue"].click()
        self.assertEqual(w.page, "confirm")
        self.assertEqual(w.chosen, SSD)
        self.assertIsNone(w.space)
        w.buttons["installer.back"].click()
        self.assertEqual(w.page, "how")

    def test_an_older_blu_aos_in_the_space_is_said_to_be_replaced(self):
        w = self.to_how(spaces=[OLDER])
        w.after_how()
        self.assertIn("is replaced", self.texts(w))
        self.assertEqual(w.buttons["installer.keep.install"].objectName(), "danger")

    def test_a_space_too_small_cannot_be_chosen_and_with_no_disk_nothing_can_be_erased(self):
        w = self.to_how(disks=(), spaces=[SMALL])
        options = self.options(w)
        self.assertFalse(options[0].isEnabled())
        self.assertIn("Too small", options[0].text())
        self.assertFalse(options[1].isEnabled())
        self.assertFalse(w.buttons["installer.continue"].isEnabled())
        w.after_how()
        self.assertEqual(w.page, "how")

    def test_a_failure_in_the_space_says_only_the_space_was_emptied(self):
        w = self.window(machine=StandIn(spaces=[RESERVED]), engine_fail="verify")
        w.check()
        self.settle_until(lambda: w.pendrive["state"] == "ok")
        w.after_check()
        w.after_how()
        w.install()
        self.settle_until(lambda: w.page == "error")
        self.assertTrue(self.engines[-1].cleaned)
        texts = self.texts(w)
        self.assertIn("the Blu AOS space was left empty, and everything else on the disk is as it was", texts)
        self.assertNotIn("the disk was left empty", texts)

    def test_an_install_in_the_space_cut_short_is_cleaned_in_the_space_only(self):
        (self.run_folder / "installing").write_text(f"/dev/sdb\nspace {layout.MIB} {layout.MIB + 128 * GIB} 512\n")
        with mock.patch.object(ui.engine_mod, "clean_space", return_value=True) as cleaned, \
                mock.patch.object(ui.subprocess, "run") as ran:
            w = self.window()
            qt_support.settle(50)
        self.assertEqual(w.page, "error")
        self.assertEqual(cleaned.call_args.args[1:], ("/dev/sdb", 512, layout.MIB, layout.MIB + 128 * GIB))
        self.assertFalse([c for c in ran.call_args_list if "--zap-all" in c.args[0] or "wipefs" in c.args[0]])
        self.assertIn("the Blu AOS space was left empty", self.texts(w))
        (self.run_folder / "installing").write_text("/dev/sdb\nspace 1048576 oops 512\n")   # a damaged mark: no guess
        with mock.patch.object(ui.engine_mod, "clean_space") as cleaned, mock.patch.object(ui.subprocess, "run") as ran:
            w = self.window()
            qt_support.settle(50)
        self.assertFalse(cleaned.called)
        self.assertFalse(ran.called)
        self.assertIn("could not be emptied again", self.texts(w))

    def test_the_choice_in_bangla(self):
        w = self.to_how(spaces=[RESERVED])
        w.set_language("bn")
        options = self.options(w)
        self.assertIn("Blu AOS-এর জন্য রাখা জায়গায় ইনস্টল করুন", options[0].text())
        self.assertIn("১২৮ GiB", options[0].text())
        self.assertNotRegex(options[0].text(), r"[0-9]+ (GB|GiB)")
        self.assertIn("মুছে ইনস্টল করুন", options[1].text())

    def test_enter_presses_the_focused_button_and_never_erase_by_itself(self):
        w = self.window()
        qt_support.settle(30)
        self.assertTrue(w.buttons["installer.start"].hasFocus())
        QTest.keyClick(w, ui.Qt.Key.Key_Return)
        self.assertEqual(w.page, "check")
        self.settle_until(lambda: w.pendrive["state"] == "ok")
        w.after_check()
        self.assertEqual(w.page, "confirm")
        qt_support.settle(30)
        self.assertTrue(w.buttons["installer.back"].hasFocus())
        QTest.keyClick(w, ui.Qt.Key.Key_Return)                 # the focus is on Back
        self.assertEqual(w.page, "check")
        self.assertEqual(self.engines, [])

    def test_the_window_follows_the_screen(self):
        w = self.window()
        w.resize(640, 480)
        w._fit_screen()
        screen = ui.QGuiApplication.primaryScreen().geometry()
        self.assertEqual(w.geometry().size(), screen.size())

    def test_a_long_check_scrolls_and_the_buttons_keep_their_size(self):
        # A small laptop screen and every row with a note: the rows scroll, the buttons are never squeezed.
        notes = [Finding("boot", "ok", "installer.check.bios", "installer.check.bios.note"),
                 Finding("disk", "warn", "WDC 500 GB", "installer.check.disk_slow"),
                 Finding("memory", "warn", "1.9 GiB", "installer.check.memory_slow"),
                 Finding("wifi", "warn", "installer.check.unknown", "installer.check.wifi_none"),
                 Finding("graphics", "warn", "Intel", "installer.check.graphics_basic"),
                 Finding("drivers", "warn", "BCM43142 802.11b/g/n (wl, wl) · NVIDIA GeForce GTX 1050 (nvidia, closed)",
                         "installer.check.drivers_key")]
        w = self.window(machine=StandIn(findings=notes * 2))      # twice over: more than fits, whatever the type's size
        w.resize(1366, 768)
        w.check()
        self.settle_until(lambda: w.page == "check")
        w.set_language("bn")                                    # the longer of the two
        qt_support.settle(100)
        button = w.buttons["installer.continue"]
        self.assertGreaterEqual(button.height(), button.sizeHint().height())
        self.assertLessEqual(w.panel.geometry().bottom(), w.height())
        scroll = w.rows_area.verticalScrollBar()
        self.assertGreater(scroll.maximum(), 0)
        scroll.setValue(scroll.maximum() // 2)
        where = scroll.value()
        w.pendrive["state"] = "checking"
        w._pendrive_progress("pendrive", 0.37)                  # the check goes on: the rows stay where they are
        qt_support.settle(50)
        self.assertEqual(scroll.value(), where)
        self.assertIn("৩৭", w.pendrive_value.text())                # in Bangla's own digits

    def test_the_rows_take_the_room_there_is_and_scroll_only_without_it(self):
        w = self.window()
        w.resize(1280, 800)
        w.check()
        self.settle_until(lambda: w.page == "check")
        qt_support.settle(100)
        self.assertEqual(w.rows_area.verticalScrollBar().maximum(), 0)      # all the rows show
        inside = w.rows_area.widget()
        self.assertGreaterEqual(w.rows_area.height(), inside.sizeHint().height())

    def test_both_languages(self):
        w = self.window()
        w.set_language("bn")
        texts = self.texts(w)
        self.assertIn("ইনস্টল", texts)
        self.assertIn("English", [b.text() for b in w.panel.findChildren(ui.QPushButton)])

    def test_in_bangla_the_sizes_it_measures_are_in_bangla_digits_as_its_sentences_are(self):
        # The 1.1.4.0 VM: "...মাত্র 30 GiB। Blu AOS ২৫৬ GB বা তার বেশি..." mixed the two.
        self.assertEqual(ui.figures("107 GB (100 GiB) · vda", "bn"), "১০৭ GB (১০০ GiB) · vda")
        self.assertEqual(ui.figures("2.4 GiB", "bn"), "২.৪ GiB")
        self.assertEqual(ui.figures("Samsung SSD 500GB · nvme0n1", "bn"), "Samsung SSD 500GB · nvme0n1")   # names stay
        self.assertEqual(ui.figures("107 GB (100 GiB)", "en"), "107 GB (100 GiB)")
        self.assertIn("৩০ GiB", ui.tr("installer.check.disk_tight", "bn", data="30 GiB"))
        self.assertIn("২৯%", ui.tr("installer.check.pendrive_checking", "bn", percent=29))
        w = self.window()
        w.set_language("bn")
        w.check()
        self.settle_until(lambda: w.page == "check")
        texts = self.texts(w)
        self.assertNotRegex(texts, r"[0-9]+(\.[0-9]+)? (GB|GiB)")
        self.assertRegex(texts, r"[০-৯]+\.?[০-৯]* GiB")

    def test_the_boot_animation_carries_on_from_the_splash(self):
        with mock.patch.dict("os.environ", {"BLUAOS_BOOT_FROM": "1.5"}):
            self.assertEqual(ui.boot_from(), 1.5)
        with mock.patch.dict("os.environ", {"BLUAOS_BOOT_FROM": "x"}):
            self.assertIsNone(ui.boot_from())
        window = ui.InstallerWindow(machine=StandIn(), boot_from=1.5, power=self.press_power, places=StandInPlaces(),
                                    keep=lambda: 0)
        window.resize(800, 600)
        window.show()
        self.addCleanup(window.close)
        window.begin()
        self.assertTrue(window.animation.running)
        self.assertGreaterEqual(window.animation.time, 1.5)
        self.assertEqual(window.page, "")
        window.animation.finish()
        self.assertEqual(window.page, "welcome")


if __name__ == "__main__":
    unittest.main()


class StepWordsTests(unittest.TestCase):
    def test_every_step_of_the_installation_has_its_words_in_both_languages(self):
        from bluaos import i18n
        from bluaos.installer import engine
        for step in engine.STEPS:
            for language in ("en", "bn"):
                self.assertNotEqual(i18n.tr(f"installer.step.{step}", language), f"installer.step.{step}",
                                    f"{step} ({language})")

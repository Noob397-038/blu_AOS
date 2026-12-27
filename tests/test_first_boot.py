"""First boot: the shell offers only the setup wizard until it is done, then becomes the shell."""

import contextlib
import io
import os
import subprocess
import sys
import unittest
from pathlib import Path

import qt_support
from bluaos import settings
from bluaos.__main__ import dev_power, needs_setup
from bluaos.setup import COMPLETE_SETTING
from bluaos.shell.window import ShellWindow
from bluaos.stubs.setup import KEY_OK

ROOT = Path(__file__).resolve().parents[1]


class FirstBootWindowTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.window = ShellWindow(first_boot=True)
        self.window.resize(1280, 800)
        self.window.windows.animate = False
        self.window.show()
        self.assertTrue(qt_support.wait_until(
            lambda: qt_support.eval_js(self.window.wizard.page(), "document.body?.dataset.ready === '1'")))

    def tearDown(self):
        self.window.windows.close_all()
        self.window._leaving = True
        self.window.close()
        super().tearDown()

    def test_starts_on_the_wizard_alone(self):
        w = self.window
        self.assertIsNotNone(w.wizard)
        self.assertIs(w.host("setup"), w.wizard)
        self.assertEqual(w.wizard.exposed_names(), {"setup"})
        self.assertEqual(w.windows.open_apps(), [])
        self.assertIsNone(w.sidebar.active)
        self.assertFalse(w.stage.isVisible())

    def test_the_wizard_has_the_whole_area_and_nothing_else_is_offered(self):
        w = self.window
        for hidden in (w.sidebar, w.stage, w.sidebar.power, w.topbar.status, w.topbar.search, w.topbar.launcher):
            self.assertFalse(hidden.isVisible())
        self.assertTrue(w.wizard.isVisible())
        self.assertGreater(w.wizard.width(), w.width() - 60)
        self.assertFalse(w.topbar.bell.isEnabled())
        w.topbar.bell.click()
        self.assertEqual(w.windows.open_apps(), [])
        self.assertFalse(w.notification_panel.is_open())

    def test_no_app_can_be_opened(self):
        w = self.window
        for screen in ("files", "settings", "control_panel", "task_manager", "library", "browser"):
            w.launch(screen)
            self.assertEqual(w.windows.open_apps(), [], screen)
        w.open_settings("network")
        w.sidebar.app_selected.emit("files")
        self.assertEqual(w.windows.open_apps(), [])

    def test_finishing_hands_over_to_the_shell(self):
        w = self.window
        s = w.setup
        s._source._memory = 16 * 1024 ** 3  # whatever this machine has; the rule itself is tested elsewhere
        s.confirm("language"); s.join_network("cafe"); s.activate(KEY_OK); s.set_company("Acme")
        s.create_owner("Sam", "correct horse battery", "correct horse battery")
        for i in range(3):
            s.record_phrase(i)
        s.choose_model("default"); s.choose_backup("usb")
        self.assertEqual(w.setup_bridge.finish(), '{"ok": true}')
        self.assertFalse(w._in_setup)
        self.assertIsNone(w.wizard)                         # the wizard is gone, not hidden
        self.assertIsNone(w.host("setup"))
        for shown in (w.sidebar, w.stage, w.sidebar.power, w.topbar.status, w.topbar.search, w.topbar.launcher):
            self.assertTrue(shown.isVisible())
        self.assertTrue(w.topbar.bell.isEnabled())
        self.assertEqual(settings.get("owner_name"), "Sam")
        self.assertEqual(w.sidebar.profile.owner, "Sam")
        self.assertEqual(w.lock_screen.owner, "Sam")
        w.launch("files")
        self.assertEqual(w.windows.status("files"), "open")
        self.assertTrue(w.stage.isAncestorOf(w.windows.window("files")))
        self.assertIs(settings.get(COMPLETE_SETTING), True)


class NeedsSetupTests(qt_support.ConfigTestCase):
    def test_a_machine_that_never_finished_needs_it(self):
        self.assertTrue(needs_setup())

    def test_a_finished_machine_does_not(self):
        settings.put(COMPLETE_SETTING, True)
        self.assertFalse(needs_setup())

    def test_the_dev_flag_runs_it_again_regardless(self):
        settings.put(COMPLETE_SETTING, True)
        self.assertTrue(needs_setup(force=True))

    def test_rerunning_does_not_clear_the_flag(self):
        settings.put(COMPLETE_SETTING, True)
        needs_setup(force=True)
        self.assertFalse(needs_setup())

    def test_the_flag_is_offered_on_the_command_line(self):
        result = subprocess.run([sys.executable, "-m", "bluaos", "--help"], cwd=ROOT, capture_output=True,
                                text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr[-400:])
        self.assertIn("--setup", result.stdout)
        self.assertIn("--no-boot", result.stdout)


class RenderingTests(unittest.TestCase):
    """How the apps' pages are drawn is decided before the application exists, by where the screen is."""

    def prepared(self, remote: bool, **before) -> dict:
        from unittest import mock
        from bluaos.__main__ import prepare_rendering
        with mock.patch.dict(os.environ, before, clear=True):
            prepare_rendering(remote)
            return dict(os.environ)

    def test_a_screen_of_the_machines_own_is_left_to_the_graphics_card(self):
        self.assertEqual(self.prepared(False), {})

    def test_a_screen_served_over_vnc_draws_its_pages_in_memory(self):
        env = self.prepared(True)
        self.assertEqual(env["QT_QUICK_BACKEND"], "software")
        self.assertIn("--disable-gpu", env["QTWEBENGINE_CHROMIUM_FLAGS"].split())

    def test_flags_already_set_are_kept(self):
        env = self.prepared(True, QTWEBENGINE_CHROMIUM_FLAGS="--no-sandbox")
        self.assertEqual(env["QTWEBENGINE_CHROMIUM_FLAGS"].split(), ["--no-sandbox", "--disable-gpu"])
        env = self.prepared(True, QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu", QT_QUICK_BACKEND="rhi")
        self.assertEqual(env["QTWEBENGINE_CHROMIUM_FLAGS"], "--disable-gpu")       # not said twice
        self.assertEqual(env["QT_QUICK_BACKEND"], "rhi")                           # and a choice made by hand stands

    def test_the_remote_script_says_the_screen_is_remote_and_starts_at_1920_by_1080(self):
        script = (Path(__file__).resolve().parents[1] / "scripts" / "remote.sh").read_text()
        self.assertIn("BLUAOS_REMOTE=${BLUAOS_REMOTE:-1}", script)
        self.assertIn("SIZE=${BLUAOS_VNC_SIZE:-1920x1080}", script)

    def test_the_measuring_scripts_are_there_and_parse(self):
        import ast
        import subprocess
        scripts = Path(__file__).resolve().parents[1] / "scripts"
        self.assertTrue(os.access(scripts / "perf.sh", os.X_OK))
        subprocess.run(["sh", "-n", str(scripts / "perf.sh")], check=True)
        for name in ("perf.py", "vnc_probe.py"):
            ast.parse((scripts / name).read_text())


class DevPowerTests(qt_support.ConfigTestCase):
    """--dev leaves the machine alone, and shows what would have followed instead."""

    class FakeShell:
        def __init__(self):
            self.said = []
            self.shutdown = self
            self.window = self

        def leave(self):
            self.said.append("leave")

        def dismiss(self):
            self.said.append("dismiss")

        def play_boot(self, skippable=False):
            self.said.append(("boot", skippable))

    def test_power_off_ends_the_shell(self):
        shell = self.FakeShell()
        dev_power(shell, "power_off")
        self.assertEqual(shell.said, ["leave"])

    def test_reboot_plays_the_boot_animation_again(self):
        shell = self.FakeShell()
        dev_power(shell, "reboot")
        self.assertEqual(shell.said, ["dismiss", ("boot", True)])

    def test_sleep_changes_nothing_and_says_the_machine_was_left_alone(self):
        shell = self.FakeShell()
        with contextlib.redirect_stderr(io.StringIO()) as said:
            dev_power(shell, "sleep")
        self.assertEqual(shell.said, [])
        self.assertIn("left as it is", said.getvalue())

    def test_the_entry_point_gives_dev_a_stand_in_and_everything_else_the_real_machine(self):
        source = (ROOT / "bluaos" / "__main__.py").read_text()
        self.assertIn("StubPowerSource() if args.dev else SystemPowerSource()", source)


if __name__ == "__main__":
    unittest.main()

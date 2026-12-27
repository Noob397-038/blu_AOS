"""The repair unlock: two secrets, both or nothing; the session it opens; and the development placeholders,
which must be impossible to ship by accident."""

import contextlib
import inspect
import io
import re
import subprocess
import unittest
from pathlib import Path

import qt_support
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QWidget

from bluaos import __main__ as entry, i18n, repair
from bluaos.repair import (DEV_PLACEHOLDER_DEVICE_SECURITY_KEY__NEVER_SHIP as KEY, DEV_PLACEHOLDER_REPAIR_CODE__NEVER_SHIP as CODE,
                           FIRST_WAIT, FREE_TRIES, LONGEST_WAIT, SESSION_SECONDS, RepairError, RepairService)
from bluaos.shell.repair import RepairScreen, account
from bluaos.system.repair import MachineTools
from bluaos.terminal import TerminalError
from test_terminal import Scripted

REPO = Path(__file__).resolve().parent.parent


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class RealSecrets:
    """What the real thing will be like: made for one machine, and the code good once."""
    placeholder = False

    def __init__(self):
        self.spent: list[str] = []

    def device_key_matches(self, given: str) -> bool:
        return given == "machinekey7"

    def repair_code_matches(self, given: str) -> bool:
        return given == "onetime42" and given not in self.spent

    def spend_repair_code(self, given: str) -> None:
        self.spent.append(given)


class Tools:
    def __init__(self, **there):
        self.there = {"recovery": False, "developer": False, **there}
        self.opened: list[str] = []
        self.fail = ""
        self.terminal: Scripted | None = None
        self.shuts = 0

    def available(self) -> dict:
        return dict(self.there)

    def open(self, tool: str):
        if self.fail:
            raise RepairError(self.fail)
        self.opened.append(tool)
        if tool == "developer":
            self.terminal = Scripted()
            return self.terminal

    def shut(self) -> None:
        self.shuts += 1
        if self.terminal is not None:
            self.terminal.close()


class BothOrNothingTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.repair = RepairService(clock=self.clock)

    def test_both_secrets_together_open_a_session(self):
        opened = self.repair.unlock(KEY, CODE)
        self.assertTrue(opened["ok"] and opened["open"])
        self.assertEqual(opened["seconds"], SESSION_SECONDS)
        self.assertTrue(self.repair.is_open())

    def test_either_one_alone_does_nothing(self):
        for given in ((KEY, ""), ("", CODE), (KEY, "000000"), ("000000000000000000", CODE), ("", ""), (CODE, KEY)):
            fresh = RepairService(clock=self.clock)
            self.assertFalse(fresh.unlock(*given)["ok"], given)
            self.assertFalse(fresh.is_open(), given)
            self.assertEqual(fresh.open_tool("recovery")["error"], "locked", given)

    def test_a_wrong_try_never_says_which_of_the_two_was_wrong(self):
        answers = [RepairService(clock=self.clock).unlock(*given)
                   for given in ((KEY, "000000"), ("000000000000000000", CODE), ("nothing", "like it"), ("", ""))]
        self.assertEqual(answers, [{"ok": False, "error": "no_match", "seconds": 0}] * 4)

    def test_both_are_always_checked_so_the_time_it_takes_tells_nothing(self):
        asked = []

        class Watching(RealSecrets):
            def device_key_matches(self, given):
                asked.append("key")
                return False

            def repair_code_matches(self, given):
                asked.append("code")
                return False
        RepairService(Watching(), clock=self.clock).unlock("wrong", "wrong")
        self.assertEqual(asked, ["key", "code"])

    def test_the_spaces_and_dashes_people_type_into_a_long_number_are_not_part_of_it(self):
        spaced = " ".join(KEY[i:i + 6] for i in range(0, len(KEY), 6))
        self.assertTrue(self.repair.unlock(f"  {spaced} ", CODE[:3] + "-" + CODE[3:])["ok"])

    def test_what_is_not_text_or_is_absurdly_long_is_simply_wrong(self):
        for given in ((None, CODE), (KEY, int(CODE)), (KEY * 20, CODE), ([KEY], CODE)):
            self.assertFalse(RepairService(clock=self.clock).unlock(*given)["ok"], given)

    def test_guessing_is_slowed_down_and_the_right_answer_waits_too(self):
        for _ in range(FREE_TRIES - 1):
            self.assertEqual(self.repair.unlock(KEY, "000000")["seconds"], 0)
        self.assertEqual(self.repair.unlock(KEY, "000000"), {"ok": False, "error": "no_match", "seconds": FIRST_WAIT})
        self.assertEqual(self.repair.unlock(KEY, CODE), {"ok": False, "error": "wait", "seconds": FIRST_WAIT})    # even the right one
        self.clock.now += FIRST_WAIT
        self.assertEqual(self.repair.unlock(KEY, "000000")["seconds"], FIRST_WAIT * 2)                             # and longer each time
        self.clock.now += FIRST_WAIT * 2
        self.assertTrue(self.repair.unlock(KEY, CODE)["ok"])
        self.assertEqual(self.repair.wait(), 0)

    def test_the_wait_never_grows_past_an_hour(self):
        for _ in range(40):
            self.repair.unlock("no", "no")
            self.clock.now += self.repair.wait()
        self.repair.unlock("no", "no")
        self.assertEqual(self.repair.wait(), LONGEST_WAIT)

    def test_a_real_one_time_code_is_spent_by_the_session_it_opens(self):
        secrets = RealSecrets()
        service = RepairService(secrets, clock=self.clock)
        self.assertTrue(service.unlock("machinekey7", "onetime42")["ok"])
        self.assertEqual(secrets.spent, ["onetime42"])
        service.close()
        self.assertFalse(service.unlock("machinekey7", "onetime42")["ok"])         # good once

    def test_a_wrong_try_spends_nothing(self):
        secrets = RealSecrets()
        RepairService(secrets, clock=self.clock).unlock("not the key", "onetime42")
        self.assertEqual(secrets.spent, [])


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.tools = Tools()
        self.repair = RepairService(tools=self.tools, clock=self.clock)

    def test_it_opens_the_recovery_tool_and_a_developers_session_and_nothing_else(self):
        self.assertEqual(repair.TOOLS, ("recovery", "developer"))
        self.assertEqual([tool["id"] for tool in self.repair.session()["tools"]], ["recovery", "developer"])

    def test_a_factory_reset_is_not_behind_it(self):
        # A customer must always be able to wipe their own machine without us: nothing here is, or names, a reset.
        source = (REPO / "bluaos" / "repair.py").read_text()
        self.assertNotIn("reset", " ".join(repair.TOOLS))
        self.assertIn("a factory reset is not behind it", source)

    def test_a_shell_not_started_for_real_reaches_no_tool_and_says_so(self):
        # Built in a test or a script, the shell is given no tools: nothing but the real start can put a shell on the machine.
        plain = RepairService(clock=self.clock)
        plain.unlock(KEY, CODE)
        self.assertEqual([tool["available"] for tool in plain.session()["tools"]], [False, False])
        self.assertEqual(plain.open_tool("recovery"), {"ok": False, "error": "not_built"})
        self.assertEqual(plain.open_tool("developer"), {"ok": False, "error": "not_built"})

    def test_a_tool_opens_only_inside_an_open_session(self):
        self.tools.there["recovery"] = True
        self.assertEqual(self.repair.open_tool("recovery"), {"ok": False, "error": "locked"})
        self.assertEqual(self.tools.opened, [])
        self.repair.unlock(KEY, CODE)
        self.assertEqual(self.repair.open_tool("recovery"), {"ok": True})
        self.assertEqual(self.tools.opened, ["recovery"])
        self.assertEqual(self.repair.open_tool("developer")["error"], "not_built")
        self.assertEqual(self.repair.open_tool("factory_reset")["error"], "unknown_tool")

    def test_a_tool_that_will_not_open_says_why(self):
        self.tools.there["developer"] = True
        self.tools.fail = "no terminal"
        self.repair.unlock(KEY, CODE)
        self.assertEqual(self.repair.open_tool("developer"), {"ok": False, "error": "failed", "detail": "no terminal"})

    def test_the_session_closes_by_itself(self):
        self.tools.there["recovery"] = True
        self.repair.unlock(KEY, CODE)
        self.clock.now += SESSION_SECONDS - 1
        self.assertEqual(self.repair.session()["seconds"], 1)
        self.clock.now += 1
        self.assertFalse(self.repair.is_open())
        self.assertEqual(self.repair.session()["seconds"], 0)
        self.assertEqual(self.repair.open_tool("recovery")["error"], "locked")

    def test_ending_it_needs_both_secrets_again(self):
        self.repair.unlock(KEY, CODE)
        self.repair.close()
        self.assertFalse(self.repair.is_open())
        self.assertFalse(self.repair.unlock(KEY, "")["ok"])
        self.assertTrue(self.repair.unlock(KEY, CODE)["ok"])


class DevelopersSessionTests(unittest.TestCase):
    """The developer's session is a terminal on the machine, in recovery mode. It exists only inside an open
    repair session, which takes both secrets, and it ends when the session does."""

    def setUp(self):
        self.clock = Clock()
        self.tools = Tools(developer=True)
        self.repair = RepairService(tools=self.tools, clock=self.clock)
        self.addCleanup(self.repair.close)

    def test_there_is_no_terminal_without_both_secrets(self):
        self.assertIsNone(self.repair.terminal())
        self.assertEqual(self.repair.open_tool("developer"), {"ok": False, "error": "locked"})
        for key, code in ((KEY, ""), ("", CODE), (KEY, "000000"), ("0" * 18, CODE)):
            self.repair.unlock(key, code)
            self.assertEqual(self.repair.open_tool("developer")["error"], "locked")
            self.assertIsNone(self.repair.terminal())
        self.assertEqual(self.tools.opened, [])
        self.assertIsNone(self.tools.terminal)

    def test_an_open_session_opens_it(self):
        self.repair.unlock(KEY, CODE)
        self.assertIsNone(self.repair.terminal())                     # not until it is asked for
        self.assertEqual(self.repair.open_tool("developer"), {"ok": True})
        self.assertIs(self.repair.terminal(), self.tools.terminal)
        self.assertTrue(self.repair.terminal().alive())

    def test_ending_the_session_ends_the_terminal(self):
        self.repair.unlock(KEY, CODE)
        self.repair.open_tool("developer")
        shell = self.repair.terminal()
        self.repair.close()
        self.assertTrue(shell.closed)
        self.assertIsNone(self.repair.terminal())

    def test_a_session_that_runs_out_takes_its_terminal_with_it(self):
        self.repair.unlock(KEY, CODE)
        self.repair.open_tool("developer")
        shell = self.repair.terminal()
        self.clock.now += SESSION_SECONDS - 1
        self.assertIs(self.repair.terminal(), shell)
        self.clock.now += 1
        self.assertIsNone(self.repair.terminal())                     # whether or not anything was watching the clock
        self.assertTrue(shell.closed)

    def test_watching_the_clock_ends_it_on_time(self):
        self.repair.unlock(KEY, CODE)
        self.repair.open_tool("developer")
        shell = self.repair.terminal()
        self.repair.settle()
        self.assertFalse(shell.closed)
        self.clock.now += SESSION_SECONDS
        self.repair.settle()
        self.assertTrue(shell.closed)
        self.repair.settle()
        self.assertEqual(self.tools.shuts, 1)

    def test_closing_the_terminal_leaves_the_session_open(self):
        self.repair.unlock(KEY, CODE)
        self.repair.open_tool("developer")
        shell = self.repair.terminal()
        self.repair.shut_tools()
        self.assertTrue(shell.closed)
        self.assertTrue(self.repair.is_open())
        self.assertIsNone(self.repair.terminal())
        self.repair.open_tool("developer")
        self.assertIsNot(self.repair.terminal(), shell)

    def test_a_shell_that_was_left_is_cleared_away(self):
        self.repair.unlock(KEY, CODE)
        self.repair.open_tool("developer")
        self.tools.terminal.end()                                     # `exit`
        self.assertIsNone(self.repair.terminal())
        self.assertEqual(self.tools.shuts, 1)
        self.assertTrue(self.repair.is_open())

    def test_whoever_is_showing_it_is_told_before_it_is_closed(self):
        self.repair.unlock(KEY, CODE)
        self.repair.open_tool("developer")
        shell, seen = self.repair.terminal(), []
        self.repair.subscribe(lambda: seen.append(shell.closed))
        self.repair.close()
        self.assertEqual(seen, [False])                               # told while it was still open
        self.assertTrue(shell.closed)
        self.repair.close()
        self.assertEqual(seen, [False])                               # and not again when there is nothing to end

    def test_the_machine_is_handed_its_own_tools_only_where_it_is_started_for_real(self):
        self.assertIn('"repair_source": MachineTools()', inspect.getsource(entry.machine))
        from bluaos.shell.window import ShellWindow
        self.assertIsNone(inspect.signature(ShellWindow.__init__).parameters["repair_source"].default)
        self.assertIsInstance(RepairService()._tools, repair.NoTools)


class NeverShipTests(unittest.TestCase):
    """The two secrets are development placeholders, the same on every machine. Everything that could let that
    be forgotten is checked here. If one of these fails, fix the cause; do not quiet the test."""

    def test_they_are_named_so_that_nobody_can_use_them_without_reading_that(self):
        names = [name for name in vars(repair) if "PLACEHOLDER" in name]
        self.assertEqual(sorted(names), ["DEV_PLACEHOLDER_DEVICE_SECURITY_KEY__NEVER_SHIP", "DEV_PLACEHOLDER_REPAIR_CODE__NEVER_SHIP"])
        for name in names:
            self.assertTrue(name.startswith("DEV_PLACEHOLDER_") and name.endswith("__NEVER_SHIP"), name)

    def test_the_file_says_it_where_they_are_written(self):
        source = (REPO / "bluaos" / "repair.py").read_text()
        banner = source[:source.index("DEV_PLACEHOLDER_DEVICE_SECURITY_KEY__NEVER_SHIP =")]
        for said in ("DEVELOPMENT PLACEHOLDERS", "MUST NEVER SHIP", "THE SAME ON EVERY MACHINE", "one leak", "DELETED"):
            self.assertIn(said, banner, said)

    def test_the_values_are_written_in_exactly_one_file_of_the_code(self):
        # A copy anywhere else would outlive the day this file is put right. (The tests import them by name.)
        holders = []
        for path in [*REPO.joinpath("bluaos").rglob("*"), *REPO.joinpath("screens").rglob("*"), *REPO.joinpath("scripts").rglob("*"),
                     *REPO.joinpath("install").rglob("*"), *REPO.joinpath("tests").rglob("*.py"), REPO / "README.md"]:
            if not path.is_file() or path.suffix in (".ttf", ".pyc"):
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            if KEY in text or re.search(rf"(?<!\d){CODE}(?!\d)", text):
                holders.append(str(path.relative_to(REPO)))
        self.assertEqual(holders, ["bluaos/repair.py"])

    def test_this_copy_is_not_fit_to_be_released_and_says_why(self):
        self.assertEqual(repair.release_blockers(), ["repair.placeholders", "repair.fixed_secrets"])

    def test_putting_real_secrets_in_is_not_enough_while_the_placeholders_are_still_in_the_code(self):
        self.assertEqual(repair.release_blockers(RealSecrets()), ["repair.placeholders"])

    def test_the_release_check_fails(self):
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            self.assertEqual(entry.main(["--release-check"]), 1)
        self.assertIn("NOT FIT FOR RELEASE", said.getvalue())
        self.assertIn("development placeholders", said.getvalue())
        done = subprocess.run(["python3", "-m", "bluaos", "--release-check"], cwd=REPO, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 1)                              # as a build would run it

    def test_the_installer_will_not_install_it_as_a_release_and_says_what_it_carries(self):
        installer = (REPO / "scripts" / "install.sh").read_text()
        self.assertIn('grep -q "NEVER_SHIP" "$HERE/bluaos/repair.py"', installer)
        self.assertIn("BLUAOS_RELEASE", installer)
        self.assertIn("development repair keys", installer)
        guard = installer[installer.index("carries_development_keys()"):]
        self.assertLess(guard.index("BLUAOS_RELEASE"), guard.index("\ninstall_packages\n"))      # refused before anything is changed

    def test_the_machine_says_it_at_every_start_as_a_security_matter(self):
        from bluaos.system.alerts import SystemNotificationSource
        from machine import Tools as Scripted
        source = SystemNotificationSource(None, runner=Scripted({"systemctl list-units": ""}), tools=lambda _tool: True,
                                          background=False, area=lambda: {"installed": False})
        (alert,) = [item for item in source.items() if item.id == "dev_keys"]
        self.assertEqual(alert.source, "security")
        self.assertIn("same on every machine", alert.body)
        source.clear("dev_keys")
        self.assertTrue(next(item for item in source.items() if item.id == "dev_keys").cleared)
        again = SystemNotificationSource(None, runner=Scripted({"systemctl list-units": ""}), tools=lambda _tool: True,
                                         background=False, area=lambda: {"installed": False})
        self.assertFalse(next(item for item in again.items() if item.id == "dev_keys").cleared)     # back at the next start

    def test_the_shell_is_handed_the_real_thing_and_it_is_the_development_stand_in(self):
        self.assertTrue(RepairService().placeholder())
        self.assertTrue(RepairService().session()["placeholder"])


class RepairScreenTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.repair = RepairService(clock=self.clock)
        self.shell = QWidget()
        self.shell.resize(1280, 800)
        self.screen = RepairScreen(self.shell, self.repair)
        self.shell.show()
        self.addCleanup(self.shell.deleteLater)
        self.addCleanup(self.screen._tick.stop)

    def type(self, key: str, code: str) -> None:
        QTest.keyClicks(self.screen.key, key)
        QTest.keyClicks(self.screen.code, code)
        QTest.mouseClick(self.screen.open_button, Qt.MouseButton.LeftButton)

    def test_it_covers_the_shell_and_asks_for_both(self):
        self.assertFalse(self.screen.is_up())
        self.screen.open()
        self.assertTrue(self.screen.is_up())
        self.assertEqual(self.screen.geometry(), self.shell.rect())
        self.assertEqual((self.screen.key.placeholderText(), self.screen.code.placeholderText()),
                         ("Device security key (the customer's)", "Repair code (our developer's)"))
        self.assertTrue(self.screen.key.isVisible() and self.screen.code.isVisible())
        self.assertFalse(self.screen.end_button.isVisible())

    def test_neither_secret_is_shown_as_it_is_typed_or_kept_afterwards(self):
        self.screen.open()
        for field in (self.screen.key, self.screen.code):
            self.assertEqual(field.echoMode(), field.EchoMode.Password)
        self.type(KEY, "000000")
        self.assertEqual((self.screen.key.text(), self.screen.code.text()), ("", ""))

    def test_a_wrong_try_says_only_that_it_did_not_open(self):
        self.screen.open()
        self.type(KEY, "000000")
        self.assertEqual(self.screen.message, "That did not open it.")
        self.type("000000000000000000", CODE)
        self.assertEqual(self.screen.message, "That did not open it.")
        self.assertFalse(self.repair.is_open())

    def test_both_together_open_the_session_and_show_what_it_reaches(self):
        self.screen.open()
        self.type(KEY, CODE)
        self.assertTrue(self.repair.is_open())
        self.assertFalse(self.screen.key.isVisible())
        self.assertTrue(self.screen.end_button.isVisible())
        self.assertEqual(self.screen.session_text(), "Repair session open. It closes in 30:00.")
        self.assertEqual(self.screen.tool_lines(), ["Recovery tool: not on this machine yet", "Terminal: not on this machine yet"])
        self.assertFalse(self.screen.terminal_button.isVisible())       # and nothing offers to open what is not there

    def test_enter_in_the_first_field_goes_to_the_second_and_in_the_second_tries(self):
        self.screen.open()
        QTest.keyClicks(self.screen.key, KEY)
        QTest.keyClick(self.screen.key, Qt.Key.Key_Return)
        self.assertFalse(self.repair.is_open())
        QTest.keyClicks(self.screen.code, CODE)
        QTest.keyClick(self.screen.code, Qt.Key.Key_Return)
        self.assertTrue(self.repair.is_open())

    def test_ending_the_session_asks_for_both_again(self):
        self.screen.open()
        self.type(KEY, CODE)
        QTest.mouseClick(self.screen.end_button, Qt.MouseButton.LeftButton)
        self.assertFalse(self.repair.is_open())
        self.assertTrue(self.screen.key.isVisible())

    def test_leaving_puts_it_away_and_keeps_nothing_typed(self):
        left = []
        self.screen.closed.connect(lambda: left.append(True))
        self.screen.open()
        QTest.keyClicks(self.screen.key, "half a key")
        QTest.mouseClick(self.screen.back_button, Qt.MouseButton.LeftButton)
        self.assertFalse(self.screen.is_up())
        self.assertEqual(left, [True])
        self.screen.open()
        self.assertEqual(self.screen.key.text(), "")
        QTest.keyClick(self.screen, Qt.Key.Key_Escape)
        self.assertFalse(self.screen.is_up())

    def test_after_too_many_tries_it_waits_and_says_how_long(self):
        self.screen.open()
        for _ in range(FREE_TRIES):
            self.type("no", "no")
        self.assertEqual(self.screen.message, f"Too many tries. Try again in {int(FIRST_WAIT)} s.")
        self.assertFalse(self.screen.key.isEnabled() or self.screen.open_button.isEnabled())
        self.clock.now += FIRST_WAIT
        self.screen._second()
        self.assertTrue(self.screen.key.isEnabled())
        self.assertEqual(self.screen.message, "")

    def test_it_says_in_red_that_the_secrets_are_development_ones(self):
        self.screen.open()
        qt_support.settle(50)
        picture = self.screen.grab().toImage()
        from bluaos import theme
        from PyQt6.QtGui import QColor
        self.assertEqual(picture.pixelColor(20, 6).name().lower(), QColor(theme.DANGER).name().lower())
        self.assertIn("NEVER SHIP", i18n.tr("repair.placeholder", "en"))

    def test_real_secrets_have_no_red_band(self):
        real = RepairScreen(self.shell, RepairService(RealSecrets(), clock=self.clock))
        self.addCleanup(real._tick.stop)
        real.open()
        qt_support.settle(50)
        from bluaos import theme
        from PyQt6.QtGui import QColor
        self.assertNotEqual(real.grab().toImage().pixelColor(20, 6).name().lower(), QColor(theme.DANGER).name().lower())

    def test_it_is_in_bengali_when_the_shell_is(self):
        self.screen.set_language("bn")
        self.assertEqual(self.screen.open_button.text(), i18n.tr("repair.open", "bn"))
        self.assertNotEqual(i18n.tr("repair.hint", "bn"), i18n.tr("repair.hint", "en"))
        self.assertEqual(self.screen.close_terminal_button.text(), i18n.tr("repair.terminal.close", "bn"))


class TerminalInTheRepairScreenTests(unittest.TestCase):
    """The developer's session on the screen: offered by an open repair session, given the whole screen and the
    keyboard, and gone the moment the session is."""

    def setUp(self):
        self.clock = Clock()
        self.shells: list[Scripted] = []
        self.journal: list[str] = []
        self.tools = MachineTools(start=self.start, usable=lambda: True, say=self.journal.append)
        self.repair = RepairService(tools=self.tools, clock=self.clock)
        self.shell = QWidget()
        self.shell.resize(1280, 800)
        self.screen = RepairScreen(self.shell, self.repair)
        self.shell.show()
        self.addCleanup(self.shell.deleteLater)
        self.addCleanup(self.screen._tick.stop)
        self.addCleanup(self.repair.close)
        self.screen.open()

    def start(self) -> Scripted:
        self.shells.append(Scripted())
        self.addCleanup(self.shells[-1].end)
        return self.shells[-1]

    def unlock(self) -> None:
        QTest.keyClicks(self.screen.key, KEY)
        QTest.keyClicks(self.screen.code, CODE)
        QTest.mouseClick(self.screen.open_button, Qt.MouseButton.LeftButton)

    def open_terminal(self) -> Scripted:
        self.unlock()
        QTest.mouseClick(self.screen.terminal_button, Qt.MouseButton.LeftButton)
        qt_support.settle(30)
        return self.shells[-1]

    def test_only_an_open_session_offers_it(self):
        self.assertFalse(self.screen.terminal_button.isVisible())
        self.screen.open_terminal()                                   # asked for anyway: nothing starts
        self.assertEqual(self.shells, [])
        self.assertIsNone(self.screen.terminal)
        self.unlock()
        self.assertTrue(self.screen.terminal_button.isVisible())
        self.assertEqual(self.screen.terminal_button.text(), "Open")
        self.assertEqual(self.screen.tool_lines(), ["Recovery tool: not on this machine yet", "Terminal: ready"])
        box = self.screen.terminal_button.geometry()
        self.assertFalse(box.intersects(self.screen.end_button.geometry()) or box.intersects(self.screen.back_button.geometry()))
        self.assertEqual(self.shells, [])                             # offered is not started

    def test_opening_it_gives_it_the_screen_and_the_keyboard(self):
        shell = self.open_terminal()
        view = self.screen.terminal
        self.assertIs(view.terminal, shell)
        self.assertTrue(view.isVisible())
        self.assertIs(QApplication.focusWidget(), view)
        self.assertGreater(view.width(), self.screen.width() - 40)
        self.assertGreater(view.height(), self.screen.height() - 120)
        self.assertTrue(self.screen.rect().contains(view.geometry()))
        self.assertGreaterEqual(view.geometry().top(), 34)            # below the red band, which stays
        for hidden in (self.screen.end_button, self.screen.back_button, self.screen.terminal_button, self.screen.key):
            self.assertFalse(hidden.isVisible())
        self.assertTrue(self.screen.close_terminal_button.isVisible())
        self.assertFalse(self.screen.close_terminal_button.geometry().intersects(view.geometry()))
        self.assertEqual(self.screen.terminal_text(), f"Terminal, as {account()}. The session closes in 30:00.")
        self.assertEqual(self.journal, ["a developer's terminal was opened"])
        self.assertEqual(shell.sizes[-1], view.size_in_cells())

    def test_the_red_band_stays_above_it(self):
        self.open_terminal()
        qt_support.settle(30)
        from bluaos import theme
        from PyQt6.QtGui import QColor
        self.assertEqual(self.screen.grab().toImage().pixelColor(20, 6).name().lower(), QColor(theme.DANGER).name().lower())

    def test_every_key_is_the_shells_and_escape_does_not_leave(self):
        shell = self.open_terminal()
        QTest.keyClicks(self.screen.terminal, "ls")
        QTest.keyClick(self.screen.terminal, Qt.Key.Key_Escape)
        QTest.keyClick(self.screen.terminal, Qt.Key.Key_Tab)
        self.assertEqual(bytes(shell.typed), b"ls\x1b\t")
        self.assertTrue(self.screen.is_up())
        self.assertIs(QApplication.focusWidget(), self.screen.terminal)

    def test_closing_the_terminal_ends_its_shell_and_shows_the_session_again(self):
        shell = self.open_terminal()
        QTest.mouseClick(self.screen.close_terminal_button, Qt.MouseButton.LeftButton)
        self.assertTrue(shell.closed)
        self.assertIsNone(self.screen.terminal)
        self.assertTrue(self.repair.is_open())
        self.assertTrue(self.screen.end_button.isVisible() and self.screen.terminal_button.isVisible())
        self.assertFalse(self.screen.close_terminal_button.isVisible())
        self.assertEqual(self.journal[-1], "the developer's terminal was closed")
        QTest.mouseClick(self.screen.terminal_button, Qt.MouseButton.LeftButton)      # and it can be opened again
        self.assertEqual(len(self.shells), 2)
        self.assertIs(self.screen.terminal.terminal, self.shells[1])

    def test_a_shell_that_is_left_closes_the_terminal(self):
        shell = self.open_terminal()
        shell.end()                                                   # `exit`
        self.assertTrue(qt_support.wait_until(lambda: self.screen.terminal is None))
        self.assertTrue(self.repair.is_open())
        self.assertTrue(self.screen.end_button.isVisible())

    def test_ending_the_session_ends_the_terminal_and_stops_listening_first(self):
        shell = self.open_terminal()
        view, listening = self.screen.terminal, []
        close = shell.close
        shell.close = lambda: (listening.append(view._notifier.isEnabled()), close())
        self.repair.close()                                           # as locking the machine does
        self.assertEqual(listening, [False])
        self.assertTrue(shell.closed)
        self.assertIsNone(self.screen.terminal)
        self.assertTrue(self.screen.key.isVisible())                  # both secrets again
        self.assertFalse(self.screen.close_terminal_button.isVisible())

    def test_leaving_the_screen_keeps_it_for_as_long_as_the_session(self):
        shell = self.open_terminal()
        view = self.screen.terminal
        self.screen.leave()
        self.assertFalse(self.screen.is_up())
        self.assertFalse(shell.closed)
        self.assertTrue(self.screen._tick.isActive())                 # the clock is still watched
        self.screen.open()
        self.assertIs(self.screen.terminal, view)
        self.assertTrue(view.isVisible())
        self.assertEqual(len(self.shells), 1)

    def test_time_running_out_ends_it_even_with_the_screen_put_away(self):
        shell = self.open_terminal()
        self.screen.leave()
        self.clock.now += SESSION_SECONDS
        self.screen._second()
        self.assertTrue(shell.closed)
        self.assertIsNone(self.screen.terminal)
        self.assertFalse(self.screen._tick.isActive())
        self.screen.open()
        self.assertTrue(self.screen.key.isVisible())

    def test_time_running_out_with_it_on_the_screen_asks_for_both_again(self):
        shell = self.open_terminal()
        self.clock.now += SESSION_SECONDS
        self.screen._second()
        qt_support.settle(30)
        self.assertTrue(shell.closed)
        self.assertTrue(self.screen.is_up() and self.screen.key.isVisible())
        self.assertIs(QApplication.focusWidget(), self.screen.key)

    def test_a_terminal_that_will_not_start_says_so(self):
        def refuse():
            raise TerminalError("out of terminals")
        self.tools._start = refuse
        self.unlock()
        QTest.mouseClick(self.screen.terminal_button, Qt.MouseButton.LeftButton)
        self.assertIsNone(self.screen.terminal)
        self.assertEqual(self.screen.message, "The terminal would not start.")
        self.assertTrue(self.screen.end_button.isVisible())

    def test_a_machine_that_cannot_make_one_offers_none(self):
        self.tools._usable = lambda: False
        self.unlock()
        self.assertFalse(self.screen.terminal_button.isVisible())
        self.assertEqual(self.screen.tool_lines()[1], "Terminal: not on this machine yet")


if __name__ == "__main__":
    unittest.main()

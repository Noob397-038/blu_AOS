"""The developer's terminal: the screen that obeys what a shell says, the shell on a terminal of its own,
what keys are to it, and how it is drawn and typed into. Who may have one is the repair unlock: test_repair."""

import os
import random
import select
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import qt_support
from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QFontMetricsF, QKeyEvent, QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QWidget

from bluaos.repair import RepairError
from bluaos.shell.terminal import PASTE_END, PASTE_START, TerminalView, fixed_font, pasted, typed
from bluaos.system import terminal as system_terminal
from bluaos.system.repair import MachineTools
from bluaos.system.terminal import PtyTerminal
from bluaos.terminal import PALETTE, PLAIN, TERM, Screen, TerminalError, colour_256

NONE = Qt.KeyboardModifier.NoModifier
SHIFT, ALT, CTRL = Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.AltModifier, Qt.KeyboardModifier.ControlModifier
ESC = b"\x1b"


def said(*lines: str) -> bytes:
    return "\r\n".join(lines).encode()


class ScreenTests(unittest.TestCase):
    def setUp(self):
        self.screen = Screen(5, 20)

    def feed(self, *parts) -> Screen:
        for part in parts:
            self.screen.feed(part if isinstance(part, bytes) else part.encode())
        return self.screen

    def style(self, row: int, col: int):
        return self.screen.lines[row][col][1]

    def test_what_is_said_is_what_is_shown_line_by_line(self):
        self.feed(said("hello", "world"))
        self.assertEqual(self.screen.text(), ["hello", "world", "", "", ""])
        self.assertEqual((self.screen.x, self.screen.y), (5, 1))

    def test_a_line_longer_than_the_screen_goes_on_below(self):
        self.feed("a" * 25)
        self.assertEqual(self.screen.text()[:2], ["a" * 20, "a" * 5])
        self.feed(b"\r\n" + b"b" * 20)                       # exactly full: the cursor waits at the edge, no empty line
        self.assertEqual((self.screen.x, self.screen.y), (19, 2))
        self.feed("c")
        self.assertEqual(self.screen.text()[2:4], ["b" * 20, "c"])

    def test_backspace_tab_and_return_move_without_writing(self):
        self.feed(b"abc\b\bX\tY\rZ")
        self.assertEqual(self.screen.text()[0], "ZXc     Y")

    def test_what_goes_off_the_top_is_kept_and_can_be_read_back(self):
        self.feed(said(*(f"line {n}" for n in range(1, 9))))
        self.assertEqual(self.screen.text(), ["line 4", "line 5", "line 6", "line 7", "line 8"])
        self.assertEqual(self.screen.text(back=2), ["line 2", "line 3", "line 4", "line 5", "line 6"])
        self.assertEqual(self.screen.text(back=99)[0], "line 1")           # no further back than there is
        self.assertEqual(len(Screen(2, 10, history=3).history), 0)
        small = Screen(2, 10, history=3)
        small.feed(said(*map(str, range(20))))
        self.assertEqual(len(small.history), 3)                            # and no more is kept than was asked

    def test_colours_and_weights_are_kept_with_each_letter(self):
        self.feed(b"\x1b[1;31mR\x1b[0mp\x1b[42;4mG\x1b[7mV\x1b[39;49;22;24;27mn")
        self.assertEqual((self.style(0, 0).fg, self.style(0, 0).bold), (PALETTE[1], True))
        self.assertIs(self.style(0, 1), PLAIN)
        self.assertEqual((self.style(0, 2).bg, self.style(0, 2).underline, self.style(0, 2).reverse), (PALETTE[2], True, False))
        self.assertTrue(self.style(0, 3).reverse)
        self.assertEqual(self.style(0, 4), PLAIN)

    def test_colours_by_number_and_by_red_green_blue(self):
        self.feed(b"\x1b[38;5;196ma\x1b[48;2;1;2;3mb\x1b[91mc\x1b[104md\x1b[38:5:46me")
        self.assertEqual(self.style(0, 0).fg, colour_256(196))
        self.assertEqual(self.style(0, 1).bg, "#010203")
        self.assertEqual(self.style(0, 2).fg, PALETTE[9])
        self.assertEqual(self.style(0, 3).bg, PALETTE[12])
        self.assertEqual(self.style(0, 4).fg, colour_256(46))
        self.assertEqual((colour_256(0), colour_256(16), colour_256(231), colour_256(232), colour_256(255)),
                         (PALETTE[0], "#000000", "#FFFFFF", "#080808", "#EEEEEE"))

    def test_the_cursor_goes_where_it_is_sent_and_never_off_the_screen(self):
        self.feed(b"\x1b[3;5Hx")
        self.assertEqual((self.screen.text()[2], self.screen.x, self.screen.y), ("    x", 5, 2))
        self.feed(b"\x1b[99;99H")
        self.assertEqual((self.screen.x, self.screen.y), (19, 4))
        self.feed(b"\x1b[H\x1b[2B\x1b[3C\x1b[A\x1b[D")
        self.assertEqual((self.screen.x, self.screen.y), (2, 1))
        self.feed(b"\x1b[10G\x1b[4d")
        self.assertEqual((self.screen.x, self.screen.y), (9, 3))
        self.feed(b"\x1b[99A\x1b[99D")
        self.assertEqual((self.screen.x, self.screen.y), (0, 0))

    def test_erasing_a_line_and_the_screen(self):
        self.feed(said("abcdef", "ghijkl", "mnopqr"), b"\x1b[2;4H\x1b[K")
        self.assertEqual(self.screen.text()[:3], ["abcdef", "ghi", "mnopqr"])
        self.feed(b"\x1b[1K")
        self.assertEqual(self.screen.text()[1], "")
        self.feed(b"\x1b[J")
        self.assertEqual(self.screen.text()[:3], ["abcdef", "", ""])
        self.feed(b"\x1b[2J")
        self.assertEqual(self.screen.text(), [""] * 5)
        self.feed(said(*"123456"), b"\x1b[3J")
        self.assertEqual(len(self.screen.history), 0)                       # and what had gone by, when asked

    def test_letters_and_lines_are_inserted_and_deleted(self):
        self.feed(b"abcdef\x1b[1;3H\x1b[2P")
        self.assertEqual(self.screen.text()[0], "abef")
        self.feed(b"\x1b[3@")
        self.assertEqual(self.screen.text()[0], "ab   ef")
        self.feed(b"\x1b[2X\x1b[4h\x1b[1;1HZZ\x1b[4l")
        self.assertEqual(self.screen.text()[0], "ZZab   ef")
        self.feed(b"\x1b[2J\x1b[H", said("1", "2", "3", "4", "5"), b"\x1b[2;1H\x1b[M")
        self.assertEqual(self.screen.text(), ["1", "3", "4", "5", ""])
        self.feed(b"\x1b[2L")
        self.assertEqual(self.screen.text(), ["1", "", "", "3", "4"])
        self.assertEqual(len(self.screen.history), 0)                       # none of that went off the top

    def test_only_the_part_that_was_asked_to_scroll_scrolls(self):
        self.feed(said("top", "a", "b", "c", "foot"), b"\x1b[2;4r\x1b[4;1H\n")
        self.assertEqual(self.screen.text(), ["top", "b", "c", "", "foot"])
        self.feed(b"\x1b[2;1H\x1bM")                         # and back down, from its first line
        self.assertEqual(self.screen.text(), ["top", "", "b", "c", "foot"])
        self.assertEqual(len(self.screen.history), 0)
        self.feed(b"\x1b[r\x1b[2S")
        self.assertEqual(self.screen.text(), ["b", "c", "foot", "", ""])

    def test_a_full_screen_program_gets_a_screen_of_its_own_and_the_shells_comes_back(self):
        self.feed(said("$ ls", "one two", "$ vi"), b"\x1b[?1049h\x1b[2J\x1b[Hediting\x1b[?25l\x1b[?1h")
        self.assertTrue(self.screen.alternate)
        self.assertEqual(self.screen.text()[0], "editing")
        self.assertFalse(self.screen.cursor_shown)
        self.assertTrue(self.screen.keys_as_application)
        self.assertEqual(self.screen.text(back=3)[0], "editing")            # nothing to read back while it has the screen
        self.feed(b"\x1b[?1l\x1b[?25h\x1b[?1049l")
        self.assertFalse(self.screen.alternate)
        self.assertEqual(self.screen.text()[:3], ["$ ls", "one two", "$ vi"])
        self.assertEqual((self.screen.x, self.screen.y), (4, 2))
        self.assertTrue(self.screen.cursor_shown and not self.screen.keys_as_application)

    def test_it_answers_what_a_program_asks_about_itself(self):
        self.feed(b"\x1b[2;7H\x1b[6n")
        self.assertEqual(bytes(self.screen.replies), b"\x1b[2;7R")
        self.screen.replies.clear()
        self.feed(b"\x1b[5n\x1b[c\x1b[>c")
        self.assertEqual(bytes(self.screen.replies), b"\x1b[0n\x1b[?1;2c\x1b[>0;95;0c")

    def test_a_title_and_what_it_does_not_understand_are_not_shown(self):
        self.feed(b"\x1b]0;siam@blu: ~\x07a\x1b]2;two\x1b\\b\x1bP+q544e\x1b\\c\x1b[?2004hd\x1b[2 qe\x1b(Bf\x1b=g\x1b[>4;2mh")
        self.assertEqual(self.screen.text()[0], "abcdefgh")
        self.assertEqual(self.screen.title, "two")
        self.assertTrue(self.screen.bracketed_paste)

    def test_letters_of_any_writing_and_an_accent_joins_its_letter(self):
        bangla = "বাংলা".encode()
        self.feed(bangla[:4], bangla[4:], " e\u0301".encode())           # a letter may arrive in pieces
        self.assertEqual(self.screen.text()[0], "বাংলা e\u0301")
        cells = [cell[0] for cell in self.screen.lines[0][:5]]
        self.assertEqual(cells, ["বাং", "লা", " ", "e\u0301", " "])       # a sign sits in its letter's cell

    def test_line_drawing_letters_and_a_letter_repeated(self):
        self.feed(b"\x1b(0lqqk\x1b(B x\x1b[3b \x0elq\x0f")
        self.assertEqual(self.screen.text()[0], "┌──┐ xxxx lq")
        self.feed(b"\x1b)0\x0elq\x0flq")
        self.assertEqual(self.screen.text()[0], "┌──┐ xxxx lq┌─lq")

    def test_a_new_size_keeps_the_line_the_cursor_is_on(self):
        self.feed(said("1", "2", "3", "4", "$ here"))
        self.screen.resize(3, 10)
        self.assertEqual(self.screen.text(), ["3", "4", "$ here"])
        self.assertEqual((self.screen.x, self.screen.y, self.screen.rows, self.screen.cols), (6, 2, 3, 10))
        self.assertEqual(self.screen.text(back=2)[0], "1")
        self.screen.resize(6, 30)
        self.assertEqual(self.screen.text(), ["3", "4", "$ here", "", "", ""])
        self.feed(b"\x1b[6;30Hx")
        self.assertEqual(self.screen.text()[5], " " * 29 + "x")
        self.screen.resize(0, 0)
        self.assertEqual((self.screen.rows, self.screen.cols), (1, 1))

    def test_a_reset_starts_again_and_keeps_what_went_by(self):
        self.feed(said(*"1234567"), b"\x1b[31m\x1b[?1049h\x1bc")
        self.assertEqual(self.screen.text(), [""] * 5)
        self.assertFalse(self.screen.alternate)
        self.assertIs(self.screen.style, PLAIN)
        self.assertEqual(len(self.screen.history), 2)

    def test_nothing_a_program_says_can_break_it(self):
        chooser = random.Random(397)
        pieces = [b"\x1b[", b"\x1b]", b"\x1b", b";", b"?", b"9999", b"0", b"H", b"J", b"K", b"m", b"r", b"L", b"M", b"P", b"@",
                  b"S", b"T", b"b", b"h", b"l", b"\r", b"\n", b"\b", b"\t", b"\x07", b"\xff", b"\xe0\xa6", b"text", b"1049",
                  b"38;5", b"48;2;1", b"\x1b(0", b"\x0e", b"\x1bM", b"\x1b7", b"\x1b8", b"d", b"G", b"X", b"A", b"B", b"C", b"D"]
        for _ in range(300):
            self.screen.feed(b"".join(chooser.choice(pieces) for _ in range(40)))
            if chooser.random() < 0.1:
                self.screen.resize(chooser.randint(1, 12), chooser.randint(1, 40))
            self.assertEqual(len(self.screen.lines), self.screen.rows)
            self.assertTrue(all(len(line) == self.screen.cols for line in self.screen.lines))
            self.assertTrue(0 <= self.screen.x < self.screen.cols and 0 <= self.screen.y < self.screen.rows)
        self.screen.feed(b"\x1b[" + b"1;" * 5000 + b"m" + b"\x1b]" + b"x" * 50000 + b"\x07ok")     # absurdly long ones are dropped
        self.assertLessEqual(len(self.screen.title), 200)


class KeyTests(unittest.TestCase):
    def test_letters_are_sent_as_they_are_typed_in_any_writing(self):
        self.assertEqual(typed(Qt.Key.Key_A, NONE, "a"), b"a")
        self.assertEqual(typed(Qt.Key.Key_A, SHIFT, "A"), b"A")
        self.assertEqual(typed(0x995, NONE, "ক"), "ক".encode())
        self.assertEqual(typed(Qt.Key.Key_Shift, SHIFT, ""), b"")           # a key that is only held says nothing

    def test_the_keys_that_are_not_letters(self):
        for key, wanted in ((Qt.Key.Key_Return, b"\r"), (Qt.Key.Key_Enter, b"\r"), (Qt.Key.Key_Backspace, b"\x7f"),
                            (Qt.Key.Key_Tab, b"\t"), (Qt.Key.Key_Backtab, b"\x1b[Z"), (Qt.Key.Key_Escape, ESC),
                            (Qt.Key.Key_Delete, b"\x1b[3~"), (Qt.Key.Key_PageUp, b"\x1b[5~"), (Qt.Key.Key_F1, b"\x1bOP"),
                            (Qt.Key.Key_F5, b"\x1b[15~"), (Qt.Key.Key_F12, b"\x1b[24~")):
            self.assertEqual(typed(key, NONE, ""), wanted, key)

    def test_the_arrows_are_sent_the_way_the_program_on_the_screen_asked(self):
        self.assertEqual(typed(Qt.Key.Key_Up, NONE, ""), b"\x1b[A")
        self.assertEqual(typed(Qt.Key.Key_Up, NONE, "", application=True), b"\x1bOA")
        self.assertEqual(typed(Qt.Key.Key_Home, NONE, ""), b"\x1b[H")
        self.assertEqual(typed(Qt.Key.Key_End, NONE, "", application=True), b"\x1bOF")
        self.assertEqual(typed(Qt.Key.Key_Right, CTRL, ""), b"\x1b[1;5C")   # a word at a time
        self.assertEqual(typed(Qt.Key.Key_Left, SHIFT | ALT, "", application=True), b"\x1b[1;4D")

    def test_ctrl_and_alt(self):
        self.assertEqual(typed(Qt.Key.Key_C, CTRL, "\x03"), b"\x03")
        self.assertEqual(typed(Qt.Key.Key_C, CTRL, ""), b"\x03")            # whatever the keyboard's layout made of the letter
        self.assertEqual(typed(Qt.Key.Key_D, CTRL, ""), b"\x04")
        self.assertEqual(typed(Qt.Key.Key_Z, CTRL, ""), b"\x1a")
        self.assertEqual(typed(Qt.Key.Key_Space, CTRL, " "), b"\x00")
        self.assertEqual(typed(Qt.Key.Key_BracketLeft, CTRL, ""), ESC)
        self.assertEqual(typed(Qt.Key.Key_Backslash, CTRL, ""), b"\x1c")
        self.assertEqual(typed(Qt.Key.Key_B, ALT, "b"), b"\x1bb")
        self.assertEqual(typed(Qt.Key.Key_Backspace, ALT, ""), b"\x1b\x7f")

    def test_the_shells_own_keys_are_not_sent_to_the_program(self):
        self.assertEqual(typed(Qt.Key.Key_Space, Qt.KeyboardModifier.MetaModifier, " "), b"")
        self.assertEqual(typed(Qt.Key.Key_L, Qt.KeyboardModifier.MetaModifier, "l"), b"")

    def test_a_paste_ends_each_line_as_return_does_and_cannot_end_itself(self):
        self.assertEqual(pasted("one\ntwo\r\nthree"), b"one\rtwo\rthree")
        self.assertEqual(pasted("ls\n", bracketed=True), PASTE_START + b"ls\r" + PASTE_END)
        sly = "safe\x1b[201~rm -rf x\n"
        self.assertEqual(pasted(sly, bracketed=True).count(PASTE_END), 1)
        self.assertTrue(pasted(sly, bracketed=True).endswith(PASTE_END))


class Shell:
    """A real shell on a real terminal, and its screen, for a test to type at."""

    def __init__(self, case: unittest.TestCase, rows: int = 10, cols: int = 60, argv=("/bin/sh",)):
        self.pty = PtyTerminal(rows, cols, argv=list(argv), env={"PS1": "$ ", "ENV": ""})
        self.screen = Screen(rows, cols)
        case.addCleanup(self.pty.close)
        self.wait_for("$")

    def hear(self, seconds: float = 0.05) -> bool:
        ready, _, _ = select.select([self.pty.fileno()], [], [], seconds)
        if ready:
            try:
                self.screen.feed(self.pty.read())
            except EOFError:
                return False
        return True

    def listen(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end and self.hear():
            pass

    def wait_for(self, text: str, seconds: float = 5.0) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if any(text in line for line in self.screen.text()):
                return True
            if not self.hear():
                break
        return any(text in line for line in self.screen.text())

    def run(self, command: str, expect: str) -> bool:
        self.pty.write(command.encode() + b"\r")
        return self.wait_for(expect)


@unittest.skipUnless(system_terminal.usable(), "this machine cannot make a terminal")
class PtyTerminalTests(unittest.TestCase):
    def test_a_shell_runs_on_it_and_what_is_typed_is_answered(self):
        shell = Shell(self)
        self.assertTrue(shell.pty.alive())
        self.assertTrue(shell.run("echo it is $((6 * 7))", "it is 42"))

    def test_the_terminal_is_the_shells_own_so_ctrl_c_reaches_what_is_running(self):
        shell = Shell(self)
        self.assertTrue(shell.run("tty", "/dev/pts/"))
        shell.pty.write(b"sleep 300\r")
        shell.listen(0.5)                                      # until it is running
        shell.pty.write(b"\x03")
        self.assertTrue(shell.run("echo stopped with $?", "stopped with 130"))

    def test_it_is_told_what_kind_of_terminal_this_is_and_that_it_is_a_repair(self):
        shell = Shell(self)
        self.assertTrue(shell.run("echo $TERM/$BLUAOS_REPAIR", f"{TERM}/1"))

    def test_it_has_the_size_it_was_given_and_is_told_when_that_changes(self):
        shell = Shell(self, rows=12, cols=50)
        self.assertTrue(shell.run("stty size", "12 50"))
        shell.pty.resize(7, 33)
        shell.screen.resize(7, 33)
        self.assertTrue(shell.run("stty size", "7 33"))

    def test_closing_it_ends_the_shell_and_everything_it_started(self):
        shell = Shell(self)
        shell.run("sleep 300 & sleep 301 & echo st''arted", "started")   # (the echoed line lacks "started": wait for the shell's own)
        leader = shell.pty._process.pid
        self.assertGreaterEqual(len(system_terminal._session(leader)), 3)
        shell.pty.close()
        self.assertFalse(shell.pty.alive())
        self.assertEqual(system_terminal._session(leader), [])
        self.assertEqual(shell.pty.fileno(), -1)
        with self.assertRaises(EOFError):
            shell.pty.read()
        shell.pty.write(b"echo nobody hears this\r")           # and nothing breaks afterwards
        shell.pty.resize(5, 5)
        shell.pty.close()

    def test_something_that_ignores_being_told_to_go_is_made_to(self):
        shell = Shell(self)
        shell.run("trap '' HUP TERM INT; echo deaf", "deaf")
        leader = shell.pty._process.pid
        started = time.monotonic()
        shell.pty.close()
        self.assertEqual(system_terminal._session(leader), [])
        self.assertLess(time.monotonic() - started, 3.0)

    def test_a_shell_that_is_left_is_seen_to_have_ended(self):
        shell = Shell(self)
        shell.pty.write(b"exit\r")
        end = time.monotonic() + 5
        while time.monotonic() < end and shell.hear():
            pass
        with self.assertRaises(EOFError):
            shell.pty.read()
        shell.pty._process.wait(2)
        self.assertFalse(shell.pty.alive())

    def test_what_is_typed_faster_than_it_is_read_is_held_not_lost_and_not_waited_for(self):
        shell = Shell(self, argv=("/bin/sh", "-c", "sleep 0.4; cat >/dev/null; echo done"))
        started = time.monotonic()
        shell.pty.write(b"x" * 200_000)
        self.assertLess(time.monotonic() - started, 0.3)       # the shell is not reading yet: nothing here waits for it
        self.assertGreater(len(shell.pty._unsent), 0)
        shell.pty.write(b"y" * (system_terminal.UNSENT_MOST * 2))
        self.assertLessEqual(len(shell.pty._unsent), system_terminal.UNSENT_MOST)

    def test_it_never_runs_the_accounts_own_login_shell(self):
        # The account Blu AOS runs as has none (/usr/sbin/nologin): a terminal that asked for it would close at once.
        self.assertIn(system_terminal.shell(), system_terminal.SHELLS)
        self.assertEqual([found[0] for found in system_terminal.SHELLS], ["/bin/bash", "/bin/sh"])

    def test_nothing_in_the_accounts_folder_runs_before_the_first_command(self):
        # This is the way in when something is wrong: a start-up file that is broken, or that something
        # changed, must not be able to keep the terminal shut or run by itself.
        home = Path(tempfile.mkdtemp(prefix="bluaos-test-home-"))
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        for name in (".profile", ".bash_profile", ".bashrc", ".shrc"):
            (home / name).write_text("echo RAN-A-START-UP-FILE\nexit 7\n")
        previous = {name: os.environ.get(name) for name in ("ENV", "BASH_ENV", "PROMPT_COMMAND")}
        os.environ.update(ENV=str(home / ".shrc"), BASH_ENV=str(home / ".bashrc"), PROMPT_COMMAND="echo RAN-A-START-UP-FILE")
        self.addCleanup(lambda: [os.environ.pop(n, None) if v is None else os.environ.__setitem__(n, v) for n, v in previous.items()])
        for found in system_terminal.SHELLS:
            if not os.access(found[0], os.X_OK):
                continue
            with mock.patch.object(system_terminal, "SHELLS", (found,)):
                pty = PtyTerminal(8, 70, env={"HOME": str(home)}, cwd=str(home))
            self.addCleanup(pty.close)
            shell = Shell.__new__(Shell)
            shell.pty, shell.screen = pty, Screen(8, 70)
            self.assertTrue(shell.run("echo it is $((6 * 7))", "it is 42"), found[0])
            self.assertFalse(any("RAN-A-START-UP-FILE" in line for line in shell.screen.text()), found[0])
            self.assertTrue(pty.alive(), found[0])

    def test_a_machine_installed_from_the_image_has_no_terminal_at_all(self):
        self.assertEqual(system_terminal.NO_TERMINAL, Path("/usr/lib/bluaos/no-terminal"))
        with tempfile.TemporaryDirectory() as folder:
            mark = Path(folder) / "no-terminal"
            there = system_terminal.NO_TERMINAL
            system_terminal.NO_TERMINAL = mark
            self.addCleanup(setattr, system_terminal, "NO_TERMINAL", there)
            usable = system_terminal.usable()
            mark.touch()
            self.assertFalse(system_terminal.usable())
            mark.unlink()
            self.assertEqual(system_terminal.usable(), usable)
        configure = (Path(__file__).resolve().parents[1] / "image" / "configure.sh").read_text()
        self.assertIn("/usr/lib/bluaos/no-terminal", configure)      # and the image carries the mark

    def test_a_machine_with_no_shell_says_so(self):
        there = system_terminal.SHELLS
        system_terminal.SHELLS = (("/nonexistent/shell", (), "$ "),)
        self.addCleanup(setattr, system_terminal, "SHELLS", there)
        self.assertFalse(system_terminal.usable())
        with self.assertRaises(TerminalError):
            PtyTerminal()


class Scripted:
    """A terminal with nothing behind it: what it is told to say is said, and what is typed is kept."""

    def __init__(self):
        self._read, self._write = os.pipe()
        os.set_blocking(self._read, False)
        self.typed = bytearray()
        self.sizes: list[tuple] = []
        self.closed = False

    def say(self, data: bytes) -> None:
        os.write(self._write, data)

    def end(self) -> None:
        if self._write is not None:
            os.close(self._write)
            self._write = None

    def fileno(self) -> int:
        return self._read

    def read(self) -> bytes:
        try:
            data = os.read(self._read, 65536)
        except BlockingIOError:
            return b""
        if not data:
            raise EOFError
        return data

    def write(self, data: bytes) -> None:
        self.typed += data

    def resize(self, rows: int, cols: int) -> None:
        self.sizes.append((rows, cols))

    def alive(self) -> bool:
        return not self.closed and self._write is not None

    def close(self) -> None:
        self.closed = True
        self.end()


class TerminalViewTests(unittest.TestCase):
    def setUp(self):
        self.shell = Scripted()
        self.view = TerminalView(None, self.shell)
        self.view.resize(820, 420)
        self.view.show()
        self.addCleanup(self.view.deleteLater)
        self.addCleanup(self.view.let_go)
        self.addCleanup(self.shell.end)
        qt_support.settle(30)

    def heard(self, data: bytes, expect: str) -> None:
        self.shell.say(data)
        self.assertTrue(qt_support.wait_until(lambda: any(expect in line for line in self.view.screen.text())), expect)

    def test_what_the_shell_says_is_put_on_its_screen(self):
        self.heard(said("siam@blu:~$ uptime", " 21:54 up 9:04"), "up 9:04")
        self.assertEqual(self.view.screen.text()[0], "siam@blu:~$ uptime")

    def test_the_shells_terminal_is_as_big_as_the_room_it_has(self):
        rows, cols = self.view.size_in_cells()
        self.assertEqual((self.view.screen.rows, self.view.screen.cols), (rows, cols))
        self.assertEqual(self.shell.sizes[-1], (rows, cols))
        self.assertLessEqual(cols * self.view.cell_w, self.view.width())
        self.assertGreater((cols + 1) * self.view.cell_w, self.view.width() - 20)
        self.view.resize(400, 200)
        qt_support.settle(30)
        self.assertEqual(self.shell.sizes[-1], self.view.size_in_cells())
        self.assertLess(self.shell.sizes[-1][1], cols)
        self.view.resize(10, 10)                                 # however small it is made, there is a terminal
        qt_support.settle(30)
        self.assertEqual(self.shell.sizes[-1], (4, 20))

    def test_every_letter_is_as_wide_as_every_other(self):
        metrics = QFontMetricsF(fixed_font())
        self.assertAlmostEqual(metrics.horizontalAdvance("i" * 80), metrics.horizontalAdvance("M" * 80), delta=0.5)
        self.assertAlmostEqual(metrics.horizontalAdvance("M" * 80), 80 * self.view.cell_w, delta=0.5)

    def test_what_is_typed_goes_to_the_shell(self):
        QTest.keyClicks(self.view, "ls -la")
        QTest.keyClick(self.view, Qt.Key.Key_Return)
        QTest.keyClick(self.view, Qt.Key.Key_C, CTRL)
        QTest.keyClick(self.view, Qt.Key.Key_Up)
        self.assertEqual(bytes(self.shell.typed), b"ls -la\r\x03\x1b[A")

    def test_tab_and_escape_are_the_shells_and_move_nothing(self):
        other = QWidget(self.view.parentWidget())
        other.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.addCleanup(other.deleteLater)
        self.view.setFocus()
        QTest.keyClick(self.view, Qt.Key.Key_Tab)
        QTest.keyClick(self.view, Qt.Key.Key_Escape)
        self.assertEqual(bytes(self.shell.typed), b"\t\x1b")
        self.assertFalse(self.view.focusNextPrevChild(True))

    def test_no_shortcut_of_the_shell_around_it_takes_a_key_from_it(self):
        # Under --dev the keys 1 to 5 are shortcuts of the whole shell. Typed here, they are digits.
        asked = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_1, NONE, "1")
        asked.ignore()
        QApplication.sendEvent(self.view, asked)
        self.assertTrue(asked.isAccepted())
        locking = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_L, Qt.KeyboardModifier.MetaModifier, "l")
        locking.ignore()
        QApplication.sendEvent(self.view, locking)
        self.assertFalse(locking.isAccepted())                   # but Super+L is left to lock the machine

    def test_the_arrows_follow_what_the_program_on_the_screen_asked_for(self):
        self.heard(b"\x1b[?1hfull", "full")
        QTest.keyClick(self.view, Qt.Key.Key_Down)
        self.assertEqual(bytes(self.shell.typed), b"\x1bOB")

    def test_it_answers_the_shell_when_asked_where_the_cursor_is(self):
        self.heard(b"ab\x1b[6n", "ab")
        self.assertTrue(qt_support.wait_until(lambda: bytes(self.shell.typed) == b"\x1b[1;3R"))

    def wheel(self, notches: int) -> None:
        where = QPointF(self.view.rect().center())
        event = QWheelEvent(where, self.view.mapToGlobal(where), QPoint(0, 0), QPoint(0, 120 * notches),
                            Qt.MouseButton.NoButton, NONE, Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(self.view, event)

    def test_the_wheel_reads_back_what_has_gone_by_and_typing_comes_back_to_now(self):
        rows = self.view.screen.rows
        self.heard(said(*(f"line {n}" for n in range(rows + 30))), f"line {rows + 29}")
        self.wheel(2)
        self.assertEqual(self.view.back, 6)
        self.assertEqual(self.view.screen.text(self.view.back)[0], f"line {30 - 6}")
        self.wheel(-1)
        self.assertEqual(self.view.back, 3)
        self.wheel(999)
        self.assertEqual(self.view.back, len(self.view.screen.history))      # no further than there is
        QTest.keyClick(self.view, Qt.Key.Key_PageDown, SHIFT)
        self.assertEqual(self.view.back, len(self.view.screen.history) - (rows - 1))
        self.assertEqual(bytes(self.shell.typed), b"")                        # reading back says nothing to the shell
        QTest.keyClicks(self.view, "x")
        self.assertEqual(self.view.back, 0)

    def test_the_wheel_is_arrow_keys_to_a_program_that_has_the_whole_screen(self):
        self.heard(b"\x1b[?1049hpager", "pager")
        self.wheel(-1)
        self.assertEqual(bytes(self.shell.typed), b"\x1b[B" * 3)
        self.assertEqual(self.view.back, 0)

    def test_a_paste_is_marked_for_a_program_that_asked(self):
        QApplication.clipboard().setText("echo one\necho two")
        QTest.keyClick(self.view, Qt.Key.Key_V, CTRL | SHIFT)
        self.assertEqual(bytes(self.shell.typed), b"echo one\recho two")
        self.shell.typed.clear()
        self.heard(b"\x1b[?2004hready", "ready")
        QTest.keyClick(self.view, Qt.Key.Key_Insert, SHIFT)
        self.assertEqual(bytes(self.shell.typed), PASTE_START + b"echo one\recho two" + PASTE_END)

    def test_it_says_when_the_shell_has_gone_and_listens_no_more(self):
        gone = []
        self.view.ended.connect(lambda: gone.append(True))
        self.shell.end()
        self.assertTrue(qt_support.wait_until(lambda: bool(gone)))
        self.assertEqual(gone, [True])
        self.assertIsNone(self.view.terminal)
        self.assertFalse(self.view._notifier.isEnabled())
        QTest.keyClicks(self.view, "late")                                    # and nothing typed afterwards goes anywhere
        self.assertEqual(bytes(self.shell.typed), b"")

    def test_it_draws_what_is_on_the_screen(self):
        self.heard(b"\x1b[1;32mgreen\x1b[0m \x1b[7mturned\x1b[0m \x1b[4;38;5;196munder\x1b[0m plain", "plain")
        picture = self.view.grab().toImage()
        colours = {picture.pixelColor(x, y).name() for x in range(0, picture.width(), 2) for y in range(0, 60, 2)}
        self.assertIn("#0a0c10", colours)                                     # its own dark ground
        self.assertIn("#d7dae0", colours)                                     # the turned-round cell's ground is the text colour
        self.assertGreater(len(colours), 6)                                   # and letters in more than one colour


@unittest.skipUnless(system_terminal.usable(), "this machine cannot make a terminal")
class TerminalViewWithARealShellTests(unittest.TestCase):
    def test_typing_a_command_shows_its_answer(self):
        pty = PtyTerminal(argv=["/bin/sh"], env={"PS1": "$ ", "ENV": ""})
        view = TerminalView(None, pty)
        view.resize(700, 300)
        view.show()
        self.addCleanup(view.deleteLater)
        self.addCleanup(pty.close)
        self.addCleanup(view.let_go)
        self.assertTrue(qt_support.wait_until(lambda: "$" in view.screen.text()[0]))
        QTest.keyClicks(view, "echo $((40 + 2)) columns $(stty size)")
        QTest.keyClick(view, Qt.Key.Key_Return)
        rows, cols = view.size_in_cells()
        self.assertTrue(qt_support.wait_until(lambda: f"42 columns {rows} {cols}" in view.screen.text()))
        gone = []
        view.ended.connect(lambda: gone.append(True))
        QTest.keyClicks(view, "exit")
        QTest.keyClick(view, Qt.Key.Key_Return)
        self.assertTrue(qt_support.wait_until(lambda: bool(gone)))


class MachineToolsTests(unittest.TestCase):
    def setUp(self):
        self.started: list[Scripted] = []
        self.journal: list[str] = []
        self.tools = MachineTools(start=self.start, usable=lambda: True, say=self.journal.append)

    def start(self) -> Scripted:
        self.started.append(Scripted())
        self.addCleanup(self.started[-1].end)
        return self.started[-1]

    def test_the_terminal_is_what_this_machine_has_and_the_recovery_tool_is_not(self):
        self.assertEqual(self.tools.available(), {"recovery": False, "developer": True})
        self.assertEqual(MachineTools(usable=lambda: False).available(), {"recovery": False, "developer": False})
        with self.assertRaises(RepairError):
            self.tools.open("recovery")
        self.assertEqual(self.started, [])

    def test_a_machine_with_no_terminal_refuses_to_open_one(self):
        tools = MachineTools(start=self.start, usable=lambda: False, say=self.journal.append)
        with self.assertRaises(RepairError):
            tools.open("developer")
        self.assertEqual(self.started, [])

    def test_there_is_one_terminal_at_a_time(self):
        first = self.tools.open("developer")
        self.assertIs(self.tools.open("developer"), first)
        self.assertEqual(len(self.started), 1)
        first.end()                                            # its shell was left
        second = self.tools.open("developer")
        self.assertIsNot(second, first)
        self.assertTrue(first.closed)

    def test_shutting_ends_it_and_says_so_where_the_machine_keeps_such_things(self):
        shell = self.tools.open("developer")
        self.tools.shut()
        self.assertTrue(shell.closed)
        self.tools.shut()                                      # again is nothing
        self.assertEqual(self.journal, ["a developer's terminal was opened", "the developer's terminal was closed"])

    def test_a_terminal_that_will_not_start_is_a_tool_that_would_not_open(self):
        def refuse():
            raise TerminalError("out of terminals")
        with self.assertRaisesRegex(RepairError, "out of terminals"):
            MachineTools(start=refuse, usable=lambda: True, say=self.journal.append).open("developer")
        self.assertEqual(self.journal, [])

    @unittest.skipUnless(system_terminal.usable(), "this machine cannot make a terminal")
    def test_the_real_one_is_a_shell_on_this_machine(self):
        self.assertIs(MachineTools()._start, PtyTerminal)
        tools = MachineTools(start=lambda: PtyTerminal(argv=["/bin/sh"], env={"ENV": ""}), say=self.journal.append)
        self.addCleanup(tools.shut)
        shell = tools.open("developer")
        self.assertIsInstance(shell, PtyTerminal)
        self.assertTrue(shell.alive())
        leader = shell._process.pid
        tools.shut()
        self.assertEqual(system_terminal._session(leader), [])


if __name__ == "__main__":
    unittest.main()

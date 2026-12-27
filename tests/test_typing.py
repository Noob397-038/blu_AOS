"""Typing beyond a layout: Bangla by sound (Avro) in any box, and English in password boxes."""

import ctypes.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import qt_support
from PyQt6.QtCore import QEvent, QPoint, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QApplication, QLineEdit, QPushButton, QVBoxLayout, QWidget

from browser_support import SurfaceCase
from bluaos import fonts
from bluaos.avro import Avro
from bluaos.keyboard import KeyboardService
from bluaos.setup import STEPS
from bluaos.shell.typing import ENGLISH_ONLY, Typing, _ask
from bluaos.shell.window import ShellWindow
from bluaos.stubs.controls import StubControlsSource
from bluaos.stubs.display import StubDisplaySource
from bluaos.stubs.keyboard import StubKeyboardSource
from bluaos.stubs.power import StubPowerSource

LEFT = Qt.MouseButton.LeftButton
KEYS = {" ": Qt.Key.Key_Space, "\n": Qt.Key.Key_Return, "\b": Qt.Key.Key_Backspace, "\x1b": Qt.Key.Key_Escape,
        "↓": Qt.Key.Key_Down, "↑": Qt.Key.Key_Up, "\t": Qt.Key.Key_Tab}
A_KEY, S_KEY = 38, 39             # where English has a and s (X keycodes)
PROBHAT_A = "া"                    # what Probhat has there


def box_has_the_keyboard(english_only: bool | None = None) -> bool:
    """Whether a box that takes text has the keyboard (and, if asked, whether it takes only English)."""
    from bluaos.shell.typing import _focus
    focus = _focus(QApplication.instance())
    if not _ask(focus, Qt.InputMethodQuery.ImEnabled):
        return False
    hints = _ask(focus, Qt.InputMethodQuery.ImHints) or 0
    return english_only is None or bool(hints & ENGLISH_ONLY) == english_only


def engine() -> Avro:
    """An engine of its own, with picks that go nowhere another test reads."""
    return Avro(choices=Path(tempfile.mkdtemp(prefix="bluaos-avro-")) / "avro.json")


def press(window, text: str) -> None:
    """Keys as the machine sends them: to the window, which hands them on to what has the keyboard."""
    for letter in text:
        if letter in KEYS:
            QTest.keyClick(window, KEYS[letter])
        else:
            QTest.keyClick(window, letter)


def probhat_key(window, keycode: int = A_KEY, text: str = PROBHAT_A) -> None:
    """A key as the X server sends it while Probhat is in use: the Bangla letter, and where the key is."""
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QApplication.sendEvent(window, QKeyEvent(kind, 0, Qt.KeyboardModifier.NoModifier, keycode, 0, 0, text))


class TypingCase(qt_support.ConfigTestCase):
    @classmethod
    def setUpClass(cls):
        fonts.load()
        cls.engine = engine()

    def setUp(self):
        super().setUp()
        self.machine = StubKeyboardSource()
        self.machine.english = {A_KEY: "aA", S_KEY: "sS"}
        self.keyboard = KeyboardService(self.machine)
        self.keyboard.start()
        self.typing = Typing(self.keyboard, self.engine)
        QApplication.instance().installEventFilter(self.typing)
        self.addCleanup(QApplication.instance().removeEventFilter, self.typing)
        self.addCleanup(self.typing.list.deleteLater)
        self.keyboard.choose("bd-avro")


class AvroInABoxTests(TypingCase):
    def setUp(self):
        super().setUp()
        self.window = QWidget()
        rows = QVBoxLayout(self.window)
        self.box, self.second, self.password = QLineEdit(), QLineEdit(), QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.button = QPushButton("OK")
        for widget in (self.box, self.second, self.password, self.button):
            rows.addWidget(widget)
        self.window.resize(500, 400)
        self.window.show()
        self.addCleanup(self.window.deleteLater)
        self.box.setFocus()
        qt_support.settle()
        self.keys = self.window.windowHandle()

    def test_ami_is_আমি(self):
        press(self.keys, "ami")
        self.assertEqual(self.box.text(), "")                       # still being typed: shown, not yet in the text
        self.assertEqual(self.typing.words[self.typing.chosen], "আমি")
        press(self.keys, " ")
        self.assertEqual(self.box.text(), "আমি ")
        press(self.keys, "amar sonar bangladesh.\n")
        self.assertEqual(self.box.text(), "আমি আমার সোনার বাংলাদেশ।")

    def test_the_list_shows_what_was_typed_and_the_words_beneath_the_word(self):
        press(self.keys, "bangla")
        shown = self.typing.list
        self.assertTrue(shown.isVisible())
        self.assertEqual(shown.typed, "bangla")
        self.assertIn("বাংলা", shown.words)
        self.assertIn("বাঙলা", shown.words)
        self.assertIs(shown.parentWidget(), self.window)
        box = self.box.geometry()
        self.assertGreaterEqual(shown.y(), box.top() + 10)          # beneath the line being typed in
        self.assertLess(shown.y(), box.bottom() + 20)
        self.assertLess(abs(shown.x() - box.left()), 30)            # where the word starts
        self.assertEqual(shown.focusPolicy(), Qt.FocusPolicy.NoFocus)
        press(self.keys, " ")
        self.assertFalse(shown.isVisible())

    def test_down_and_up_pick_another_word_and_enter_puts_it_in(self):
        press(self.keys, "bangla")
        first = self.typing.words[self.typing.chosen]
        press(self.keys, "↓")
        second = self.typing.words[self.typing.chosen]
        self.assertNotEqual(first, second)
        self.assertEqual(self.typing.list.chosen, self.typing.chosen)
        press(self.keys, "↓↑\n")
        self.assertEqual(self.box.text(), second)

    def test_backspace_takes_a_letter_off_and_then_the_text_s_own(self):
        press(self.keys, "x kh")
        press(self.keys, "\b")
        self.assertEqual(self.typing.typed, "k")
        press(self.keys, "\b")
        self.assertEqual((self.typing.typed, self.typing.list.isVisible()), ("", False))
        self.assertEqual(self.box.text(), "এক্স ")
        press(self.keys, "\b")
        self.assertEqual(self.box.text(), "এক্স")

    def test_escape_keeps_what_was_typed_in_english(self):
        press(self.keys, "ok\x1b")
        self.assertEqual(self.box.text(), "ok")
        self.assertFalse(self.typing.list.isVisible())

    def test_a_click_on_a_word_in_the_list_puts_that_one_in(self):
        press(self.keys, "kemon")
        words = list(self.typing.words)
        shown = self.typing.list
        QTest.mouseClick(shown, LEFT, pos=QPoint(20, 6 + 26 + 34 + 17))
        self.assertEqual(self.box.text(), words[1])

    def test_a_click_elsewhere_puts_the_word_in_first(self):
        press(self.keys, "ami")
        QTest.mouseClick(self.box, LEFT)
        self.assertEqual(self.box.text(), "আমি")
        self.assertEqual(self.typing.typed, "")

    def test_moving_to_another_box_puts_the_word_in_the_first(self):
        press(self.keys, "ami")
        self.second.setFocus()
        qt_support.settle()
        self.assertEqual((self.box.text(), self.second.text()), ("আমি", ""))
        press(self.keys, "tumi ")
        self.assertEqual(self.second.text(), "তুমি ")

    def test_shortcuts_still_work_and_put_the_word_in_first(self):
        press(self.keys, "ami")
        QTest.keyClick(self.keys, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.box.text(), "আমি")
        self.assertEqual(self.box.selectedText(), "আমি")

    def test_switching_to_english_puts_the_word_in_and_then_keys_are_english(self):
        press(self.keys, "ami")
        self.keyboard.choose("us")
        self.assertEqual(self.box.text(), "আমি")
        press(self.keys, " ami")
        self.assertEqual(self.box.text(), "আমি ami")
        self.assertFalse(self.typing.list.isVisible())

    def test_where_nothing_takes_text_the_keys_are_left_alone(self):
        self.button.setFocus()
        qt_support.settle()
        press(self.keys, "ami")
        self.assertEqual(self.typing.typed, "")
        self.assertFalse(self.typing.list.isVisible())

    def test_a_password_box_types_english_with_avro(self):
        self.password.setFocus()
        qt_support.settle()
        press(self.keys, "ami 123")
        self.assertEqual(self.password.text(), "ami 123")
        self.assertFalse(self.typing.list.isVisible())

    def test_a_password_box_types_english_with_probhat_and_other_boxes_type_probhat(self):
        self.keyboard.choose("bd-probhat")
        self.password.setFocus()
        qt_support.settle()
        probhat_key(self.keys)
        probhat_key(self.keys, S_KEY, "ি")
        self.assertEqual(self.password.text(), "as")
        self.box.setFocus()
        qt_support.settle()
        probhat_key(self.keys)
        self.assertEqual(self.box.text(), PROBHAT_A)

    def test_shift_and_caps_lock_type_capitals_in_a_password_box_with_probhat(self):
        self.keyboard.choose("bd-probhat")
        self.password.setFocus()
        qt_support.settle()
        QApplication.sendEvent(self.keys, QKeyEvent(QEvent.Type.KeyPress, 0, Qt.KeyboardModifier.ShiftModifier, A_KEY, 0, 0, "অ"))
        QApplication.sendEvent(self.keys, QKeyEvent(QEvent.Type.KeyPress, 0, Qt.KeyboardModifier.NoModifier, A_KEY, 0, 0x2, PROBHAT_A))
        self.assertEqual(self.password.text(), "AA")

    def test_an_engine_that_will_not_load_types_english_rather_than_nothing(self):
        QApplication.instance().removeEventFilter(self.typing)
        broken = Typing(self.keyboard, Avro(folder=Path(tempfile.mkdtemp()), choices=Path(tempfile.mkdtemp()) / "a.json"))
        QApplication.instance().installEventFilter(broken)
        self.addCleanup(QApplication.instance().removeEventFilter, broken)
        press(self.keys, "ami ami")
        self.assertTrue(broken.broken)
        self.assertEqual(self.box.text(), "ami ami")


class AvroInAWebPageTests(TypingCase):
    def setUp(self):
        super().setUp()
        self.view = QWebEngineView()
        self.view.resize(700, 300)
        self.view.setHtml("<input id=t><input id=p type=password><input id=e type=email><textarea id=a></textarea>")
        self.view.show()
        self.addCleanup(self.view.deleteLater)
        self.assertTrue(qt_support.wait_until(lambda: self.js("document.getElementById('a') !== null")))
        self.view.setFocus()
        self.keys = self.view.window().windowHandle()

    def js(self, code: str):
        return qt_support.eval_js(self.view.page(), code)

    def focus(self, element: str) -> None:
        self.js(f"document.getElementById('{element}').focus()")
        self.assertTrue(qt_support.wait_until(box_has_the_keyboard))

    def value(self, element: str) -> str:
        return self.js(f"document.getElementById('{element}').value")

    def test_bangla_by_sound_goes_into_a_web_page(self):
        self.focus("t")
        press(self.keys, "amar sonar bangladesh ")
        self.assertTrue(qt_support.wait_until(lambda: self.value("t") == "আমার সোনার বাংলাদেশ "), self.value("t"))
        self.focus("a")
        press(self.keys, "kemon acho")
        self.assertTrue(self.typing.list.isVisible())
        press(self.keys, "\n")
        self.assertTrue(qt_support.wait_until(lambda: self.value("a") == "কেমন আছ\n"), repr(self.value("a")))

    def test_the_word_being_typed_is_shown_in_the_page(self):
        self.focus("t")
        press(self.keys, "ami")
        self.assertTrue(qt_support.wait_until(lambda: self.value("t") == "আমি"))      # shown, underlined, as Avro's own

    def test_a_web_password_box_and_an_email_box_type_english(self):
        self.focus("p")
        press(self.keys, "ami")
        self.assertTrue(qt_support.wait_until(lambda: self.value("p") == "ami"), self.value("p"))
        self.focus("e")
        press(self.keys, "ami.bd")
        self.assertTrue(qt_support.wait_until(lambda: self.value("e") == "ami.bd"), self.value("e"))
        self.assertFalse(self.typing.list.isVisible())

    def test_a_word_left_when_the_page_moves_to_another_box_stays_where_it_was_typed(self):
        self.focus("t")
        press(self.keys, "ami")
        self.js("document.getElementById('p').focus()")              # the page's own doing, not a click or Tab
        qt_support.settle(150)
        press(self.keys, "x1")
        self.assertTrue(qt_support.wait_until(lambda: self.value("p") == "x1"), self.value("p"))
        self.assertEqual(self.value("t"), "আমি")
        self.focus("a")
        press(self.keys, "tumi")
        self.js("document.getElementById('t').focus()")
        qt_support.settle(150)
        press(self.keys, "ke ")
        self.assertTrue(qt_support.wait_until(lambda: self.value("t") == "আমিকে "), self.value("t"))
        self.assertEqual(self.value("a"), "তুমি")

    def test_a_web_password_box_types_english_with_probhat(self):
        self.keyboard.choose("bd-probhat")
        self.focus("p")
        probhat_key(self.keys)
        self.assertTrue(qt_support.wait_until(lambda: self.value("p") == "a"), self.value("p"))


class AvroInTheBrowserTests(SurfaceCase):
    """A web page in the Browser itself, signed in to the way a person would."""

    def setUp(self):
        super().setUp()
        fonts.load()
        self.machine = StubKeyboardSource()
        self.keyboard = KeyboardService(self.machine)
        self.keyboard.start()
        self.typing = Typing(self.keyboard, engine())
        QApplication.instance().installEventFilter(self.typing)
        self.addCleanup(QApplication.instance().removeEventFilter, self.typing)
        self.keyboard.choose("bd-avro")

    def test_a_name_in_bangla_and_the_password_in_english(self):
        self.load(self.web.url("/login"))
        view = self.surface._tabs[self.active()["id"]].view
        js = lambda code: qt_support.eval_js(view.page(), code)    # noqa: E731
        view.setFocus()
        keys = self.surface.window().windowHandle()
        js("document.getElementById('p').focus()")
        # A page just loaded drops the first keys it is sent (with or without Avro): wait until it takes them.
        self.keyboard.choose("us")
        self.assertTrue(qt_support.wait_until(lambda: (press(keys, "-"), js("document.getElementById('p').value"))[1] != ""))
        js("document.getElementById('p').value = ''")
        self.keyboard.choose("bd-avro")
        js("document.getElementById('u').focus()")
        self.assertTrue(qt_support.wait_until(lambda: box_has_the_keyboard(english_only=False)))
        press(keys, "rohim ")
        self.assertTrue(qt_support.wait_until(lambda: js("document.getElementById('u').value") == "রহিম "),
                        js("document.getElementById('u').value"))
        js("document.getElementById('p').focus()")
        self.assertTrue(qt_support.wait_until(lambda: box_has_the_keyboard(english_only=True)))
        press(keys, "pass123")
        self.assertTrue(qt_support.wait_until(lambda: js("document.getElementById('p').value") == "pass123"),
                        js("document.getElementById('p').value"))


class AvroInTheShellTests(qt_support.ConfigTestCase):
    """The shell: Avro in the Setup Wizard, which is the first thing ever typed in, and Super+Space to reach it."""

    def setUp(self):
        super().setUp()
        self.window = ShellWindow(power_source=StubPowerSource(), controls_source=StubControlsSource(),
                                  display_source=StubDisplaySource(), first_boot=True, avro=engine())
        self.window.resize(1280, 800)
        self.window.show()
        self.page = self.window.wizard.page()
        self.assertTrue(qt_support.wait_until(lambda: self.js("document.body?.dataset.ready === '1'")))

    def tearDown(self):
        self.window.windows.close_all()
        self.window._leaving = True
        self.window.close()
        super().tearDown()

    def js(self, code: str):
        return qt_support.eval_js(self.page, code)

    def goto(self, step: str) -> None:
        self.window.setup._index = self.window.setup._steps.index(step)
        self.js("refresh().then(() => 0)")
        self.assertTrue(qt_support.wait_until(lambda: self.js(f"document.getElementById('step').dataset.step === '{step}'")))

    def focus(self, element: str) -> None:
        self.window.wizard.setFocus()
        self.js(f"document.getElementById('{element}').focus()")
        self.assertTrue(qt_support.wait_until(box_has_the_keyboard))

    def value(self, element: str) -> str:
        return self.js(f"document.getElementById('{element}').value")

    def test_the_company_s_name_is_typed_in_bangla_after_super_space(self):
        self.assertIn("company", STEPS)
        self.goto("company")
        self.focus("company-name")
        keys = self.window.windowHandle()
        QTest.keyClick(keys, Qt.Key.Key_Space, Qt.KeyboardModifier.MetaModifier)
        self.assertEqual(self.window.keyboard.active().id, "bd-avro")
        self.assertEqual(self.window.topbar.layout_button.short, "বাং")
        press(keys, "amader dokan")
        self.assertTrue(qt_support.wait_until(lambda: self.value("company-name") == "আমাদের দোকান"), self.value("company-name"))
        press(keys, " ")
        self.assertFalse(self.window.typing.list.isVisible())
        self.assertIs(self.window.typing.list.parentWidget(), self.window)

    def test_the_owner_s_password_is_english_whatever_is_in_use(self):
        self.goto("owner")
        self.window.keyboard.choose("bd-avro")
        self.focus("owner-name")
        keys = self.window.windowHandle()
        press(keys, "rohim ")
        self.focus("owner-pass")
        press(keys, "rohim123")
        self.assertTrue(qt_support.wait_until(lambda: self.value("owner-pass") == "rohim123"), self.value("owner-pass"))
        self.assertTrue(qt_support.wait_until(lambda: self.value("owner-name") == "রহিম "), self.value("owner-name"))


XVNC = shutil.which("Xtigervnc") or shutil.which("Xvnc")
HERE = Path(__file__).resolve().parent


@unittest.skipUnless(XVNC and shutil.which("xkbcomp") and ctypes.util.find_library("Xtst"), "needs a VNC server, xkbcomp and libXtst")
class OnARealXServerTests(unittest.TestCase):
    """Real key presses through a real X server with no window manager, the way they arrive on the machine's own
    screen (tests/x_typing.py, on a private display of its own, never the one a person is watching)."""

    @classmethod
    def setUpClass(cls):
        number = next((n for n in range(60, 90) if not Path(f"/tmp/.X11-unix/X{n}").exists()
                       and not Path(f"/tmp/.X{n}-lock").exists()), None)
        if number is None:
            raise unittest.SkipTest("no free display number")
        cls.display = f":{number}"
        cls.server = subprocess.Popen([XVNC, cls.display, "-geometry", "1366x768", "-rfbport", str(5900 + number),
                                       "-localhost", "yes", "-SecurityTypes", "None"],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not qt_support.wait_until(lambda: Path(f"/tmp/.X11-unix/X{number}").exists(), 10000):
            cls.server.kill()
            raise unittest.SkipTest("the VNC server did not come up")

    @classmethod
    def tearDownClass(cls):
        cls.server.terminate()
        try:
            cls.server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            cls.server.kill()

    def run_typing(self, what: str) -> dict:
        done = subprocess.run([sys.executable, str(HERE / "x_typing.py"), what], capture_output=True, text=True,
                              timeout=240, env={**os.environ, "DISPLAY": self.display, "QT_QPA_PLATFORM": "xcb",
                                                "vblank_mode": "0"})   # a VNC server seen by nobody shows a frame a second
        line = next((l for l in done.stdout.splitlines() if l.startswith("SEEN ")), None)
        self.assertIsNotNone(line, done.stderr[-2000:])
        return json.loads(line[5:])

    def test_qts_own_boxes_in_a_window_qt_does_not_count_as_active(self):
        seen = self.run_typing("boxes")
        self.assertFalse(seen["active"])                   # the way keys arrive with no window manager
        self.assertEqual(seen["avro"], "আমি বাংলাদেশের ")
        self.assertEqual(seen["avro password"], "Ami12")
        self.assertEqual(seen["group"], 1)                 # Probhat is the keyboard's own second group
        self.assertEqual(seen["probhat password"], "asDf1")
        self.assertEqual(seen["probhat"], "াস")

    def test_the_shell_takes_the_keyboard_and_types_bangla_in_the_setup_wizard(self):
        seen = self.run_typing("shell")
        self.assertTrue(seen["active"])                    # it asked for the keyboard itself
        self.assertEqual(seen["after super space"], "bd-avro")
        self.assertEqual(seen["company"], "আমাদের দোকান ")
        self.assertEqual(seen["avro password"], "Rohim123")
        self.assertEqual(seen["probhat password"], "asdf")
        self.assertEqual(seen["probhat name"], "াস")


if __name__ == "__main__":
    unittest.main()

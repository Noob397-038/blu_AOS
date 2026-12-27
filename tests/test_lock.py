"""Locking: the rule (bluaos/lock.py), the screen that asks (bluaos/shell/lock.py), and knowing when the
machine has slept (bluaos/shell/sleep_watch.py)."""

import unittest

import qt_support
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QPushButton, QWidget

from bluaos import i18n, lock, theme
from bluaos.lock import LockService
from bluaos.shell.lock import LockScreen
from bluaos.shell.sleep_watch import GAP, SleepWatch

PASSWORD = "correct horse battery"


class Owner:
    """Keeps a device password the way a setup source does: it says yes or no, and nothing else."""

    def __init__(self, passphrase: str | None = PASSWORD):
        self.passphrase = passphrase
        self.asked: list[str] = []

    def has_owner(self) -> bool:
        return self.passphrase is not None

    def check_owner(self, passphrase: str) -> bool:
        self.asked.append(passphrase)
        return passphrase == self.passphrase


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class LockServiceTests(unittest.TestCase):
    def setUp(self):
        self.owner, self.clock = Owner(), Clock()
        self.service = LockService(self.owner, self.clock)

    def test_it_starts_open_and_locks_when_asked(self):
        self.assertFalse(self.service.locked)
        self.assertTrue(self.service.lock())
        self.assertTrue(self.service.locked)

    def test_only_the_device_password_opens_it(self):
        self.service.lock()
        self.assertEqual(self.service.unlock("not it"), {"ok": False, "error": "wrong_password", "left": 4})
        self.assertTrue(self.service.locked)
        self.assertEqual(self.service.unlock(PASSWORD), {"ok": True})
        self.assertFalse(self.service.locked)

    def test_nothing_typed_is_not_a_try(self):
        self.service.lock()
        self.assertEqual(self.service.unlock(""), {"ok": False, "error": "empty"})
        self.assertEqual(self.owner.asked, [])

    def test_a_machine_with_no_owner_yet_is_not_locked(self):
        service = LockService(Owner(None))
        self.assertFalse(service.available())
        self.assertFalse(service.lock())            # a lock nobody could open would be worse than none
        self.assertFalse(service.locked)

    def test_a_source_that_cannot_say_has_nothing_to_lock_with(self):
        self.assertFalse(LockService(object()).lock())

    def test_guessing_is_slowed_down_and_more_each_time(self):
        self.service.lock()
        for _ in range(lock.FREE_TRIES - 1):
            self.assertEqual(self.service.unlock("guess")["error"], "wrong_password")
        self.assertEqual(self.service.unlock("guess"), {"ok": False, "error": "wait", "seconds": 30})
        self.assertEqual(self.service.unlock(PASSWORD), {"ok": False, "error": "wait", "seconds": 30})   # even the right one waits
        self.assertEqual(len(self.owner.asked), lock.FREE_TRIES)                                         # and is not even looked at
        self.clock.now += 30
        self.assertEqual(self.service.unlock("guess"), {"ok": False, "error": "wait", "seconds": 60})
        self.clock.now += 60
        self.assertEqual(self.service.unlock("guess")["seconds"], 120)
        for _ in range(6):
            self.clock.now += lock.LONGEST_WAIT
            self.assertLessEqual(self.service.unlock("guess")["seconds"], lock.LONGEST_WAIT)

    def test_the_right_password_after_the_wait_opens_it_and_the_count_starts_again(self):
        self.service.lock()
        for _ in range(lock.FREE_TRIES):
            self.service.unlock("guess")
        self.clock.now += 31
        self.assertEqual(self.service.unlock(PASSWORD), {"ok": True})
        self.service.lock()
        self.assertEqual(self.service.unlock("guess"), {"ok": False, "error": "wrong_password", "left": 4})

    def test_whoever_listens_is_told_when_it_locks_and_unlocks(self):
        heard = []
        self.service.subscribe(lambda: heard.append(self.service.locked))
        self.service.lock()
        self.service.lock()                          # locked already: nothing new to tell
        self.service.unlock("wrong")
        self.service.unlock(PASSWORD)
        self.assertEqual(heard, [True, False])

    def test_unlocking_what_is_not_locked_is_nothing(self):
        self.assertEqual(self.service.unlock(""), {"ok": True})

    def test_every_word_it_needs_is_in_both_languages(self):
        for key in ("title", "hint", "password", "unlock", "wrong", "wait"):
            for language in i18n.LANGUAGES:
                self.assertIn(language, i18n.STRINGS[f"lock.{key}"], key)


class LockScreenTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.shell = QWidget()
        self.shell.resize(1200, 800)
        self.beneath = QPushButton("Open the safe", self.shell)      # something of the shell's, under the lock
        self.beneath.setGeometry(500, 380, 200, 40)
        self.pressed = []
        self.beneath.clicked.connect(lambda: self.pressed.append(True))
        self.owner, self.clock = Owner(), Clock()
        self.service = LockService(self.owner, self.clock)
        self.screen = LockScreen(self.shell, self.service)
        self.screen.set_owner("Ayesha")
        self.shell.show()
        qt_support.settle()

    def tearDown(self):
        self.shell.close()
        super().tearDown()

    def type(self, text: str) -> None:
        QTest.keyClicks(self.screen.field, text)
        QTest.keyClick(self.screen.field, Qt.Key.Key_Return)
        qt_support.settle()

    def test_it_is_not_there_until_the_machine_is_locked(self):
        self.assertFalse(self.screen.isVisible())
        self.assertTrue(self.screen.engage())
        self.assertTrue(self.screen.isVisible() and self.screen.is_locked())
        self.assertEqual(self.screen.geometry(), self.shell.rect())

    def test_it_covers_everything_and_nothing_shows_through(self):
        self.screen.engage()
        qt_support.settle()
        picture = self.shell.grab().toImage()
        alone = self.screen.grab().toImage()                 # the locked screen by itself: the shell must add nothing
        for x, y in ((5, 5), (520, 384), (self.shell.width() - 5, self.shell.height() - 5)):
            self.assertEqual(QColor(picture.pixel(x, y)).alpha(), 255)
            self.assertEqual(QColor(picture.pixel(x, y)).name(), QColor(alone.pixel(x, y)).name(), (x, y))
        self.assertLess(QColor(picture.pixel(5, 5)).lightness(), 30)           # the design's dark, not the shell
        self.assertIs(self.shell.childAt(600, 400), self.screen)

    def test_a_click_or_a_key_reaches_nothing_beneath_it(self):
        self.screen.engage()
        QTest.mouseClick(self.shell.childAt(600, 400), Qt.MouseButton.LeftButton, pos=self.beneath.geometry().center())
        QTest.keyClick(self.screen, Qt.Key.Key_Space)
        QTest.keyClick(self.screen, Qt.Key.Key_Escape)
        self.assertEqual(self.pressed, [])
        self.assertTrue(self.screen.is_locked())

    def test_the_keyboard_stays_with_the_password_field(self):
        self.screen.engage()
        qt_support.settle()
        self.assertTrue(self.screen.field.hasFocus())
        self.beneath.setFocus()                      # something beneath asks for it
        qt_support.settle(60)
        self.assertTrue(self.screen.field.hasFocus())

    def test_it_says_plainly_that_it_is_locked_and_whose_it_is(self):
        self.screen.engage()
        self.assertEqual(self.screen.accessibleName(), "Locked")
        self.assertEqual(self.screen.owner, "Ayesha")
        self.assertEqual(self.screen.field.placeholderText(), "Device password")
        self.assertEqual(self.screen.button.text(), "Unlock")
        self.assertEqual(self.screen.field.echoMode(), self.screen.field.EchoMode.Password)      # what is typed is not shown

    def test_the_device_password_opens_it(self):
        opened = []
        self.screen.unlocked.connect(lambda: opened.append(True))
        self.screen.engage()
        self.type(PASSWORD)
        self.assertEqual(opened, [True])
        self.assertFalse(self.screen.isVisible())
        self.assertFalse(self.service.locked)
        QTest.mouseClick(self.beneath, Qt.MouseButton.LeftButton)
        self.assertEqual(self.pressed, [True])       # the shell is the shell's again

    def test_a_wrong_one_says_so_and_what_was_typed_is_gone(self):
        self.screen.engage()
        self.type("not the password")
        self.assertTrue(self.screen.is_locked())
        self.assertEqual(self.screen.message, "That password didn't match.")
        self.assertEqual(self.screen.field.text(), "")

    def test_the_button_does_what_enter_does(self):
        self.screen.engage()
        QTest.keyClicks(self.screen.field, PASSWORD)
        QTest.mouseClick(self.screen.button, Qt.MouseButton.LeftButton)
        self.assertFalse(self.screen.is_locked())

    def test_after_too_many_tries_it_says_how_long_to_wait_and_takes_none_meanwhile(self):
        self.screen.engage()
        for _ in range(lock.FREE_TRIES):
            self.type("guess")
        self.assertEqual(self.screen.message, "Too many tries. Try again in 30 s.")
        self.assertFalse(self.screen.field.isEnabled())
        self.clock.now += 12
        self.screen._second()
        self.assertEqual(self.screen.message, "Too many tries. Try again in 18 s.")
        self.clock.now += 19
        self.screen._second()
        self.assertTrue(self.screen.field.isEnabled())
        self.type(PASSWORD)
        self.assertFalse(self.screen.is_locked())

    def test_with_no_device_password_there_is_nothing_to_show(self):
        screen = LockScreen(self.shell, LockService(Owner(None)))
        self.assertFalse(screen.engage())
        self.assertFalse(screen.isVisible())

    def test_it_follows_the_shell_when_the_screen_changes_size(self):
        self.screen.engage()
        self.shell.resize(1000, 700)
        qt_support.settle()
        self.assertEqual(self.screen.geometry(), self.shell.rect())

    def test_it_speaks_the_shells_language(self):
        self.screen.set_language("bn")
        self.screen.engage()
        self.assertEqual(self.screen.button.text(), i18n.tr("lock.unlock", "bn"))
        self.type("guess")
        self.assertEqual(self.screen.message, i18n.tr("lock.wrong", "bn"))


class SleepWatchTests(unittest.TestCase):
    """The clocks: one of them keeps counting through a sleep and the other does not."""

    def setUp(self):
        self.awake, self.always = Clock(), Clock()
        self.watch = SleepWatch(bus=False, awake=self.awake, always=self.always, interval_ms=0)
        self.woke = []
        self.watch.woke.connect(lambda: self.woke.append(True))

    def tick(self, seconds: float, asleep: float = 0.0) -> None:
        self.awake.now += seconds
        self.always.now += seconds + asleep
        self.watch.check()

    def test_time_passing_while_awake_is_not_a_sleep(self):
        for _ in range(5):
            self.tick(1.0)
        self.tick(600.0)                              # even a long stall of the shell itself
        self.assertEqual(self.woke, [])

    def test_a_jump_between_the_clocks_is_a_sleep_that_has_ended(self):
        self.tick(1.0)
        self.tick(1.0, asleep=3600.0)
        self.assertEqual(self.woke, [True])
        self.tick(1.0)                                # and it is said once
        self.assertEqual(self.woke, [True])

    def test_a_hiccup_is_not_a_sleep(self):
        self.tick(1.0, asleep=GAP / 2)
        self.assertEqual(self.woke, [])

    def test_what_logind_says_is_passed_on_and_not_said_again_by_the_clocks(self):
        going = []
        self.watch.sleeping.connect(lambda: going.append(True))
        self.watch._prepare(True)
        self.assertEqual((going, self.woke), ([True], []))
        self.awake.now += 1
        self.always.now += 7200
        self.watch._prepare(False)
        self.assertEqual(self.woke, [True])
        self.tick(1.0)
        self.assertEqual(self.woke, [True])

    def test_without_a_bus_it_holds_nothing_and_still_works(self):
        self.assertFalse(self.watch.listening())
        self.assertIsNone(self.watch._held)
        self.watch.close()


if __name__ == "__main__":
    unittest.main()

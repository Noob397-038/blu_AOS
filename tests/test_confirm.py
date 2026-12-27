"""The question the shell puts over everything before it does something that cannot be taken back."""

import unittest

import qt_support
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QWidget

from bluaos.shell.confirm import ConfirmDialog

LEFT = Qt.MouseButton.LeftButton


class ConfirmDialogTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.shell = QWidget()
        self.shell.resize(1200, 800)
        self.dialog = ConfirmDialog(self.shell)
        self.yes, self.no = [], []
        self.dialog.confirmed.connect(self.yes.append)
        self.dialog.cancelled.connect(self.no.append)
        self.shell.show()

    def tearDown(self):
        self.shell.close()
        super().tearDown()

    def ask(self, subject="reboot"):
        self.dialog.ask(subject, "reboot", "Reboot this device?", "Everything will stop, then start again.",
                        confirm="Reboot", cancel="Cancel", danger=True)

    def gone(self) -> bool:
        return qt_support.wait_until(lambda: not self.dialog.isVisible(), 2000)

    def test_it_is_not_there_until_something_is_asked(self):
        self.assertFalse(self.dialog.isVisible())
        self.assertFalse(self.dialog.is_open())

    def test_asking_covers_the_shell_with_the_question_and_two_answers(self):
        self.ask()
        self.assertTrue(self.dialog.is_open())
        self.assertEqual(self.dialog.geometry(), self.shell.rect())
        self.assertEqual((self.dialog.title, self.dialog.body), ("Reboot this device?", "Everything will stop, then start again."))
        self.assertEqual((self.dialog.cancel_button.text(), self.dialog.confirm_button.text()), ("Cancel", "Reboot"))
        self.assertTrue(self.dialog.cancel_button.isVisible() and self.dialog.confirm_button.isVisible())
        self.assertEqual((self.yes, self.no), ([], []))

    def test_the_card_is_in_the_middle_with_both_buttons_inside_it(self):
        self.ask()
        self.assertTrue(qt_support.wait_until(lambda: self.dialog._shown == 1.0))
        card = self.dialog.card()
        self.assertAlmostEqual(card.center().x(), 600, delta=1)
        self.assertAlmostEqual(card.center().y(), 400, delta=1)
        for button in (self.dialog.cancel_button, self.dialog.confirm_button):
            self.assertTrue(card.toRect().contains(button.geometry()), button.text())
        self.assertLess(self.dialog.cancel_button.geometry().right(), self.dialog.confirm_button.geometry().left())

    def test_the_safe_answer_has_the_keyboard(self):
        self.ask()
        self.assertIs(self.shell.focusWidget(), self.dialog.cancel_button)   # where a key goes in this window

    def test_yes_says_which_thing_was_agreed_to_once(self):
        self.ask("power_off")
        QTest.mouseClick(self.dialog.confirm_button, LEFT)
        self.assertEqual((self.yes, self.no), (["power_off"], []))
        self.assertFalse(self.dialog.is_open())
        QTest.mouseClick(self.dialog.confirm_button, LEFT)      # it is on its way out: a second click is nothing
        self.assertEqual(self.yes, ["power_off"])
        self.assertTrue(self.gone())

    def test_cancel_says_no(self):
        self.ask()
        QTest.mouseClick(self.dialog.cancel_button, LEFT)
        self.assertEqual((self.yes, self.no), ([], ["reboot"]))
        self.assertTrue(self.gone())

    def test_escape_is_no(self):
        self.ask()
        QTest.keyClick(self.dialog, Qt.Key.Key_Escape)
        self.assertEqual((self.yes, self.no), ([], ["reboot"]))

    def test_enter_does_not_agree_by_accident(self):
        self.ask()
        QTest.keyClick(self.dialog.cancel_button, Qt.Key.Key_Return)
        QTest.keyClick(self.dialog, Qt.Key.Key_Return)
        self.assertEqual(self.yes, [])

    def test_a_click_on_the_dimmed_screen_is_no_and_reaches_nothing_beneath(self):
        beneath = []
        self.shell.mousePressEvent = lambda event: beneath.append(1)
        self.ask()
        QTest.mouseClick(self.dialog, LEFT, pos=QPoint(20, 20))
        self.assertEqual((self.yes, self.no, beneath), ([], ["reboot"], []))

    def test_a_click_on_the_card_itself_is_not_an_answer(self):
        self.ask()
        QTest.mouseClick(self.dialog, LEFT, pos=self.dialog.card().center().toPoint() - QPoint(0, 40))
        self.assertEqual((self.yes, self.no), ([], []))
        self.assertTrue(self.dialog.is_open())

    def test_telling_has_one_button_and_nothing_to_agree_to(self):
        self.dialog.tell("warning", "That didn't work", "The device could not do that.", "OK")
        self.assertTrue(self.dialog.is_open())
        self.assertTrue(self.dialog.confirm_button.isHidden())
        self.assertEqual(self.dialog.cancel_button.text(), "OK")
        self.dialog.confirm()
        self.assertEqual(self.yes, [])
        QTest.mouseClick(self.dialog.cancel_button, LEFT)
        self.assertTrue(self.gone())

    def test_asking_again_after_telling_has_both_buttons_back(self):
        self.dialog.tell("warning", "x", "y", "OK")
        self.ask()
        self.assertFalse(self.dialog.confirm_button.isHidden())
        self.assertGreater(self.dialog.confirm_button.width(), 100)

    def test_it_follows_the_shell_as_it_changes_size(self):
        self.ask()
        self.shell.resize(900, 600)
        qt_support.settle()
        self.assertEqual(self.dialog.geometry(), self.shell.rect())
        self.assertAlmostEqual(self.dialog.card().center().x(), 450, delta=1)


if __name__ == "__main__":
    unittest.main()

"""The scrolling pane the two side panels are, and the flyout the shell's panels and menus are."""

import unittest

import qt_support
from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PyQt6.QtGui import QEnterEvent, QImage, QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QVBoxLayout, QWidget

from bluaos.shell import flyout, scroll
from bluaos.shell.flyout import Flyout, MenuFlyout, MenuItem
from bluaos.shell.scroll import ScrollPane


def pointer(widget: QWidget, inside: bool) -> None:
    """Tell a widget the pointer came over it, or left."""
    where = QPointF(10, 10)
    event = QEnterEvent(where, where, QPointF(widget.mapToGlobal(where.toPoint()))) if inside else QEvent(QEvent.Type.Leave)
    QApplication.sendEvent(widget, event)


def wheel(widget: QWidget, notches: float) -> None:
    where = QPointF(widget.width() / 2, widget.height() / 2)
    event = QWheelEvent(where, QPointF(widget.mapToGlobal(where.toPoint())), QPoint(0, 0), QPoint(0, int(120 * notches)),
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(widget, event)


class ScrollPaneTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.content = QWidget()
        self.content.setMinimumHeight(900)
        self.pane = ScrollPane(self.content)
        self.pane.resize(200, 300)
        self.pane.show()
        qt_support.settle()

    def tearDown(self):
        self.pane.close()
        super().tearDown()

    def test_an_event_that_arrives_while_the_pane_is_being_taken_apart_is_not_an_error(self):
        del self.pane.__dict__["content"]            # what is left of it then: the widget, with nothing it named
        try:
            self.assertFalse(self.pane.eventFilter(self.content, QEvent(QEvent.Type.LayoutRequest)))
        finally:
            self.pane.content = self.content

    def test_content_taller_than_the_pane_can_be_scrolled_to_its_end_and_no_further(self):
        self.assertTrue(self.pane.overflows())
        self.assertEqual(self.pane.max_offset(), 600)
        self.pane.scroll_to(250, now=True)
        self.assertEqual((self.pane.offset(), self.content.y()), (250, -250))
        self.pane.scroll_to(5000, now=True)
        self.assertEqual(self.pane.offset(), 600)
        self.pane.scroll_to(-40, now=True)
        self.assertEqual(self.pane.offset(), 0)

    def test_the_content_is_as_wide_as_the_pane(self):
        self.assertEqual(self.content.width(), 200)
        self.pane.resize(260, 300)
        qt_support.settle()
        self.assertEqual(self.content.width(), 260)

    def test_the_wheel_scrolls_and_glides_there(self):
        wheel(self.pane, -2)                                            # two notches down
        self.assertEqual(self.pane.offset(), 0)                         # it has not jumped
        self.assertTrue(qt_support.wait_until(lambda: self.pane.offset() == 2 * scroll.WHEEL_STEP, 1500))
        wheel(self.pane, 1)
        self.assertTrue(qt_support.wait_until(lambda: self.pane.offset() == scroll.WHEEL_STEP, 1500))

    def test_content_that_fits_fills_the_pane_and_does_not_scroll(self):
        self.content.setMinimumHeight(120)
        self.pane.refit()
        self.assertFalse(self.pane.overflows())
        self.assertEqual(self.content.height(), 300)                    # stretched to the pane, to share the room out
        self.assertFalse(self.pane.bar().isVisible())
        wheel(self.pane, -3)
        qt_support.settle(250)
        self.assertEqual(self.pane.offset(), 0)

    def test_it_follows_what_a_layout_inside_needs(self):
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        for _ in range(4):
            card = QWidget()
            card.setMinimumHeight(100)
            column.addWidget(card, 1)
        pane = ScrollPane(holder)
        pane.resize(200, 300)
        pane.show()
        qt_support.settle()
        self.assertEqual(pane.content_height(), 430)                    # four of 100 and three gaps
        self.assertTrue(pane.overflows())
        pane.resize(200, 600)
        qt_support.settle()
        self.assertFalse(pane.overflows())
        self.assertEqual(holder.height(), 600)
        pane.close()

    def test_growing_the_pane_pulls_the_content_back_into_view(self):
        self.pane.scroll_to(600, now=True)
        self.pane.resize(200, 700)
        qt_support.settle()
        self.assertEqual(self.pane.offset(), 200)                       # as far as there now is to scroll

    def test_ensure_visible_scrolls_only_as_far_as_it_must(self):
        self.pane.ensure_visible(100, 200)
        qt_support.settle(250)
        self.assertEqual(self.pane.offset(), 0)                         # already in view
        self.pane.ensure_visible(700, 800)
        self.assertTrue(qt_support.wait_until(lambda: self.pane.offset() == 500, 1500))

    def test_the_bar_is_thin_and_shows_only_under_the_pointer_or_while_moving(self):
        bar = self.pane.bar()
        pointer(self.pane, False)                                       # the pointer is somewhere else
        self.assertTrue(qt_support.wait_until(lambda: bar.strength() == 0.0, 1500))
        self.assertTrue(bar.isVisible())                                # there is something to scroll...
        self.assertLessEqual(bar.width(), 12)
        self.assertLessEqual(bar.thumb().width(), 6)                    # ...but nothing is drawn until it is wanted
        image = QImage(bar.size(), QImage.Format.Format_ARGB32)
        image.fill(0)
        bar.render(image, flags=QWidget.RenderFlag.DrawChildren)        # what it paints itself, no backdrop
        self.assertFalse(any(bytes(image.constBits().asarray(image.width() * image.height() * 4))))
        pointer(self.pane, True)                                        # the pointer comes over the pane
        self.assertTrue(qt_support.wait_until(lambda: bar.strength() > 0.9, 1500))
        pointer(self.pane, False)
        self.assertTrue(qt_support.wait_until(lambda: bar.strength() < 0.05, 1500))

    def test_the_bar_shows_while_the_pane_moves_even_with_the_pointer_elsewhere(self):
        pointer(self.pane, False)
        self.pane.scroll_to(200, now=True)
        self.assertTrue(qt_support.wait_until(lambda: self.pane.bar().strength() > 0.9, 1500))

    def test_the_thumb_says_where_the_pane_is_and_how_much_there_is(self):
        bar = self.pane.bar()
        top = bar.thumb()
        self.assertAlmostEqual(top.height() / (bar.height() - 8), 300 / 900, delta=0.02)
        self.pane.scroll_to(600, now=True)
        self.assertGreater(bar.thumb().top(), top.top())
        self.assertAlmostEqual(bar.thumb().bottom(), bar.height() - 4, delta=1.5)

    def test_dragging_the_thumb_scrolls(self):
        bar = self.pane.bar()
        grab = bar.thumb().center().toPoint()
        QTest.mousePress(bar, Qt.MouseButton.LeftButton, pos=grab)
        QTest.mouseMove(bar, QPoint(grab.x(), grab.y() + 60))
        QTest.mouseRelease(bar, Qt.MouseButton.LeftButton, pos=QPoint(grab.x(), grab.y() + 60))
        self.assertGreater(self.pane.offset(), 150)

    def test_the_two_side_panels_scroll_separately(self):
        other = QWidget()
        other.setMinimumHeight(900)
        second = ScrollPane(other)
        second.resize(200, 300)
        second.show()
        self.pane.scroll_to(300, now=True)
        self.assertEqual(second.offset(), 0)
        second.close()


class FlyoutTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.shell = QWidget()
        self.shell.resize(900, 600)
        self.anchor = QWidget(self.shell)
        self.anchor.setGeometry(40, 10, 80, 30)
        self.shell.show()
        self.panel = Flyout(self.shell, animate=False)
        self.panel.anchor = self.anchor
        self.panel.set_panel_size(300, 200)
        qt_support.settle()

    def tearDown(self):
        self.panel.close_flyout(now=True)
        self.shell.close()
        super().tearDown()

    def panel_rect(self) -> QRect:
        return QRect(self.panel.mapTo(self.shell, self.panel.panel_rect().topLeft()), self.panel.panel_rect().size())

    def test_it_opens_under_what_it_was_opened_from(self):
        self.panel.place(self.anchor.geometry(), align="left")
        self.panel.open()
        self.assertTrue(self.panel.is_open() and self.panel.isVisible())
        rect = self.panel_rect()
        self.assertEqual(rect.left(), 40)
        self.assertGreater(rect.top(), self.anchor.geometry().bottom())
        self.assertEqual(rect.size().width(), 300)

    def test_right_aligned_it_lines_up_with_the_right_edge(self):
        self.anchor.setGeometry(800, 10, 60, 30)
        self.panel.place(self.anchor.geometry(), align="right")
        self.assertEqual(self.panel_rect().right(), self.anchor.geometry().right())

    def test_it_never_leaves_the_shell(self):
        self.panel.place(QRect(880, 580, 10, 10), align="left")
        rect = self.panel_rect()
        self.assertLessEqual(rect.right(), self.shell.width() - flyout.EDGE)
        self.assertLessEqual(rect.bottom(), self.shell.height() - flyout.EDGE)
        self.panel.place(QRect(-50, 0, 10, 10), align="left")
        self.assertGreaterEqual(self.panel_rect().left(), flyout.EDGE)

    def test_a_click_elsewhere_closes_it(self):
        self.panel.place(self.anchor.geometry())
        self.panel.open()
        seen = []
        self.panel.closed.connect(lambda: seen.append(1))
        QTest.mouseClick(self.shell, Qt.MouseButton.LeftButton, pos=QPoint(700, 500))
        self.assertFalse(self.panel.is_open())
        self.assertFalse(self.panel.isVisible())
        self.assertEqual(seen, [1])

    def test_a_click_inside_it_does_not(self):
        self.panel.place(self.anchor.geometry())
        self.panel.open()
        QTest.mouseClick(self.panel.body, Qt.MouseButton.LeftButton, pos=QPoint(30, 30))
        self.assertTrue(self.panel.is_open())

    def test_a_click_on_what_it_was_opened_from_is_left_to_that(self):
        self.panel.place(self.anchor.geometry())
        self.panel.open()
        QTest.mouseClick(self.anchor, Qt.MouseButton.LeftButton)
        self.assertTrue(self.panel.is_open())            # the anchor toggles it itself; it must not close and reopen

    def test_escape_closes_it(self):
        self.panel.place(self.anchor.geometry())
        self.panel.open()
        QTest.keyClick(self.panel, Qt.Key.Key_Escape)
        self.assertFalse(self.panel.is_open())

    def test_the_keyboard_goes_back_to_whatever_had_it(self):
        from PyQt6.QtWidgets import QLineEdit
        field = QLineEdit(self.shell)
        field.setGeometry(400, 300, 200, 30)
        field.show()
        field.setFocus()
        self.shell.activateWindow()
        qt_support.settle()
        self.panel.place(self.anchor.geometry())
        self.panel.open()
        self.assertIs(self.shell.focusWidget(), self.panel)             # Escape reaches the panel
        self.panel.close_flyout()
        self.assertIs(self.shell.focusWidget(), field)

    def test_opening_and_closing_are_announced_once_each(self):
        seen = []
        self.panel.opened.connect(lambda: seen.append("open"))
        self.panel.closed.connect(lambda: seen.append("closed"))
        self.panel.open()
        self.panel.open()
        self.panel.close_flyout()
        self.panel.close_flyout()
        self.assertEqual(seen, ["open", "closed"])

    def test_its_middle_is_solid_so_nothing_behind_is_drawn_for_it(self):
        self.assertTrue(self.panel.body.autoFillBackground())
        self.assertTrue(self.panel.panel_rect().contains(self.panel.body.geometry()))

    def test_it_comes_and_goes_with_movement_when_animated(self):
        moving = Flyout(self.shell, animate=True)
        moving.set_panel_size(200, 120)
        moving.place(self.anchor.geometry())
        home = moving.pos()
        moving.open()
        self.assertTrue(moving.isVisible())
        self.assertLess(moving.pos().y(), home.y())                      # it starts a little above...
        self.assertTrue(qt_support.wait_until(lambda: moving.pos() == home, 1500))   # ...and settles
        moving.close_flyout()
        self.assertTrue(qt_support.wait_until(lambda: not moving.isVisible(), 1500))


class MenuTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.shell = QWidget()
        self.shell.resize(600, 400)
        self.shell.show()
        self.menu = MenuFlyout(self.shell, animate=False)
        self.menu.set_items([MenuItem("a", "Apples", "check"), MenuItem("b", "Bananas", "", True), MenuItem("c", "Cherries")], "Fruit")
        self.menu.place(QRect(20, 20, 30, 30))
        self.menu.open()
        qt_support.settle()

    def tearDown(self):
        self.menu.close_flyout(now=True)
        self.shell.close()
        super().tearDown()

    def test_it_lists_what_it_was_given_and_ticks_the_one_in_force(self):
        self.assertEqual(self.menu.labels(), ["Apples", "Bananas", "Cherries"])
        self.assertEqual(self.menu.checked(), "b")
        self.assertEqual(self.menu.caption.text, "Fruit")

    def test_choosing_announces_it_and_closes(self):
        seen = []
        self.menu.chosen.connect(seen.append)
        QTest.mouseClick(self.menu.rows[2], Qt.MouseButton.LeftButton)
        self.assertEqual(seen, ["c"])
        self.assertFalse(self.menu.is_open())

    def test_rows_fit_inside_the_panel(self):
        for row in self.menu.rows:
            self.assertTrue(self.menu.body.rect().contains(row.geometry()), row.item.label)

    def test_it_is_wide_enough_for_its_longest_line(self):
        narrow = self.menu.panel_rect().width()
        self.menu.set_items([MenuItem("x", "A considerably longer thing to choose from this menu")])
        self.assertGreater(self.menu.panel_rect().width(), narrow)

    def test_new_items_replace_the_old(self):
        self.menu.set_items([MenuItem("z", "Zebra", "", True)])
        self.assertEqual(self.menu.labels(), ["Zebra"])
        self.assertEqual(self.menu.checked(), "z")


if __name__ == "__main__":
    unittest.main()

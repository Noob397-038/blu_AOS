"""The repair screen: where the two secrets are given, and what a repair session then shows.

It covers the whole shell, like the locked screen, and can be reached from it: a machine whose owner
cannot get in is exactly the machine that needs repairing. It asks for both secrets at once, the
customer's device security key and our developer's repair code, and says nothing about either if
they do not open it. Opened, it shows the session: how long it has, and the two tools it reaches.
One of them is the developer's session, a terminal (bluaos/shell/terminal.py), which takes the whole
screen while it is open and is ended with the session. Leaving the screen leaves whatever was beneath
as it was: a locked machine is still locked.

bluaos.repair.RepairService decides; this only asks and shows. While the machine's secrets are the
development placeholders it says so, in red, and cannot be made to stop.
"""

import getpass

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QRadialGradient
from PyQt6.QtWidgets import QApplication, QLineEdit, QWidget

from bluaos import i18n, icons, theme
from bluaos.repair import TERMINAL, TOOLS, RepairService
from bluaos.shell.backdrop import paint_backdrop, paint_mark, paint_panel
from bluaos.shell.cards import blend, colour, font
from bluaos.shell.confirm import DialogButton
from bluaos.shell.terminal import TerminalView

WIDTH, FIELD_HEIGHT = 380, 44
BANNER = 34             # the height of the red band that says the secrets are development ones
BAR = 54                # the strip above an open terminal: whose it is, how long it has, and the way out of it
EDGE = 12               # between an open terminal and the screen's edges


def account() -> str:
    """Whose rights the terminal has: the account Blu AOS runs as."""
    try:
        return getpass.getuser()
    except (OSError, KeyError):
        return "?"


class RepairScreen(QWidget):
    closed = pyqtSignal()

    def __init__(self, parent: QWidget, service: RepairService, language: str = i18n.DEFAULT_LANGUAGE):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.service = service
        self.language = language
        self.message = ""                 # that the last try did not open it, or how long to wait
        self.key = self._field()          # the customer's
        self.code = self._field()         # our developer's
        self.key.returnPressed.connect(self.code.setFocus)
        self.code.returnPressed.connect(self.submit)
        self.open_button = DialogButton(self, primary=True)
        self.open_button.clicked.connect(self.submit)
        self.back_button = DialogButton(self)
        self.back_button.clicked.connect(self.leave)
        self.end_button = DialogButton(self, primary=True)
        self.end_button.clicked.connect(self.end)
        self.terminal_button = DialogButton(self)             # beside the terminal's line, in an open session
        self.terminal_button.clicked.connect(self.open_terminal)
        self.close_terminal_button = DialogButton(self)       # above the terminal, while it is open
        self.close_terminal_button.clicked.connect(self.close_terminal)
        self.terminal: TerminalView | None = None             # the developer's session, while it is on the screen
        service.subscribe(self._terminal_ending)
        self._tick = QTimer(self)         # the seconds left of a session, or still to wait
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._second)
        self.hide()
        parent.installEventFilter(self)
        QApplication.instance().focusChanged.connect(self._keep_the_keyboard)
        self.set_language(language)
        self.restyle()

    def _field(self) -> QLineEdit:
        field = QLineEdit(self)
        field.setEchoMode(QLineEdit.EchoMode.Password)
        field.setMaxLength(64)
        field.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)      # nothing to copy a secret out by
        return field

    # --- coming and going ---------------------------------------------------------------------------

    def is_up(self) -> bool:
        return not self.isHidden()

    def open(self) -> None:
        """Cover the shell and ask for the two secrets (or show the session, if one is still open)."""
        self.setGeometry(self.parentWidget().rect())
        self.key.clear()
        self.code.clear()
        self.message = ""
        self._arrange()
        self.show()
        self.raise_()
        self._tick.start()
        self._focus()

    def leave(self) -> None:
        """Put the screen away. A session that is open stays open until it runs out or is ended, and so does
        its terminal: the clock goes on being watched so that both end when the time is up."""
        self.key.clear()
        self.code.clear()
        if not self.service.is_open():
            self._tick.stop()
        self.hide()
        self.closed.emit()

    def end(self) -> None:
        """End the session, and its terminal with it: the next one needs both secrets again."""
        self.service.close()
        self.message = ""
        self._arrange()
        self._focus()

    # --- the developer's session: a terminal ---------------------------------------------------------

    def open_terminal(self) -> None:
        """Start the developer's session and give it the screen. Only an open repair session can."""
        if self.terminal is not None:
            return
        shell = self.service.terminal()
        if shell is None and self.service.open_tool(TERMINAL)["ok"]:
            shell = self.service.terminal()
        if shell is None:
            self.message = i18n.tr("repair.terminal.failed", self.language)
            self._arrange()
            return
        self.message = ""
        self.terminal = TerminalView(self, shell)
        self.terminal.ended.connect(self.close_terminal)
        self._arrange()
        self.terminal.show()
        self._focus()

    def close_terminal(self) -> None:
        """End the terminal's shell (or see that it has gone) and show the session again. The session stays open."""
        self._drop_terminal()
        self.service.shut_tools()
        self._arrange()
        self._focus()

    def _drop_terminal(self) -> None:
        if self.terminal is not None:
            view, self.terminal = self.terminal, None
            view.let_go()
            view.hide()
            view.deleteLater()

    def _terminal_ending(self) -> None:
        """The session is ending its terminal (it was ended, it ran out, or the machine was locked): stop
        listening to the shell before it is closed."""
        if self.terminal is not None:
            self._drop_terminal()
            self._arrange()
            QTimer.singleShot(0, self._take_the_keyboard)

    def submit(self) -> None:
        if not self.is_up() or self.service.is_open():
            return
        result = self.service.unlock(self.key.text(), self.code.text())
        self.key.clear()                          # right or wrong, what was typed is not kept on the screen
        self.code.clear()
        self.message = "" if result["ok"] else self._said(result)
        self._arrange()
        self._focus()

    def _said(self, result: dict) -> str:
        waiting = result.get("seconds") or self.service.wait()
        if waiting:
            return i18n.tr("repair.wait", self.language).format(seconds=waiting)
        return i18n.tr("repair.no_match", self.language)

    def _second(self) -> None:
        self.service.settle()                     # a session whose time is up takes its terminal with it
        if not self.is_up():
            if not self.service.is_open():
                self._tick.stop()
            return
        waiting = self.service.wait()
        if not self.service.is_open() and (waiting or not self.key.isEnabled()):
            self.message = i18n.tr("repair.wait", self.language).format(seconds=waiting) if waiting else ""
        self._arrange()

    def _focus(self) -> None:
        (self.terminal if self.terminal is not None else self.end_button if self.service.is_open()
         else self.key if self.key.isEnabled() else self.back_button).setFocus()

    # --- nothing beneath it hears a key or a click ---------------------------------------------------

    @pyqtSlot("QWidget*", "QWidget*")
    def _keep_the_keyboard(self, _old, now) -> None:
        if self.is_up() and (now is None or not (now is self or self.isAncestorOf(now))):
            QTimer.singleShot(0, self._take_the_keyboard)        # a slot of its own: it must not be called once this is gone

    @pyqtSlot()
    def _take_the_keyboard(self) -> None:
        if self.is_up():
            self._focus()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.leave()
        event.accept()

    def mousePressEvent(self, event) -> None:
        event.accept()

    def wheelEvent(self, event) -> None:
        event.accept()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.parentWidget() and event.type() == event.Type.Resize:
            self.setGeometry(self.parentWidget().rect())
        return False

    # --- how it looks -------------------------------------------------------------------------------

    def set_language(self, language: str) -> None:
        self.language = language
        for field, key in ((self.key, "repair.device_key"), (self.code, "repair.code")):
            field.setPlaceholderText(i18n.tr(key, language))
            field.setAccessibleName(i18n.tr(key, language))
        self.open_button.setText(i18n.tr("repair.open", language))
        self.back_button.setText(i18n.tr("repair.back", language))
        self.end_button.setText(i18n.tr("repair.end", language))
        self.terminal_button.setText(i18n.tr("repair.terminal.open", language))
        self.close_terminal_button.setText(i18n.tr("repair.terminal.close", language))
        self.setAccessibleName(i18n.tr("repair.title", language))
        self.update()

    def restyle(self) -> None:
        for field in (self.key, self.code):
            field.setFont(font(15))
            field.setStyleSheet(
                f"QLineEdit {{ background: #071C2D; color: {theme.TEXT}; border: 1px solid #1A4767; border-radius: 8px;"
                f" padding: 0 14px; font-size: 15px; selection-background-color: {theme.ACCENT}; }}"
                f"QLineEdit:focus {{ border: 1px solid {theme.ACCENT}; }}"
                f"QLineEdit:disabled {{ color: {blend(theme.SURFACE, theme.TEXT, 0.4).name()}; }}")
        self.update()

    def _top(self) -> float:
        """Where the title goes: the card it is on stands in the middle of what is below the red band."""
        band = self._bar_top()
        return band + (self.height() - band) / 2 - 110

    def _bar_top(self) -> int:
        return BANNER if self.service.placeholder() else 0

    def _arrange(self) -> None:
        """Show what belongs to the state it is in: the two fields, the open session, or the session's terminal."""
        is_open, waiting, in_terminal = self.service.is_open(), bool(self.service.wait()), self.terminal is not None
        left, top = round((self.width() - WIDTH) / 2), round(self._top())
        for field in (self.key, self.code):
            field.setVisible(not is_open)
            field.setEnabled(not waiting)
        self.open_button.setVisible(not is_open)
        self.open_button.setEnabled(not waiting)
        self.end_button.setVisible(is_open and not in_terminal)
        self.back_button.setVisible(not in_terminal)
        self.close_terminal_button.setVisible(in_terminal)
        has_terminal = is_open and any(tool["id"] == TERMINAL and tool["available"] for tool in self.service.session()["tools"])
        self.terminal_button.setVisible(has_terminal and not in_terminal)
        row = top + 108 + 5 + TOOLS.index(TERMINAL) * (FIELD_HEIGHT + 5)
        self.terminal_button.setGeometry(left + WIDTH - 96 - 6, row + (FIELD_HEIGHT - self.terminal_button.height()) // 2,
                                         96, self.terminal_button.height())
        if in_terminal:
            bar = self._bar_top()
            self.close_terminal_button.setGeometry(self.width() - 170 - EDGE, bar + (BAR - self.close_terminal_button.height()) // 2,
                                                   170, self.close_terminal_button.height())
            self.terminal.setGeometry(EDGE, bar + BAR, max(1, self.width() - 2 * EDGE), max(1, self.height() - bar - BAR - EDGE))
        self.key.setGeometry(left, top + 108, WIDTH, FIELD_HEIGHT)
        self.code.setGeometry(left, top + 108 + FIELD_HEIGHT + 10, WIDTH, FIELD_HEIGHT)
        below = top + 108 + 2 * FIELD_HEIGHT + 24
        half = (WIDTH - 10) // 2
        self.open_button.setGeometry(left, below, half, self.open_button.height())
        self.end_button.setGeometry(left, below, half, self.end_button.height())
        self.back_button.setGeometry(left + half + 10, below, WIDTH - half - 10, self.back_button.height())
        self.update()

    def resizeEvent(self, event) -> None:
        self._arrange()
        super().resizeEvent(event)

    def _time_left(self) -> str:
        seconds = self.service.session()["seconds"]
        return f"{seconds // 60}:{seconds % 60:02d}"

    def session_text(self) -> str:
        """How long the open session has, in minutes and seconds."""
        return i18n.tr("repair.session", self.language).format(time=self._time_left())

    def terminal_text(self) -> str:
        """What is said above an open terminal: whose rights it has, and how long the session has."""
        return i18n.tr("repair.terminal.title", self.language).format(account=account(), time=self._time_left())

    def tool_lines(self) -> list[str]:
        """Each tool the session reaches, and whether this machine has it."""
        return [i18n.tr(f"repair.tool.{tool['id']}", self.language) + ": "
                + i18n.tr("repair.tool.ready" if tool["available"] else "repair.tool.not_built", self.language)
                for tool in self.service.session()["tools"]]

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        centre = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
        if self.terminal is None:            # the design's backdrop, opaque: nothing of the shell shows through
            paint_backdrop(p, self.width(), self.height(), mark=False)
            paint_mark(p, QPointF(32, self._bar_top() + 26))
        else:
            p.fillRect(self.rect(), QColor(theme.BACKGROUND))
        if self.service.placeholder():
            # Development secrets, the same on every machine: said in red wherever repair is shown.
            p.fillRect(QRectF(0, 0, self.width(), BANNER), QColor(theme.DANGER))
            p.setFont(font(12, QFont.Weight.Bold, 1.2 if self.language == "en" else 0.0))     # spacing pulls Bangla's joined letters apart
            p.setPen(QColor(theme.BACKGROUND))
            p.drawText(QRectF(0, 0, self.width(), BANNER), centre, i18n.tr("repair.placeholder", self.language))
        if self.terminal is not None:
            p.setFont(font(13, QFont.Weight.Medium))
            p.setPen(colour(theme.TEXT, 0.82))
            p.drawText(QRectF(EDGE + 6, self._bar_top(), self.width() - 2 * EDGE - 190, BAR),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.terminal_text())
            return
        top, left = self._top(), (self.width() - WIDTH) / 2
        line = lambda y, h: QRectF(0, top + y, self.width(), h)       # noqa: E731
        paint_panel(p, QRectF(left - 70, top - 96, WIDTH + 140, 96 + 108 + 2 * FIELD_HEIGHT + 24 + self.open_button.height() + 56))
        ring = QPointF(self.width() / 2, top - 30)                      # the padlock in the design's disc, as the lock's
        glow = QRadialGradient(ring, 34 * 2.4)
        glow.setColorAt(0.0, colour(theme.ACCENT, 0.24))
        glow.setColorAt(1.0, colour(theme.ACCENT, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(ring, 34 * 2.4, 34 * 2.4)
        p.setPen(QPen(QColor("#22618E"), 1.5))
        p.setBrush(QColor("#0F3A5E"))
        p.drawEllipse(ring, 30, 30)
        icons.paint(p, "lock", QRectF(ring.x() - 13, ring.y() - 14, 26, 26), QColor(theme.ACCENT_SOFT), weight=1.9)
        p.setPen(colour(theme.TEXT, 0.96))
        p.setFont(font(22, QFont.Weight.DemiBold))
        p.drawText(line(0, 32), centre, i18n.tr("repair.title", self.language))
        p.setFont(font(13))
        p.setPen(colour(theme.TEXT, 0.6))
        if not self.service.is_open():
            wrapped = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap
            p.drawText(QRectF(left - 40, top + 42, WIDTH + 80, 56), wrapped, i18n.tr("repair.hint", self.language))
            if self.message:
                p.setPen(QColor(theme.DANGER))
                p.drawText(line(108 + 2 * FIELD_HEIGHT + 24 + self.open_button.height() + 14, 22), centre, self.message)
            return
        p.drawText(line(42, 22), centre, self.session_text())
        box = QRectF(left, top + 108, WIDTH, 2 * FIELD_HEIGHT + 10)
        p.setPen(QPen(blend(theme.HAIRLINE, theme.TEXT, 0.2), 1))
        p.setBrush(QColor(theme.PANEL))
        p.drawRoundedRect(box, 11, 11)
        p.setPen(colour(theme.TEXT, 0.82))
        for row, text in enumerate(self.tool_lines()):
            p.drawText(QRectF(box.left() + 16, box.top() + 5 + row * (FIELD_HEIGHT + 5), box.width() - 32, FIELD_HEIGHT),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        if self.message:
            p.setPen(QColor(theme.DANGER))
            p.drawText(line(108 + 2 * FIELD_HEIGHT + 24 + self.end_button.height() + 14, 22), centre, self.message)

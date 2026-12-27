"""The locked screen: all there is to see of a machine that has been asleep until its owner is back.

It covers the whole shell, and nothing of the shell shows through: not a window, not a name on a
tab, not a notification. What it does show says plainly that the machine is locked, whose it is,
and what will open it: the device password, typed into the one field there is. Every key and every
click goes to it and to nothing beneath it. bluaos.lock.LockService decides; this only asks and shows.
"""

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QRadialGradient
from PyQt6.QtWidgets import QApplication, QLineEdit, QPushButton, QWidget

from bluaos import i18n, icons, theme
from bluaos.lock import LockService
from bluaos.shell.backdrop import paint_backdrop, paint_panel
from bluaos.shell.cards import blend, colour, font
from bluaos.shell.confirm import DialogButton

FIELD_WIDTH, FIELD_HEIGHT = 320, 44
RING = 34.0             # the radius of the ring the padlock sits in


class LockScreen(QWidget):
    unlocked = pyqtSignal()
    repair_asked = pyqtSignal()      # the way to the repair screen: a machine nobody can get into is one to repair

    def __init__(self, parent: QWidget, service: LockService, timekeeper=None, language: str = i18n.DEFAULT_LANGUAGE):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.service = service
        self.language = language
        self.owner = ""
        self.message = ""               # what went wrong with the last try, if anything did
        self.keyboard: dict | None = None    # the layout the keyboard is in, when it is not English
        self._keeper = timekeeper
        self.field = QLineEdit(self)
        self.field.setEchoMode(QLineEdit.EchoMode.Password)
        self.field.setMaxLength(256)
        self.field.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)     # nothing to copy a password out by
        self.field.returnPressed.connect(self.submit)
        self.button = DialogButton(self, primary=True)
        self.button.clicked.connect(self.submit)
        self.repair_button = QPushButton(self)
        self.repair_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.repair_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.repair_button.setFlat(True)
        self.repair_button.clicked.connect(self.repair_asked.emit)
        self.above: QWidget | None = None    # a screen put up over this one (repair): the keyboard is its while it is up
        self._tick = QTimer(self)       # the clock, and the count of seconds still to wait after too many tries
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._second)
        self.hide()
        parent.installEventFilter(self)
        QApplication.instance().focusChanged.connect(self._keep_the_keyboard)
        self.set_language(language)
        self.restyle()

    # --- locking and unlocking ------------------------------------------------------------------------

    def is_locked(self) -> bool:
        return not self.isHidden()               # up, whether or not the shell itself has been shown yet

    def engage(self) -> bool:
        """Lock, and cover the shell. False where there is no device password to lock with (and nothing is covered)."""
        if not self.service.lock():
            return False
        self.setGeometry(self.parentWidget().rect())
        self.field.clear()
        self._say()
        self.show()
        self.raise_()
        self.field.setFocus()
        self._tick.start()
        return True

    def submit(self) -> None:
        if not self.is_locked():
            return
        result = self.service.unlock(self.field.text())
        self.field.clear()                       # right or wrong, what was typed is not kept on the screen
        if result["ok"]:
            self._tick.stop()
            self.hide()
            self.unlocked.emit()
            return
        self._say(result)
        self.field.setFocus()

    def _say(self, result: dict | None = None) -> None:
        """What to tell the person at the keyboard: nothing, that it was wrong, or how long to wait."""
        waiting = self.service.wait()
        if waiting:
            self.message = i18n.tr("lock.wait", self.language).format(seconds=waiting)
        elif result and result.get("error") == "wrong_password":
            self.message = i18n.tr("lock.wrong", self.language)
        else:
            self.message = ""
        self.field.setEnabled(not waiting)
        self.button.setEnabled(not waiting)
        self.update()

    def _second(self) -> None:
        if not self.field.isEnabled():           # counting down: say how long is left, and open the field when it is over
            self._say({"error": "wrong_password"} if not self.service.wait() else None)
            if self.field.isEnabled():
                self.message = ""
                self.field.setFocus()
        self.update()                            # the clock

    # --- nothing beneath it hears a key or a click ------------------------------------------------------

    @pyqtSlot("QWidget*", "QWidget*")
    def _keep_the_keyboard(self, _old, now) -> None:
        if self.above is not None and not self.above.isHidden():
            return
        if self.is_locked() and (now is None or not (now is self or self.isAncestorOf(now))):
            QTimer.singleShot(0, self._take_the_keyboard)        # a slot of its own: it must not be called once this is gone

    @pyqtSlot()
    def _take_the_keyboard(self) -> None:
        if self.is_locked() and (self.above is None or self.above.isHidden()):
            self.field.setFocus()

    def keyPressEvent(self, event) -> None:
        event.accept()

    def mousePressEvent(self, event) -> None:
        self.field.setFocus()
        event.accept()

    def wheelEvent(self, event) -> None:
        event.accept()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.parentWidget() and event.type() == event.Type.Resize:
            self.setGeometry(self.parentWidget().rect())
        return False

    # --- how it looks -----------------------------------------------------------------------------------

    def set_language(self, language: str) -> None:
        self.language = language
        self.field.setPlaceholderText(i18n.tr("lock.password", language))
        self.field.setAccessibleName(i18n.tr("lock.password", language))
        self.button.setText(i18n.tr("lock.unlock", language))
        self.repair_button.setText(i18n.tr("repair.title", language))
        self.setAccessibleName(i18n.tr("lock.title", language))
        if self.is_locked():
            self._say()

    def set_owner(self, name: str) -> None:
        self.owner = name

    def set_layout(self, keyboard: dict) -> None:
        """Which layout the keyboard is in (bluaos.keyboard.KeyboardService.snapshot()). A password box types
        English whichever it is (bluaos/shell/typing.py); while it is not English, that is said, so that
        nobody wonders which the password goes in."""
        self.keyboard = keyboard if keyboard["available"] and keyboard["active"] != "us" else None
        self.update()

    def keyboard_text(self) -> str:
        return i18n.tr("lock.english", self.language) if self.keyboard is not None else ""
        self.update()

    def restyle(self) -> None:
        self.field.setStyleSheet(          # the design's field: dark, a blue edge, the accent's when typed in
            f"QLineEdit {{ background: #071C2D; color: {theme.TEXT}; border: 1px solid #1A4767; border-radius: 8px;"
            f" padding: 0 14px; font-size: 15px; selection-background-color: {theme.ACCENT}; }}"
            f"QLineEdit:focus {{ border: 1px solid {theme.ACCENT}; }}"
            f"QLineEdit:disabled {{ color: {blend(theme.SURFACE, theme.TEXT, 0.4).name()}; }}")
        self.repair_button.setStyleSheet(f"QPushButton {{ color: {theme.ACCENT_SOFT}; border: none; font-size: 12px; }}"
                                         f"QPushButton:hover {{ color: {theme.TEXT}; text-decoration: underline; }}")
        self.update()

    def _middle(self) -> QPointF:
        return QPointF(self.width() / 2, self.height() / 2 + 10)

    def resizeEvent(self, event) -> None:
        c = self._middle()
        self.field.setGeometry(round(c.x() - FIELD_WIDTH / 2), round(c.y() + 34), FIELD_WIDTH, FIELD_HEIGHT)
        self.button.setGeometry(round(c.x() - FIELD_WIDTH / 2), round(c.y() + 34 + FIELD_HEIGHT + 12), FIELD_WIDTH, self.button.height())
        self.repair_button.setGeometry(self.width() - 120, self.height() - 52, 96, 30)       # out of the way, at the foot
        super().resizeEvent(event)

    def clock_text(self) -> str:
        return i18n.digits(self._keeper.now().strftime("%H:%M"), self.language) if self._keeper is not None else ""

    def date_text(self) -> str:
        if self._keeper is None:
            return ""
        now = self._keeper.now()
        day, month = i18n.tr(f"day.{now.weekday()}", self.language), i18n.tr(f"month.{now.month}", self.language)
        return i18n.digits(f"{day}, {now.day} {month} {now.year}", self.language)

    def panel_rect(self) -> QRectF:
        """The panel the padlock, the words and the password are on, as the design's panels."""
        c = self._middle()
        return QRectF(c.x() - 230, c.y() - 196, 460, 196 + 34 + FIELD_HEIGHT + 12 + self.button.height() + 30)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_backdrop(p, self.width(), self.height())
        c = self._middle()
        centre = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
        line = lambda y, h: QRectF(0, c.y() + y, self.width(), h)     # noqa: E731
        p.setPen(colour(theme.TEXT, 0.95))
        p.setFont(font(56, QFont.Weight.Normal))
        p.drawText(line(-318, 76), centre, self.clock_text())
        p.setFont(font(14, QFont.Weight.Medium))
        p.setPen(QColor(theme.TEXT_2))
        p.drawText(line(-244, 24), centre, self.date_text())
        paint_panel(p, self.panel_rect())
        # The padlock, in a ring, lit from behind in Blu's colour.
        ring = QPointF(c.x(), c.y() - 132)
        glow = QRadialGradient(ring, RING * 2.4)
        glow.setColorAt(0.0, colour(theme.ACCENT, 0.24))
        glow.setColorAt(1.0, colour(theme.ACCENT, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(ring, RING * 2.4, RING * 2.4)
        p.setPen(QPen(QColor("#22618E"), 1.5))
        p.setBrush(QColor("#0F3A5E"))
        p.drawEllipse(ring, RING, RING)
        icons.paint(p, "lock", QRectF(ring.x() - 14, ring.y() - 15, 28, 28), QColor(theme.ACCENT_SOFT), weight=1.9)
        p.setPen(colour(theme.TEXT, 0.96))
        p.setFont(font(22, QFont.Weight.DemiBold))
        p.drawText(line(-82, 32), centre, i18n.tr("lock.title", self.language))
        p.setFont(font(14, QFont.Weight.Medium))
        p.setPen(colour(theme.TEXT, 0.78))
        p.drawText(line(-46, 22), centre, self.owner)
        p.setFont(font(13))
        p.setPen(colour(theme.TEXT, 0.58))
        p.drawText(line(-20, 22), centre, i18n.tr("lock.hint", self.language))
        below = 34 + FIELD_HEIGHT + 12 + self.button.height() + 14
        if self.message:
            p.setPen(QColor(theme.DANGER))
            p.drawText(line(below, 22), centre, self.message)
        if self.keyboard is not None:
            p.setPen(colour(theme.TEXT, 0.5))
            p.drawText(line(below + 30, 22), centre, self.keyboard_text())

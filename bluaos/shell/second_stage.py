"""The second screen, when it is room of its own (the "extend" arrangement).

Its background is the home screen's centre: the nucleus in its rings, moving as it does there (setup 02: a
bare sheet with one line on it was taken for a screen that did not work). App windows live on a layer over it: a window
is sent here from its title bar, or dragged across and let go, and is used here as it is there. Nothing
else lives on it: the top bar, the apps and the cards stay on the main screen. Until a window is here, a
quiet line at its foot says how one gets here.

While the machine is locked (or the repair screen is up) the windows on it are put out of sight and it shows
the locked screen's face, the clock and the padlock, and that the main screen is where it opens: a second
screen is not a way round the lock.
"""

from typing import Callable

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QRadialGradient
from PyQt6.QtWidgets import QWidget

from bluaos import i18n, icons, theme
from bluaos.shell.cards import blend, colour, font
from bluaos.shell.nucleus import FRAME_MS, Nucleus
from bluaos.shell.windows import WindowLayer

RING = 34.0              # the padlock's ring, as on the locked screen


class _Hint(QWidget):
    """The quiet line at the foot of the screen, over the stream and under the windows."""

    def __init__(self, parent: "SecondStage"):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.text = ""

    def say(self, text: str) -> None:
        if text != self.text:
            self.text = text
            self.update()

    def paintEvent(self, event) -> None:
        if not self.text:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setFont(font(13, QFont.Weight.Medium))
        p.setPen(colour(theme.TEXT, 0.48))
        p.drawText(QRectF(self.rect()), Qt.AlignmentFlag.AlignCenter, self.text)


class SecondStage(QWidget):
    def __init__(self, language: str = i18n.DEFAULT_LANGUAGE, clock: Callable[[], str] | None = None):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle("Blu")
        self.language = language
        self.covered = False
        self.leaving = False              # set only as the shell itself goes
        self._clock = clock or (lambda: "")
        # The nucleus, as on the home screen (to look at only). A second one is drawn more slowly: the main screen's is
        # the one that has to keep up with the person in front of it.
        self.presence = Nucleus(self, interactive=False)
        self.presence.set_frame_interval(FRAME_MS * 2)
        self.presence.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hint = _Hint(self)
        self.layer = WindowLayer(self)
        self.layer.resized.connect(self.update)
        self.layer.installEventFilter(self)          # a window coming or going changes what the hint says
        self._tick = QTimer(self)            # the locked face's clock
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self.update)

    def place(self, geometry: QRect) -> None:
        """Fill the second screen, wherever and however large it is now."""
        if self.geometry() != geometry:
            self.setGeometry(geometry)
        self.show()
        self._run()
        self._say()

    def set_covered(self, covered: bool) -> None:
        """Locked: the windows on it go out of sight, and come back as they were."""
        if covered != self.covered:
            self.covered = covered
            self.layer.setVisible(not covered)
            self.presence.setVisible(not covered)
            self.hint.setVisible(not covered)
            self._run()
            self._say()
            self.update()

    def set_language(self, language: str) -> None:
        self.language = language
        self._say()
        self.update()

    def set_state(self, state) -> None:
        self.presence.set_state(state)

    def set_load(self, load: float) -> None:
        self.presence.set_load(load)

    def _run(self) -> None:
        """The stream moves only while it can be seen, and the clock ticks only on the locked face."""
        self.presence.set_running(self.isVisible() and not self.covered)
        if self.covered and self.isVisible():
            self._tick.start()
        else:
            self._tick.stop()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.presence.setGeometry(self.rect())
        self.hint.setGeometry(0, self.height() - 76, self.width(), 48)
        self.layer.setGeometry(self.rect())

    def eventFilter(self, obj, event) -> bool:
        if obj is self.layer and event.type() in (event.Type.ChildAdded, event.Type.ChildRemoved):
            QTimer.singleShot(0, self._say)
        return False

    def _say(self) -> None:
        self.hint.say("" if self.covered else self.note())

    def closeEvent(self, event) -> None:
        if self.leaving:
            self.presence.set_running(False)
            self._tick.stop()
            event.accept()
        else:
            event.ignore()                # like the shell's own window: nothing closes it but the shell

    def note(self) -> str:
        """What it says: that it is locked, or (with no window on it yet) how a window gets here."""
        if self.covered:
            return i18n.tr("lock.title", self.language)
        return "" if self.layer.windows() else i18n.tr("second.hint", self.language)

    def paintEvent(self, event) -> None:
        self._say()
        p = QPainter(self)
        if not self.covered:
            p.fillRect(self.rect(), QColor(theme.BACKGROUND))     # the nucleus is drawn over it
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._paint_locked(p)

    def _paint_locked(self, p: QPainter) -> None:
        """The locked screen's face: the clock, the padlock in its ring, and where the machine opens."""
        p.fillRect(self.rect(), QColor(theme.BACKGROUND))
        middle = QPointF(self.width() / 2, self.height() / 2 + 40)
        centre = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
        line = lambda y, h: QRectF(0, middle.y() + y, self.width(), h)     # noqa: E731
        p.setPen(colour(theme.TEXT, 0.92))
        p.setFont(font(64, QFont.Weight.Light))
        p.drawText(line(-262, 76), centre, self._clock())
        ring = QPointF(middle.x(), middle.y() - 132)
        glow = QRadialGradient(ring, RING * 3.2)
        glow.setColorAt(0.0, colour(theme.ACCENT, 0.22))
        glow.setColorAt(1.0, colour(theme.ACCENT, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(ring, RING * 3.2, RING * 3.2)
        p.setPen(QPen(blend(theme.HAIRLINE, theme.TEXT, 0.35), 1.5))
        p.setBrush(QColor(theme.PANEL))
        p.drawEllipse(ring, RING, RING)
        icons.paint(p, "lock", QRectF(ring.x() - 14, ring.y() - 15, 28, 28), colour(theme.TEXT, 0.95), weight=1.9)
        p.setPen(colour(theme.TEXT, 0.96))
        p.setFont(font(22, QFont.Weight.DemiBold))
        p.drawText(line(-82, 32), centre, i18n.tr("lock.title", self.language))
        p.setFont(font(13))
        p.setPen(colour(theme.TEXT, 0.58))
        p.drawText(line(-46, 22), centre, i18n.tr("second.locked", self.language))

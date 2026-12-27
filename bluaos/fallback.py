"""Blu AOS's own screen for the moments the shell is not there: python3 -m bluaos.fallback WHAT [SECONDS]

    WHAT = hold: the boot animation's card, held as the boot splash holds it, while the shell (or the
    installer) starts: from the display server's first picture until theirs (scripts/session.sh). It goes
    when the one it stands in for has shown its window (BLUAOS_SHOWN_MARK), or after SECONDS.

Shown by scripts/session.sh when the shell stopped by itself, while it is started again, so that the
screen says what is happening in Blu AOS's words and never shows a console. WHAT is one of the boot
screen's messages (bluaos/i18n.py "boot.message.*"), drawn the way the boot splash draws them: the boot
animation's sky, the message in English and in Bangla under where the card stands.

It uses nothing but Qt's widgets (no web engine, nothing of the shell), so it still works when the
shell does not. It goes by itself after SECONDS (default 4), or at once on a key or a click.
"""

import os
import signal
import sys
from pathlib import Path

from PyQt6.QtCore import QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter
from PyQt6.QtWidgets import QApplication, QWidget

from bluaos import fonts, i18n, theme

SECONDS = 4.0
WITH_LOGS = ("disk-missing", "system-damaged", "state-damaged", "restarting", "display", "data-missing")


def known(what: str) -> bool:
    return f"boot.message.{what}" in i18n.STRINGS and what != "logs"


class FallbackScreen(QWidget):
    def __init__(self, what: str):
        super().__init__()
        self.what = what
        self.setWindowTitle("Blu AOS")
        self.setCursor(Qt.CursorShape.BlankCursor)

    def lines(self) -> list[tuple[str, int, str]]:
        """(text, size in design pixels, colour), top to bottom."""
        out = [(i18n.tr(f"boot.message.{self.what}", "en"), 28, "#FFFFFF"),
               (i18n.tr(f"boot.message.{self.what}", "bn"), 26, "#FFFFFF")]
        if self.what in WITH_LOGS:
            out.append((f'{i18n.tr("boot.message.logs", "en")}  ·  {i18n.tr("boot.message.logs", "bn")}', 19, "#9FB3CF"))
        return out

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        w, h = float(self.width()), float(self.height())
        sky = QLinearGradient(0, 0, 0, h)
        for stop, shade in theme.BOOT_SKY:
            sky.setColorAt(stop, QColor(shade))
        p.fillRect(QRectF(0, 0, w, h), sky)
        s = min(w / 1920.0, h / 1080.0)
        left, top = w / 2 - 960 * s, h / 2 - 540 * s
        y = top + 952 * s                                     # where the boot splash shows its messages
        for text, size, shade in self.lines():
            face = QFont(theme.FONT)
            face.setPixelSize(max(int(size * s), 11))
            face.setWeight(QFont.Weight.Medium if size > 20 else QFont.Weight.Normal)
            p.setFont(face)
            p.setPen(QColor(shade))
            height = face.pixelSize() * 1.45
            p.drawText(QRectF(left + 80 * s, y, 1760 * s, height), Qt.AlignmentFlag.AlignCenter, text)
            y += height
        p.end()

    def keyPressEvent(self, event) -> None:
        self.close()

    def mousePressEvent(self, event) -> None:
        self.close()


HOLD_SECONDS = 120.0


def mark_shown() -> None:
    """The shell or the installer has its window up: the holding picture can go (scripts/session.sh)."""
    mark = os.environ.get("BLUAOS_SHOWN_MARK", "")
    if mark:
        try:
            Path(mark).touch()
        except OSError:
            pass


def hold(seconds: float) -> int:
    """The boot animation's card, held, until the window it stands in for is up (or `seconds` pass)."""
    from bluaos.shell.boot import BootAnimation
    app = QApplication.instance() or QApplication(sys.argv[:1])
    fonts.load()
    picture = BootAnimation()
    picture.setWindowTitle("Blu AOS")
    picture.setCursor(Qt.CursorShape.BlankCursor)
    picture.set_time(1.5)                            # where the boot splash holds it, and the shell carries on
    picture.showFullScreen()
    mark = os.environ.get("BLUAOS_SHOWN_MARK", "")
    watch = QTimer()
    watch.setInterval(200)
    watch.timeout.connect(lambda: app.quit() if mark and os.path.exists(mark) else None)
    watch.start()
    QTimer.singleShot(int(seconds * 1000), app.quit)
    return app.exec()


def main(argv: list[str]) -> int:
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    if len(argv) > 1 and argv[1] == "hold":
        try:
            return hold(float(argv[2]) if len(argv) > 2 else HOLD_SECONDS)
        except ValueError:
            return hold(HOLD_SECONDS)
    what = argv[1] if len(argv) > 1 and known(argv[1]) else "restarting"
    try:
        seconds = float(argv[2]) if len(argv) > 2 else SECONDS
    except ValueError:
        seconds = SECONDS
    app = QApplication.instance() or QApplication(argv[:1])
    fonts.load()
    screen = FallbackScreen(what)
    screen.showFullScreen()
    QTimer.singleShot(int(seconds * 1000), screen.close)
    app.setQuitOnLastWindowClosed(True)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main(sys.argv))

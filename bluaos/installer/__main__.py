"""python3 -m bluaos.installer: the Blu AOS installer, full screen (the installer pendrive's session)."""

import os
import shutil
import signal
import subprocess
import sys

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from bluaos import collector, fallback, fonts
from bluaos.installer.ui import InstallerWindow, boot_from


def screen_at_its_own_size() -> None:
    """The display server may start in the mode the boot splash left (a small one): the screen's own preferred
    mode is set before anything is drawn, as the shell's display service does for the shell."""
    if os.environ.get("DISPLAY") and shutil.which("xrandr"):
        subprocess.run(["xrandr", "--auto"], capture_output=True, timeout=10, check=False)


def main() -> int:
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    screen_at_its_own_size()
    app = QApplication([sys.argv[0]])
    app.setApplicationName("bluaos-installer")
    app.setApplicationDisplayName("Blu AOS")
    collector.take_over(app)
    fonts.load()
    window = InstallerWindow(boot_from=boot_from())
    window.showFullScreen()
    window.activateWindow()                 # there is no window manager: the keyboard is given to it
    window.begin()
    QTimer.singleShot(300, fallback.mark_shown)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

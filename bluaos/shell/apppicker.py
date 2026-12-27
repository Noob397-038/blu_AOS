"""The file picker an app opens (docs/contract/APP-SDK.md, `pick`): Blu AOS's own, on the person's screen, in their
Home only, showing the kinds the app asked for. The app never sees the folders: it gets a copy of the one file the
person chose (bluaos/appfiles.py, Picks), and, when it asked to write, what it saves goes back over that file."""

from pathlib import Path

from PyQt6.QtCore import QEventLoop, Qt, QUrl
from PyQt6.QtWidgets import QFileDialog, QWidget

from bluaos import i18n, theme

PLACES = ("Documents", "Downloads", "Pictures", "Music", "Videos", "Desktop")


class AppFilePicker:
    def __init__(self, language, home: Path | None = None, parent: QWidget | None = None):
        self._language = language
        self.home = Path(home) if home is not None else Path.home()
        self._parent = parent
        self.dialog: QFileDialog | None = None

    def pick(self, app_name: str, title: str, kinds: list, write: bool) -> Path | None:
        """Shown until the person chooses a file or cancels; the file (in their Home), or None."""
        words = self._language()
        dialog = QFileDialog(self._parent)
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)
        dialog.setOption(QFileDialog.Option.DontResolveSymlinks, True)
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptOpen)
        dialog.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        heading = i18n.tr("apps.pick.title", words).replace("{app}", app_name)
        dialog.setWindowTitle(f"{heading}: {title}" if title else heading)
        dialog.setLabelText(QFileDialog.DialogLabel.Accept, i18n.tr("apps.pick.choose" if not write else "apps.pick.give",
                                                                    words))
        dialog.setLabelText(QFileDialog.DialogLabel.Reject, i18n.tr("apps.pick.cancel", words))
        endings = [str(k).lstrip(".").lower() for k in kinds if str(k).strip(".").isalnum()]
        if endings:
            dialog.setNameFilters([i18n.tr("apps.pick.kinds", words).replace("{kinds}", ", ".join(endings))
                                   + " (" + " ".join(f"*.{e}" for e in endings) + ")"])
        places = [self.home / p for p in PLACES if (self.home / p).is_dir()]
        dialog.setSidebarUrls([QUrl.fromLocalFile(str(p)) for p in [self.home, *places]])
        start = self.home / "Documents"
        dialog.setDirectory(str(start if start.is_dir() else self.home))
        dialog.directoryEntered.connect(lambda folder: self._stay_home(dialog, folder))
        dialog.setStyleSheet(f"QFileDialog {{ background: {theme.PANEL}; color: {theme.TEXT}; }}")
        self.dialog = dialog
        loop = QEventLoop()
        dialog.finished.connect(lambda _code: loop.quit())
        dialog.open()
        loop.exec()
        self.dialog = None
        chosen = dialog.selectedFiles() if dialog.result() == QFileDialog.DialogCode.Accepted else []
        if not chosen:
            return None
        path = Path(chosen[0])
        try:
            real = path.resolve(strict=True)
        except OSError:
            return None
        home = self.home.resolve()
        if home not in real.parents or not real.is_file():
            return None                                 # nothing outside the person's Home is handed to an app
        return real

    def _stay_home(self, dialog: QFileDialog, folder: str) -> None:
        try:
            inside = Path(folder).resolve() == self.home.resolve() or self.home.resolve() in Path(folder).resolve().parents
        except OSError:
            inside = False
        if not inside:
            dialog.setDirectory(str(self.home))

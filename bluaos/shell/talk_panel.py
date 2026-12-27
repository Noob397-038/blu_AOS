"""The talk panel: talking to Blu, on the dashboard (a toggle, not an app: Siam, 30 Oct).

It stands over the dashboard's right column (Organization and Schedule) while it is open, under any app's window, in a
panel of the dashboard's own look; inside it is the talk screen (screens/voice/index.html, its bridge `talk`), the
same one the Voice Assistant opens. The view is made the first time the panel opens and kept, so the conversation is
where it was each time it comes back.
"""

from PyQt6.QtCore import QRectF, pyqtSignal
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from bluaos.shell.home import paint_panel

INSET = 6


class TalkPanel(QWidget):
    toggled = pyqtSignal(bool)

    def __init__(self, make_view, parent: QWidget | None = None):
        super().__init__(parent)
        self._make_view = make_view       # (parent) -> the talk screen's view, made once
        self.view = None
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(INSET, INSET, INSET, INSET)
        self.setAccessibleName("talk")
        self.hide()

    def is_open(self) -> bool:
        return self.isVisible()

    def open(self) -> None:
        if self.view is None:
            self.view = self._make_view(self)
            self._layout.addWidget(self.view)
        self.show()
        self.raise_()
        parent = self.parentWidget()
        windows = getattr(parent, "windows", None)
        if windows is not None:
            windows.raise_()              # app windows stay over it
        self.view.setFocus()
        self.toggled.emit(True)

    def close_panel(self) -> None:
        if self.isVisible():
            self.hide()
            self.toggled.emit(False)

    def toggle(self) -> None:
        self.close_panel() if self.is_open() else self.open()

    def paintEvent(self, event) -> None:
        paint_panel(QPainter(self), QRectF(self.rect()))

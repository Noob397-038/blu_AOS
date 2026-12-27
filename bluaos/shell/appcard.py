"""The card that asks the person for an app's access, the first time the app uses it (docs/contract/APP-PACKAGE.md,
"Access"): "<App> asks to <what>" and why it says it needs it, with Allow once, Always and Don't allow."""

from PyQt6.QtCore import QEventLoop, Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from bluaos import i18n, theme


class AppAccessCard(QWidget):
    def __init__(self, language, parent: QWidget | None = None):
        super().__init__(parent, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self._language = language
        self.setObjectName("appCard")
        self.setStyleSheet(f"#appCard {{ background: {theme.PANEL}; border: 1px solid {theme.LINE_STRONG}; border-radius: 12px; }}"
                           f" QLabel {{ color: {theme.TEXT}; font: 13px '{theme.FONT}'; }} QPushButton {{ color: {theme.TEXT};"
                           f" background: {theme.SURFACE}; border: 1px solid {theme.HAIRLINE}; border-radius: 8px; padding: 6px 12px; }}")
        self.title, self.why = QLabel(self), QLabel(self)
        for label in (self.title, self.why):
            label.setWordWrap(True)
        self.buttons = {answer: QPushButton(self) for answer in ("once", "always", "never")}
        row = QHBoxLayout()
        for answer, button in self.buttons.items():
            button.clicked.connect(lambda _=False, a=answer: self._answer(a))
            row.addWidget(button)
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 16, 18, 16)
        box.addWidget(self.title)
        box.addWidget(self.why)
        box.addLayout(row)
        self.answer = "never"
        self._loop: QEventLoop | None = None

    def ask(self, app_name: str, access: str, why: str) -> str:
        """Shown until the person answers: "once", "always" or "never"."""
        words = self._language()
        what = i18n.tr(f"apps.access.{access.split(':')[0]}", words).replace("{place}", access.partition(":")[2])
        self.title.setText(i18n.tr("apps.asks", words).replace("{app}", app_name).replace("{what}", what))
        self.why.setText(why)
        self.why.setVisible(bool(why))
        for answer, button in self.buttons.items():
            button.setText(i18n.tr(f"apps.answer.{answer}", words))
        self.adjustSize()
        screen = self.screen().availableGeometry() if self.screen() else None
        if screen is not None:
            self.move(screen.center().x() - self.width() // 2, screen.top() + 120)
        self.answer = "never"
        self.show()
        self.raise_()
        self._loop = QEventLoop()
        self._loop.exec()
        return self.answer

    def _answer(self, answer: str) -> None:
        self.answer = answer
        self.hide()
        if self._loop is not None:
            self._loop.quit()

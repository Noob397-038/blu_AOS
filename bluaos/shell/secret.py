"""A secret typed on the Blu AOS screen: a meeting's passcode, and the vault's own passphrase.

Put over the whole shell, as the questions before power are (bluaos/shell/confirm.py): the screen dims and a card asks.
What is typed is masked, never spoken, never kept: it goes into one request to Blu's vault and the field is cleared.

    passcode   Blu was asked something sensitive in a meeting (money, clients and deals, staff, internal plans,
               accounts and passwords, anything marked private) and needs the meeting passcode on its screen. The vault
               checks it; Blu is told only "ok", "failed" or "cancelled". After three failures Blu locks sensitive
               questions for the rest of that meeting (Blu's rule, not the page's).
    meeting    the admin gives the meeting that has just started its own passcode (twice), or none (Siam, 3 Nov 2026:
               one per meeting, with its invitation; no fixed passcode)
    unlock     the vault's passphrase, once after each start
    setup      the vault's passphrase (twice), once
"""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from bluaos import i18n, theme
from bluaos.shell.cards import colour
from bluaos.shell.confirm import DialogButton

CARD_WIDTH = 440
FIELDS = {"passcode": ("passcode",), "unlock": ("passphrase",), "meeting": ("passcode", "passcode_again"),
          "setup": ("passphrase", "passphrase_again")}


class SecretDialog(QWidget):
    answered = pyqtSignal(str, object)     # the mode, and what was typed ({field: value}): used at once, never kept
    cancelled = pyqtSignal(str)            # the mode

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.mode = ""
        self.language = i18n.DEFAULT_LANGUAGE
        self.card = QWidget(self)
        self.card.setObjectName("card")
        self.title = QLabel(self.card)
        self.title.setWordWrap(True)
        self.body = QLabel(self.card)
        self.body.setWordWrap(True)
        self.message = QLabel(self.card)
        self.message.setWordWrap(True)
        self.fields: dict[str, QLineEdit] = {}
        self.labels: dict[str, QLabel] = {}
        self.ok = DialogButton(self.card, primary=True)
        self.cancel = DialogButton(self.card)
        self.ok.clicked.connect(self.submit)
        self.cancel.clicked.connect(self.dismiss)
        self.ok.setMinimumWidth(150)          # drawn buttons (bluaos/shell/confirm.py): they say no size of their own
        self.cancel.setMinimumWidth(110)
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(10)
        layout.addWidget(self.title)
        layout.addWidget(self.body)
        self._form = QVBoxLayout()
        self._form.setSpacing(6)
        layout.addLayout(self._form)
        layout.addWidget(self.message)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.cancel)
        buttons.addWidget(self.ok)
        layout.addLayout(buttons)
        self.card.setFixedWidth(CARD_WIDTH)
        self.hide()

    def _style(self) -> None:
        self.card.setStyleSheet(
            f"#card {{ background: {theme.PANEL}; border: 1px solid {theme.LINE_STRONG}; border-radius: 14px; }}"
            f"QLabel {{ color: {theme.TEXT}; font-size: 13px; }}"
            f"QLineEdit {{ background: #071C2D; color: {theme.TEXT}; border: 1px solid #1A4767; border-radius: 8px;"
            f" padding: 0 12px; min-height: 36px; font-size: 14px; selection-background-color: {theme.ACCENT}; }}"
            f"QLineEdit:focus {{ border: 1px solid {theme.ACCENT}; }}")
        self.title.setStyleSheet(f"color: {theme.TEXT}; font-size: 17px; font-weight: 600;")
        self.body.setStyleSheet(f"color: {theme.TEXT_2}; font-size: 13px;")
        self.message.setStyleSheet(f"color: {theme.DANGER}; font-size: 12.5px;")

    def ask(self, mode: str, language: str, detail: str = "") -> None:
        """Put the card up for `mode`. `detail`: what Blu was asked (short, no secret), on the passcode page."""
        self.mode, self.language = mode, language
        tr = lambda key: i18n.tr(key, language)     # noqa: E731
        for name in list(self.fields):
            self.fields.pop(name).deleteLater()
            self.labels.pop(name).deleteLater()
        for name in FIELDS[mode]:
            label = QLabel(tr(f"secret.field.{name}"), self.card)
            field = QLineEdit(self.card)
            field.setEchoMode(QLineEdit.EchoMode.Password)
            field.setMaxLength(256)
            field.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)    # nothing to copy a secret out by
            field.returnPressed.connect(self.submit)
            self._form.addWidget(label)
            self._form.addWidget(field)
            self.labels[name], self.fields[name] = label, field
        self.title.setText(tr(f"secret.{mode}.title"))
        body = tr(f"secret.{mode}.body")
        self.body.setText(body.replace("{question}", detail) if detail else body.replace(" {question}", ""))
        self.message.setText("")
        self.ok.setText(tr(f"secret.{mode}.ok"))
        own = f"secret.{mode}.cancel"                       # a mode may name its "no" (a meeting: "No passcode")
        self.cancel.setText(tr(own) if tr(own) != own else tr("secret.cancel"))
        self._style()
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self._place()
        next(iter(self.fields.values())).setFocus()

    def is_up(self) -> bool:
        return self.isVisible()

    def say(self, key: str) -> None:
        """Something wrong with what was typed: said on the card, which stays up."""
        self.message.setText(i18n.tr(key, self.language))
        for field in self.fields.values():
            field.clear()
        next(iter(self.fields.values())).setFocus()

    def submit(self) -> None:
        if not self.isVisible():
            return
        values = {name: field.text() for name, field in self.fields.items()}
        for field in self.fields.values():
            field.clear()                                # typed, used, gone from the screen
        if self.mode == "setup":
            if not values["passphrase"] or values["passphrase"] != values["passphrase_again"]:
                self.say("secret.mismatch.passphrase")
                return
            values = {"passphrase": values["passphrase"]}
        elif self.mode == "meeting":
            if not values["passcode"] or values["passcode"] != values["passcode_again"]:
                self.say("secret.mismatch.passcode")
                return
            values = {"passcode": values["passcode"]}
        elif not next(iter(values.values())):
            self.say("secret.empty")
            return
        self.answered.emit(self.mode, values)

    def close_card(self) -> None:
        for field in self.fields.values():
            field.clear()
        self.hide()

    def dismiss(self) -> None:
        mode = self.mode
        self.close_card()
        self.cancelled.emit(mode)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.dismiss()
        else:
            super().keyPressEvent(event)

    def _place(self) -> None:
        self.card.adjustSize()
        self.card.move((self.width() - self.card.width()) // 2, (self.height() - self.card.height()) // 2)

    def resizeEvent(self, event) -> None:
        self._place()
        super().resizeEvent(event)

    def mousePressEvent(self, event) -> None:
        event.accept()                                   # nothing beneath answers while it is up

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), colour(theme.BACKGROUND, 0.72))

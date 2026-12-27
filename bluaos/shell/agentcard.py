"""The agent cursor on the screen (docs/contract/AGENT-CURSOR.md): the small label at the corner of an agent's cursor,
the card that asks the person when they move while it works, and "Agents at work" (the right button held long).

They only show what bluaos/agentcursor.py decides and hand back what the person chose; none of them takes input but its
own buttons, and the label lets every click through.
"""

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from bluaos import i18n, theme

FLAGS = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
         | Qt.WindowType.X11BypassWindowManagerHint)


class CursorLabel(QWidget):
    """The agent's name at the lower right of its cursor; clicks go through it."""

    def __init__(self, label: str, parent: QWidget | None = None):
        super().__init__(parent, FLAGS | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.text = QLabel(label, self)
        self.text.setStyleSheet(f"QLabel {{ background: {theme.ACCENT}; color: {theme.TEXT}; border-radius: 6px;"
                                f" padding: 2px 7px; font: 600 11px '{theme.FONT}'; }}")
        self.text.adjustSize()
        self.resize(self.text.size())

    def follow(self, x: int, y: int) -> None:
        self.move(x + 18, y + 20)
        if not self.isVisible():
            self.show()
        self.raise_()


class CursorCard(QWidget):
    """"<Agent> is using the mouse: <why>" and the three choices."""

    CHOICES = ("background", "pause", "give-back")

    def __init__(self, choose, language, parent: QWidget | None = None):
        super().__init__(parent, FLAGS)
        self._choose = choose                    # (session id, choice) -> dict
        self._language = language
        self.session = ""
        self.setObjectName("agentCard")
        self.setStyleSheet(f"#agentCard {{ background: {theme.PANEL}; border: 1px solid {theme.LINE_STRONG};"
                           f" border-radius: 12px; }} QLabel {{ color: {theme.TEXT}; font: 13px '{theme.FONT}'; }}"
                           f" QPushButton {{ color: {theme.TEXT}; background: {theme.SURFACE}; border: 1px solid"
                           f" {theme.HAIRLINE}; border-radius: 8px; padding: 6px 12px; font: 13px '{theme.FONT}'; }}"
                           f" QPushButton:disabled {{ color: #5F7D96; }}")
        self.title = QLabel(self)
        self.title.setWordWrap(True)
        self.note = QLabel(self)
        self.note.setWordWrap(True)
        self.buttons = {choice: QPushButton(self) for choice in self.CHOICES}
        row = QHBoxLayout()
        for choice, button in self.buttons.items():
            button.clicked.connect(lambda _=False, c=choice: self._chosen(c))
            row.addWidget(button)
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 14)
        box.addWidget(self.title)
        box.addWidget(self.note)
        box.addLayout(row)

    def ask(self, session, near: QPoint) -> None:
        words = self._language()
        self.session = session.id
        self.title.setText(i18n.tr("agent.card.title", words).replace("{agent}", session.label)
                           + (f": {session.status or session.why}" if (session.status or session.why) else ""))
        for choice, button in self.buttons.items():
            button.setText(i18n.tr(f"agent.card.{choice}", words))
        self.buttons["background"].setEnabled(session.can_background)
        self.note.setText("" if session.can_background else
                          i18n.tr("agent.card.on_screen_only", words).replace("{agent}", session.label))
        self.note.setVisible(not session.can_background)
        self.adjustSize()
        self.move(near + QPoint(18, 44))
        self.show()
        self.raise_()

    def _chosen(self, choice: str) -> None:
        if self.session:
            self._choose(self.session, choice)
        self.hide()

    def done_with(self, session) -> None:
        if session.id == self.session:
            self.session = ""
            self.hide()


class AgentsPanel(QWidget):
    """"Agents at work": each agent in the background or paused, where it is, what it is doing; Show, Pause, Stop."""

    def __init__(self, choose, language, parent: QWidget | None = None):
        super().__init__(parent, FLAGS)
        self._choose = choose
        self._language = language
        self.setObjectName("agentsPanel")
        self.setStyleSheet(f"#agentsPanel {{ background: {theme.PANEL}; border: 1px solid {theme.LINE_STRONG};"
                           f" border-radius: 12px; }} QLabel {{ color: {theme.TEXT}; font: 13px '{theme.FONT}'; }}"
                           f" QPushButton {{ color: {theme.TEXT}; background: {theme.SURFACE}; border: 1px solid"
                           f" {theme.HAIRLINE}; border-radius: 8px; padding: 4px 10px; }}")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(16, 14, 16, 14)
        self.rows: dict[str, QWidget] = {}

    def show_at(self, agents: list[dict], at: QPoint) -> None:
        words = self._language()
        while self.box.count():
            item = self.box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.rows = {}
        head = QLabel(i18n.tr("agent.panel.title", words), self)
        head.setStyleSheet("font-weight: 600;")
        self.box.addWidget(head)
        for agent in agents:
            row = QWidget(self)
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 6, 0, 0)
            where = i18n.tr(f"agent.panel.{agent['state']}", words).replace("{until}", (agent.get("until") or "")[11:16])
            text = QLabel(f"<b>{agent['label']}</b> · {where}<br>{agent['status'] or agent['why']}", row)
            line.addWidget(text, 1)
            for choice in ("show", "pause", "stop"):
                button = QPushButton(i18n.tr(f"agent.panel.{choice}", words), row)
                button.clicked.connect(lambda _=False, s=agent["session"], c=choice: (self._choose(s, c), self.hide()))
                line.addWidget(button)
            self.box.addWidget(row)
            self.rows[agent["session"]] = row
        self.adjustSize()
        self.move(at)
        self.show()
        self.raise_()

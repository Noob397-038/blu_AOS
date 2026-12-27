"""The terminal as it is seen and typed into: a shell's screen drawn in fixed-width letters.

`TerminalView` is given a running shell (a bluaos.terminal.Terminal). It keeps a `Screen` of what the
shell has said, draws it, sizes the shell's terminal to the room it has, and turns keys into what a
shell expects to hear. The wheel (or Shift+PageUp) reads back what has gone by; Ctrl+Shift+V pastes.

It is only ever shown inside an open repair session (bluaos/shell/repair.py), which also ends it.
"""

import math

from PyQt6.QtCore import QPointF, QRectF, QSocketNotifier, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QFontMetricsF, QPainter, QPen
from PyQt6.QtWidgets import QApplication, QWidget

from bluaos import fonts
from bluaos.terminal import PLAIN, Screen, Style, Terminal

# A terminal is dark whatever the shell around it looks like: what programs colour their output for.
BACKGROUND, TEXT = "#0A0C10", "#D7DAE0"
LETTER = 14                 # pixels
PAD = 10                    # between the letters and the widget's edge
SMALLEST = (4, 20)          # rows and columns it is never made smaller than
WHEEL_LINES = 3

_MOD = Qt.KeyboardModifier
_KEY = Qt.Key
# What each key that is not a letter is sent as (the xterm way, which is what TERM says this is).
KEYS = {
    _KEY.Key_Return: b"\r", _KEY.Key_Enter: b"\r", _KEY.Key_Backspace: b"\x7f", _KEY.Key_Tab: b"\t",
    _KEY.Key_Backtab: b"\x1b[Z", _KEY.Key_Escape: b"\x1b",
    _KEY.Key_Insert: b"\x1b[2~", _KEY.Key_Delete: b"\x1b[3~", _KEY.Key_PageUp: b"\x1b[5~", _KEY.Key_PageDown: b"\x1b[6~",
    _KEY.Key_F1: b"\x1bOP", _KEY.Key_F2: b"\x1bOQ", _KEY.Key_F3: b"\x1bOR", _KEY.Key_F4: b"\x1bOS",
    _KEY.Key_F5: b"\x1b[15~", _KEY.Key_F6: b"\x1b[17~", _KEY.Key_F7: b"\x1b[18~", _KEY.Key_F8: b"\x1b[19~",
    _KEY.Key_F9: b"\x1b[20~", _KEY.Key_F10: b"\x1b[21~", _KEY.Key_F11: b"\x1b[23~", _KEY.Key_F12: b"\x1b[24~",
}
# The arrows, Home and End: one letter each, sent three ways (plain, as a full-screen program asked, with Shift/Alt/Ctrl).
MOVES = {_KEY.Key_Up: b"A", _KEY.Key_Down: b"B", _KEY.Key_Right: b"C", _KEY.Key_Left: b"D",
         _KEY.Key_Home: b"H", _KEY.Key_End: b"F"}
# Ctrl with a key that is not a letter.
CONTROLS = {_KEY.Key_Space: b"\x00", _KEY.Key_At: b"\x00", _KEY.Key_2: b"\x00", _KEY.Key_BracketLeft: b"\x1b",
            _KEY.Key_Backslash: b"\x1c", _KEY.Key_BracketRight: b"\x1d", _KEY.Key_AsciiCircum: b"\x1e", _KEY.Key_6: b"\x1e",
            _KEY.Key_Underscore: b"\x1f", _KEY.Key_Minus: b"\x1f", _KEY.Key_Slash: b"\x1f", _KEY.Key_Question: b"\x7f",
            _KEY.Key_8: b"\x7f"}
PASTE_START, PASTE_END = b"\x1b[200~", b"\x1b[201~"


def typed(key: int, modifiers, text: str, application: bool = False) -> bytes:
    """What a key press is to the shell. Nothing for a key that is only held (Shift, Ctrl) or that is the shell's own (Super)."""
    shift, alt, ctrl = (bool(modifiers & m) for m in (_MOD.ShiftModifier, _MOD.AltModifier, _MOD.ControlModifier))
    if modifiers & _MOD.MetaModifier:
        return b""
    if key in MOVES:
        held = 1 + shift + 2 * alt + 4 * ctrl
        if held > 1:
            return b"\x1b[1;%d" % held + MOVES[key]
        return (b"\x1bO" if application else b"\x1b[") + MOVES[key]
    said = b""
    if key in KEYS:
        said = KEYS[key]
    elif ctrl and _KEY.Key_A <= key <= _KEY.Key_Z:
        said = bytes([key - _KEY.Key_A + 1])
    elif ctrl and key in CONTROLS:
        said = CONTROLS[key]
    elif text and not (len(text) == 1 and ord(text) < 32 and not ctrl):
        said = text.encode("utf-8", "replace")
    return b"\x1b" + said if alt and said else said


def pasted(text: str, bracketed: bool = False) -> bytes:
    """Text from the clipboard as the shell hears it: each line ended as the Return key ends one. A program that
    asked to be told is told where it starts and ends, and the text cannot say that it has ended itself."""
    data = text.replace("\r\n", "\r").replace("\n", "\r").encode("utf-8", "replace")
    if not bracketed:
        return data
    return PASTE_START + data.replace(PASTE_END, b"") + PASTE_END


def fixed_font(pixels: int = LETTER) -> QFont:
    """The machine's fixed-width face: every letter as wide as every other, which a terminal's columns need."""
    face = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    face.setStyleHint(QFont.StyleHint.Monospace)
    face.setFixedPitch(True)
    face.setPixelSize(pixels)
    face.setKerning(False)
    if fonts.BANGLA not in QFont.substitutes(face.family()):
        QFont.insertSubstitution(face.family(), fonts.BANGLA)      # a fixed-width face has no Bangla: a file's name may
    return face


class TerminalView(QWidget):
    ended = pyqtSignal()        # the shell has gone: it was left with `exit`, or it was ended from outside

    def __init__(self, parent: QWidget, terminal: Terminal):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.terminal: Terminal | None = terminal
        self.screen = Screen()
        self.back = 0                         # how many lines up what has gone by a person has scrolled
        self.face = fixed_font()
        self.bold_face = QFont(self.face)
        self.bold_face.setBold(True)
        metrics = QFontMetricsF(self.face)
        self.cell_w = max(1.0, metrics.horizontalAdvance("M"))
        self.cell_h = float(math.ceil(metrics.height()))
        self._ascent = metrics.ascent()
        self._paint_soon = QTimer(self)       # a burst of output is drawn once, not once a line
        self._paint_soon.setSingleShot(True)
        self._paint_soon.setInterval(16)
        self._paint_soon.timeout.connect(self.update)
        self._notifier = QSocketNotifier(terminal.fileno(), QSocketNotifier.Type.Read, self)
        self._notifier.activated.connect(self._heard)

    # --- the shell at the other end -----------------------------------------------------------------

    def let_go(self) -> None:
        """Stop listening to the shell: it is about to be ended, or has gone. Called before its terminal is closed."""
        self._notifier.setEnabled(False)
        self.terminal = None

    def _heard(self, *_) -> None:
        if self.terminal is None:
            return
        try:
            said = self.terminal.read()
        except EOFError:
            self.let_go()
            self.ended.emit()
            return
        if not said:
            return
        self.screen.feed(said)
        if self.screen.replies:
            self.terminal.write(bytes(self.screen.replies))
            self.screen.replies.clear()
        if not self._paint_soon.isActive():
            self._paint_soon.start()

    def send(self, data: bytes) -> None:
        if data and self.terminal is not None:
            self.back = 0                     # typing goes where the cursor is: show it
            self.terminal.write(data)
            self.update()

    def paste(self) -> None:
        text = QApplication.clipboard().text()
        if text:
            self.send(pasted(text, self.screen.bracketed_paste))

    # --- its size -----------------------------------------------------------------------------------

    def size_in_cells(self) -> tuple[int, int]:
        """The rows and columns that fit in the room this has."""
        return (max(SMALLEST[0], int((self.height() - 2 * PAD) / self.cell_h)),
                max(SMALLEST[1], int((self.width() - 2 * PAD) / self.cell_w)))

    def resizeEvent(self, event) -> None:
        rows, cols = self.size_in_cells()
        if (rows, cols) != (self.screen.rows, self.screen.cols):
            self.screen.resize(rows, cols)
            if self.terminal is not None:
                self.terminal.resize(rows, cols)
        super().resizeEvent(event)

    # --- keys and the wheel -------------------------------------------------------------------------

    def event(self, event) -> bool:
        if event.type() == event.Type.ShortcutOverride and not event.modifiers() & _MOD.MetaModifier:
            event.accept()                    # every key is the shell's: no shortcut of ours takes a letter or a Ctrl+C from it
            return True                       # (but Super is ours: Super+L still locks the machine from here)
        return super().event(event)

    def focusNextPrevChild(self, forward: bool) -> bool:
        return False                          # Tab completes a word here; it does not move to the next button

    def keyPressEvent(self, event) -> None:
        key, modifiers = event.key(), event.modifiers()
        event.accept()
        if modifiers == _MOD.ShiftModifier and key in (_KEY.Key_PageUp, _KEY.Key_PageDown):
            self.scroll((self.screen.rows - 1) * (1 if key == _KEY.Key_PageUp else -1))
        elif (modifiers == _MOD.ControlModifier | _MOD.ShiftModifier and key == _KEY.Key_V) \
                or (modifiers == _MOD.ShiftModifier and key == _KEY.Key_Insert):
            self.paste()
        else:
            self.send(typed(key, modifiers, event.text(), self.screen.keys_as_application))

    def scroll(self, lines: int) -> None:
        """Read back what has gone by: `lines` further up (or, negative, back down)."""
        self.back = min(max(self.back + lines, 0), len(self.screen.history))
        self.update()

    def wheelEvent(self, event) -> None:
        steps = event.angleDelta().y() / 120
        if steps:
            if self.screen.alternate:         # a pager or an editor has the screen: the wheel is its arrow keys
                arrow = typed(_KEY.Key_Up if steps > 0 else _KEY.Key_Down, _MOD.NoModifier, "", self.screen.keys_as_application)
                self.send(arrow * WHEEL_LINES)
            else:
                self.scroll(round(steps * WHEEL_LINES) or (1 if steps > 0 else -1))
        event.accept()

    def mousePressEvent(self, event) -> None:
        self.setFocus()
        event.accept()

    def focusInEvent(self, event) -> None:
        self.update()
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:
        self.update()
        super().focusOutEvent(event)

    # --- how it looks -------------------------------------------------------------------------------

    @staticmethod
    def colours(style: Style) -> tuple[QColor, QColor | None]:
        """The colour of a cell's letter, and of the cell behind it (None: the terminal's own)."""
        fg, bg = style.fg or TEXT, style.bg
        if style.reverse:
            fg, bg = bg or BACKGROUND, fg
        ink = QColor(fg)
        if style.dim:
            ink.setAlphaF(0.6)
        return ink, QColor(bg) if bg else None

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(BACKGROUND))
        screen, cell_w, cell_h = self.screen, self.cell_w, self.cell_h
        for row, line in enumerate(screen.shown(self.back)):
            y, at, end = PAD + row * cell_h, 0, min(len(line), screen.cols)
            while at < end:
                letter, style = line[at]
                stop = at + 1
                if letter.isascii():          # letters in one style are drawn together; anything else in its own cell
                    while stop < end and line[stop][1] is style and line[stop][0].isascii():
                        stop += 1
                x, text = PAD + at * cell_w, "".join(cell[0] for cell in line[at:stop])
                at, wide = stop, (stop - at) * cell_w
                if style is PLAIN and text.isspace():
                    continue                  # most of a screen: nothing to draw
                ink, behind = self.colours(style)
                if behind is not None:
                    p.fillRect(QRectF(x, y, wide, cell_h), behind)
                if not text.isspace():
                    p.setFont(self.bold_face if style.bold else self.face)
                    p.setPen(ink)
                    p.drawText(QPointF(x, y + self._ascent), text)
                if style.underline:
                    p.setPen(QPen(ink, 1))
                    p.drawLine(QPointF(x, y + cell_h - 1.5), QPointF(x + wide, y + cell_h - 1.5))
        if screen.cursor_shown and self.back == 0 and self.terminal is not None:
            box = QRectF(PAD + screen.x * cell_w, PAD + screen.y * cell_h, cell_w, cell_h)
            if self.hasFocus():
                p.fillRect(box, QColor(TEXT))
                letter = screen.lines[screen.y][screen.x][0]
                if not letter.isspace():
                    p.setFont(self.face)
                    p.setPen(QColor(BACKGROUND))
                    p.drawText(QPointF(box.left(), box.top() + self._ascent), letter)
            else:
                p.setPen(QPen(QColor(TEXT), 1))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(box.adjusted(0.5, 0.5, -0.5, -0.5))

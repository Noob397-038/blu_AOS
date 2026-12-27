"""Typing that a layout alone does not do: Bangla by sound (Avro Phonetic), and English in the boxes that
take only English.

**Avro.** While Bangla (Avro Phonetic) is in use (bluaos/keyboard.py), the keys are English's and what is
typed goes to Avro's own engine (bluaos/avro.py) instead of straight into the text. The word so far is
shown in the text, underlined, and the words Avro offers for it in a list beneath, with what was typed at
the top, the way Avro users know it:

    Space, Enter, Tab   put the word in (the one picked in the list), then do what they do
    Up, Down            another word from the list; that one is offered first for it next time
    Backspace           takes a letter off the word
    Escape              puts in what was typed, as typed, in English
    a click             puts the word in, then does what it does; a click on a word in the list puts that one in
    Ctrl, Alt, Super    put the word in, then the shortcut does what it does

It is done for the whole shell at once, the way an input method is: a key is taken where it first arrives,
before any window or web page has it, and the word goes to whatever has the keyboard as Qt's own
input-method events. So it is the same in the shell's own boxes, the apps' pages, the Setup Wizard and web
pages in the Browser, and none of them needs to know about it. Where nothing takes text (a button, a page
with no box in it), the keys are left alone, so a page's own shortcuts still work; so is the developer's
terminal, which is typed in English.

**English where only English goes.** A password box always types English, and so does a box for an email
address, a web address or a number. Avro leaves them alone, and a fixed layout's keys (Probhat's, or a
pack's) are turned into the ones English has at the same place, so a password is the same password
whichever layout is in use. Qt says what a box takes (its input-method hints): a password box is "hidden
text" in Qt's own boxes and in web pages alike.
"""

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, QSize, Qt, QTimer, QVariant, pyqtSignal
from PyQt6.QtGui import (QFont, QFontMetrics, QGuiApplication, QInputMethodEvent, QInputMethodQueryEvent, QKeyEvent, QPainter,
                         QPen, QTextCharFormat, QWindow)
from PyQt6.QtWidgets import QApplication, QWidget

from bluaos import theme
from bluaos.avro import Avro, AvroError
from bluaos.keyboard import KeyboardService
from bluaos.shell.cards import blend, colour, font

_HINT = Qt.InputMethodHint
# What a box can say about itself that means English only.
ENGLISH_ONLY = 0
for _hint in (_HINT.ImhHiddenText, _HINT.ImhSensitiveData, _HINT.ImhLatinOnly, _HINT.ImhEmailCharactersOnly,
              _HINT.ImhUrlCharactersOnly, _HINT.ImhDigitsOnly, _HINT.ImhFormattedNumbersOnly,
              _HINT.ImhDialableCharactersOnly):
    ENGLISH_ONLY |= _hint.value

_KEY = Qt.Key
_MOD = Qt.KeyboardModifier
SHORTCUT_KEYS = _MOD.ControlModifier | _MOD.AltModifier | _MOD.MetaModifier
SHORTCUT_KEYS_ALONE = {_KEY.Key_Control, _KEY.Key_Alt, _KEY.Key_AltGr, _KEY.Key_Meta, _KEY.Key_Super_L, _KEY.Key_Super_R}
# Keys that put the word in and then go on to do what they do (ibus-avro's own list, with its list upright).
PUTS_IN = {_KEY.Key_Space, _KEY.Key_Return, _KEY.Key_Enter, _KEY.Key_Tab, _KEY.Key_Backtab, _KEY.Key_Insert,
           _KEY.Key_Delete, _KEY.Key_Home, _KEY.Key_End, _KEY.Key_PageUp, _KEY.Key_PageDown, _KEY.Key_Left,
           _KEY.Key_Right, _KEY.Key_Up, _KEY.Key_Down}
CAPS_LOCK = 0x2                 # X's Lock bit, in a key's native modifiers

ROW = 34                        # one word in the list
HEAD = 26                       # what was typed, above the words
PAD = 6
GAP = 4                         # between the text and the list
MIN_WIDTH = 132


def _length(text: str) -> int:
    """How long Qt counts a piece of text (in UTF-16 units)."""
    return len(text.encode("utf-16-le")) // 2


def _ask(target: QObject | None, what: Qt.InputMethodQuery):
    """What a box says about itself (as an input method asks it), or None."""
    if target is None or sip.isdeleted(target):
        return None
    query = QInputMethodQueryEvent(what)
    QApplication.sendEvent(target, query)
    return query.value(what)


def _focus(arrived_at: QObject) -> QObject | None:
    """What has the keyboard, for a key that arrived at this window or widget. Qt says so for the window it counts
    as active; with no window manager (the machine's own screen) it may count none as active and still hand the
    keys to the box that has the keyboard inside the window, so the window is asked too."""
    focus = QGuiApplication.focusObject()
    if focus is None and isinstance(arrived_at, QWindow):
        focus = arrived_at.focusObject()
    if focus is None and isinstance(arrived_at, QWidget):
        focus = arrived_at.focusWidget() or arrived_at
    return focus


class Typing(QObject):
    """Installed on the application: QApplication.instance().installEventFilter(typing)."""

    def __init__(self, keyboard: KeyboardService, engine: Avro | None = None, parent: QObject | None = None):
        super().__init__(parent)
        self.keyboard = keyboard
        self.engine = engine if engine is not None else Avro()
        self.broken = False             # the engine would not load: Avro types English rather than nothing
        self.typed = ""                 # the word so far, as typed (English letters)
        self.words: list[str] = []      # what Avro offers for it, best first
        self.chosen = 0                 # which of them is picked
        self.list = Suggestions()
        self.list.picked.connect(self._picked)
        self._target: QObject | None = None     # what the word is being typed into
        self._focus: QObject | None = None      # what has the keyboard, for the key being decided on
        self._where: object = None              # what kind of box it is, as it said when the word began
        self._anchor: QRect | None = None       # where the word starts on the screen: the list hangs from it
        self._seen: tuple | None = None         # the key last decided on, and what was decided
        self._answer = False
        self._held: set[int] = set()            # keys taken on the way down: their way up is taken too
        keyboard.subscribe(self._layout_changed)
        QGuiApplication.instance().focusObjectChanged.connect(self._focus_moved)

    def avro(self) -> bool:
        return self.keyboard.active().engine == "avro" and not self.broken

    # --- what arrives ---------------------------------------------------------------------------------

    def eventFilter(self, obj, event) -> bool:
        kind = event.type()
        if kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            # A key is handed on from the window to what has the keyboard, and each hand-over comes through
            # here: it is decided once, where it first arrives, and the same answer is given after that.
            mark = (sip.unwrapinstance(event), kind, event.key(), event.timestamp())
            if mark != self._seen:
                self._seen = mark
                self._focus = _focus(obj)
                self._answer = self._key(obj, event)
            return self._answer
        if kind == QEvent.Type.ShortcutOverride and self.typed:
            if event.modifiers() & SHORTCUT_KEYS:
                self.commit()                       # the shortcut goes ahead, with the word put in first
                return False
            event.accept()                          # a word is being typed: the key is the word's, not a shortcut's
            return True
        if kind == QEvent.Type.MouseButtonPress and self.typed and not self.list.under(event.globalPosition().toPoint()):
            self.commit()
        return False

    def _key(self, obj, event) -> bool:
        press = event.type() == QEvent.Type.KeyPress
        if not press and event.key() in self._held:
            self._held.discard(event.key())
            return True
        if press and self.typed and self._focus is not self._target:
            self.commit()                   # the keyboard went elsewhere without a word said (no window manager)
        if press and self.typed and self._ended_by_the_page():
            self._let_go()
        takes_text, english_only = self._field()
        if english_only or not takes_text:
            if press and self.typed:
                if self._target is self._focus:
                    self._let_go()          # still the same page, now in a password box: the page put the word in itself
                else:
                    self.commit()
            return english_only and self._in_english(obj, event)
        if not press or not self.avro():
            return False
        taken = self._avro(event)
        if taken:
            self._held.add(event.key())
        return taken

    def _kind(self) -> object:
        """What kind of box has the keyboard, as it says itself (its input-method hints)."""
        return _ask(self._focus, Qt.InputMethodQuery.ImHints)

    def _ended_by_the_page(self) -> bool:
        """Whether a web page took the keyboard to another kind of box while a word was being typed (from a
        script, say). The page has then put the word in where it was being typed, itself, so it is not put in
        again. (A page's boxes all live in one Qt object, so it is what the box says it is that tells them apart:
        the text around the cursor would too, but a page says that a moment late.)"""
        return self._target is not None and self._target is self._focus and self._kind() != self._where

    def _field(self) -> tuple[bool, bool]:
        """Whether what has the keyboard takes text, and whether it takes only English."""
        if not _ask(self._focus, Qt.InputMethodQuery.ImEnabled):
            return False, False
        hints = self._kind()
        hints = hints if isinstance(hints, int) else getattr(hints, "value", 0)
        return True, bool(hints & ENGLISH_ONLY)

    # --- English only ---------------------------------------------------------------------------------

    def _in_english(self, obj, event) -> bool:
        """A key of a fixed layout that is not English (Probhat's), typed into a box that takes only English:
        handed on as the key English has at the same place. Whether it was."""
        layout = self.keyboard.active()
        text = event.text()
        if layout.engine or layout.id == "us" or not text or all(ord(c) < 0x7F for c in text):
            return False
        shift = bool(event.modifiers() & _MOD.ShiftModifier)
        english = self.keyboard.latin(event.nativeScanCode(), shift, bool(event.nativeModifiers() & CAPS_LOCK))
        if len(english) != 1:
            return False
        key = ord(english.upper()) if english.isalpha() else ord(english)
        twin = QKeyEvent(event.type(), key, event.modifiers(), event.nativeScanCode(), ord(english),
                         event.nativeModifiers(), english, event.isAutoRepeat(), event.count())
        QApplication.sendEvent(obj, twin)
        return True

    # --- Avro -----------------------------------------------------------------------------------------

    def _avro(self, event) -> bool:
        """A key while Avro is in use: whether it was taken for the word."""
        key, text, held = event.key(), event.text(), event.modifiers()
        if key in (_KEY.Key_Shift, _KEY.Key_CapsLock):
            return False
        if held & SHORTCUT_KEYS or key in SHORTCUT_KEYS_ALONE:
            self.commit()
            return False
        if len(text) == 1 and 33 <= ord(text) <= 126:           # a letter, a digit or a mark: ibus-avro's own range
            if not self.typed:
                self._target = self._focus
                self._where = self._kind()
                self._anchor = self._caret()
            self.typed += text
            self._suggest()
            return True
        if not self.typed:
            return False
        if key == _KEY.Key_Backspace:
            self.typed = self.typed[:-1]
            if self.typed:
                self._suggest()
            else:
                self._send(QInputMethodEvent("", []))
                self._reset()
            return True
        if key == _KEY.Key_Escape:
            self.commit(as_typed=True)
            return True
        if key in (_KEY.Key_Up, _KEY.Key_Down) and len(self.words) > 1:
            self._pick((self.chosen + (1 if key == _KEY.Key_Down else -1)) % len(self.words))
            return True
        if key in PUTS_IN:
            self.commit()
        return False

    def _suggest(self) -> None:
        try:
            self.words, self.chosen = self.engine.suggest(self.typed)
        except AvroError:
            self.broken = True                  # from now on Avro types English, starting with what was just typed
            self.commit(as_typed=True)
            return
        self._show()

    def _show(self) -> None:
        word = self.words[self.chosen]
        underline = QTextCharFormat()
        underline.setFontUnderline(True)
        attribute = QInputMethodEvent.Attribute
        kind = QInputMethodEvent.AttributeType
        self._send(QInputMethodEvent(word, [attribute(kind.TextFormat, 0, _length(word), underline),
                                            attribute(kind.Cursor, _length(word), 1, QVariant())]))
        self.list.show_words(self.typed, self.words, self.chosen, self._anchor, self._target)

    def _pick(self, index: int) -> None:
        self.chosen = index
        try:
            self.engine.chose(self.typed, self.words[index])
        except AvroError:
            pass
        self._show()

    def _picked(self, index: int) -> None:
        """A word in the list was clicked."""
        if self.typed and 0 <= index < len(self.words):
            self._pick(index)
            self.commit()

    def commit(self, as_typed: bool = False) -> None:
        """Put the word into the text: the one picked, or what was typed as it was typed."""
        if not self.typed:
            return
        self._focus = QGuiApplication.focusObject() or self._focus
        if self._ended_by_the_page():
            self._let_go()
            return
        word = self.typed if as_typed or not self.words else self.words[self.chosen]
        done = QInputMethodEvent("", [])
        done.setCommitString(word)
        self._send(done)
        if not as_typed and not self.broken:
            try:
                self.engine.committed(self.typed, word)
            except AvroError:
                pass
        self._reset()

    def _send(self, event: QInputMethodEvent) -> None:
        target = self._target
        if target is not None and not sip.isdeleted(target):
            QApplication.sendEvent(target, event)

    def _let_go(self) -> None:
        """Forget the word without putting it in: the page already has. It is told there is nothing being typed any
        more, or it goes on waiting for the word and takes no keys meanwhile."""
        self._send(QInputMethodEvent("", []))
        self._reset()

    def _reset(self) -> None:
        self.typed, self.words, self.chosen = "", [], 0
        self._target = self._where = self._anchor = None
        self.list.hide()

    def _caret(self) -> QRect | None:
        """Where the text cursor is on the screen, or None if what has the keyboard does not say."""
        rect = _ask(self._focus, Qt.InputMethodQuery.ImCursorRectangle)
        if isinstance(self._focus, QWidget) and isinstance(rect, (QRect, QRectF)) and rect.isValid():
            rect = QRectF(rect)
            return QRect(self._focus.mapToGlobal(rect.topLeft().toPoint()), rect.size().toSize())
        window = QGuiApplication.focusWindow()        # anything else that takes text: as Qt itself places it
        rect = QGuiApplication.inputMethod().cursorRectangle()
        if window is None or not rect.isValid():
            return None
        return QRect(window.mapToGlobal(rect.topLeft().toPoint()), rect.size().toSize())

    # --- what happens around it -----------------------------------------------------------------------

    def _focus_moved(self, now) -> None:
        if self.typed and now is not self._target:
            self._focus = now
            self.commit()                       # into the box it was being typed into, before the keyboard left it

    def _layout_changed(self) -> None:
        self.commit()
        if self.avro() and not self.engine.loaded():
            QTimer.singleShot(0, self._warm)   # once the layout's change has been shown: it takes a moment

    def _warm(self) -> None:
        try:
            self.engine.load()
        except AvroError:
            self.broken = True


class Suggestions(QWidget):
    """The list of words Avro offers, hung beneath the word being typed: what was typed at the top, then the
    words, the picked one lit. It never takes the keyboard; a click on a word puts it in."""

    picked = pyqtSignal(int)

    def __init__(self):
        super().__init__(None)
        self.setObjectName("avro-suggestions")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.typed = ""
        self.words: list[str] = []
        self.chosen = 0
        self.hide()

    def show_words(self, typed: str, words: list[str], chosen: int, anchor: QRect | None, target: QObject | None) -> None:
        self.typed, self.words, self.chosen = typed, list(words), chosen
        focus = target if isinstance(target, QWidget) else QApplication.focusWidget()
        home = focus.window() if focus is not None else None
        if home is None:
            self.hide()
            return
        if self.parentWidget() is not home:
            self.setParent(home)
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        word_font, typed_font = font(17), font(12, QFont.Weight.Medium)
        widest = max([QFontMetrics(word_font).horizontalAdvance(w) for w in self.words]
                     + [QFontMetrics(typed_font).horizontalAdvance(typed)])
        width, height = max(MIN_WIDTH, widest + 4 * PAD + 8), HEAD + len(self.words) * ROW + 2 * PAD
        room = home.rect()
        if anchor is None:                      # what has the keyboard does not say where its cursor is: under it
            anchor = QRect(focus.mapToGlobal(QPoint(0, 0)), QSize(1, focus.height()))
        start = home.mapFromGlobal(anchor.topLeft())
        x = min(max(start.x() - PAD, 0), max(room.width() - width, 0))
        below = start.y() + anchor.height() + GAP
        y = below if below + height <= room.height() or start.y() - GAP - height < 0 else start.y() - GAP - height
        self.setGeometry(x, y, width, height)
        self.raise_()
        self.show()
        self.update()

    def under(self, point: QPoint) -> bool:
        """Whether a point on the screen is on the list."""
        return self.isVisible() and self.rect().contains(self.mapFromGlobal(point))

    def row_at(self, y: float) -> int:
        index = int((y - PAD - HEAD) // ROW)
        return index if 0 <= index < len(self.words) and y >= PAD + HEAD else -1

    def mousePressEvent(self, event) -> None:
        index = self.row_at(event.position().y())
        if event.button() == Qt.MouseButton.LeftButton and index >= 0:
            self.picked.emit(index)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(blend(theme.HAIRLINE, theme.TEXT, 0.18), 1))
        p.setBrush(colour(theme.PANEL))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 11, 11)
        p.setFont(font(12, QFont.Weight.Medium))
        p.setPen(colour(theme.TEXT, 0.5))
        p.drawText(QRectF(2 * PAD, PAD, self.width() - 4 * PAD, HEAD), Qt.AlignmentFlag.AlignVCenter, self.typed)
        p.setFont(font(17))
        for index, word in enumerate(self.words):
            row = QRectF(PAD, PAD + HEAD + index * ROW, self.width() - 2 * PAD, ROW)
            if index == self.chosen:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(blend(theme.SURFACE, theme.TEXT, 0.08))
                p.drawRoundedRect(row.adjusted(0, 1, 0, -1), 8, 8)
            p.setPen(colour(theme.TEXT, 1.0 if index == self.chosen else 0.72))
            p.drawText(row.adjusted(PAD, 0, -PAD, 0), Qt.AlignmentFlag.AlignVCenter, word)

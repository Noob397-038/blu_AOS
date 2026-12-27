"""A terminal's screen: what a shell has said, once every escape sequence in it has been obeyed.

The developer's session is a terminal on the machine itself, in recovery mode, behind the repair
unlock (bluaos.repair). The machine has no terminal program to borrow, so this is one. `Screen` takes
what the shell says, as bytes, and keeps the grid of letters a person would see. What draws it and
turns keys into what the shell hears is bluaos/shell/terminal.py; the shell itself is a `Terminal`
(bluaos/system/terminal.py).

It keeps what `TERM=xterm-256color` promises closely enough for a shell, an editor, a pager and the
system's own tools (bash, nano, vi, less, top, journalctl, systemctl). What it does not do: report the
mouse, give wide letters two cells, or lay a line out again when the size changes.
"""

import codecs
import re
import unicodedata
from collections import deque
from dataclasses import dataclass, replace
from itertools import islice
from typing import Protocol

TERM = "xterm-256color"           # what the shell is told it is talking to
ROWS, COLS = 24, 80               # until whatever shows it says how much room there is
HISTORY = 2000                    # lines kept after they have gone off the top
LONGEST_SEQUENCE = 256            # an escape sequence longer than this is not one: it is dropped
LONGEST_STRING = 4096             # and a title or the like longer than this


class TerminalError(Exception):
    """The shell could not be started."""


class Terminal(Protocol):
    """A shell running on a terminal of its own."""

    def fileno(self) -> int: ...                        # what to watch to know it has said something
    def read(self) -> bytes: ...                        # what it has said since: b"" for nothing yet; EOFError once it has ended
    def write(self, data: bytes) -> None: ...           # what was typed
    def resize(self, rows: int, cols: int) -> None: ...
    def alive(self) -> bool: ...
    def close(self) -> None: ...                        # end it, and everything it started, now


@dataclass(frozen=True)
class Style:
    fg: str | None = None         # "#rrggbb"; None is the terminal's own colour
    bg: str | None = None
    bold: bool = False
    dim: bool = False
    italic: bool = False
    underline: bool = False
    reverse: bool = False


PLAIN = Style()
BLANK = (" ", PLAIN)              # a cell is (what is in it, how it is drawn)

# The sixteen colours a program asks for by number: eight, then the same eight brighter.
PALETTE = ("#1C1F26", "#E05561", "#8CC265", "#D18F52", "#4AA5F0", "#C162DE", "#42B3C2", "#D7DAE0",
           "#5A6374", "#FF616E", "#A5E075", "#F0A45D", "#4DC4FF", "#DE73FF", "#4CD1E0", "#FFFFFF")
# The letters that stand for line-drawing pieces while a program has asked for them (boxes, in menus and dialogs).
_LINE_DRAWING = str.maketrans("`afgjklmnopqrstuvwxyz{|}~", "◆▒°±┘┐┌└┼⎺⎻─⎼⎽├┤┴┬│≤≥π≠£·")
_PLAIN_RUN = re.compile(r"[^\x00-\x1f\x7f]+")
_JOINERS = "\u200c\u200d\ufe0e\ufe0f"     # these, like accents and vowel signs, belong to the letter before them


def colour_256(number: int) -> str:
    """One of the 256 colours by its number: the sixteen, a 6x6x6 cube, then 24 greys."""
    number = min(max(number, 0), 255)
    if number < 16:
        return PALETTE[number]
    if number < 232:
        number -= 16
        level = lambda step: 0 if step == 0 else 55 + 40 * step       # noqa: E731
        return "#%02X%02X%02X" % (level(number // 36), level(number // 6 % 6), level(number % 6))
    grey = 8 + 10 * (number - 232)
    return "#%02X%02X%02X" % (grey, grey, grey)


class Screen:
    def __init__(self, rows: int = ROWS, cols: int = COLS, history: int = HISTORY):
        self.rows, self.cols = max(1, rows), max(1, cols)
        self.history: deque[list] = deque(maxlen=history)      # lines that have gone off the top, oldest first
        self.replies = bytearray()        # what the terminal itself answers when asked (where the cursor is): to be written back
        self.title = ""
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.reset()

    def reset(self) -> None:
        """As a terminal is when it is switched on. What has scrolled away is kept."""
        self.lines = [self._blank_line() for _ in range(self.rows)]
        self.x = self.y = 0
        self.style = PLAIN
        self.top, self.bottom = 0, self.rows - 1      # the part that scrolls
        self.keys_as_application = False              # the arrow keys are sent the way full-screen programs ask for
        self.autowrap = True
        self.insert = False                           # what is typed pushes the rest of the line along
        self.cursor_shown = True
        self.bracketed_paste = False                  # the program wants to be told where a paste starts and ends
        self.alternate = False                        # a full-screen program has the screen; the shell's is kept
        self._kept: tuple | None = None               # (lines, x, y) of the shell's screen meanwhile
        self._saved = (0, 0, PLAIN)
        self._wrap_next = False                       # the last cell of the line is full: the next letter starts a new line
        self._state, self._buf, self._kind = "ground", "", ""
        self._graphics, self._shift, self._which = [False, False], 0, 0
        self._last = " "

    def _blank_line(self, cell: tuple = BLANK) -> list:
        return [cell] * self.cols

    def _blank(self) -> tuple:
        """An erased cell: empty, in the background colour in use."""
        return (" ", Style(bg=self.style.bg)) if self.style.bg else BLANK

    # --- what is shown ------------------------------------------------------------------------------

    def shown(self, back: int = 0) -> list[list]:
        """The lines on the screen; `back` lines further up, when a person has scrolled to read what went by."""
        if back <= 0 or self.alternate or not self.history:
            return self.lines
        back = min(back, len(self.history))
        past = list(islice(self.history, len(self.history) - back, None))
        return (past + self.lines)[:self.rows]

    def text(self, back: int = 0) -> list[str]:
        """The same as plain lines of text, without what trails each one."""
        return ["".join(cell[0] for cell in line).rstrip() for line in self.shown(back)]

    # --- taking what the shell says -----------------------------------------------------------------

    def feed(self, data: bytes) -> None:
        text = self._decoder.decode(data)
        at, end = 0, len(text)
        while at < end:
            if self._state == "ground":
                run = _PLAIN_RUN.match(text, at)
                if run:
                    self._write(run.group())
                    at = run.end()
                    continue
            self._take(text[at])
            at += 1

    def _take(self, ch: str) -> None:
        state = self._state
        if state == "ground":
            self._control(ch)
        elif state == "esc":
            self._escape(ch)
        elif state == "csi":
            if "@" <= ch <= "~":
                self._state = "ground"
                self._sequence(self._buf, ch)
            elif ch < " ":
                self._control(ch)                     # a control in the middle of a sequence is obeyed where it stands
            elif len(self._buf) < LONGEST_SEQUENCE:
                self._buf += ch
            else:
                self._state = "ground"
        elif state == "string":                       # a title, or something only another terminal understands
            if ch == "\x07" or ch == "\x1b":
                self._state = "esc" if ch == "\x1b" else "ground"
                self._string(self._buf)
            elif len(self._buf) < LONGEST_STRING:
                self._buf += ch
        elif state == "charset":
            self._graphics[self._which] = ch == "0"
            self._state = "ground"
        else:                                         # "skip": one more letter belongs to something not acted on
            self._state = "ground"

    def _control(self, ch: str) -> None:
        if ch == "\x1b":
            self._state, self._buf = "esc", ""
        elif ch == "\r":
            self.x, self._wrap_next = 0, False
        elif ch in "\n\x0b\x0c":
            self._wrap_next = False
            self._line_feed()
        elif ch == "\b":
            self.x, self._wrap_next = max(0, self.x - 1), False
        elif ch == "\t":
            self.x, self._wrap_next = min(self.cols - 1, (self.x // 8 + 1) * 8), False
        elif ch == "\x0e":
            self._shift = 1
        elif ch == "\x0f":
            self._shift = 0
        # the bell and the rest are nothing to show

    def _escape(self, ch: str) -> None:
        self._state = "ground"
        if ch == "[":
            self._state, self._buf = "csi", ""
        elif ch in "]P_^X":
            self._state, self._buf, self._kind = "string", "", ch
        elif ch in "()":
            self._state, self._which = "charset", "()".index(ch)
        elif ch in "*+-./#% ":
            self._state = "skip"
        elif ch == "7":
            self._save()
        elif ch == "8":
            self._restore()
        elif ch == "D":
            self._line_feed()
        elif ch == "E":
            self.x = 0
            self._line_feed()
        elif ch == "M":
            self._reverse_line_feed()
        elif ch == "c":
            self.reset()
        elif ch == "\x1b":
            self._state = "esc"
        # "=" and ">" (the number pad), "\" (the end of a string) and anything else: nothing to do

    def _string(self, said: str) -> None:
        if self._kind == "]" and said[:2] in ("0;", "2;"):
            self.title = said[2:][:200]

    # --- letters ------------------------------------------------------------------------------------

    def _write(self, text: str) -> None:
        if self._graphics[self._shift]:
            text = text.translate(_LINE_DRAWING)
        if text.isascii():
            self._put(text)
            return
        for ch in text:
            if unicodedata.category(ch)[0] == "M" or ch in _JOINERS:
                x = self.x if self._wrap_next else self.x - 1
                if x >= 0:
                    before, style = self.lines[self.y][x]
                    self.lines[self.y][x] = (before + ch, style)
            else:
                self._put(ch)

    def _put(self, text: str) -> None:
        style, at, end = self.style, 0, len(text)
        while at < end:
            if self._wrap_next:
                self._wrap_next = False
                if self.autowrap:
                    self.x = 0
                    self._line_feed()
            line = self.lines[self.y]
            part = text[at:at + self.cols - self.x]
            cells = [(ch, style) for ch in part]
            if self.insert:
                line[self.x:self.x] = cells
                del line[self.cols:]
            else:
                line[self.x:self.x + len(part)] = cells
            at += len(part)
            self.x += len(part)
            if self.x >= self.cols:
                self.x, self._wrap_next = self.cols - 1, True
        self._last = text[-1]

    # --- moving and scrolling -----------------------------------------------------------------------

    def _line_feed(self) -> None:
        if self.y == self.bottom:
            self._scroll_up(1)
        elif self.y < self.rows - 1:
            self.y += 1

    def _reverse_line_feed(self) -> None:
        if self.y == self.top:
            self._scroll_down(1)
        elif self.y > 0:
            self.y -= 1

    def _scroll_up(self, count: int, start: int | None = None) -> None:
        """The scrolling part moves up `count` lines (from `start` down, when lines are being deleted there)."""
        top = self.top if start is None else start
        for _ in range(min(count, self.bottom - top + 1)):
            gone = self.lines.pop(top)
            if top == 0 and start is None and not self.alternate:
                self.history.append(gone)             # only what really leaves the top of the shell's own screen is kept
            self.lines.insert(self.bottom, self._blank_line(self._blank()))

    def _scroll_down(self, count: int, start: int | None = None) -> None:
        top = self.top if start is None else start
        for _ in range(min(count, self.bottom - top + 1)):
            self.lines.pop(self.bottom)
            self.lines.insert(top, self._blank_line(self._blank()))

    def _move(self, x: int | None = None, y: int | None = None) -> None:
        if x is not None:
            self.x = min(max(x, 0), self.cols - 1)
        if y is not None:
            self.y = min(max(y, 0), self.rows - 1)
        self._wrap_next = False

    def _save(self) -> None:
        self._saved = (self.x, self.y, self.style)

    def _restore(self) -> None:
        x, y, self.style = self._saved
        self._move(x, y)

    def _use_alternate(self, on: bool) -> None:
        if on == self.alternate:
            return
        if on:
            self._kept = (self.lines, self.x, self.y)
            self.lines = [self._blank_line() for _ in range(self.rows)]
        else:
            self.lines, x, y = self._kept
            self._kept = None
            self._move(x, y)
        self.alternate = on
        self.top, self.bottom = 0, self.rows - 1

    # --- escape sequences ---------------------------------------------------------------------------

    def _sequence(self, said: str, final: str) -> None:
        private = said[:1] if said[:1] in "?><=" else ""
        body = said[len(private):]
        numbers = body.rstrip(" !\"#$%&'()*+,-./")
        between = body[len(numbers):]
        given = [min(int(part[:6]), 9999) if part.isdigit() else 0 for part in numbers.replace(":", ";").split(";")] if numbers else []
        count = (given[0] if given else 0) or 1       # how many: none given, or 0, is one
        first = given[0] if given else 0
        if between:
            return                                    # the cursor's shape and the like: not acted on
        if private:
            if final in "hl" and private == "?":
                for mode in given:
                    self._mode(mode, final == "h")
            elif final == "c" and private == ">":
                self.replies += b"\x1b[>0;95;0c"
            return
        if final == "A":
            self._move(y=max(self.y - count, self.top if self.y >= self.top else 0))
        elif final in "Be":
            self._move(y=min(self.y + count, self.bottom if self.y <= self.bottom else self.rows - 1))
        elif final in "Ca":
            self._move(x=self.x + count)
        elif final == "D":
            self._move(x=self.x - count)
        elif final == "E":
            self._move(0, min(self.y + count, self.bottom if self.y <= self.bottom else self.rows - 1))
        elif final == "F":
            self._move(0, max(self.y - count, self.top if self.y >= self.top else 0))
        elif final in "G`":
            self._move(x=count - 1)
        elif final == "d":
            self._move(y=count - 1)
        elif final in "Hf":
            self._move((given[1] if len(given) > 1 and given[1] else 1) - 1, count - 1)
        elif final == "J":
            self._erase_screen(first)
        elif final == "K":
            self._erase_line(first)
        elif final == "L":
            if self.top <= self.y <= self.bottom:
                self._scroll_down(count, self.y)
                self._move(x=0)
        elif final == "M":
            if self.top <= self.y <= self.bottom:
                self._scroll_up(count, self.y)
                self._move(x=0)
        elif final == "P":
            line, count = self.lines[self.y], min(count, self.cols - self.x)
            del line[self.x:self.x + count]
            line.extend([self._blank()] * count)
            self._wrap_next = False
        elif final == "@":
            line, count = self.lines[self.y], min(count, self.cols - self.x)
            line[self.x:self.x] = [self._blank()] * count
            del line[self.cols:]
            self._wrap_next = False
        elif final == "X":
            end = min(self.x + count, self.cols)
            self.lines[self.y][self.x:end] = [self._blank()] * (end - self.x)
            self._wrap_next = False
        elif final == "S":
            self._scroll_up(count)
        elif final == "T":
            self._scroll_down(count)
        elif final == "b":
            self._put(self._last * min(count, self.rows * self.cols))
        elif final == "m":
            self._colours(given or [0])
        elif final == "r":
            top, bottom = (first or 1) - 1, (given[1] if len(given) > 1 and given[1] else self.rows) - 1
            if 0 <= top < bottom < self.rows:
                self.top, self.bottom = top, bottom
                self._move(0, 0)
        elif final == "s":
            self._save()
        elif final == "u":
            self._restore()
        elif final in "hl":
            if 4 in given:
                self.insert = final == "h"
        elif final == "n":
            if first == 5:
                self.replies += b"\x1b[0n"
            elif first == 6:
                self.replies += b"\x1b[%d;%dR" % (self.y + 1, self.x + 1)
        elif final == "c":
            self.replies += b"\x1b[?1;2c"

    def _mode(self, mode: int, on: bool) -> None:
        if mode == 1:
            self.keys_as_application = on
        elif mode == 7:
            self.autowrap = on
        elif mode == 25:
            self.cursor_shown = on
        elif mode in (47, 1047):
            self._use_alternate(on)
        elif mode == 1048:
            self._save() if on else self._restore()
        elif mode == 1049:
            if on:
                self._save()
                self._use_alternate(True)
            else:
                self._use_alternate(False)
                self._restore()
        elif mode == 2004:
            self.bracketed_paste = on

    def _erase_screen(self, how: int) -> None:
        blank = self._blank()
        if how == 0:
            self._erase_line(0)
            for y in range(self.y + 1, self.rows):
                self.lines[y] = self._blank_line(blank)
        elif how == 1:
            self._erase_line(1)
            for y in range(self.y):
                self.lines[y] = self._blank_line(blank)
        elif how == 2:
            self.lines = [self._blank_line(blank) for _ in range(self.rows)]
        elif how == 3:
            self.history.clear()
        self._wrap_next = False

    def _erase_line(self, how: int) -> None:
        line, blank = self.lines[self.y], self._blank()
        if how == 0:
            line[self.x:] = [blank] * (self.cols - self.x)
        elif how == 1:
            line[:self.x + 1] = [blank] * (self.x + 1)
        elif how == 2:
            line[:] = [blank] * self.cols
        self._wrap_next = False

    def _colours(self, given: list[int]) -> None:
        style, at = self.style, 0
        while at < len(given):
            code = given[at]
            if code == 0:
                style = PLAIN
            elif code == 1:
                style = replace(style, bold=True)
            elif code == 2:
                style = replace(style, dim=True)
            elif code == 3:
                style = replace(style, italic=True)
            elif code == 4:
                style = replace(style, underline=True)
            elif code == 7:
                style = replace(style, reverse=True)
            elif code == 22:
                style = replace(style, bold=False, dim=False)
            elif code == 23:
                style = replace(style, italic=False)
            elif code == 24:
                style = replace(style, underline=False)
            elif code == 27:
                style = replace(style, reverse=False)
            elif 30 <= code <= 37:
                style = replace(style, fg=PALETTE[code - 30])
            elif 40 <= code <= 47:
                style = replace(style, bg=PALETTE[code - 40])
            elif 90 <= code <= 97:
                style = replace(style, fg=PALETTE[code - 82])
            elif 100 <= code <= 107:
                style = replace(style, bg=PALETTE[code - 92])
            elif code == 39:
                style = replace(style, fg=None)
            elif code == 49:
                style = replace(style, bg=None)
            elif code in (38, 48):                    # a colour by number (5) or by red, green and blue (2)
                chosen, used = None, 0
                if given[at + 1:at + 2] == [5] and len(given) > at + 2:
                    chosen, used = colour_256(given[at + 2]), 2
                elif given[at + 1:at + 2] == [2] and len(given) > at + 4:
                    chosen, used = "#%02X%02X%02X" % tuple(min(v, 255) for v in given[at + 2:at + 5]), 4
                else:
                    break
                style = replace(style, fg=chosen) if code == 38 else replace(style, bg=chosen)
                at += used
            at += 1
        self.style = style

    # --- the room it has ----------------------------------------------------------------------------

    def resize(self, rows: int, cols: int) -> None:
        """Take a new size. Lines are cut or padded, not laid out again: the shell draws its line afresh."""
        rows, cols = max(1, rows), max(1, cols)
        if (rows, cols) == (self.rows, self.cols):
            return
        self.rows, self.cols = rows, cols
        self.lines, self.y = self._fit(self.lines, self.y, keep=not self.alternate)
        if self._kept is not None:
            lines, x, y = self._kept
            lines, y = self._fit(lines, y, keep=True)
            self._kept = (lines, min(x, cols - 1), y)
        self.top, self.bottom = 0, rows - 1
        self._move(self.x, self.y)

    def _fit(self, lines: list[list], y: int, keep: bool) -> tuple[list[list], int]:
        lines = [line[:self.cols] + [BLANK] * (self.cols - len(line)) for line in lines]
        while len(lines) > self.rows:
            if len(lines) - 1 > y and all(cell[0] == " " for cell in lines[-1]):
                lines.pop()                           # empty lines below the cursor go first
            else:
                gone = lines.pop(0)
                if keep:
                    self.history.append(gone)
                y -= 1
        lines.extend(self._blank_line() for _ in range(self.rows - len(lines)))
        return lines, min(max(y, 0), self.rows - 1)

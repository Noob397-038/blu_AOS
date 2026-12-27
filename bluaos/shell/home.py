"""The home screen: the design package's dashboard (screens/1920x1080/dashboard.png).

    ┌─ the HUD ──────────────────────────────────────┬─ Organization ───────────┐
    │ status, uptime                                  │  connect later           │
    │  CPU ◔ 14%         ( nucleus )       NET ◔ 8 MB/s├─ Schedule ───────────────┤
    │  RAM ◔ 54%     in its rings     STORAGE ◔ 67%   │  connect later           │
    ├─ Music ──────┬─ Meeting ────┬─ Mail ────────┬─ News ─────────────────────────┤
    │ connect later│ connect later│ connect later │ connect later                  │
    └──────────────┴──────────────┴───────────────┴────────────────────────────────┘

Everything with a number in it is the machine's own (bluaos/metrics.py, bluaos/sensors.py). The top-right
meter is the separate graphics card's where there is one that says its load; elsewhere it is the network's,
which every machine has: a reading the machine does not have is never shown made up. Music is connected: what is
playing, and its buttons (bluaos/music.py); so is the Meeting button, meeting mode on and off (bluaos/meeting.py).
Blu's other areas (Organization, Schedule, Mail, News) are built
in the design's look and ship empty: they say they are to be connected later, and show nothing invented.

App windows open over all of it (`windows`), inside the frame: the rail and the top bar stay in view.

Sizes are the design's at 1920 x 1080, times `scale` (set by the shell from the screen it is on); the layout
stretches to whatever shape the screen is, 16:9, 16:10 or wider, with no bars.
"""

from collections.abc import Sequence

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PyQt6.QtWidgets import QWidget

from bluaos import i18n, icons, theme
from bluaos.shell.cards import colour, font
from bluaos.shell.nucleus import Nucleus
from bluaos.shell.windows import WindowLayer

PAD = 16          # the design's padding round the workspace
GAP = 12          # and between its panels
DOCK = 150        # the dock's height
RIGHT = 625       # the right column's width
RADIUS = 12


def mono(px: float, weight: QFont.Weight = QFont.Weight.Medium) -> QFont:
    face = QFont(theme.MONO)
    face.setPixelSize(max(int(round(px)), 6))
    face.setWeight(weight)
    return face


def sized(px: float, scale: float, weight: QFont.Weight = QFont.Weight.Normal, spacing: float = 0.0) -> QFont:
    return font(max(int(round(px * scale)), 7), weight, spacing * scale)


def paint_panel(p: QPainter, rect: QRectF, radius: float = RADIUS) -> None:
    """A panel as the design draws one: navy, a shade lighter at its top left, edged in a blue hairline."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    fill = QLinearGradient(rect.topLeft(), rect.bottomRight())
    fill.setColorAt(0.0, colour("#071523", 0.93))
    fill.setColorAt(1.0, colour("#04111D", 0.92))
    p.setPen(QPen(QColor(theme.HAIRLINE), 1))
    p.setBrush(fill)
    p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
    p.setPen(QPen(colour("#5799C0", 0.05), 1))
    p.drawLine(QPointF(rect.left() + radius, rect.top() + 1.5), QPointF(rect.right() - radius, rect.top() + 1.5))


class BluArea(QWidget):
    """One of Blu's areas, empty until it is connected: its title with its icon, and that it is to come."""

    def __init__(self, area: str, icon: str, parent: QWidget | None = None, compact: bool = False):
        super().__init__(parent)
        self.area = area
        self.icon = icon
        self.compact = compact          # the dock's: a short panel, the message on one line
        self.language = i18n.DEFAULT_LANGUAGE
        self.scale = 1.0
        self.setAccessibleName(area)

    def title(self) -> str:
        return i18n.tr(f"area.{self.area}", self.language)

    def texts(self) -> tuple[str, str]:
        return i18n.tr("area.empty", self.language), i18n.tr("area.later", self.language)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        s = self.scale
        box = QRectF(self.rect())
        paint_panel(p, box)
        head = (37 if self.compact else 48) * s
        icons.paint(p, self.icon, QRectF(16 * s, head / 2 - 9 * s, 18 * s, 18 * s), QColor(theme.ACCENT))
        p.setFont(sized(14, s, QFont.Weight.DemiBold))
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(42 * s, 0, box.width() - 58 * s, head), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   self.title())
        empty, later = self.texts()
        room = box.adjusted(16 * s, head, -16 * s, -12 * s)
        disc = (38 if self.compact else 52) * s
        if self.compact:
            centre = QPointF(room.left() + disc / 2, room.center().y())
            text_left = room.left() + disc + 14 * s
            lines = QRectF(text_left, centre.y() - 20 * s, room.right() - text_left, 40 * s)
        else:
            centre = QPointF(room.center().x(), room.center().y() - 24 * s)
            lines = QRectF(room.left(), centre.y() + disc / 2 + 10 * s, room.width(), 44 * s)
        p.setPen(QPen(colour(theme.ACCENT, 0.40), 1))
        p.setBrush(colour(theme.ACCENT, 0.14))
        p.drawEllipse(centre, disc / 2, disc / 2)
        icons.paint(p, self.icon, QRectF(centre.x() - disc * 0.24, centre.y() - disc * 0.24, disc * 0.48, disc * 0.48),
                    QColor(theme.ACCENT_SOFT))
        align = Qt.AlignmentFlag.AlignLeft if self.compact else Qt.AlignmentFlag.AlignHCenter
        p.setFont(sized(12.5, s, QFont.Weight.Medium))
        p.setPen(QColor(theme.TEXT_2))
        p.drawText(QRectF(lines.left(), lines.top(), lines.width(), lines.height() / 2),
                   align | Qt.AlignmentFlag.AlignBottom, empty)
        p.setFont(sized(11, s, QFont.Weight.Medium, 0.4))
        p.setPen(colour(theme.ACCENT_SOFT, 0.9))
        p.drawText(QRectF(lines.left(), lines.top() + lines.height() / 2 + 3 * s, lines.width(), lines.height() / 2),
                   align | Qt.AlignmentFlag.AlignTop, later)


def clock_text(seconds: float) -> str:
    """A track's time as a player says it: 3:05, 1:02:40."""
    whole = max(int(seconds or 0), 0)
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


class MailArea(BluArea):
    """The dock's Mail: what Blu's mail really is now (bluaos/mailbox.py), never a fixed picture (on 6 Nov it said "Not
    connected yet" whatever was true). Connected: Blu's address and the last mail sent; not: what to do. Anywhere on
    it opens the Mail window, with every mail Blu sent and those waiting for their time."""

    open_asked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__("mail", "mail", parent, compact=True)
        self.status_words = ("mail.tile.no_blu", "mail.tile.open", "")
        self.address = ""
        self.last = None

    def show_status(self, words: tuple[str, str, str], address: str, last: dict | None) -> None:
        self.status_words, self.address, self.last = words, address, last
        self.update()

    def texts(self) -> tuple[str, str]:
        first, second, _kind = self.status_words
        top = i18n.tr(first, self.language).replace("{address}", self.address)
        under = i18n.tr(second, self.language)
        if self.last:
            under = under.replace("{subject}", str(self.last.get("subject", ""))[:40]).replace(
                "{when}", str(self.last.get("when", ""))[-5:])
        return top, under

    def mouseMoveEvent(self, event) -> None:
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.open_asked.emit()


class MusicArea(QWidget):
    """The dock's Music: what is playing (bluaos/music.py), how far in, and the previous, play/pause and next buttons.
    Anywhere else on it opens the Music app. With nothing playing it says so, and how to start."""

    open_asked = pyqtSignal()
    control = pyqtSignal(str)          # "previous", "toggle", "next"

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.area = "music"
        self.language = i18n.DEFAULT_LANGUAGE
        self.scale = 1.0
        self.music: dict = {"status": "stopped", "track": None}
        self._buttons: dict[str, QRectF] = {}
        self._pressed = ""
        self.setMouseTracking(True)
        self.setAccessibleName(self.title())

    def title(self) -> str:
        return i18n.tr("area.music", self.language)

    def set_music(self, state: dict) -> None:
        self.music = dict(state)
        track = self.music.get("track")
        self.setAccessibleName(f"{self.title()}: {track['title']}" if track else self.title())
        self.update()

    def _layout(self) -> tuple[QRectF, QRectF, dict[str, QRectF]]:
        s = self.scale
        box = QRectF(self.rect())
        head = 37 * s
        room = box.adjusted(16 * s, head, -16 * s, -12 * s)
        disc = 38 * s
        disc_box = QRectF(room.left(), room.center().y() - disc / 2, disc, disc)
        big, small, gap = 40 * s, 30 * s, 8 * s
        right = room.right()
        cy = room.center().y()
        buttons = {"next": QRectF(right - small, cy - small / 2, small, small)}
        buttons["toggle"] = QRectF(buttons["next"].left() - gap - big, cy - big / 2, big, big)
        buttons["previous"] = QRectF(buttons["toggle"].left() - gap - small, cy - small / 2, small, small)
        text = QRectF(disc_box.right() + 14 * s, room.top(), buttons["previous"].left() - 14 * s - disc_box.right() - 14 * s,
                      room.height())
        return disc_box, text, buttons

    def _open_box(self) -> QRectF:
        s = self.scale
        return QRectF(self.width() - 16 * s - 110 * s, 0, 110 * s, 37 * s)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = self.scale
        box = QRectF(self.rect())
        paint_panel(p, box)
        head = 37 * s
        icons.paint(p, "music", QRectF(16 * s, head / 2 - 9 * s, 18 * s, 18 * s), QColor(theme.ACCENT))
        p.setFont(sized(14, s, QFont.Weight.DemiBold))
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(42 * s, 0, box.width() - 58 * s, head), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   self.title())
        # The way into the app, said in its header as the design has it.
        p.setFont(sized(11, s, QFont.Weight.Medium, 0.2))
        p.setPen(colour(theme.ACCENT_SOFT, 0.95))
        p.drawText(self._open_box(), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                   i18n.tr("music.widget.open", self.language))
        disc_box, text, buttons = self._layout()
        self._buttons = buttons
        track = self.music.get("track")
        playing = self.music.get("status") == "playing"
        # The disc: lit while something plays.
        p.setPen(QPen(colour(theme.ACCENT, 0.55 if playing else 0.40), 1))
        p.setBrush(colour(theme.ACCENT, 0.24 if playing else 0.14))
        p.drawEllipse(disc_box)
        inner = disc_box.adjusted(disc_box.width() * 0.26, disc_box.height() * 0.26, -disc_box.width() * 0.26, -disc_box.height() * 0.26)
        icons.paint(p, "playing" if playing else "music", inner, QColor(theme.ACCENT_SOFT))
        title = track["title"] if track else i18n.tr("music.widget.nothing", self.language)
        # The second line as the app has it: who, and the album or else the folder.
        sub = (" · ".join(part for part in (track.get("artist"), track.get("album") or track.get("folder_name")) if part)
               if track else i18n.tr("music.widget.hint", self.language))
        p.setFont(sized(13, s, QFont.Weight.DemiBold))
        p.setPen(QColor(theme.TEXT))
        line = QFontMetricsF(p.font())
        top = text.center().y() - (24 * s if track else 18 * s)
        p.drawText(QRectF(text.left(), top, text.width(), 20 * s), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   line.elidedText(title, Qt.TextElideMode.ElideRight, text.width()))
        p.setFont(sized(11, s, QFont.Weight.Medium))
        p.setPen(QColor(theme.TEXT_2))
        p.drawText(QRectF(text.left(), top + 20 * s, text.width(), 17 * s), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   QFontMetricsF(p.font()).elidedText(sub, Qt.TextElideMode.ElideRight, text.width()))
        if track:
            duration = self.music.get("duration") or 0
            position = self.music.get("position") or 0
            share = min(max(position / duration, 0.0), 1.0) if duration else 0.0
            times = i18n.digits(f"{clock_text(position)} / {clock_text(duration)}", self.language) if duration else ""
            p.setFont(mono(10.5 * s))
            room = QFontMetricsF(p.font()).horizontalAdvance(times) + 10 * s if times and text.width() > 190 * s else 0
            bar = QRectF(text.left(), top + 46 * s, text.width() - room, 4 * s)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#0E2C40"))
            p.drawRoundedRect(bar, bar.height() / 2, bar.height() / 2)
            if share:
                p.setBrush(QColor(theme.ACCENT))
                p.drawRoundedRect(QRectF(bar.left(), bar.top(), max(bar.width() * share, bar.height()), bar.height()),
                                  bar.height() / 2, bar.height() / 2)
            if room:
                p.setPen(QColor(theme.TEXT_2))
                p.drawText(QRectF(bar.right() + 10 * s, bar.center().y() - 8 * s, room - 10 * s, 16 * s),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, times)
        for name, rect in buttons.items():
            lit = name == "toggle"
            p.setOpacity(1.0 if track else 0.5)          # with nothing to play the buttons rest; a press opens Music
            if lit:
                p.setPen(QPen(colour(theme.ACCENT, 0.9), 1))
                p.setBrush(colour(theme.ACCENT, 0.55 if track else 0.16))
            else:                                        # as the app's: an outline only
                p.setPen(QPen(QColor(theme.HAIRLINE).lighter(125), 1))
                p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(rect)
            glyph = {"previous": "previous", "next": "next", "toggle": "pause" if playing else "play"}[name]
            size = rect.width() * (0.42 if lit else 0.46)
            icons.paint(p, glyph, QRectF(rect.center().x() - size / 2 + (size * 0.06 if glyph == "play" else 0),
                                         rect.center().y() - size / 2, size, size), QColor(theme.TEXT), filled=True)
            p.setOpacity(1.0)

    def _button_at(self, position) -> str:
        return next((name for name, rect in self._buttons.items() if rect.adjusted(-4, -4, 4, 4).contains(position)), "")

    def mouseMoveEvent(self, event) -> None:
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event) -> None:
        self._pressed = self._button_at(event.position()) if event.button() == Qt.MouseButton.LeftButton else ""

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        name = self._button_at(event.position())
        if name and name == self._pressed:
            if self.music.get("track") or name == "toggle":
                self.control.emit(name) if self.music.get("track") else self.open_asked.emit()
        elif not self._pressed:
            self.open_asked.emit()
        self._pressed = ""


class MeetingArea(QWidget):
    """The dock's Meeting button (where the design had Social): meeting mode on and off (bluaos/meeting.py). Off, it
    says so and offers the meeting's language (Bangla unless English is chosen); on, it says it is recording, for how
    long, in which language, and its button ends it. Its header's link, or anywhere else on it, opens Blu Meet."""

    toggle_asked = pyqtSignal()
    language_asked = pyqtSignal(str)
    open_asked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.area = "meeting"
        self.language = i18n.DEFAULT_LANGUAGE
        self.scale = 1.0
        self.meeting: dict | None = None       # the meeting on now (MeetingService.current), or None
        self.chosen = "bn"                     # the language the next meeting is in
        self.elapsed = ""                      # how long it has been recording, "12:04"
        self._boxes: dict[str, QRectF] = {}
        self._pressed = ""
        self.setMouseTracking(True)
        self.setAccessibleName(self.title())

    def title(self) -> str:
        return i18n.tr("area.meeting", self.language)

    def set_meeting(self, current: dict | None, chosen: str, elapsed: str = "") -> None:
        self.meeting, self.chosen, self.elapsed = (dict(current) if current else None), chosen, elapsed
        on = i18n.tr("meeting.recording", self.language) if current else i18n.tr("meeting.off", self.language)
        self.setAccessibleName(f"{self.title()}: {on}")
        self.update()

    def _layout(self) -> dict[str, QRectF]:
        s = self.scale
        box = QRectF(self.rect())
        head = 37 * s
        room = box.adjusted(16 * s, head, -16 * s, -12 * s)
        big = 40 * s
        boxes = {"toggle": QRectF(room.right() - big, room.center().y() - big / 2, big, big),
                 "open": QRectF(box.width() - 16 * s - 110 * s, 0, 110 * s, head)}
        if self.meeting is None:
            chip_h, chip_w = 22 * s, 64 * s
            left = room.left() + 38 * s + 14 * s
            top = room.center().y() + 2 * s
            boxes["bn"] = QRectF(left, top, chip_w, chip_h)
            boxes["en"] = QRectF(left + chip_w + 6 * s, top, chip_w, chip_h)
        return boxes

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = self.scale
        box = QRectF(self.rect())
        paint_panel(p, box)
        head = 37 * s
        on = self.meeting is not None
        icons.paint(p, "users", QRectF(16 * s, head / 2 - 9 * s, 18 * s, 18 * s), QColor(theme.ACCENT))
        p.setFont(sized(14, s, QFont.Weight.DemiBold))
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(42 * s, 0, box.width() - 58 * s, head), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   self.title())
        boxes = self._boxes = self._layout()
        p.setFont(sized(11, s, QFont.Weight.Medium, 0.2))
        p.setPen(colour(theme.ACCENT_SOFT, 0.95))
        p.drawText(boxes["open"], Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                   i18n.tr("meeting.open", self.language))
        room = box.adjusted(16 * s, head, -16 * s, -12 * s)
        disc = 38 * s
        centre = QPointF(room.left() + disc / 2, room.center().y())
        warm = QColor(theme.LISTENING)
        p.setPen(QPen(colour(theme.LISTENING, 0.7) if on else colour(theme.ACCENT, 0.40), 1))
        p.setBrush(colour(theme.LISTENING, 0.22) if on else colour(theme.ACCENT, 0.14))
        p.drawEllipse(centre, disc / 2, disc / 2)
        icons.paint(p, "voice" if on else "users",
                    QRectF(centre.x() - disc * 0.24, centre.y() - disc * 0.24, disc * 0.48, disc * 0.48),
                    warm if on else QColor(theme.ACCENT_SOFT))
        text_left = room.left() + disc + 14 * s
        width = boxes["toggle"].left() - 10 * s - text_left
        metrics = QFontMetricsF(sized(13, s, QFont.Weight.DemiBold))
        p.setFont(sized(13, s, QFont.Weight.DemiBold))
        p.setPen(QColor(theme.TEXT))
        if on:
            first = i18n.tr("meeting.recording", self.language)
            if self.meeting.get("recorder") == "failed":
                first = i18n.tr("meeting.failed", self.language)
            elif self.elapsed:
                first = f"{first} · {i18n.digits(self.elapsed, self.language)}"
            spoken = i18n.tr(f"meeting.language.{self.meeting.get('language', 'bn')}", self.language)
            second = i18n.tr("meeting.in", self.language).format(language=spoken)
            if self.meeting.get("kind") == "online":
                second = f"{i18n.tr('meeting.online', self.language)} · {second}"
            p.drawText(QRectF(text_left, centre.y() - 22 * s, width, 20 * s),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       metrics.elidedText(first, Qt.TextElideMode.ElideRight, width))
            p.setFont(sized(11, s, QFont.Weight.Medium))
            p.setPen(QColor(theme.TEXT_2))
            p.drawText(QRectF(text_left, centre.y() + 1 * s, width, 18 * s),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       QFontMetricsF(p.font()).elidedText(second, Qt.TextElideMode.ElideRight, width))
        else:
            p.drawText(QRectF(text_left, centre.y() - 22 * s, width, 20 * s),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       metrics.elidedText(i18n.tr("meeting.off", self.language), Qt.TextElideMode.ElideRight, width))
            p.setFont(sized(10.5, s, QFont.Weight.Medium))
            for code in ("bn", "en"):
                chip = boxes[code]
                chosen = code == self.chosen
                p.setPen(QPen(colour(theme.ACCENT, 0.85) if chosen else QColor(theme.HAIRLINE).lighter(125), 1))
                p.setBrush(colour(theme.ACCENT, 0.30) if chosen else Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(chip, chip.height() / 2, chip.height() / 2)
                p.setPen(QColor(theme.TEXT) if chosen else QColor(theme.TEXT_2))
                p.drawText(chip, Qt.AlignmentFlag.AlignCenter, i18n.tr(f"meeting.language.{code}", self.language))
        # The button: a round one with a recording dot to start, a square to end.
        button = boxes["toggle"]
        p.setPen(QPen(colour(theme.LISTENING, 0.9) if on else colour(theme.ACCENT, 0.9), 1))
        p.setBrush(colour(theme.LISTENING, 0.30) if on else colour(theme.ACCENT, 0.45))
        p.drawEllipse(button)
        p.setPen(Qt.PenStyle.NoPen)
        if on:
            side = button.width() * 0.32
            p.setBrush(QColor(theme.TEXT))
            p.drawRoundedRect(QRectF(button.center().x() - side / 2, button.center().y() - side / 2, side, side),
                              2 * s, 2 * s)
        else:
            p.setBrush(QColor(theme.DANGER))
            p.drawEllipse(button.center(), button.width() * 0.2, button.width() * 0.2)

    def box_at(self, position) -> str:
        return next((name for name, rect in self._boxes.items() if rect.adjusted(-4, -4, 4, 4).contains(position)), "")

    def mouseMoveEvent(self, event) -> None:
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._boxes = self._layout()
            self._pressed = self.box_at(event.position()) or "area"

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        name = self.box_at(event.position()) or "area"
        if name == self._pressed:
            if name == "toggle":
                self.toggle_asked.emit()
            elif name in ("bn", "en"):
                self.language_asked.emit(name)
            else:
                self.open_asked.emit()
        self._pressed = ""


class Meter(QWidget):
    """One of the HUD's four: a ring for how full or busy, its name, the figure, a line under it, and the
    last two minutes as a sparkline."""

    def __init__(self, key: str, parent: QWidget | None = None, mirrored: bool = False):
        super().__init__(parent)
        self.key = key
        self.mirrored = mirrored          # on the right: the ring on the outside, as in the design
        self.language = i18n.DEFAULT_LANGUAGE
        self.scale = 1.0
        self.share: float | None = None   # what the ring shows, 0..1; None: a figure with no ring of its own
        self.value = "—"
        self.detail = ""
        self.history: list[float] = []
        self.ceiling = 1.0
        self.spark_room: float | None = None    # how far its sparkline may reach, from its outer edge
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def name(self) -> str:
        return i18n.tr(f"home.{self.key}", self.language)

    def set_reading(self, share: float | None, value: str, detail: str, history: Sequence[float], ceiling: float = 1.0) -> None:
        self.share, self.value, self.detail = share, value, detail
        self.history, self.ceiling = list(history), max(ceiling, 1e-9)
        self.setAccessibleName(f"{self.name()}: {value} {detail}".strip())
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = self.scale
        ring = 66 * s
        thick = 7 * s
        w = self.width()
        ring_box = QRectF(w - ring if self.mirrored else 0, 0, ring, ring)
        inner = ring_box.adjusted(thick / 2, thick / 2, -thick / 2, -thick / 2)
        p.setPen(QPen(QColor("#0E2C40"), thick))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(inner)
        if self.share is not None:
            pen = QPen(QColor(theme.ACCENT), thick, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap)
            p.setPen(pen)
            p.drawArc(inner, 90 * 16, int(-360 * 16 * min(max(self.share, 0.0), 1.0)))
        glow = QRadialGradient(ring_box.center(), ring * 0.5)       # inside its own box: never cut off square
        glow.setColorAt(0.70, colour(theme.ACCENT, 0.0))
        glow.setColorAt(0.86, colour(theme.ACCENT, 0.12))
        glow.setColorAt(1.0, colour(theme.ACCENT, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(ring_box.center(), ring * 0.5, ring * 0.5)
        text_w = w - ring - 13 * s
        if self.mirrored:                  # on the right the words sit close to the ring, as on the left
            label = self.name().upper() if self.language == "en" else self.name()
            text_w = min(text_w, 6 * s + max(
                QFontMetricsF(sized(14, s, QFont.Weight.DemiBold, 0.4)).horizontalAdvance(label),
                QFontMetricsF(sized(29, s, QFont.Weight.DemiBold)).horizontalAdvance(self.value),
                QFontMetricsF(sized(12, s)).horizontalAdvance(self.detail)))
        text_left = w - ring - 13 * s - text_w if self.mirrored else ring + 13 * s
        align = Qt.AlignmentFlag.AlignLeft
        p.setPen(QColor(theme.TEXT))
        p.setFont(sized(14, s, QFont.Weight.DemiBold, 0.4 if self.language == "en" else 0.0))
        label = self.name().upper() if self.language == "en" else self.name()
        p.drawText(QRectF(text_left, -2 * s, text_w, 20 * s), align | Qt.AlignmentFlag.AlignVCenter, label)
        p.setFont(sized(29, s, QFont.Weight.DemiBold))
        p.drawText(QRectF(text_left, 16 * s, text_w, 36 * s), align | Qt.AlignmentFlag.AlignVCenter, self.value)
        p.setFont(sized(12, s))
        p.setPen(QColor("#97B4CA"))
        p.drawText(QRectF(text_left, 50 * s, text_w, 18 * s), align | Qt.AlignmentFlag.AlignVCenter, self.detail)
        room = min(self.spark_room or w, w)
        self._paint_spark(p, QRectF(w - room if self.mirrored else 0, ring - 6 * s, room, 40 * s))

    def _paint_spark(self, p: QPainter, box: QRectF) -> None:
        values = self.history
        if len(values) < 2:
            return
        step = box.width() / (len(values) - 1)
        line = QPainterPath()
        for i, value in enumerate(values):
            y = box.bottom() - 4 - min(max(value / self.ceiling, 0.0), 1.0) * (box.height() - 8)
            point = QPointF(box.left() + i * step, y)
            line.moveTo(point) if i == 0 else line.lineTo(point)
        fill = QPainterPath(line)
        fill.lineTo(box.right(), box.bottom())
        fill.lineTo(box.left(), box.bottom())
        fill.closeSubpath()
        shade = QLinearGradient(box.topLeft(), box.bottomLeft())
        shade.setColorAt(0.0, colour(theme.ACCENT, 0.22))
        shade.setColorAt(1.0, colour(theme.ACCENT, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(shade)
        p.drawPath(fill)
        p.setPen(QPen(QColor("#19A2FF"), 1.8))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(line)


class Hud(QWidget):
    """The dashboard's centre panel: the nucleus in its rings, the four meters round it, and two lines of state. The
    nucleus's parts are pointed at through it (it has the pointer; the nucleus says what is under it)."""

    voice_asked = pyqtSignal()        # the line at its foot: the Voice Assistant (to be connected later)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.language = i18n.DEFAULT_LANGUAGE
        self.scale = 1.0
        self.nucleus = Nucleus(self)
        self.nucleus.lift = 0.08                         # the design has it a little above the panel's middle
        self.nucleus.keep_clear = self._keep_clear       # its notes stand clear of the meters and the lines of state
        self.meters = {"cpu": Meter("cpu", self), "top_right": Meter("network", self, mirrored=True),
                       "ram": Meter("ram", self), "storage": Meter("storage", self, mirrored=True)}
        self.status_ok = True
        self.uptime = ""
        self.foot_left = ""
        self.setMouseTracking(True)

    def state_text(self) -> str:
        """What Blu is doing, in a word: idle, listening, thinking, speaking, working."""
        return i18n.tr(f"presence.{self.nucleus.state.value}", self.language)

    def set_language(self, language: str) -> None:
        self.language = language
        self.nucleus.set_language(language)
        for meter in self.meters.values():
            meter.language = language
            meter.update()
        self.update()

    def set_scale(self, scale: float) -> None:
        self.scale = scale
        for meter in self.meters.values():
            meter.scale = scale
        self._place()
        self.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place()

    def _place(self) -> None:
        s, w, h = self.scale, self.width(), self.height()
        self.nucleus.setGeometry(0, 0, w, h)
        width, height = 220 * s, 66 * s - 6 * s + 40 * s
        # The sparklines stop short of the nucleus's glow, which comes nearer in a narrower panel (1366 x 768).
        clear = w / 2 - self.nucleus.radius() * 1.16 - 20 * s - 6 * s
        edge = 20 * s
        for key, (left, top) in {"cpu": (True, 0.18), "top_right": (False, 0.18),
                                 "ram": (True, 0.59), "storage": (False, 0.59)}.items():
            x = edge if left else w - edge - width
            self.meters[key].setGeometry(int(x), int(h * top), int(width), int(height))
            self.meters[key].spark_room = max(min(width, clear), 90 * s)

    def _keep_clear(self) -> list[QRectF]:
        """What a nucleus part's note must not cover: the four meters, the lines of state at the top left, the foot."""
        s = self.scale
        return [QRectF(m.geometry()) for m in self.meters.values()] + [
            QRectF(16 * s, 8 * s, 380 * s, 72 * s), QRectF(0, self.height() - 52 * s, self.width(), 52 * s)]

    def voice_box(self) -> QRectF:
        s = self.scale
        return QRectF(self.width() * 0.62, self.height() - 46 * s, self.width() * 0.38 - 26 * s, 30 * s)

    def mouseMoveEvent(self, event) -> None:
        self.nucleus.hover_at(event.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if self.voice_box().contains(event.position())
                       or self.nucleus.hovered else Qt.CursorShape.ArrowCursor)

    def leaveEvent(self, event) -> None:
        self.nucleus.hover_at(None)
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self.voice_box().contains(event.position()):
            self.voice_asked.emit()
        else:
            self.nucleus.tap_at(event.position())              # a tap holds a part's note up (a touch screen has no hover)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = self.scale
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        back = QRadialGradient(QPointF(box.width() * 0.51, box.height() * 0.45), max(box.width(), box.height()) * 0.62)
        back.setColorAt(0.0, QColor("#063A58"))
        back.setColorAt(0.39 * 1.3, QColor("#041725"))
        back.setColorAt(1.0, QColor("#020B14"))
        path = QPainterPath()
        path.addRoundedRect(box, RADIUS, RADIUS)
        p.fillPath(path, back)
        # The fine grid, fading out from the middle.
        p.save()
        p.setClipPath(path)
        step = 38 * s
        fade = QRadialGradient(box.center(), max(box.width(), box.height()) * 0.55)
        fade.setColorAt(0.15, colour("#118CEB", 0.09))
        fade.setColorAt(0.85, colour("#118CEB", 0.0))
        p.setPen(QPen(fade, 1))
        x = box.left() + (box.width() / 2) % step
        while x < box.right():
            p.drawLine(QPointF(x, box.top()), QPointF(x, box.bottom()))
            x += step
        y = box.top() + (box.height() / 2) % step
        while y < box.bottom():
            p.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))
            y += step
        p.restore()
        p.setPen(QPen(QColor(theme.HAIRLINE), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(box, RADIUS, RADIUS)
        # The two lines of state, top left.
        upper = self.language == "en"
        state = i18n.tr("home.stable" if self.status_ok else "home.attention", self.language)
        lines = ((f"{i18n.tr('home.status', self.language)} : {state}", theme.SUCCESS if self.status_ok else theme.WARNING),
                 (f"{i18n.tr('home.uptime', self.language)} : {self.uptime}", theme.ACCENT),
                 (f"Blu : {self.state_text()}", theme.ACCENT))          # Blu's own colour, as the nucleolus
        p.setFont(sized(11, s, QFont.Weight.Medium, 0.7 if upper else 0.0))
        for i, (text, dot) in enumerate(lines):
            y = 26 * s + i * 20 * s
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(dot))
            p.drawEllipse(QPointF(30 * s, y), 3.2 * s, 3.2 * s)
            p.setPen(QColor(theme.TEXT_2))
            p.drawText(QRectF(42 * s, y - 9 * s, box.width() / 2, 18 * s), Qt.AlignmentFlag.AlignVCenter,
                       text.upper() if upper else text)
        # Its foot: what it is reading from, and the way to talk to Blu (the talk panel).
        p.setFont(sized(10.5, s, QFont.Weight.Medium, 1.0 if upper else 0.0))
        p.setPen(QColor("#688DA7"))
        foot = i18n.tr("home.telemetry", self.language)
        p.drawText(QRectF(32 * s, box.height() - 46 * s, box.width() * 0.3, 30 * s), Qt.AlignmentFlag.AlignVCenter,
                   foot.upper() if upper else foot)
        hub = i18n.tr("home.hub", self.language)
        p.drawText(QRectF(box.width() * 0.3, box.height() - 46 * s, box.width() * 0.3, 30 * s), Qt.AlignmentFlag.AlignCenter,
                   hub.upper() if upper else hub)
        voice = i18n.tr("home.voice", self.language)
        p.setPen(QColor("#54C0FB"))
        target = self.voice_box()
        p.drawText(target.adjusted(0, 0, -22 * s, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                   voice.upper() if upper else voice)
        icons.paint(p, "voice", QRectF(target.right() - 16 * s, target.center().y() - 8 * s, 16 * s, 16 * s),
                    QColor("#54C0FB"))


class Home(QWidget):
    """The dashboard, and the layer app windows open on."""

    voice_asked = pyqtSignal()

    def __init__(self, language: str = i18n.DEFAULT_LANGUAGE, parent: QWidget | None = None):
        super().__init__(parent)
        self.language = language
        self.scale = 1.0
        self.hud = Hud(self)
        self.hud.voice_asked.connect(self.voice_asked)
        self.presence = self.hud.nucleus                    # the moving centre, as Blu's stream and the globe were
        self.areas = {
            "organization": BluArea("organization", "organization", self),
            "schedule": BluArea("schedule", "calendar", self),
            "music": MusicArea(self),
            "meeting": MeetingArea(self),
            "mail": MailArea(self),
            "news": BluArea("news", "news", self, compact=True),
        }
        self.talk: QWidget | None = None                  # the talk panel, over the right column while it is open
        self.windows = WindowLayer(self)
        self.set_language(language)

    # --- what the shell tells it -----------------------------------------------------------------------------

    def set_language(self, language: str) -> None:
        self.language = language
        self.hud.set_language(language)
        for area in self.areas.values():
            area.language = language
            area.update()

    def set_scale(self, scale: float) -> None:
        self.scale = scale
        self.hud.set_scale(scale)
        for area in self.areas.values():
            area.scale = scale
            area.update()
        self._place()

    def set_state(self, state) -> None:
        self.presence.set_state(state)
        self.hud.update()

    def content_rect(self) -> QRect:
        """Where an app's window opens: the room above the dock, as the design's pages have it."""
        s = self.scale
        pad, gap, dock = PAD * s, GAP * s, max(DOCK * s, 118.0)
        return QRect(int(pad), int(pad), int(self.width() - 2 * pad), int(self.height() - 2 * pad - dock - gap))

    def restyle(self) -> None:
        self.presence.restyle()
        self.update()
        for child in (self.hud, *self.areas.values(), *self.hud.meters.values()):
            child.update()

    # --- where everything goes --------------------------------------------------------------------------------

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place()

    def _place(self) -> None:
        s, w, h = self.scale, self.width(), self.height()
        pad, gap = PAD * s, GAP * s
        dock = max(DOCK * s, 118.0)
        right = min(max(RIGHT * s, w * 0.30), w * 0.40)
        top_h = h - 2 * pad - dock - gap
        hud_w = w - 2 * pad - gap - right
        self.hud.setGeometry(int(pad), int(pad), int(hud_w), int(top_h))
        org_h = (top_h - gap) * 0.52
        self.areas["organization"].setGeometry(int(pad + hud_w + gap), int(pad), int(right), int(org_h))
        self.areas["schedule"].setGeometry(int(pad + hud_w + gap), int(pad + org_h + gap), int(right), int(top_h - org_h - gap))
        if self.talk is not None:
            self.talk.setGeometry(int(pad + hud_w + gap), int(pad), int(right), int(top_h))
        shares = (1.1, 1.0, 1.0, 1.04)
        room = w - 2 * pad - 3 * gap
        x = pad
        for key, share in zip(("music", "meeting", "mail", "news"), shares):
            width = room * share / sum(shares)
            self.areas[key].setGeometry(int(x), int(h - pad - dock), int(width), int(dock))
            x += width + gap
        self.windows.setGeometry(self.rect())
        self.windows.raise_()

    def paintEvent(self, event) -> None:
        QPainter(self).fillRect(self.rect(), QColor(theme.BACKGROUND))

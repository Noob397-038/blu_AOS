"""The calendar: opens above the clock. Timezone picker, a month grid, and the
regional calendar systems shown alongside Gregorian."""

from datetime import date, timedelta

from PyQt6.QtCore import QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import (
    QComboBox, QCompleter, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from bluaos import calendars, i18n, regions, theme
from bluaos.calendars import System
from bluaos.timekeeper import TimeKeeper

WIDTH = 344
CELL_H = 38


def _font(px: int, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    font = QFont()
    font.setPixelSize(px)
    font.setWeight(weight)
    return font


def _colour(hex_colour: str, alpha: float = 1.0) -> QColor:
    colour = QColor(hex_colour)
    colour.setAlphaF(alpha)
    return colour


class MonthGrid(QWidget):
    """Six weeks of days: the Gregorian number large, the regional one small beside it."""

    HEADER_H = 22

    language = i18n.DEFAULT_LANGUAGE        # the shell's: the weekdays and the day numbers are said in it

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedHeight(self.HEADER_H + 6 * CELL_H)
        self._first = date.today().replace(day=1)
        self._today = date.today()
        self._week_start = 0
        self._local: System | None = None

    def show_month(self, first: date, today: date, week_start: int, local: System | None) -> None:
        self._first, self._today, self._week_start, self._local = first, today, week_start, local
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cell_w = self.width() / 7
        grid_start = self._first - timedelta(days=(self._first.weekday() - self._week_start) % 7)

        p.setFont(_font(10, QFont.Weight.DemiBold))
        p.setPen(_colour(theme.CLOCK_TEXT, 0.45))
        for i in range(7):
            weekday = (self._week_start + i) % 7
            name = (calendars.WEEKDAYS[weekday][:3].upper() if self.language == "en"
                    else i18n.tr(f"day.{weekday}", self.language))
            p.drawText(QRectF(i * cell_w, 0, cell_w, self.HEADER_H), Qt.AlignmentFlag.AlignCenter, name)

        for n in range(42):
            day = grid_start + timedelta(days=n)
            cell = QRectF((n % 7) * cell_w, self.HEADER_H + (n // 7) * CELL_H, cell_w, CELL_H)
            inside = day.month == self._first.month
            if day == self._today:
                p.setBrush(_colour(theme.CLOCK_LED, 0.16))
                p.setPen(QPen(_colour(theme.CLOCK_LED, 0.9), 1))
                p.drawRoundedRect(cell.adjusted(2, 2, -2, -2), 6, 6)

            p.setFont(_font(14, QFont.Weight.DemiBold if day == self._today else QFont.Weight.Normal))
            p.setPen(_colour(theme.CLOCK_LED if day == self._today else theme.CLOCK_TEXT, 1.0 if inside else 0.28))
            p.drawText(cell.adjusted(0, 3, 0, 0), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                       i18n.digits(str(day.day), self.language))

            if self._local is not None and self._local.own_months:
                local = self._local.convert(day)
                if local is not None:
                    # The first day of a regional month is labelled with the month's name.
                    label = local.month_name[:3] if local.day == 1 else i18n.digits(str(local.day), self.language)
                    p.setFont(_font(9, QFont.Weight.DemiBold if local.day == 1 else QFont.Weight.Normal))
                    p.setPen(_colour(theme.CLOCK_LED, (0.9 if local.day == 1 else 0.6) * (1.0 if inside else 0.35)))
                    p.drawText(cell.adjusted(0, 0, 0, -3), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom, label)


class CalendarFlyout(QFrame):
    def __init__(self, keeper: TimeKeeper, parent: QWidget):
        super().__init__(parent)
        self._keeper = keeper
        self._shown = date.today().replace(day=1)  # the first of the month on display
        self.setFixedWidth(WIDTH)
        self.setObjectName("flyout")
        self.setStyleSheet(
            f"#flyout {{ background: {theme.CLOCK_BACKGROUND}; border: 1px solid {theme.HAIRLINE}; border-radius: 10px; }}"
            f"QLabel {{ color: {theme.CLOCK_TEXT}; }}"
            f"#title {{ font-size: 16px; font-weight: 600; }}"
            f"#local {{ color: {theme.CLOCK_LED}; font-size: 12px; }}"
            f"#foot {{ color: {theme.CLOCK_TEXT}; font-size: 12px; }}"
            f"#region {{ color: #8A8F98; font-size: 11px; }}"
            f"QPushButton {{ background: transparent; color: {theme.CLOCK_TEXT}; border: none; font-size: 16px; padding: 4px 10px; }}"
            f"QPushButton:hover {{ color: {theme.CLOCK_LED}; }}"
            f"QComboBox {{ background: #0C0C0C; color: {theme.CLOCK_TEXT}; border: 1px solid {theme.HAIRLINE};"
            f"  border-radius: 6px; padding: 5px 8px; font-size: 12px; }}"
            f"QComboBox QAbstractItemView {{ background: #0C0C0C; color: {theme.CLOCK_TEXT};"
            f"  selection-background-color: {theme.CLOCK_LED}; selection-color: #000000; }}"
        )

        self._zone = QComboBox()
        self._zone.setEditable(True)
        self._zone.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._zone.setMaxVisibleItems(14)
        for z in regions.zones():
            self._zone.addItem(regions.zone_label(z), z.tz_id)
        completer = self._zone.completer()
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self._zone.activated.connect(self._zone_chosen)

        self._prev = QPushButton("‹")
        self._next = QPushButton("›")
        self._title = QPushButton()
        self._title.setObjectName("title")
        self._title.setToolTip(i18n.tr("calendar.today", i18n.DEFAULT_LANGUAGE))
        self._title.setStyleSheet("font-size: 16px; font-weight: 600;")
        self._prev.clicked.connect(lambda: self._step(-1))
        self._next.clicked.connect(lambda: self._step(+1))
        self._title.clicked.connect(self._to_today)
        for button in (self._prev, self._next, self._title):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._local_line = QLabel()
        self._local_line.setObjectName("local")
        self._local_line.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._grid = MonthGrid()
        self._foot = QLabel()
        self._foot.setObjectName("foot")
        self._region = QLabel()
        self._region.setObjectName("region")

        head = QHBoxLayout()
        head.addWidget(self._prev)
        head.addWidget(self._title, 1)
        head.addWidget(self._next)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 12)
        layout.setSpacing(6)
        layout.addWidget(self._zone)
        layout.addLayout(head)
        layout.addWidget(self._local_line)
        layout.addWidget(self._grid)
        layout.addWidget(self._foot)
        layout.addWidget(self._region)

        keeper.changed.connect(self._timezone_changed)
        keeper.ticked.connect(self._maybe_new_day)
        self._today = keeper.now().date()
        self.hide()
        self._sync_zone()
        self._refresh()

    # --- state -------------------------------------------------------------

    def open(self) -> None:
        self._to_today()
        self.show()
        self.raise_()

    def _sync_zone(self) -> None:
        index = self._zone.findData(self._keeper.tz_id)
        if index < 0:  # an alias the tz database lists no country for
            self._zone.insertItem(0, f"{self._keeper.tz_id}   {regions.utc_offset_label(self._keeper.tz_id)}", self._keeper.tz_id)
            index = 0
        self._zone.setCurrentIndex(index)

    def _zone_chosen(self, index: int) -> None:
        self._keeper.set_timezone(self._zone.itemData(index))

    def _timezone_changed(self) -> None:
        self._sync_zone()
        self._today = self._keeper.now().date()
        self._to_today()

    def _maybe_new_day(self) -> None:
        today = self._keeper.now().date()
        if today != self._today:
            self._today = today
            self._refresh()

    def _step(self, months: int) -> None:
        index = self._shown.year * 12 + (self._shown.month - 1) + months
        if 1 <= index // 12 <= 9998:
            self._shown = date(index // 12, index % 12 + 1, 1)
            self._refresh()

    def _to_today(self) -> None:
        self._today = self._keeper.now().date()
        self._shown = self._today.replace(day=1)
        self._refresh()

    def set_language(self, language: str) -> None:
        self._grid.language = language
        self._grid.update()
        self._refresh()

    # --- content -----------------------------------------------------------

    def _refresh(self) -> None:
        country = regions.country_of(self._keeper.tz_id)
        systems = calendars.systems_for(country)
        grid_system = next((s for s in systems if s.own_months), None)
        last = (self._shown + timedelta(days=31)).replace(day=1) - timedelta(days=1)

        language = self._grid.language
        month = calendars.MONTHS[self._shown.month - 1] if language == "en" else i18n.tr(f"month.{self._shown.month}", language)
        self._title.setText(f"{month} {i18n.digits(str(self._shown.year), language)}")
        self._title.setToolTip(i18n.tr("calendar.today", language))
        spans = [calendars.month_span(s, self._shown, last) for s in systems]
        self._local_line.setText("   ·   ".join(s for s in spans if s))
        self._local_line.setVisible(any(spans))
        self._grid.show_month(self._shown, self._today, regions.week_start(country), grid_system)

        lines = [f"{s.name}   {local}" for s in systems if (local := s.convert(self._today)) is not None]
        self._foot.setText(i18n.digits("\n".join(lines), language) if lines else i18n.tr("calendar.gregorian", language))

        zone = regions.zone(self._keeper.tz_id)
        place = zone.country if zone and zone.country else self._keeper.tz_id
        self._region.setText(f"{place} · {i18n.digits(regions.utc_offset_label(self._keeper.tz_id), language)}")
        self.adjustSize()

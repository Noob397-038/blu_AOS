"""Regional calendar systems, converted from a Gregorian date.

Each system turns a datetime.date into a LocalDate. Which systems a region uses is
the REGION_SYSTEMS table at the bottom; everything else here is arithmetic, so it
works offline. Two honest caveats:

- Hijri is *calculated*. Umm al-Qura (Saudi Arabia's official calendar) when the
  optional `hijridate` package is installed, the tabular civil calendar otherwise.
  Countries that sight the moon (Bangladesh, Pakistan, ...) can differ by a day.
- Bikram Sambat (Nepal) is table-driven, covering 1975-2100 BS.
"""

import csv
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Callable

try:  # optional: exact Umm al-Qura dates for Hijri
    from hijridate import Gregorian as _UmmAlQuraGregorian
except ImportError:
    try:
        from hijri_converter import Gregorian as _UmmAlQuraGregorian
    except ImportError:
        _UmmAlQuraGregorian = None

MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


@dataclass(frozen=True)
class LocalDate:
    year: int
    month: int        # 1-based, in that calendar
    day: int
    month_name: str
    year_label: str   # "1433 BS", "Reiwa 8"

    @property
    def month_key(self) -> tuple[int, int]:
        return (self.year, self.month)

    def __str__(self) -> str:
        return f"{self.day} {self.month_name} {self.year_label}"


@dataclass(frozen=True)
class System:
    key: str
    name: str
    convert: Callable[[date], LocalDate | None]  # None: outside the supported range
    # False when months coincide with Gregorian ones and only the year differs.
    own_months: bool = True


def _is_leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _jdn(d: date) -> int:
    return d.toordinal() + 1721425


def _walk(offset: int, lengths: list[int]) -> tuple[int, int]:
    """(zero-based month, zero-based day) for a day offset into a year of these month lengths."""
    for month, length in enumerate(lengths):
        if offset < length:
            return month, offset
        offset -= length
    raise ValueError("offset beyond the year")


# --- Bengali (Bangladesh revised calendar, 1987) ----------------------------------

_BENGALI = ("Boishakh", "Joishtho", "Asharh", "Srabon", "Bhadro", "Ashwin",
            "Kartik", "Agrahayan", "Poush", "Magh", "Falgun", "Choitro")
# Month starts are fixed Gregorian dates in this calendar (Falgun gains a day in leap years).
_BENGALI_STARTS = ((4, 14), (5, 15), (6, 15), (7, 16), (8, 16), (9, 16),
                   (10, 16), (11, 15), (12, 15), (1, 14), (2, 13), (3, 15))


def _bengali(d: date) -> LocalDate:
    starts = sorted((date(d.year, m, day), i) for i, (m, day) in enumerate(_BENGALI_STARTS))
    starts.insert(0, (date(d.year - 1, 12, 15), 8))  # Poush, begun the previous December
    start, i = [s for s in starts if s[0] <= d][-1]
    year = d.year - 593 if d >= date(d.year, 4, 14) else d.year - 594
    return LocalDate(year, i + 1, (d - start).days + 1, _BENGALI[i], f"{year} BS")


# --- Saka (India's national calendar) ---------------------------------------------

_SAKA = ("Chaitra", "Vaisakha", "Jyaistha", "Asadha", "Sravana", "Bhadra",
         "Asvina", "Kartika", "Agrahayana", "Pausa", "Magha", "Phalguna")


def _saka(d: date) -> LocalDate:
    def new_year(gy: int) -> date:
        return date(gy, 3, 21 if _is_leap(gy) else 22)

    gy = d.year if d >= new_year(d.year) else d.year - 1
    lengths = [31 if _is_leap(gy) else 30] + [31] * 5 + [30] * 6
    month, day = _walk((d - new_year(gy)).days, lengths)
    year = gy - 78
    return LocalDate(year, month + 1, day + 1, _SAKA[month], f"{year} SE")


# --- Solar Hijri (Iran, Afghanistan) ----------------------------------------------

_PERSIAN = ("Farvardin", "Ordibehesht", "Khordad", "Tir", "Mordad", "Shahrivar",
            "Mehr", "Aban", "Azar", "Dey", "Bahman", "Esfand")
_AFGHAN = ("Hamal", "Sawr", "Jawza", "Saratan", "Asad", "Sunbula",
           "Mizan", "Aqrab", "Qaws", "Jadi", "Dalw", "Hut")
_JALALI_BREAKS = (-61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210,
                  1635, 2060, 2097, 2192, 2262, 2324, 2394, 2456, 3178)


def _nowruz_march_day(jy: int) -> int:
    """Day of March on which Solar Hijri year jy begins (33-year-cycle rule)."""
    gy = jy + 621
    leap_j = -14
    jp = _JALALI_BREAKS[0]
    jump = 0
    for jm in _JALALI_BREAKS[1:]:
        jump = jm - jp
        if jy < jm:
            break
        leap_j += (jump // 33) * 8 + (jump % 33) // 4
        jp = jm
    n = jy - jp
    leap_j += (n // 33) * 8 + ((n % 33) + 3) // 4
    if jump % 33 == 4 and jump - n == 4:
        leap_j += 1
    leap_g = gy // 4 - ((gy // 100 + 1) * 3) // 4 - 150
    return 20 + leap_j - leap_g


def _solar_hijri(names: tuple[str, ...]) -> Callable[[date], LocalDate | None]:
    def convert(d: date) -> LocalDate | None:
        jy = d.year - 621
        try:
            if d < date(d.year, 3, _nowruz_march_day(jy)):
                jy -= 1
            start = date(jy + 621, 3, _nowruz_march_day(jy))
            following = date(jy + 622, 3, _nowruz_march_day(jy + 1))
        except ValueError:
            return None
        lengths = [31] * 6 + [30] * 5 + [(following - start).days - 336]
        month, day = _walk((d - start).days, lengths)
        return LocalDate(jy, month + 1, day + 1, names[month], f"{jy} SH")

    return convert


# --- Hijri (lunar) ----------------------------------------------------------------

_HIJRI = ("Muharram", "Safar", "Rabi' al-awwal", "Rabi' al-thani", "Jumada al-awwal",
          "Jumada al-thani", "Rajab", "Sha'ban", "Ramadan", "Shawwal",
          "Dhu al-Qa'dah", "Dhu al-Hijjah")


def _hijri_tabular(d: date) -> LocalDate:
    days = _jdn(d) - 1948440  # day 0 is 1 Muharram 1 AH (civil epoch)
    year = (30 * days + 10646) // 10631
    doy = days - (354 * (year - 1) + (3 + 11 * year) // 30)
    month = min(12, (2 * doy) // 59 + 1)
    day = doy - (59 * (month - 1) + 1) // 2 + 1
    return LocalDate(year, month, day, _HIJRI[month - 1], f"{year} AH")


def _hijri(d: date) -> LocalDate:
    if _UmmAlQuraGregorian is not None:
        try:
            h = _UmmAlQuraGregorian(d.year, d.month, d.day).to_hijri()
            return LocalDate(h.year, h.month, h.day, _HIJRI[h.month - 1], f"{h.year} AH")
        except (OverflowError, ValueError):
            pass  # outside Umm al-Qura's table: fall back to the arithmetic calendar
    return _hijri_tabular(d)


# --- Hebrew (Israel) --------------------------------------------------------------

_HEBREW = ("Nisan", "Iyar", "Sivan", "Tammuz", "Av", "Elul", "Tishri",
           "Heshvan", "Kislev", "Tevet", "Shevat", "Adar", "Adar II")


def _hebrew_delay1(year: int) -> int:
    months = (235 * year - 234) // 19
    day = months * 29 + (12084 + 13753 * months) // 25920
    return day + 1 if (3 * (day + 1)) % 7 < 3 else day


def _hebrew_new_year(year: int) -> int:
    """JDN of 1 Tishri."""
    delay2 = 0
    last, present, following = (_hebrew_delay1(year + k) for k in (-1, 0, 1))
    if following - present == 356:
        delay2 = 2
    elif present - last == 382:
        delay2 = 1
    return 347998 + present + delay2


def _hebrew_month_days(year: int, month: int, length: int) -> int:
    leap = (7 * year + 1) % 19 < 7
    if month in (2, 4, 6, 10, 13) or (month == 12 and not leap):
        return 29
    if month == 8 and length % 10 != 5:
        return 29
    if month == 9 and length % 10 == 3:
        return 29
    return 30


def _hebrew(d: date) -> LocalDate:
    jdn = _jdn(d)
    year = int((jdn - 347998) / 365.2468) + 1
    while _hebrew_new_year(year + 1) <= jdn:
        year += 1
    while _hebrew_new_year(year) > jdn:
        year -= 1
    length = _hebrew_new_year(year + 1) - _hebrew_new_year(year)
    leap = (7 * year + 1) % 19 < 7
    order = list(range(7, 14 if leap else 13)) + list(range(1, 7))  # Tishri ... Elul
    doy = jdn - _hebrew_new_year(year)
    for month in order:
        days = _hebrew_month_days(year, month, length)
        if doy < days:
            name = _HEBREW[month - 1]
            if leap and month == 12:
                name = "Adar I"
            return LocalDate(year, month, doy + 1, name, f"{year} AM")
        doy -= days
    raise ValueError("date beyond the Hebrew year")


# --- Ethiopian --------------------------------------------------------------------

_ETHIOPIAN = ("Meskerem", "Tikimt", "Hidar", "Tahsas", "Tir", "Yekatit", "Megabit",
              "Miazia", "Genbot", "Sene", "Hamle", "Nehase", "Pagume")


def _ethiopian(d: date) -> LocalDate:
    def new_year(year: int) -> date:  # Meskerem 1, in Gregorian year year + 7
        return date(year + 7, 9, 12 if year % 4 == 0 else 11)

    year = d.year - 7
    if d < new_year(year):
        year -= 1
    offset = (d - new_year(year)).days
    month, day = offset // 30, offset % 30
    return LocalDate(year, month + 1, day + 1, _ETHIOPIAN[month], f"{year} EC")


# --- Bikram Sambat (Nepal) --------------------------------------------------------

_BS_FIRST_DAY = date(1918, 4, 13)  # 1 Baisakh 1975 BS


@lru_cache(maxsize=1)
def _bikram_table() -> tuple[tuple[str, ...], dict[int, list[int]]]:
    with open(Path(__file__).parent / "data" / "bikram_sambat.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    names = tuple(rows[0][1:])
    return names, {int(r[0]): [int(x) for x in r[1:]] for r in rows[1:]}


def _bikram(d: date) -> LocalDate | None:
    offset = (d - _BS_FIRST_DAY).days
    if offset < 0:
        return None
    names, years = _bikram_table()
    for year in sorted(years):
        lengths = years[year]
        total = sum(lengths)
        if offset < total:
            month, day = _walk(offset, lengths)
            return LocalDate(year, month + 1, day + 1, names[month], f"{year} BS")
        offset -= total
    return None


# --- Same months as Gregorian, a different way of counting the year ---------------

def _year_counted(offset: int, label: str, minimum: int = 1) -> Callable[[date], LocalDate | None]:
    def convert(d: date) -> LocalDate | None:
        year = d.year + offset
        if year < minimum:
            return None
        return LocalDate(year, d.month, d.day, MONTHS[d.month - 1], f"{year} {label}")

    return convert


_JAPANESE_ERAS = (
    (date(2019, 5, 1), "Reiwa"), (date(1989, 1, 8), "Heisei"), (date(1926, 12, 25), "Showa"),
    (date(1912, 7, 30), "Taisho"), (date(1868, 1, 25), "Meiji"),
)


def _japanese(d: date) -> LocalDate | None:
    for start, era in _JAPANESE_ERAS:
        if d >= start:
            year = d.year - start.year + 1
            return LocalDate(year, d.month, d.day, MONTHS[d.month - 1], f"{era} {year}")
    return None


SYSTEMS: dict[str, System] = {
    s.key: s
    for s in (
        System("bengali", "Bengali (Bangla)", _bengali),
        System("saka", "Saka (national)", _saka),
        System("bikram", "Bikram Sambat", _bikram),
        System("persian", "Solar Hijri", _solar_hijri(_PERSIAN)),
        System("afghan", "Solar Hijri (Afghan)", _solar_hijri(_AFGHAN)),
        System("hijri", "Hijri (Umm al-Qura)" if _UmmAlQuraGregorian else "Hijri (calculated)", _hijri),
        System("hebrew", "Hebrew", _hebrew),
        System("ethiopian", "Ethiopian", _ethiopian),
        System("buddhist", "Buddhist Era", _year_counted(543, "BE"), own_months=False),
        System("minguo", "Minguo", _year_counted(-1911, "Minguo"), own_months=False),
        System("juche", "Juche", _year_counted(-1911, "Juche"), own_months=False),
        System("japanese", "Japanese era", _japanese, own_months=False),
    )
}

# Calendars in official or customary civil use alongside Gregorian, by country.
# The first one is what the month grid shows against each day.
REGION_SYSTEMS: dict[str, tuple[str, ...]] = {
    "BD": ("bengali", "hijri"),
    "IN": ("saka",),
    "NP": ("bikram",),
    "IR": ("persian",),
    "AF": ("afghan",),
    "IL": ("hebrew",),
    "ET": ("ethiopian",),
    "TH": ("buddhist",),
    "JP": ("japanese",),
    "TW": ("minguo",),
    "KP": ("juche",),
    **{
        code: ("hijri",)
        for code in ("SA", "AE", "QA", "KW", "BH", "OM", "YE", "IQ", "JO", "EG", "LY",
                     "SD", "DZ", "TN", "MA", "MR", "PK", "BN", "MY")
    },
}


def systems_for(country_code: str) -> tuple[System, ...]:
    return tuple(SYSTEMS[k] for k in REGION_SYSTEMS.get(country_code, ()))


def month_span(system: System, first: date, last: date) -> str:
    """The local months covered by a run of Gregorian days, e.g. 'Boishakh-Joishtho 1433 BS'."""
    a, b = system.convert(first), system.convert(last)
    if a is None or b is None:
        return ""
    if a.month_key == b.month_key:
        return f"{a.month_name} {a.year_label}"
    if a.year_label == b.year_label:
        return f"{a.month_name}–{b.month_name} {a.year_label}"
    return f"{a.month_name} {a.year_label} – {b.month_name} {b.year_label}"

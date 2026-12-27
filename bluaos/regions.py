"""Timezones and the regions they belong to, from the system's tz database."""

import os
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from zoneinfo import TZPATH, ZoneInfo, ZoneInfoNotFoundError

# First day of the week, by country (CLDR). Everywhere else it is Monday.
_SATURDAY = {"AE", "AF", "BH", "DJ", "DZ", "EG", "IQ", "IR", "JO", "KW", "LY", "OM", "QA", "SD", "SY"}
_SUNDAY = {
    "AG", "AS", "AU", "BD", "BR", "BS", "BT", "BW", "BZ", "CA", "CO", "DM", "DO", "ET", "GT", "GU",
    "HK", "HN", "ID", "IL", "IN", "JM", "JP", "KE", "KH", "KR", "LA", "MH", "MM", "MO", "MT", "MX",
    "MZ", "NI", "NP", "PA", "PE", "PH", "PK", "PR", "PT", "PY", "SA", "SG", "SV", "TH", "TT", "TW",
    "UM", "US", "VE", "VI", "WS", "YE", "ZA", "ZW",
}


@dataclass(frozen=True)
class Zone:
    tz_id: str
    city: str
    country_code: str  # "" for UTC
    country: str


def _read(name: str) -> list[list[str]]:
    for root in TZPATH:
        file = Path(root) / name
        if file.is_file():
            rows = []
            for line in file.read_text(encoding="utf-8", errors="replace").splitlines():
                if line and not line.startswith("#"):
                    rows.append(line.split("\t"))
            return rows
    return []


@lru_cache(maxsize=1)
def zones() -> tuple[Zone, ...]:
    """Every selectable timezone, UTC first then A-Z by city."""
    countries = {row[0]: row[1] for row in _read("iso3166.tab") if len(row) >= 2}
    found = []
    for row in _read("zone.tab"):
        if len(row) >= 3:
            code, tz_id = row[0], row[2]
            city = tz_id.split("/")[-1].replace("_", " ")
            found.append(Zone(tz_id, city, code, countries.get(code, code)))
    found.sort(key=lambda z: (z.city, z.country))
    return (Zone("UTC", "UTC", "", ""), *found)


def zone_label(z: Zone) -> str:
    """How a timezone is listed: "Dhaka · Bangladesh   UTC+06:00"."""
    where = f"{z.city} · {z.country}" if z.country else z.city
    return f"{where}   {utc_offset_label(z.tz_id)}"


@lru_cache(maxsize=1)
def _by_id() -> dict[str, Zone]:
    return {z.tz_id: z for z in zones()}


def zone(tz_id: str) -> Zone | None:
    return _by_id().get(tz_id)


def country_of(tz_id: str) -> str:
    z = zone(tz_id)
    return z.country_code if z else ""


def is_valid(tz_id: object) -> bool:
    if not isinstance(tz_id, str) or not tz_id:
        return False
    try:
        ZoneInfo(tz_id)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False
    return True


def listed(tz_id: str) -> str:
    """The name the list of timezones (`zones`) has for this one. A machine may call its timezone by
    another of its names: a fresh Ubuntu Server is on "Etc/UTC", which the list has as "UTC". It is the
    same zone, and this is the name that can be shown as chosen. One the list does not have at all is
    returned as it is."""
    if tz_id in _by_id():
        return tz_id
    for root in TZPATH:
        file = Path(root) / tz_id
        if file.is_file():
            same = os.path.realpath(file)
            for z in zones():
                if os.path.realpath(Path(root) / z.tz_id) == same:
                    return z.tz_id
    return tz_id


def machine_timezone(named: str | Path = "/etc/timezone", clock: str | Path = "/etc/localtime") -> str:
    """The timezone the machine itself is set to, by the name the machine gives it; UTC when it can't be told."""
    try:
        tz_id = Path(named).read_text().strip()
        if is_valid(tz_id):
            return tz_id
    except OSError:
        pass
    try:
        target = os.path.realpath(clock)
        if "zoneinfo/" in target:
            tz_id = target.split("zoneinfo/", 1)[1]
            if is_valid(tz_id):
                return tz_id
    except OSError:
        pass
    return "UTC"


def system_timezone() -> str:
    """The machine's own timezone, by the name the list of timezones has for it."""
    return listed(machine_timezone())


DEFAULT_ZONE = "Asia/Dhaka"     # Blu AOS is made in Bangladesh, for Bangladesh first


def default_timezone() -> str:
    """The timezone until the user chooses one: the machine's own if it has one, else Bangladesh's. A Blu AOS
    machine is on UTC until then (nothing sets it), and setup 02's wizard offered UTC: the wrong clock for
    the people it is for."""
    zone = system_timezone()
    return DEFAULT_ZONE if zone == "UTC" and is_valid(DEFAULT_ZONE) else zone


def utc_offset_label(tz_id: str) -> str:
    offset = datetime.now(ZoneInfo(tz_id)).utcoffset()
    minutes = int(offset.total_seconds() // 60) if offset else 0
    sign = "+" if minutes >= 0 else "-"
    hours, mins = divmod(abs(minutes), 60)
    return f"UTC{sign}{hours:02d}:{mins:02d}"


def week_start(country_code: str) -> int:
    """First weekday of the week, as Python's weekday(): Monday 0 ... Sunday 6."""
    if country_code in _SATURDAY:
        return 5
    if country_code in _SUNDAY:
        return 6
    return 0

"""The battery: whether the machine has one, how full it is, and how long it has left.

Read straight from what the kernel says (/sys/class/power_supply), so it needs nothing installed
and costs nothing to ask. A desktop has no battery, and then there is nothing to show: `present`
is False and the shell shows no battery at all.
"""

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

SUPPLIES = Path("/sys/class/power_supply")
LOW = 0.15                 # at or under this, on battery, it is worth saying so


@dataclass(frozen=True)
class Battery:
    present: bool = False
    level: float = 0.0             # 0..1
    charging: bool = False         # taking charge now
    on_mains: bool = True          # running from the wall (a full battery on its charger is on mains and not charging)
    seconds: int | None = None     # until empty on battery, until full while charging; None when it cannot be told

    @property
    def low(self) -> bool:
        return self.present and not self.on_mains and self.level <= LOW

    def as_dict(self) -> dict:
        return {**asdict(self), "low": self.low}


class BatterySource(Protocol):
    def battery(self) -> Battery: ...


class NoBattery:
    """A machine with no battery (and what a shell is given unless it is handed the real machine)."""

    def battery(self) -> Battery:
        return Battery()


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="ascii", errors="replace").strip()
    except OSError:
        return ""


def _number(path: Path) -> float | None:
    try:
        return float(_read(path))
    except ValueError:
        return None


class SystemBatterySource:
    def __init__(self, supplies: Path = SUPPLIES):
        self._supplies = supplies

    def battery(self) -> Battery:
        try:
            entries = sorted(self._supplies.iterdir())
        except OSError:
            return Battery()
        # A real battery powers the machine itself; a wireless mouse's battery ("Device" scope) is not it.
        packs = [e for e in entries if _read(e / "type") == "Battery" and _read(e / "scope") != "Device"
                 and _read(e / "present") != "0"]
        if not packs:
            return Battery()
        mains = [e for e in entries if _read(e / "type") in ("Mains", "USB", "USB_C", "USB_PD") and _read(e / "online") == "1"]
        now = full = rate = 0.0
        levels, statuses = [], []
        for pack in packs:
            statuses.append(_read(pack / "status"))
            capacity = _number(pack / "capacity")
            # Energy (µWh) on most machines, charge (µAh) on some; either way a rate in the same unit per hour.
            for amount, whole, flow in (("energy_now", "energy_full", "power_now"), ("charge_now", "charge_full", "current_now")):
                a, w = _number(pack / amount), _number(pack / whole)
                if a is not None and w:
                    now, full, rate = now + a, full + w, rate + abs(_number(pack / flow) or 0.0)
                    if capacity is None:
                        capacity = 100.0 * a / w
                    break
            if capacity is not None:
                levels.append(min(max(capacity / 100.0, 0.0), 1.0))
        level = (now / full) if full else (sum(levels) / len(levels) if levels else 0.0)
        charging = "Charging" in statuses
        on_mains = bool(mains) or charging or not any(s == "Discharging" for s in statuses)
        seconds = None
        if rate > 0 and full:
            left = (full - now) if charging else now if not on_mains else None
            if left is not None and left > 0:
                seconds = int(3600 * left / rate)
        return Battery(True, min(max(level, 0.0), 1.0), charging, on_mains, seconds)

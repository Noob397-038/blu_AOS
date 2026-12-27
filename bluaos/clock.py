"""The computer's hardware clock (its RTC): Blu AOS reads it, and never writes it.

A computer keeps its hardware clock in one of two ways, and Blu AOS follows the computer's, never changing it:
  * Windows keeps it in local time. So on a computer with Windows on an internal disk (Blu AOS run from its SSD on
    someone's PC), the hardware clock says the local time, and the system's clock is set from it read so: 23:40 in
    Dhaka is 17:40 UTC. 1.1.8.0 read it as UTC and showed 05:40 (6 hours ahead), on the ASUS VivoBook 15.
  * Every other computer keeps it in UTC (Linux's way, and what an earlier Blu AOS left on a machine of its own).

Nothing writes the hardware clock back: chrony keeps the network's time without `rtcsync` (image/configure.sh), so the
kernel never copies the system's clock into the hardware clock either; the shell never asks timedated, which would.

When it runs: bluaos-clock.service, as the system starts (before chrony, the shell and the installer), and again
whenever the person chooses another zone (bluaos-clock.path, watching ZONE_FILE, which the shell writes), until the
time has come from the network. As root:  python3 -S -m bluaos.clock apply
"""

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ZONE_FILE = Path("/var/lib/bluaos/clock/zone")     # the person's zone, written by the shell (it may: blu owns the folder)
RECORD = Path("/run/bluaos/clock.json")            # what was found and done this start, for "Collect logs"
RTC = Path("/sys/class/rtc/rtc0")
DEFAULT_ZONE = "Asia/Dhaka"                        # bluaos.regions.DEFAULT_ZONE: until the person chooses
NAME = re.compile(r"^[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*$")
# Partitions that only Windows makes: Microsoft reserved, Windows Recovery; and the file systems it keeps its own on.
WINDOWS_TYPES = frozenset({"e3c9e316-0b5c-4db8-817d-f92df00215ae", "de94bba4-06d1-4d40-a16a-bfd50179d6ac", "0x27"})
WINDOWS_FILESYSTEMS = frozenset({"ntfs", "bitlocker"})


def valid_zone(name: str) -> bool:
    if not isinstance(name, str) or not NAME.match(name) or ".." in name:
        return False
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False
    return True


def zone(path: Path | None = None) -> str:
    """The person's zone, or Bangladesh's until one is chosen."""
    path = path or ZONE_FILE
    try:
        chosen = path.read_text(encoding="utf-8").strip()
    except OSError:
        chosen = ""
    return chosen if valid_zone(chosen) else DEFAULT_ZONE


def remember_zone(name: str, path: Path | None = None) -> bool:
    """The shell's side: say which zone the person chose, where the clock service reads it. False if it cannot be
    written (a machine without the folder: a development copy), which is no failure."""
    path = path or ZONE_FILE
    if not valid_zone(name) or not path.parent.is_dir():
        return False
    try:
        if path.read_text(encoding="utf-8").strip() == name:
            return True
    except OSError:
        pass
    scratch = path.with_name(path.name + ".tmp")
    try:
        scratch.write_text(name + "\n", encoding="utf-8")
        os.replace(scratch, path)
    except OSError:
        return False
    return True


# --- the computer: does it keep its hardware clock in local time? --------------------------------------------------

def _plugged(node: dict) -> bool:
    return bool(node.get("rm")) or bool(node.get("hotplug")) or node.get("tran") == "usb"


def keeps_local_time(devices: list[dict]) -> bool:
    """Whether Windows is on an internal disk of this computer (lsblk's listing): a partition only Windows makes, or a
    file system it keeps its own on. A drive plugged in says nothing about the computer's clock."""
    def found(node: dict) -> bool:
        kind = str(node.get("parttype") or "").lower()
        fstype = str(node.get("fstype") or "").lower()
        return kind in WINDOWS_TYPES or fstype in WINDOWS_FILESYSTEMS or any(found(c) for c in node.get("children") or [])
    return any(found(disk) for disk in devices if disk.get("type") == "disk" and not _plugged(disk))


def _devices() -> list[dict]:
    try:
        done = subprocess.run(["lsblk", "-J", "-b", "-o", "NAME,TYPE,FSTYPE,PARTTYPE,RM,HOTPLUG,TRAN"],
                              capture_output=True, text=True, timeout=20)
        return json.loads(done.stdout).get("blockdevices", [])
    except (OSError, ValueError, subprocess.TimeoutExpired, AttributeError):
        return []


# --- reading the hardware clock, and the time it means -------------------------------------------------------------

def hardware_seconds(rtc: Path | None = None) -> int | None:
    """What the hardware clock says, as Linux reads it: seconds since 1970 as if it were UTC."""
    rtc = rtc or RTC
    try:
        return int((rtc / "since_epoch").read_text().strip())
    except (OSError, ValueError):
        return None


def meant(seconds: int, zone_name: str) -> float:
    """The real time a hardware clock that says `seconds` (read as UTC) means, when it is kept in local time in
    `zone_name`: the same wall-clock reading, in that zone (summer time and all)."""
    wall = datetime.fromtimestamp(seconds, timezone.utc).replace(tzinfo=ZoneInfo(zone_name))
    return wall.timestamp()


def from_network(run=subprocess.run) -> bool:
    """Whether the system's clock has come from the network already (chrony says it is synchronised): then it is
    right, and the hardware clock is not asked again."""
    try:
        done = run(["chronyc", "-n", "tracking"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return False
    for line in (done.stdout or "").splitlines():
        if line.startswith("Leap status"):
            return "Not synchronised" not in line and "Unknown" not in line
    return False


def apply(devices: list[dict] | None = None, rtc: Path | None = None, zone_file: Path | None = None,
          record: Path | None = None, set_clock=None, run=subprocess.run, now=time.time) -> dict:
    """Set the system's clock from the hardware clock as this computer keeps it, unless the network's time is in."""
    devices = _devices() if devices is None else devices
    record = record or RECORD
    local = keeps_local_time(devices)
    zone_name = zone(zone_file)
    found = {"hardware_clock": "local" if local else "utc", "zone": zone_name, "shifted": 0, "set": False}
    seconds = hardware_seconds(rtc)
    if seconds is None:
        found["why"] = "no hardware clock"
    elif not local:
        found["why"] = "kept in UTC: the system's clock is right as Linux read it"
    elif from_network(run):
        found["why"] = "the network's time is in"
    else:
        shift = seconds - meant(seconds, zone_name)                # +6 hours in Dhaka
        (set_clock or _set_clock)(_corrected(seconds, shift, now))
        found.update(shifted=int(round(shift)), set=True, why="kept in local time (Windows)")
    try:
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps(found) + "\n")
    except OSError:
        pass
    return found


def _corrected(seconds: int, shift: float, now) -> float:
    """The time to set: the hardware clock's reading, less the zone's offset. Linux set the system's clock from the
    hardware clock at the start, and keeps the fraction of a second the hardware clock does not count: while the two
    still agree, the system's clock is moved by the offset rather than replaced. Once moved (a zone chosen again),
    the hardware clock's reading is taken afresh."""
    current = now()
    if abs(current - seconds) < 5:
        return current - shift
    return seconds - shift                          # the system's clock was set otherwise: the hardware clock's word


def _set_clock(when: float) -> None:
    time.clock_settime(time.CLOCK_REALTIME, when)    # the system's clock only: the hardware clock is not touched


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] != "apply":
        print("usage: python3 -m bluaos.clock apply", file=sys.stderr)
        return 2
    try:
        found = apply()
    except OSError as error:                         # never stops the start: the time is then as Linux read it
        print(f"bluaos.clock: {error}", file=sys.stderr)
        return 0
    print(f"bluaos.clock: {json.dumps(found)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

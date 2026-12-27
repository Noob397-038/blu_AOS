"""The machine itself, for the Control Panel: what can really be read from it.

Device health is read afresh each time it is asked for. Everything else the Control Panel can
show (the licence, Blu's agents, connections to other services, backups, updates, the history)
belongs to services that do not exist on this machine yet. This source says so (`sections()`),
and the Control Panel leaves those tabs out instead of showing an invented one.
"""

import shutil
from pathlib import Path

from bluaos import sysinfo, version
from bluaos.control import AuditEntry, BackupStatus, DeviceInfo, Licence, SecurityStatus


def read_temperature(thermal_root: str | Path = "/sys/class/thermal") -> float | None:
    """The hottest thermal zone in degrees C, or None if the machine exposes none."""
    best = None
    try:
        for zone in Path(thermal_root).glob("thermal_zone*/temp"):
            try:
                value = int(zone.read_text().strip()) / 1000
            except (OSError, ValueError):
                continue
            if -50 < value < 150:
                best = value if best is None else max(best, value)
    except OSError:
        return None
    return best


def read_uptime(path: str | Path = "/proc/uptime") -> int:
    try:
        return int(float(Path(path).read_text().split()[0]))
    except (OSError, ValueError, IndexError):
        return 0


def memory_used(path: str | Path = "/proc/meminfo") -> int:
    try:
        total = avail = None
        for line in Path(path).read_text().splitlines():
            if line.startswith("MemTotal:"):
                total = int(line.split()[1]) * 1024
            elif line.startswith("MemAvailable:"):
                avail = int(line.split()[1]) * 1024
        return total - avail if total is not None and avail is not None else 0
    except (OSError, ValueError, IndexError):
        return 0


class SystemMachineSource:
    """Implements `bluaos.control.MachineSource` with what this machine really has: its own figures."""

    def __init__(self, disk: str | Path | None = None, proc: str | Path = "/proc", thermal: str | Path = "/sys/class/thermal"):
        self._disk = str(disk) if disk is not None else str(Path.home())    # where the owner's files are
        self._proc = Path(proc)
        self._thermal = thermal
        self._audit: dict[str, AuditEntry] = {}

    def sections(self) -> tuple[str, ...]:
        """The Control Panel's tabs that have something real behind them here."""
        return ("device", "parts")

    def device(self) -> DeviceInfo:
        try:
            disk = shutil.disk_usage(self._disk)
            total, used = disk.total, disk.used
        except OSError:
            total = used = 0
        return DeviceInfo(
            disk_total=total, disk_used=used,
            memory_total=sysinfo.memory_bytes() or 0, memory_used=memory_used(self._proc / "meminfo"),
            uptime_seconds=read_uptime(self._proc / "uptime"), temperature_c=read_temperature(self._thermal),
            version=version.current().name, product_number="",          # none has been issued to this machine
        )

    # --- what has no service behind it yet: nothing, and nothing to change ---------------------------

    def licence(self) -> Licence:
        return Licence("unactivated", "", None, None, ())

    def departments(self) -> list:
        return []

    def agents(self) -> list:
        return []

    def connections(self) -> list:
        return []

    def security(self) -> SecurityStatus:
        return SecurityStatus("unknown", ())

    def backup(self) -> BackupStatus:
        return BackupStatus("", False, None, ())

    def updates(self) -> list:
        return []

    def set_department_enabled(self, name: str, enabled: bool) -> None:
        raise KeyError(name)

    def set_agent_enabled(self, agent_id: str, enabled: bool) -> None:
        raise KeyError(agent_id)

    def connect(self, connection_id: str) -> None:
        raise KeyError(connection_id)

    def revoke(self, connection_id: str) -> None:
        raise KeyError(connection_id)

    def run_backup(self) -> None:
        raise KeyError("backup")

    def restore_backup(self, backup_id: str) -> None:
        raise KeyError(backup_id)

    def apply_update(self, update_id: str) -> None:
        raise KeyError(update_id)

    def rollback_update(self, update_id: str) -> None:
        raise KeyError(update_id)

    # --- the history of what was changed from the Control Panel (this run) --------------------------

    def audit(self) -> list[AuditEntry]:
        return list(self._audit.values())

    def add_audit(self, entry: AuditEntry) -> None:
        self._audit[entry.id] = entry

    def mark_restored(self, entry_id: str) -> None:
        raise KeyError(entry_id)

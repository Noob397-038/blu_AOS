"""What the machine is doing: CPU load, memory, network and storage, sampled from /proc.

`Metrics.sample()` reads the machine once and appends to a short history (for the sparklines);
nothing here knows about Qt. The readers take paths so the sampler is testable on invented files.
"""

import os
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

HISTORY = 60  # samples kept per metric


@dataclass(frozen=True)
class Reading:
    cpu: float            # 0..1, busy share since the previous sample
    memory: float         # 0..1 used
    memory_used: int      # bytes
    memory_total: int
    net_down: float       # bytes per second since the previous sample
    net_up: float
    disk: float           # 0..1 used
    disk_used: int
    disk_total: int


def _cpu_times(path: str) -> tuple[int, int] | None:
    """(busy, total) jiffies from the first line of /proc/stat."""
    try:
        with open(path, encoding="ascii") as handle:
            fields = [int(x) for x in handle.readline().split()[1:]]
    except (OSError, ValueError):
        return None
    if len(fields) < 4:
        return None
    idle = fields[3] + (fields[4] if len(fields) > 4 else 0)   # idle + iowait
    return sum(fields[:8]) - idle, sum(fields[:8])


def _memory(path: str) -> tuple[int, int]:
    """(used, total) bytes from /proc/meminfo; used = total - available."""
    values: dict[str, int] = {}
    try:
        with open(path, encoding="ascii") as handle:
            for line in handle:
                key, _, rest = line.partition(":")
                number = rest.split()
                if number and number[0].isdigit():
                    values[key] = int(number[0]) * 1024
    except OSError:
        return 0, 0
    total = values.get("MemTotal", 0)
    available = values.get("MemAvailable", values.get("MemFree", 0))
    return max(total - available, 0), total


def _net_bytes(path: str) -> tuple[int, int]:
    """(received, sent) bytes over every interface but loopback, from /proc/net/dev."""
    down = up = 0
    try:
        with open(path, encoding="ascii") as handle:
            for line in list(handle)[2:]:
                name, _, rest = line.partition(":")
                fields = rest.split()
                if name.strip() == "lo" or len(fields) < 9:
                    continue
                down += int(fields[0])
                up += int(fields[8])
    except (OSError, ValueError):
        pass
    return down, up


class Metrics:
    def __init__(self, proc: str = "/proc", disk_path: str | None = None, clock=time.monotonic):
        self._proc = proc
        # Where the owner's files are (on a machine installed from the image, the Data volume; / there is the
        # read-only system, always full).
        self._disk_path = disk_path if disk_path is not None else str(Path.home())
        self._clock = clock
        self._last_cpu: tuple[int, int] | None = None
        self._last_net: tuple[int, int] | None = None
        self._last_time: float | None = None
        self.history = {name: deque(maxlen=HISTORY) for name in ("cpu", "memory", "net", "disk")}
        self.latest: Reading | None = None

    def sample(self) -> Reading:
        now = self._clock()
        cpu_now = _cpu_times(f"{self._proc}/stat")
        cpu = 0.0
        if cpu_now and self._last_cpu and cpu_now[1] > self._last_cpu[1]:
            cpu = (cpu_now[0] - self._last_cpu[0]) / (cpu_now[1] - self._last_cpu[1])
        self._last_cpu = cpu_now or self._last_cpu

        used, total = _memory(f"{self._proc}/meminfo")

        down_total, up_total = _net_bytes(f"{self._proc}/net/dev")
        down = up = 0.0
        if self._last_net and self._last_time is not None and now > self._last_time:
            span = now - self._last_time
            down = max(down_total - self._last_net[0], 0) / span
            up = max(up_total - self._last_net[1], 0) / span
        self._last_net, self._last_time = (down_total, up_total), now

        try:
            stats = os.statvfs(self._disk_path)
            disk_total = stats.f_blocks * stats.f_frsize
            disk_used = disk_total - stats.f_bavail * stats.f_frsize
        except OSError:
            disk_total = disk_used = 0

        reading = Reading(
            cpu=min(max(cpu, 0.0), 1.0),
            memory=used / total if total else 0.0, memory_used=used, memory_total=total,
            net_down=down, net_up=up,
            disk=disk_used / disk_total if disk_total else 0.0, disk_used=disk_used, disk_total=disk_total,
        )
        self.latest = reading
        self.history["cpu"].append(reading.cpu)
        self.history["memory"].append(reading.memory)
        self.history["net"].append(down + up)
        self.history["disk"].append(reading.disk)
        return reading


def format_bytes(n: float) -> str:
    units = ("B", "KiB", "MiB", "GiB", "TiB")
    value, i = float(n), 0
    while value >= 1024 and i < len(units) - 1:
        value /= 1024
        i += 1
    return f"{value:.0f} {units[i]}" if i == 0 or value >= 100 else f"{value:.1f} {units[i]}"


def format_rate(bytes_per_second: float) -> str:
    return format_bytes(bytes_per_second) + "/s"

"""The readings the new design shows beside the four meters: the processor's clock, its temperature, a fan's
speed, the power the machine draws, and a separate graphics card's load. Each is read from what the kernel
shows in /sys and /proc, and each is None where the machine has no such thing (no fan sensor, no separate
graphics card, no battery): what is not there is hidden, never shown as a made-up value.

The readers take paths so they can be tested on invented files.
"""

from pathlib import Path


def _read(path: Path) -> str | None:
    try:
        return path.read_text().strip()
    except OSError:
        return None


def _number(path: Path) -> float | None:
    text = _read(path)
    try:
        return float(text) if text is not None else None
    except ValueError:
        return None


def cpu_ghz(cpuinfo: str | Path = "/proc/cpuinfo", sys_root: str | Path = "/sys") -> float | None:
    """The processor's clock now, in GHz: the average of its cores' current frequencies."""
    speeds = []
    for core in Path(sys_root).glob("devices/system/cpu/cpu[0-9]*/cpufreq/scaling_cur_freq"):
        value = _number(core)
        if value:
            speeds.append(value / 1e6)                     # kHz
    if not speeds:
        text = _read(Path(cpuinfo)) or ""
        for line in text.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "cpu MHz":
                try:
                    speeds.append(float(value) / 1000)
                except ValueError:
                    pass
    return round(sum(speeds) / len(speeds), 1) if speeds else None


# The kernel's names for the processor's own temperature sensors, the likeliest first.
CPU_SENSORS = ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz")


def cpu_temperature(sys_root: str | Path = "/sys") -> float | None:
    """The processor's temperature in degrees C: its package sensor if it has one, else the hottest it has."""
    root = Path(sys_root)
    found: dict[str, list[float]] = {}
    for monitor in root.glob("class/hwmon/hwmon*"):
        name = _read(monitor / "name") or ""
        for sensor in monitor.glob("temp*_input"):
            value = _number(sensor)
            if value is not None and -50 < value / 1000 < 150:
                found.setdefault(name, []).append(value / 1000)
    for name in CPU_SENSORS:
        if found.get(name):
            return round(max(found[name]), 0)
    for zone in sorted(root.glob("class/thermal/thermal_zone*")):
        if (_read(zone / "type") or "") == "x86_pkg_temp":
            value = _number(zone / "temp")
            if value is not None:
                return round(value / 1000, 0)
    return None


def fan_rpm(sys_root: str | Path = "/sys") -> int | None:
    """The fastest fan the machine can say the speed of, or None (most laptops expose none)."""
    speeds = []
    for sensor in Path(sys_root).glob("class/hwmon/hwmon*/fan*_input"):
        value = _number(sensor)
        if value is not None and value > 0:
            speeds.append(int(value))
    return max(speeds) if speeds else None


def power_watts(sys_root: str | Path = "/sys") -> float | None:
    """What the machine draws, from its battery while it runs on it; None on mains or with no battery."""
    for supply in Path(sys_root).glob("class/power_supply/*"):
        if (_read(supply / "type") or "") != "Battery" or (_read(supply / "status") or "") != "Discharging":
            continue
        power = _number(supply / "power_now")
        if power is None:
            current, voltage = _number(supply / "current_now"), _number(supply / "voltage_now")
            power = current * voltage / 1e6 if current is not None and voltage is not None else None
        if power:
            return round(abs(power) / 1e6, 1)
    return None


def gpu_busy(sys_root: str | Path = "/sys") -> float | None:
    """A separate graphics card's load, 0..1, where its driver says it (AMD's gpu_busy_percent); None otherwise.
    A laptop's own Intel graphics says nothing of the kind without administrator rights, so it shows nothing."""
    for card in Path(sys_root).glob("class/drm/card[0-9]*/device/gpu_busy_percent"):
        value = _number(card)
        if value is not None:
            return min(max(value / 100, 0.0), 1.0)
    return None

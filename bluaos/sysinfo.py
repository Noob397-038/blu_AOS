"""What Settings > About shows about the machine. Everything is read defensively: a field that can't be read
comes back as None and the screen leaves it out. The system underneath is never named: a customer sees Blu AOS."""

import os
import platform
from pathlib import Path

from bluaos import version


def _read(path: str | os.PathLike) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def cpu_model(cpuinfo: str | os.PathLike = "/proc/cpuinfo") -> str | None:
    text = _read(cpuinfo)
    if text is None:
        return None
    for line in text.splitlines():
        key, _, value = line.partition(":")
        if key.strip() in ("model name", "Model", "Hardware") and value.strip():
            return value.strip()
    return None


def memory_bytes(meminfo: str | os.PathLike = "/proc/meminfo") -> int | None:
    text = _read(meminfo)
    if text is None:
        return None
    for line in text.splitlines():
        if line.startswith("MemTotal:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                return int(parts[1]) * 1024  # the kernel reports kB
    return None


def format_bytes(count: int | None) -> str | None:
    if count is None:
        return None
    return f"{count / 1024 ** 3:.1f} GiB"


def about() -> dict[str, str | None]:
    """Keys match the settings.about.* strings."""
    return {
        "version": version.current().name,
        "build": version.current().build_id or None,
        "key": "test" if version.current().key == "test" else None,
        "kernel": platform.release() or None,
        "host": platform.node() or None,
        "arch": platform.machine() or None,
        "cpu": cpu_model(),
        "cores": str(os.cpu_count()) if os.cpu_count() else None,
        "memory": format_bytes(memory_bytes()),
    }

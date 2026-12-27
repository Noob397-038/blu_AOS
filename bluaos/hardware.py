"""What System Info shows of the machine itself: what it is, its processor, graphics, memory, storage, network
adapter, display and heat sensors. Everything is read from what the kernel shows to any account (/sys and
/proc): nothing here needs an administrator, and a fact the machine does not give (a separate graphics card,
memory speed, a fan) is left out, never guessed.

The readers take their roots so they can be tested on invented files.
"""

import os
import shutil
from functools import cache
from pathlib import Path

from bluaos import sensors

# PCI vendors whose name is enough to say whose a graphics chip is, where the PCI name list is not on the machine.
VENDORS = {"0x8086": "Intel", "0x1002": "AMD", "0x1022": "AMD", "0x10de": "NVIDIA", "0x1af4": "Virtual", "0x1234": "Virtual",
           "0x15ad": "VMware", "0x80ee": "VirtualBox"}
# What a hwmon sensor is, by the kernel's name for its driver: the words System Info puts beside it.
SENSOR_NAMES = {"coretemp": "cpu", "k10temp": "cpu", "zenpower": "cpu", "cpu_thermal": "cpu", "nvme": "drive", "drivetemp": "drive",
                "amdgpu": "gpu", "radeon": "gpu", "nouveau": "gpu", "acpitz": "board", "pch": "chipset", "iwlwifi": "wifi"}
# DMI chassis types that are carried about (SMBIOS: portable, laptop, notebook, sub-notebook, tablet, convertible, detachable).
PORTABLE = {"8", "9", "10", "14", "30", "31", "32"}


def _read(path: Path) -> str | None:
    try:
        return path.read_text(errors="replace").strip() or None
    except OSError:
        return None


def device(sys_root: str | Path = "/sys") -> dict:
    """Who made it, what it is called, and whether it is a laptop or a desktop."""
    dmi = Path(sys_root) / "class/dmi/id"
    vendor = _read(dmi / "sys_vendor")
    family = _read(dmi / "product_family")
    name = _read(dmi / "product_name")
    model = family if family and not (family.lower().startswith("to be filled") or family.lower() == "default string") else name
    chassis = _read(dmi / "chassis_type")
    return {"vendor": vendor.title() if vendor and vendor.isupper() else vendor, "model": model,
            "kind": None if chassis is None else "laptop" if chassis in PORTABLE else "desktop"}


def processor(cpuinfo: str | Path = "/proc/cpuinfo", sys_root: str | Path = "/sys") -> dict:
    text = _read(Path(cpuinfo)) or ""
    model = cores = None
    for line in text.splitlines():
        key, _, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if key == "model name" and model is None:
            model = " ".join(value.replace("(R)", "").replace("(TM)", "").replace(" CPU", "").split())
        elif key == "cpu cores" and cores is None and value.isdigit():
            cores = int(value)
    return {"model": model, "cores": cores, "threads": os.cpu_count(), "ghz": sensors.cpu_ghz(cpuinfo, sys_root),
            "temperature": sensors.cpu_temperature(sys_root)}


@cache                                     # the list is long, and the chips do not change while the machine runs
def _pci_name(vendor: str, device_id: str, ids: tuple[str, ...]) -> str | None:
    """The chip's name from the PCI list, if the machine has the list."""
    want_vendor, want_device = vendor.removeprefix("0x").lower(), device_id.removeprefix("0x").lower()
    for path in ids:
        try:
            lines = Path(path).read_text(errors="replace").splitlines()
        except OSError:
            continue
        inside = False
        for line in lines:
            if not line or line.startswith("#"):
                continue
            if not line.startswith("\t"):
                inside = line.lower().startswith(want_vendor + " ")
            elif inside and not line.startswith("\t\t") and line[1:].lower().startswith(want_device + " "):
                return line[1:].split(" ", 1)[1].strip()
        return None
    return None


def graphics(sys_root: str | Path = "/sys", ids: tuple[str, ...] = ("/usr/share/misc/pci.ids", "/usr/share/hwdata/pci.ids")) -> list[dict]:
    """Each graphics chip the kernel drives: whose it is, its name where known, its driver, and whether it is the
    processor's own or a card of its own (a separate card has its own memory, and AMD's say how busy they are)."""
    chips = []
    for card in sorted(Path(sys_root).glob("class/drm/card[0-9]")) + sorted(Path(sys_root).glob("class/drm/card[0-9][0-9]")):
        dev = card / "device"
        vendor, device_id = _read(dev / "vendor"), _read(dev / "device")
        if vendor is None:
            continue
        driver = os.path.basename(os.path.realpath(dev / "driver")) if (dev / "driver").exists() else None
        memory = _read(dev / "mem_info_vram_total")
        chips.append({"vendor": VENDORS.get(vendor.lower(), vendor), "name": _pci_name(vendor, device_id or "", ids),
                      "driver": driver, "separate": memory is not None and int(memory) > 0,
                      "memory": int(memory) if memory and memory.isdigit() else None,
                      "busy": sensors.gpu_busy(sys_root) if memory else None})
    return chips


def memory(meminfo: str | Path = "/proc/meminfo") -> dict:
    values = {}
    for line in (_read(Path(meminfo)) or "").splitlines():
        key, _, rest = line.partition(":")
        number = rest.split()[0] if rest.split() else ""
        if number.isdigit():
            values[key] = int(number) * 1024
    total, available = values.get("MemTotal"), values.get("MemAvailable")
    return {"total": total, "available": available,
            "used": total - available if total is not None and available is not None else None,
            "swap": values.get("SwapTotal") or None}


def storage(root: str = "/", sys_root: str | Path = "/sys", mounts: str | Path = "/proc/mounts") -> dict:
    """The drive the system is on: its model, and how full the system's part of it is."""
    try:
        usage = shutil.disk_usage(root)
        total, used, free = usage.total, usage.used, usage.free
    except OSError:
        total = used = free = None
    model = None
    blocks = sorted(p for p in Path(sys_root).glob("block/*") if not p.name.startswith(("loop", "dm-", "zram", "ram", "sr")))
    for block in blocks:
        if _read(block / "removable") == "1":
            continue
        model = _read(block / "device/model")
        if model:
            break
    return {"model": model, "total": total, "used": used, "free": free}


def network(proc_root: str | Path = "/proc", sys_root: str | Path = "/sys") -> dict:
    """The adapter the machine reaches the network by (its default route), and what kind it is."""
    route = _read(Path(proc_root) / "net/route") or ""
    adapter = None
    for line in route.splitlines()[1:]:
        fields = line.split()
        if len(fields) > 2 and fields[1] == "00000000":
            adapter = fields[0]
            break
    if adapter is None:
        return {"connected": False, "adapter": None, "kind": None}
    net = Path(sys_root) / "class/net" / adapter
    kind = "wifi" if (net / "wireless").exists() or (net / "phy80211").exists() else "wired"
    return {"connected": True, "adapter": adapter, "kind": kind, "speed": _speed(net / "speed")}


def _speed(path: Path) -> int | None:
    text = _read(path)
    return int(text) if text and text.lstrip("-").isdigit() and int(text) > 0 else None


def heat(sys_root: str | Path = "/sys") -> list[dict]:
    """Every temperature the machine says, named by what it is (the processor, a drive, the board), hottest of
    each kind once."""
    found: dict[str, float] = {}
    for monitor in sorted(Path(sys_root).glob("class/hwmon/hwmon*")):
        name = (_read(monitor / "name") or "").lower()
        kind = next((what for key, what in SENSOR_NAMES.items() if name.startswith(key)), None)
        if kind is None:
            continue
        for sensor in monitor.glob("temp*_input"):
            text = _read(sensor)
            # Below 15 degrees a sensor inside a running machine is not reading anything (an unused ACPI zone says 10).
            if text and text.lstrip("-").isdigit() and 15 <= int(text) / 1000 < 150:
                found[kind] = max(found.get(kind, -100.0), int(text) / 1000)
    order = ["cpu", "gpu", "drive", "chipset", "board", "wifi"]
    return [{"kind": kind, "celsius": round(found[kind])} for kind in order if kind in found]


def snapshot() -> dict:
    """All of it, as System Info asks for it."""
    return {"device": device(), "processor": processor(), "graphics": graphics(), "memory": memory(),
            "storage": storage(), "network": network(), "heat": heat()}

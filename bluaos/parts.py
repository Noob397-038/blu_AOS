"""Every part of the machine and its driver, as Windows' Device Manager shows them: what each PCI and USB part is,
which driver has it, and whether it works.

    python3 -m bluaos.parts     the list, as JSON

Blu AOS puts the drivers in the way Ubuntu does: Linux's own drivers and the firmware they load are in the image for
every kind of PC part (graphics, Wi-Fi, Bluetooth, sound, network, NVMe, USB, cameras), and the drivers Linux has
none of (NVIDIA's, Broadcom's wl) are chosen for the machine at every start, offline, by bluaos/drivers.py. This
module only reads what came of it, from what the kernel shows any account (/sys), so it says the same on the
installer pendrive and on the installed machine. A part's state:

    working       a driver has it and the part is up (a screen, a network link, a sound card, a disk, ...)
    no-function   a driver has it but nothing came up: mostly firmware the part needs and did not get
    no-driver     no driver has it: Blu AOS has none for this part
    needs-key     Blu AOS's driver for it waits for the PC to accept Blu AOS's key (Secure Boot)
    next-start    the driver chosen for it takes it at the next start
    failed        the driver chosen for it would not load (the detail says what the kernel said)

Bridges, the processor's own housekeeping devices and USB hubs are left out: they are not parts a person looks for.
"""

import json
import os
import sys
from pathlib import Path

from bluaos import drivers, hardware

PCI_IDS = ("/usr/share/misc/pci.ids", "/usr/share/hwdata/pci.ids")
USB_IDS = ("/usr/share/misc/usb.ids", "/var/lib/usbutils/usb.ids", "/usr/share/hwdata/usb.ids")

# PCI class (base class and subclass, four hex digits) -> the kind of part. Anything not here, and not in SKIPPED, is
# "other". SKIPPED: bridges, the host's own housekeeping (SMBus, IOMMU, signal processing, encryption, system
# peripherals), which have no driver a person needs.
PCI_KINDS = {"0300": "graphics", "0302": "graphics", "0380": "graphics", "0401": "sound", "0403": "sound",
             "0480": "camera", "0200": "network", "0280": "wifi", "0d11": "bluetooth", "0108": "storage",
             "0106": "storage", "0104": "storage", "0107": "storage", "0c03": "usb", "0c0a": "usb",
             "0805": "card-reader", "ff00": "other"}
PCI_SKIPPED = ("0600", "0601", "0604", "0605", "0680", "0c05", "0806", "1080", "1180", "0880", "0800", "1101",
               "0500", "0580")
# USB interface class -> the kind of part (a device's kind is its first interface's that is listed).
USB_KINDS = {"0e": "camera", "01": "sound", "03": "input", "08": "storage", "02": "modem", "0a": "modem",
             "07": "printer", "0b": "smart-card", "e0": "bluetooth", "ff": "other"}
KINDS = ("graphics", "wifi", "bluetooth", "network", "sound", "camera", "storage", "usb", "input", "modem",
         "printer", "card-reader", "smart-card", "other")


def _read(path: Path) -> str:
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return ""


def _driver(path: Path) -> str:
    link = path / "driver"
    return os.path.basename(os.readlink(link)) if link.is_symlink() else ""


def _usb_name(vendor: str, product: str, ids: tuple[str, ...]) -> str:
    """The USB list's name (its format is the PCI list's), where the machine has the list."""
    return hardware._pci_name(vendor, product, ids) or ""


def _vendor_name(vendor: str, ids: tuple[str, ...]) -> str:
    want = vendor.lower()
    for path in ids:
        try:
            with open(path, errors="replace") as source:
                for line in source:
                    if line[:4].lower() == want and line[4:5] == " ":
                        return line[5:].strip()
        except OSError:
            continue
    return ""


def _pci_working(device: Path, kind: str, sys_root: Path) -> bool:
    """Whether what the driver is for came up: a screen device, a network link, a sound card, a disk."""
    if kind == "graphics":
        return any(device.glob("drm/card*")) or _driver(device) in ("nvidia", "vfio-pci")
    if kind in ("network", "wifi"):
        return any(device.glob("net/*"))
    if kind == "sound":
        return any(device.glob("sound/card*"))
    if kind == "storage":
        return any(device.glob("nvme/nvme*")) or any(device.glob("host*")) or any(device.glob("ata*"))
    if kind == "bluetooth":
        return any(device.glob("bluetooth/hci*"))
    return True


def pci_parts(sys_root: Path = Path("/sys"), ids: tuple[str, ...] = PCI_IDS) -> list[dict]:
    parts = []
    bus = sys_root / "bus/pci/devices"
    for device in sorted(bus.iterdir()) if bus.is_dir() else []:
        vendor = _read(device / "vendor").lower().removeprefix("0x")
        product = _read(device / "device").lower().removeprefix("0x")
        cls = _read(device / "class").lower().removeprefix("0x")[:4]
        if not vendor or cls in PCI_SKIPPED:
            continue
        kind = PCI_KINDS.get(cls, "other")
        driver = _driver(device)
        state = ("working" if _pci_working(device, kind, sys_root) else "no-function") if driver else "no-driver"
        parts.append({"bus": "pci", "slot": device.name, "kind": kind,
                      "name": hardware._pci_name(vendor, product, ids) or f"{vendor}:{product}",
                      "maker": _vendor_name(vendor, ids) or hardware.VENDORS.get("0x" + vendor, ""),
                      "id": f"{vendor}:{product}", "driver": driver, "state": state, "detail": "",
                      "main_screen": _read(device / "boot_vga") == "1"})
    return parts


def usb_parts(sys_root: Path = Path("/sys"), ids: tuple[str, ...] = USB_IDS) -> list[dict]:
    parts = []
    bus = sys_root / "bus/usb/devices"
    for device in sorted(bus.iterdir()) if bus.is_dir() else []:
        if ":" in device.name or device.name.startswith("usb"):
            continue                                    # interfaces are read below; root hubs are the controller's
        vendor, product = _read(device / "idVendor").lower(), _read(device / "idProduct").lower()
        if not vendor or _read(device / "bDeviceClass") == "09":
            continue                                    # a hub
        interfaces = sorted(p for p in device.parent.glob(device.name + ":*"))
        classes = [_read(i / "bInterfaceClass").lower() for i in interfaces]
        kind = next((USB_KINDS[c] for c in classes if c in USB_KINDS and c != "ff"), USB_KINDS.get(classes[0], "other")
                    if classes else "other")
        bound = [_driver(i) for i in interfaces if _driver(i)]
        if kind == "bluetooth":
            working = any(any(i.glob("bluetooth/hci*")) for i in interfaces)
        elif kind == "camera":
            working = any(any(i.glob("video4linux/video*")) for i in interfaces)
        elif kind == "sound":
            working = any(any(i.glob("sound/card*")) for i in interfaces)
        else:
            working = bool(bound)
        name = (_read(device / "product") or _usb_name(vendor, product, ids) or f"{vendor}:{product}")
        parts.append({"bus": "usb", "slot": device.name, "kind": kind, "name": name,
                      "maker": _read(device / "manufacturer") or _vendor_name(vendor, ids),
                      "id": f"{vendor}:{product}", "driver": ",".join(dict.fromkeys(bound)),
                      "state": ("working" if working else "no-function") if bound else "no-driver", "detail": "",
                      "main_screen": False})
    return parts


def with_choices(parts: list[dict], status: dict) -> list[dict]:
    """What bluaos/drivers.py chose at this start, where it says more than the kernel does."""
    by_slot = {c.get("device"): c for c in status.get("choices", [])}
    for part in parts:
        choice = by_slot.get(part["slot"]) if part["bus"] == "pci" else None
        if not choice:
            continue
        if choice.get("state") in ("needs-key", "next-start", "failed"):
            part["state"] = choice["state"]
            part["detail"] = choice.get("detail", "")
        if choice.get("variant"):
            part["chosen"] = f'{choice.get("driver")} ({choice.get("variant")})'
    return parts


def snapshot(sys_root: Path = Path("/sys"), status: dict | None = None) -> dict:
    status = drivers.read_status() if status is None else status
    parts = with_choices(pci_parts(sys_root) + usb_parts(sys_root), status)
    parts.sort(key=lambda p: (KINDS.index(p["kind"]) if p["kind"] in KINDS else len(KINDS), p["bus"], p["slot"]))
    counts = {state: sum(p["state"] == state for p in parts) for state in
              ("working", "no-function", "no-driver", "needs-key", "next-start", "failed")}
    return {"parts": parts, "counts": counts, "secure_boot": status.get("secure_boot", drivers.secure_boot()),
            "driver_set": status.get("set", "")}


def main(argv: list[str]) -> int:
    print(json.dumps(snapshot(), indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

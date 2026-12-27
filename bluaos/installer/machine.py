"""The installer's look at the computer, before anything is erased: how it starts, its disks, its memory,
its Wi-Fi, its graphics, and the drivers it was given beyond Linux's own (bluaos/drivers.py).

Each look ends in a `Finding`: "ok", "warn" (it works, but slowly or with less room: said, and the
installer carries on) or "stop" (it cannot work: said, and nothing is touched). Only what genuinely
cannot work stops it:
  - no disk to install on (nor a Blu AOS space), or one too small for Blu AOS's 64 GiB reserve and room
    for files;
  - too little memory for Blu AOS to run at all.

A Blu AOS space (`Space`) is the room on a disk that is Blu AOS's own while the rest of the disk stays:
the "bluaos-space" partition a portable SSD is prepared with, or an older Blu AOS's partitions. It is
found on any disk but the pendrive, a USB one too, since "keep everything else" erases nothing else.
Everything is read from the kernel (/sys, /proc) and lsblk; `root` moves those for the tests.
"""

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from bluaos import drivers as drivers_mod
from bluaos.installer import layout
from bluaos.system.run import Result, run

MIN_MEMORY = 1536 * layout.MIB          # below this the shell and its web pages do not fit at all
SLOW_MEMORY = 3584 * layout.MIB         # a "4 GB" machine reports about 3.7 GiB: under 3.5 GiB is slow
SECURE_BOOT = "SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c"
# Drivers that only put a picture on the screen: no graphics chip behind them that Blu AOS can use.
BASIC_GRAPHICS = {"simpledrm", "simple-framebuffer", "efifb", "vesafb", "bochs-drm", "bochs", "cirrus",
                  "cirrus-qemu", "vboxvideo", "hyperv_drm", "ast", "mgag200", "udl", ""}
# Drivers of a real graphics chip. A virtual machine's (virtio_gpu, qxl) draws, but with no chip behind it.
NATIVE_GRAPHICS = {"i915": "Intel", "xe": "Intel", "amdgpu": "AMD", "radeon": "AMD", "nouveau": "NVIDIA", "nvidia": "NVIDIA",
                   "vmwgfx": "VMware"}
VENDORS = {"0x8086": "Intel", "0x1002": "AMD", "0x10de": "NVIDIA", "0x1af4": "Virtual", "0x1234": "Virtual",
           "0x15ad": "VMware", "0x80ee": "VirtualBox", "0x1b36": "Virtual"}
LSBLK_COLUMNS = ("NAME,PATH,TYPE,SIZE,TRAN,MODEL,SERIAL,RM,RO,ROTA,HOTPLUG,LOG-SEC,FSTYPE,LABEL,PARTLABEL,"
                 "MOUNTPOINTS,PKNAME,PARTN,START")
OWN = "bluaos-"                         # the GPT names of Blu AOS's partitions, and of its reserved space
RESERVED = "bluaos-space"
# On the installer's own medium: install only in a Blu AOS space, and never offer a whole disk to erase. The BOOT
# partition made on blu2's SSD carries it (beside blu2, with the owner's Windows NVMe in the same computer).
SPACE_ONLY = "bluaos/space-only"


@dataclass(frozen=True)
class Finding:
    key: str                    # boot, disk, memory, wifi, graphics
    level: str                  # ok, warn, stop
    value: str                  # what the row says (a name, a size), or an i18n key starting "installer."
    note: str = ""              # i18n key of the explanation, for warn and stop
    params: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Disk:
    path: str                   # /dev/sda, /dev/nvme0n1
    size: int
    model: str
    serial: str
    transport: str              # sata, nvme, usb, virtio, mmc, ...
    rotational: bool
    sector: int                 # logical sector size
    contents: tuple[str, ...]   # what is on it: bluaos, windows, linux, files; empty if nothing

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]


@dataclass(frozen=True)
class Space:
    """Blu AOS's own room on a disk whose other partitions stay as they are."""
    disk: Disk
    start: int                  # its first byte on the disk
    end: int                    # the byte after its last
    own: tuple[int, ...]        # the GPT numbers of the partitions it is made of: replaced
    kept: tuple[int, ...]       # the GPT numbers of every other partition on the disk: never touched
    kept_names: tuple[str, ...]  # those with a name, as a person knows them (their labels or GPT names)
    kind: str                   # "reserved" (the bluaos-space partition) or "bluaos" (an older Blu AOS)

    @property
    def size(self) -> int:
        return self.end - self.start

    def numbers(self, count: int) -> list[int]:
        """The first `count` GPT numbers the kept partitions leave free."""
        return [n for n in range(1, 129) if n not in self.kept][:count]


def find_space(device: dict) -> tuple[int, int, tuple[int, ...], tuple[int, ...], tuple[str, ...], str] | None:
    """The Blu AOS space of one disk in lsblk's listing: from the first byte of its Blu AOS partitions to
    the end of the last. None if it has none, or if any other partition lies inside that span, or if a
    partition's place cannot be read exactly."""
    own, kept = [], []
    for child in device.get("children") or []:
        if child.get("type", "part") != "part":
            continue
        try:
            # lsblk's START is in 512-byte units whatever the disk's sector size
            number, start, size = int(child["partn"]), int(child["start"]) * 512, int(child["size"])
        except (KeyError, TypeError, ValueError):
            return None
        name = str(child.get("partlabel") or "")
        entry = (number, start, start + size, str(child.get("label") or "") or name)
        (own if name.lower().startswith(OWN) else kept).append((entry, name.lower()))
    if not own:
        return None
    first = min(e[1] for e, _ in own)
    last = max(e[2] for e, _ in own)
    if any(e[1] < last and e[2] > first for e, _ in kept):
        return None
    kind = "reserved" if all(name == RESERVED for _, name in own) else "bluaos"
    return (first, last, tuple(sorted(e[0] for e, _ in own)), tuple(sorted(e[0] for e, _ in kept)),
            tuple(e[3] for e, _ in sorted(kept) if e[3]), kind)       # a partition with no name is not listed


def size_text(size: int) -> str:
    """A size the way a person reads it: decimal GB/TB as on the box, with the exact GiB beside it."""
    gb = size / 1e9
    gib = size / layout.GIB
    sold = f"{gb / 1000:.1f} TB" if gb >= 1000 else f"{gb:.0f} GB"
    return f"{sold} ({gib:,.0f} GiB)"


def _read(path: Path) -> str:
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return ""


class Machine:
    def __init__(self, root: str = "/", runner: Callable[..., Result] = run, medium_device: str | None = None):
        self.root = Path(root)
        self._run = runner
        self._medium = medium_device if medium_device is not None else _read(self.root / "run/bluaos/medium-device")

    # --- how it starts --------------------------------------------------------------------------------------

    def boot_mode(self) -> str:
        return "uefi" if (self.root / "sys/firmware/efi").is_dir() else "bios"

    def secure_boot(self) -> bool | None:
        variable = self.root / "sys/firmware/efi/efivars" / SECURE_BOOT
        try:
            data = variable.read_bytes()
        except OSError:
            return None
        return len(data) >= 5 and data[4] == 1          # four bytes of attributes, then the value

    # --- memory ---------------------------------------------------------------------------------------------

    def memory(self) -> int:
        for line in _read(self.root / "proc/meminfo").splitlines():
            if line.startswith("MemTotal:"):
                try:
                    return int(line.split()[1]) * 1024
                except (IndexError, ValueError):
                    return 0
        return 0

    def carried(self) -> int:
        """How many bytes of Blu's models the pendrive brings (its models/MANIFEST.json): the models space is planned
        for them, here as in the installation (bluaos/installer/layout.py, carried_room)."""
        try:
            listed = json.loads((self.root / "run/bluaos/medium/models/MANIFEST.json").read_text())
            return sum(int(size) for entry in listed.values() for size, _digest in entry["files"].values())
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return 0

    # --- disks ----------------------------------------------------------------------------------------------

    def _listing(self) -> list[dict]:
        done = self._run("lsblk", "-J", "-b", "-o", LSBLK_COLUMNS, timeout=15)
        if not done.ok:
            return []
        try:
            return json.loads(done.out).get("blockdevices", []) or []
        except (ValueError, AttributeError):
            return []

    def medium_disk(self) -> str:
        """The whole disk the installer started from (a pendrive, or the disk with the BOOT partition)."""
        return self._medium_disk()

    def _medium_disk(self) -> str:
        """The whole disk the installer pendrive is, whichever of its parts was mounted."""
        medium = self._medium
        if not medium:
            return ""
        for device in self._listing():
            if device.get("path") == medium:
                return medium
            for child in device.get("children") or []:
                if child.get("path") == medium:
                    return str(device.get("path"))
        return medium

    @staticmethod
    def _contents(device: dict) -> tuple[str, ...]:
        found = []
        for child in device.get("children") or []:
            partlabel = (child.get("partlabel") or "").lower()
            fstype = (child.get("fstype") or "").lower()
            label = (child.get("label") or "").lower()
            if partlabel.startswith("bluaos-"):
                kind = "bluaos"
            elif fstype in ("ntfs", "bitlocker") or "windows" in label or partlabel.startswith("microsoft"):
                kind = "windows"
            elif fstype in ("ext2", "ext3", "ext4", "btrfs", "xfs", "lvm2_member", "crypto_luks", "swap", "f2fs"):
                kind = "linux"
            elif fstype:
                kind = "files"
            else:
                continue
            if kind not in found:
                found.append(kind)
        if not found and (device.get("fstype") or ""):
            found.append("files")
        return tuple(found)

    @staticmethod
    def _skipped(device: dict, medium: str) -> bool:
        path = str(device.get("path") or "")
        name = path.rsplit("/", 1)[-1]
        return (device.get("type") != "disk" or not path or path == medium or bool(device.get("ro"))
                or name.startswith(("loop", "ram", "zram", "sr", "fd", "md")) or int(device.get("size") or 0) <= 0)

    def _disk(self, device: dict) -> Disk:
        return Disk(path=str(device.get("path")), size=int(device.get("size") or 0),
                    model=(device.get("model") or "").strip(), serial=(device.get("serial") or "").strip(),
                    transport=(device.get("tran") or "").strip(), rotational=bool(device.get("rota")),
                    sector=int(device.get("log-sec") or 512), contents=self._contents(device))

    def space_only(self) -> bool:
        """Whether the medium says that only a Blu AOS space may be installed in (SPACE_ONLY): then no disk is offered
        to be erased at all."""
        root = getattr(self, "root", None)          # (a stand-in machine in the tests has none)
        return root is not None and (root / "run/bluaos/medium" / SPACE_ONLY).is_file()

    def disks(self) -> list[Disk]:
        """The disks Blu AOS could be installed on: the computer's own, never the pendrive it started
        from, nor any other plugged-in drive, nor anything read-only; none at all when the medium says space only."""
        if self.space_only():
            return []
        medium = self._medium_disk()
        out = []
        for device in self._listing():
            if self._skipped(device, medium):
                continue
            if device.get("rm") or device.get("hotplug") or device.get("tran") == "usb":
                continue
            out.append(self._disk(device))
        return sorted(out, key=lambda d: (-d.size, d.path))

    def spaces(self) -> list[Space]:
        """Every Blu AOS space, largest first: on any disk (a portable SSD on USB too), the disk the installer started
        from as well when it started from a partition of it that lies outside the space (the BOOT partition on blu2's
        SSD). Never a space the medium is in or part of, and never a whole-disk medium (a CD, an ISO written whole)."""
        medium = self._medium
        out = []
        for device in self._listing():
            if self._skipped(device, "") or (medium and device.get("path") == medium):
                continue
            found = find_space(device)
            if found is not None and not self._medium_in(device, medium, found[0], found[1]):
                out.append(Space(self._disk(device), *found))
        return sorted(out, key=lambda s: (-s.size, s.disk.path))

    @staticmethod
    def _medium_in(device: dict, medium: str, first: int, last: int) -> bool:
        """Whether the installer's medium is one of this disk's partitions inside the span first..last, or one named
        as Blu AOS's own (it would be taken away with the space)."""
        for child in device.get("children") or []:
            if not medium or child.get("path") != medium:
                continue
            if str(child.get("partlabel") or "").lower().startswith(OWN):
                return True
            try:
                start = int(child["start"]) * 512
                end = start + int(child["size"])
            except (KeyError, TypeError, ValueError):
                return True                          # where it is cannot be read: never risk it
            return start < last and end > first
        return False

    def installed(self) -> Disk | None:
        """A disk that already carries Blu AOS (for Collect logs)."""
        return next((d for d in self.disks() if "bluaos" in d.contents), None)

    # --- Wi-Fi ----------------------------------------------------------------------------------------------

    def wifi(self) -> dict:
        names = []
        net = self.root / "sys/class/net"
        for interface in sorted(net.iterdir()) if net.is_dir() else []:
            if (interface / "wireless").exists() or (interface / "phy80211").exists():
                names.append(interface.name)
        blocked = False
        rfkill = self.root / "sys/class/rfkill"
        for switch in sorted(rfkill.iterdir()) if rfkill.is_dir() else []:
            if _read(switch / "type") == "wlan" and _read(switch / "hard") == "1":
                blocked = True
        return {"found": bool(names), "interfaces": names, "blocked": blocked}

    # --- graphics -------------------------------------------------------------------------------------------

    def graphics(self) -> dict:
        """The graphics chip that draws the main screen: its maker and kernel driver, and whether that
        driver can do more than put a picture on the screen."""
        best = {"driver": "", "vendor": "", "basic": True}
        drm = self.root / "sys/class/drm"
        for card in sorted(drm.glob("card[0-9]*")) if drm.is_dir() else []:
            if "-" in card.name:
                continue                                    # a connector, not a card
            driver_link = card / "device" / "driver"
            driver = os.path.basename(os.readlink(driver_link)) if driver_link.is_symlink() else ""
            vendor = VENDORS.get(_read(card / "device" / "vendor"), "") or NATIVE_GRAPHICS.get(driver, "")
            basic = driver in BASIC_GRAPHICS or driver not in NATIVE_GRAPHICS
            if best["basic"] and not basic or not best["driver"]:
                best = {"driver": driver, "vendor": vendor, "basic": basic}
        return best

    # --- drivers ----------------------------------------------------------------------------------------------

    def drivers(self) -> dict:
        """What bluaos-drivers chose for this computer when the pendrive started (bluaos/drivers.py)."""
        return drivers_mod.read_status(self.root / "run/bluaos/drivers.json")

    def driver_config(self) -> str:
        """This computer's driver choice, for the installer to write onto the new disk."""
        return drivers_mod.config_for_disk(self.root, self.root / str(drivers_mod.SET).lstrip("/"))

    def driver_key(self) -> str:
        """Blu AOS's driver key, when a driver this computer needs is signed with it and the computer has not
        accepted it yet (Secure Boot on): the installer asks the computer to accept it at the next start."""
        if not any(c.get("state") == "needs-key" for c in self.drivers().get("choices", [])):
            return ""
        drivers_set = drivers_mod.load_set(self.root / str(drivers_mod.SET).lstrip("/"))
        key = (drivers_set or {}).get("key", "")
        return str(drivers_mod.SET / key) if key else ""

    # --- all of it ----------------------------------------------------------------------------------------------

    def findings(self) -> list[Finding]:
        """What the check screen lists, before a disk is chosen (the disk's own row: disk_finding)."""
        out = []
        mode = self.boot_mode()
        if mode == "uefi":
            out.append(Finding("boot", "ok", "installer.check.uefi_secure" if self.secure_boot() else "installer.check.uefi"))
        else:
            out.append(Finding("boot", "ok", "installer.check.bios", "installer.check.bios.note"))
        out.append(target_finding(self.disks(), self.spaces(), self.memory(), self.carried()))
        memory = self.memory()
        shown = f"{memory / layout.GIB:.1f} GiB" if memory else "installer.check.unknown"
        if memory and memory < MIN_MEMORY:
            out.append(Finding("memory", "stop", shown, "installer.check.memory_low",
                               {"size": shown, "need": f"{MIN_MEMORY / layout.GIB:.1f} GiB"}))
        elif memory and memory < SLOW_MEMORY:
            out.append(Finding("memory", "warn", shown, "installer.check.memory_slow"))
        else:
            out.append(Finding("memory", "ok", shown))
        wifi = self.wifi()
        if not wifi["found"]:
            out.append(Finding("wifi", "warn", "installer.check.unknown", "installer.check.wifi_none"))
        elif wifi["blocked"]:
            out.append(Finding("wifi", "warn", ", ".join(wifi["interfaces"]), "installer.check.wifi_blocked"))
        else:
            out.append(Finding("wifi", "ok", ", ".join(wifi["interfaces"])))
        graphics = self.graphics()
        shown = " ".join(part for part in (graphics["vendor"], f'({graphics["driver"]})' if graphics["driver"] else "") if part)
        if graphics["basic"]:
            out.append(Finding("graphics", "warn", shown or "installer.check.unknown", "installer.check.graphics_basic"))
        else:
            out.append(Finding("graphics", "ok", shown))
        out.append(drivers_finding(self.drivers()))
        return out


def target_finding(disks: list[Disk], spaces: list[Space], memory: int, carried: int = 0) -> Finding:
    """The check's disk row: the disk Blu AOS would go on (the largest), as long as it can take Blu AOS; when it
    cannot, a Blu AOS space that can (installing there keeps everything else on its disk). A computer whose own
    disk is small (a 24 GiB Windows disk, an eMMC) with the portable SSD plugged in is installed on, not stopped.
    Only when nothing can take Blu AOS does the row stop it."""
    rows = [disk_finding(max(disks, key=lambda d: d.size), memory, carried)] if disks else []
    rows += [space_finding(space, memory, carried) for space in spaces]
    if not rows:
        return Finding("disk", "stop", "installer.check.unknown", "installer.check.no_disk")
    return next((row for row in rows if row.level != "stop"), rows[0])


def disk_finding(disk: Disk, memory: int, carried: int = 0) -> Finding:
    """The row for the disk Blu AOS would go on (`carried`: the pendrive's models, planned for as the install does)."""
    shown = " · ".join(part for part in (disk.model, size_text(disk.size), disk.name) if part)
    try:
        plan = layout.plan(disk.size, memory or 4 * layout.GIB, layout.fixed_models(disk.transport), carried)
    except layout.TooSmall:
        return Finding("disk", "stop", shown, "installer.check.disk_small",
                       {"size": size_text(disk.size),
                        "need": size_text(layout.least(memory or 4 * layout.GIB, layout.fixed_models(disk.transport), carried))})
    if layout.tight(disk.size):
        return Finding("disk", "warn", shown, "installer.check.disk_tight", {"data": f"{plan.data / layout.GIB:.0f} GiB"})
    if disk.rotational:
        return Finding("disk", "warn", shown, "installer.check.disk_slow")
    return Finding("disk", "ok", shown)


def space_finding(space: Space, memory: int, carried: int = 0) -> Finding:
    """The row for a Blu AOS space Blu AOS would go into, everything else on its disk kept."""
    disk = space.disk
    shown = " · ".join(part for part in (disk.model, size_text(disk.size), disk.name) if part)
    try:
        layout.plan_space(space.start, space.end, memory or 4 * layout.GIB, space.numbers(len(layout.HEAD) + 2),
                          layout.fixed_models(disk.transport), carried)
    except layout.TooSmall:
        return Finding("disk", "stop", shown, "installer.check.space_small",
                       {"size": size_text(space.size),
                        "need": size_text(layout.least(memory or 4 * layout.GIB, layout.fixed_models(disk.transport), carried))})
    return Finding("disk", "ok", shown, "installer.check.space", {"size": size_text(space.size)})


def drivers_finding(status: dict) -> Finding:
    """The row for the drivers beyond Linux's own: which device got which, or that none was needed."""
    used = [c for c in status.get("choices", []) if c.get("state") in ("loaded", "failed", "needs-key", "chosen", "next-start")]
    if not used:
        return Finding("drivers", "ok", "installer.check.drivers_none")
    shown = " · ".join(dict.fromkeys(
        f'{c.get("name", "")} ({c.get("driver", "")}{", " + c["variant"] if c.get("variant") else ""})' for c in used))
    if any(c.get("state") == "needs-key" for c in used):
        return Finding("drivers", "warn", shown, "installer.check.drivers_key")
    if any(c.get("state") == "failed" for c in used):
        return Finding("drivers", "warn", shown, "installer.check.drivers_failed")
    return Finding("drivers", "ok", shown)


def blocking(findings: list[Finding]) -> list[Finding]:
    return [f for f in findings if f.level == "stop"]

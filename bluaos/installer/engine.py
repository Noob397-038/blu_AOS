"""The installation: Linux's own tools (sgdisk, mkfs, LVM, veritysetup, grub-install, efibootmgr), run in
order and written down one by one, put Blu AOS on the chosen disk in the layout of layout.py.

    prepare     let go of the disk (anything of it in use), and erase it
    partition   the GPT: the 64 GiB head, the pool, GRUB's BIOS part
    format      the file systems, and the pool's two volumes (models, data)
    system      copy A: the pendrive's system image, every block checked as it is read
    verify      copy A read back from the disk and checked against its root hash
    recovery    the factory copy, kept on the Recovery partition
    boot        the boot partition: signed boot loaders, kernel and initrd, GRUB for UEFI and for BIOS
    settings    State and Data made ready: the blu account's home, this machine's own settings
    finish      everything written out and let go

Nothing is half-installed: if any step fails after the disk was erased, `clean()` erases it again,
so the machine is left with an empty disk rather than one that half starts. Every command and what
it printed goes to the log, which the installer saves on the pendrive.

"Install in the Blu AOS space" (a `Space`) erases nothing else: prepare takes away only the partitions of
the space (the "bluaos-space" placeholder, or an older Blu AOS's), partition lays the ten parts inside exactly
that space with GPT numbers the disk's other partitions leave free, and nothing erases the disk as a whole
(no --zap-all, no wipefs of the disk, no new partition table; GRUB's BIOS start still goes in the MBR's boot
code). After a failure, clean() takes away only Blu AOS's own partitions in the space and puts the
placeholder back, so the space can be used again. A disk on USB is portable: it starts on any computer by
the removable path, EFI/BOOT/BOOTX64.EFI, and no computer's firmware entries are made or deleted for it.

Every installation has a disk identity of its own, so two Blu AOS disks can be in one computer: the GPT id of the
disk it is on, and a volume group named for this installation alone (bluaos_<8 hex>). Both go in bluaos/disk.cfg
on the boot partition; GRUB passes them to the start-up (bluaos.disk=, bluaos.vg=), which looks for Blu AOS's
parts only on that disk (61-bluaos-own-disk.rules: /dev/disk/bluaos/<part>). Another disk's Blu AOS, and its
volume group, are never touched.
"""

import hashlib
import json
import os
import re
import secrets
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from bluaos import version
from bluaos.installer import bootcfg, layout
from bluaos.installer.machine import OWN, RESERVED, Disk, Space

STEPS = ("prepare", "partition", "format", "system", "verify", "recovery", "boot", "settings", "models", "finish")
WEIGHTS = {"prepare": 2, "partition": 2, "format": 8, "system": 45, "verify": 15, "recovery": 15,
           "boot": 6, "settings": 4, "models": 20, "finish": 3}
CHUNK = 4 * layout.MIB
VG = "bluaos"                                 # the volume group of an installation made before disk identities
BLU_UID = BLU_GID = 1000
HOME_FOLDERS = ("Documents", "Downloads", "Pictures", "Music")


class InstallError(Exception):
    def __init__(self, step: str, detail: str):
        super().__init__(f"{step}: {detail}")
        self.step = step
        self.detail = detail


@dataclass(frozen=True)
class Source:
    """What is installed: the pendrive's system image (read through dm-verity, so every block is checked
    as it is read) and the files that travel with it."""
    image: str
    image_size: int
    verity: str
    roothash: str
    kernel: str
    initrd: str
    efi: str = "/usr/lib/bluaos/efi"
    grub: str = "/usr/lib/bluaos/grub"
    models: str = ""              # Blu's default models, when the image carries them (models/MANIFEST.json)

    @classmethod
    def from_medium(cls, medium: str = "/run/bluaos/medium", mapper: str = "/dev/mapper/bluaos-live") -> "Source":
        folder = Path(medium) / "bluaos"
        return cls(image=mapper, image_size=(folder / "system.erofs").stat().st_size,
                   verity=str(folder / "system.verity"), roothash=(folder / "roothash").read_text().strip(),
                   kernel=str(folder / "vmlinuz"), initrd=str(folder / "initrd"),
                   models=str(Path(medium) / "models") if (Path(medium) / "models/MANIFEST.json").exists() else "")


class Log:
    """The installation's record, and the way every command is run."""

    def __init__(self, path: str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.step = "start"

    def write(self, line: str) -> None:
        with self.path.open("a", encoding="utf-8") as out:
            out.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {line}\n")

    def run(self, *argv: str, check: bool = True, timeout: float = 600, shown: str | None = None) -> str:
        """Run it, writing the command to the log as `shown` (if given: a secret in it is not written) or as it is."""
        self.write("$ " + (shown if shown is not None else " ".join(argv)))
        try:
            done = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout, errors="replace",
                                  env={**os.environ, "LC_ALL": "C", "LANG": "C"})
        except (OSError, subprocess.TimeoutExpired) as error:
            self.write(f"  could not run: {error}")
            if check:
                raise InstallError(self.step, f"{argv[0]}: {error}") from error
            return ""
        output = (done.stdout + done.stderr).strip()
        for line in output.splitlines()[-200:]:
            self.write("  " + line)
        self.write(f"  (exit {done.returncode})")
        if check and done.returncode != 0:
            last = output.splitlines()[-1] if output else f"exit {done.returncode}"
            raise InstallError(self.step, f"{argv[0]}: {last}")
        return done.stdout


def carried_models(source: Source) -> int:
    """How many bytes of Blu's models the pendrive brings (its models/MANIFEST.json); 0 when it brings none."""
    if not source.models:
        return 0
    try:
        listed = json.loads((Path(source.models) / "MANIFEST.json").read_text())
        return sum(int(size) for entry in listed.values() for size, _digest in entry["files"].values())
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return 0


def part_path(disk: str, number: int) -> str:
    """/dev/sda + 1 -> /dev/sda1; /dev/nvme0n1 + 1 -> /dev/nvme0n1p1 (a name ending in a digit takes a "p")."""
    return f"{disk}p{number}" if disk[-1:].isdigit() else f"{disk}{number}"


class Engine:
    def __init__(self, disk: Disk, memory: int, source: Source, log: Log, boot_mode: str = "uefi",
                 basic_graphics: bool = False, progress: Callable[[str, float], None] = lambda step, done: None,
                 target: str = "/run/bluaos/target", root: str = "/", wait: Callable[[float], None] = time.sleep,
                 driver_key: str = "", driver_config: str = "", space: Space | None = None):
        self.disk = disk
        self.space = space                      # None: the whole disk is erased
        self.memory = memory
        self.source = source
        self.log = log
        self.boot_mode = boot_mode
        self.basic_graphics = basic_graphics
        # Blu AOS's driver key, for a computer with Secure Boot on that needs a driver signed with it: the
        # computer is asked to accept it at its next start, with key_code typed there.
        self.driver_key = driver_key
        self.key_code = ""
        # The drivers chosen for this computer (bluaos/drivers.py), in effect from the installed system's
        # first start: /etc/modprobe.d/bluaos-drivers.conf on State.
        self.driver_config = driver_config
        self.progress = progress
        self.target = Path(target)
        self.root = Path(root)
        self.wait = wait
        models = layout.fixed_models(disk.transport)    # a disk on USB: the same models space on every computer
        carried = carried_models(source)                # and never less than the pendrive's models need
        self.plan = (layout.plan_space(space.start, space.end, memory, space.numbers(len(layout.HEAD) + 2), models,
                                       carried)
                     if space is not None else layout.plan(disk.size, memory, models, carried))
        self.esp_uuid = secrets.token_hex(4).upper()
        self.vg = f"{VG}_{secrets.token_hex(4)}"     # this installation's own volume group
        self.disk_id = ""                          # the GPT id of the disk, read once it is partitioned
        self.erased = False                        # past this point a failure must erase the disk again
        self.erased_parts: set[str] = set()        # the partitions (by GPT id) that were on the disk before
        self.mounted: list[Path] = []
        self.step = ""

    # --- bookkeeping ----------------------------------------------------------------------------------------

    def part(self, name: str) -> str:
        return part_path(self.disk.path, self.plan.part(name).number)

    def _report(self, fraction: float) -> None:
        total = sum(WEIGHTS.values())
        done = sum(WEIGHTS[s] for s in STEPS[:STEPS.index(self.step)])
        self.progress(self.step, min((done + WEIGHTS[self.step] * min(max(fraction, 0.0), 1.0)) / total, 1.0))

    def _mount(self, device: str, name: str, *options: str) -> Path:
        where = self.target / name
        where.mkdir(parents=True, exist_ok=True)
        self.log.run("mount", *options, device, str(where))
        self.mounted.append(where)
        return where

    def _unmount(self, where: Path) -> None:
        self.log.run("sync", check=False)
        self.log.run("umount", str(where))
        if where in self.mounted:
            self.mounted.remove(where)

    def run(self) -> None:
        """Install. Raises InstallError (with the step it stopped at); call clean() then."""
        self.log.write(version.current().for_logs)
        self.log.write(f"installing Blu AOS on {self.disk.path} ({self.disk.model}, {self.disk.size} bytes, "
                       f"{self.disk.sector}-byte sectors), {self.boot_mode} start, memory {self.memory} bytes")
        if self.space is not None:
            space = self.space
            self.log.write(f"in the Blu AOS space only: bytes {space.start} to {space.end} ({space.kind}, "
                           f"partitions {list(space.own)}); kept as they are: partitions {list(space.kept)}")
        self.log.write(f"plan: {json.dumps({p.label: [p.start, p.size] for p in self.plan.parts})}, "
                       f"models {self.plan.models}, data {self.plan.data}, spare {self.plan.spare}"
                       + (" (a portable disk: its models space is fixed, not sized from this computer's memory)"
                          if layout.fixed_models(self.disk.transport) else ""))
        for step in STEPS:
            self.step = self.log.step = step
            self.log.write(f"== {step}")
            self._report(0.0)
            try:
                getattr(self, f"_{step}")()
            except InstallError:
                raise
            except Exception as error:          # anything unforeseen is a failure of this step, said as such
                self.log.write(f"  failed: {error!r}")
                raise InstallError(step, str(error)) from error
            self._report(1.0)
        self.log.write("installed")

    # --- the steps ------------------------------------------------------------------------------------------

    def _prepare(self) -> None:
        if self.space is not None:
            self._prepare_space()
            return
        disk = self.disk.path
        # Whatever of this disk the installer's own session may have picked up: swap, mounts, volume groups.
        for line in self._read("proc/swaps").splitlines()[1:]:
            device = line.split()[0] if line.split() else ""
            if device.startswith(disk):
                self.log.run("swapoff", device, check=False)
        for line in self._read("proc/mounts").splitlines():
            device = line.split()[0] if line.split() else ""
            if device.startswith(disk):
                self.log.run("umount", "-l", line.split()[1], check=False)
        groups = self.log.run("pvs", "--noheadings", "-o", "pv_name,vg_name", check=False)
        for line in groups.splitlines():
            fields = line.split()
            if len(fields) == 2 and fields[0].startswith(disk):
                self.log.run("vgchange", "-an", fields[1], check=False)
            elif len(fields) == 2 and fields[1] == self.vg:
                raise InstallError("prepare", f"another disk ({fields[0]}) holds a volume group named {self.vg}")
        self.erased = True
        for line in self.log.run("lsblk", "-nrpo", "NAME,TYPE,PARTUUID", disk, check=False).splitlines():
            fields = line.split()
            if len(fields) >= 2 and fields[1] == "part":
                if len(fields) == 3:
                    self.erased_parts.add(fields[2].lower())     # what the firmware's boot entries may point at
                self.log.run("wipefs", "-a", "-f", fields[0], check=False)
        self.log.run("wipefs", "-a", "-f", disk)
        self.log.run("sgdisk", "--zap-all", disk)
        self._settle()

    def _prepare_space(self) -> None:
        """Let go of the space's partitions and take them away; the disk's others are not touched, even
        when they are in use."""
        disk, space = self.disk.path, self.space
        now = read_parts(self.log, disk)
        own = {n: p for n, p in now.items() if p["name"].lower().startswith(OWN)}
        if tuple(sorted(own)) != space.own or any(n not in now for n in space.kept):
            raise InstallError("prepare", "the disk's partitions are not what was chosen any more")
        for number, part in now.items():
            if number not in own and part["start"] < space.end and part["end"] > space.start:
                raise InstallError("prepare", f"partition {number} lies inside the Blu AOS space")
        paths = {part_path(disk, n) for n in own}
        for line in self._read("proc/swaps").splitlines()[1:]:
            device = line.split()[0] if line.split() else ""
            if device in paths:
                self.log.run("swapoff", device, check=False)
        for line in self._read("proc/mounts").splitlines():
            device = line.split()[0] if line.split() else ""
            if device in paths:
                self.log.run("umount", "-l", line.split()[1], check=False)
        groups = self.log.run("pvs", "--noheadings", "-o", "pv_name,vg_name", check=False)
        for line in groups.splitlines():
            fields = line.split()
            if len(fields) == 2 and fields[0] in paths:
                self.log.run("vgchange", "-an", fields[1], check=False)
            elif len(fields) == 2 and fields[1] == self.vg:
                raise InstallError("prepare", f"another disk ({fields[0]}) holds a volume group named {self.vg}")
        self.erased = True
        for number, part in sorted(own.items()):
            if part["uuid"]:
                self.erased_parts.add(part["uuid"])
            self.log.run("wipefs", "-a", "-f", part_path(disk, number), check=False)
        args = ["sgdisk"]
        for number in sorted(own):
            args += ["-d", str(number)]
        self.log.run(*args, disk)
        self._settle()

    def _partition(self) -> None:
        if self.space is not None:
            self._partition_space()
            return
        disk, sector = self.disk.path, self.disk.sector
        args = ["sgdisk", "-o"]
        for p in self.plan.parts:
            if p.kind == "bios":
                continue
            args += ["-n", f"{p.number}:{p.start // sector}:{p.end // sector - 1}", "-t", f"{p.number}:{p.code}",
                     "-c", f"{p.number}:{p.label}"]
        self.log.run(*args, disk)
        bios = self.plan.part("bios")
        first = 2 + 16384 // sector                 # after the GPT's header and its 128 entries
        self.log.run("sgdisk", "-a", "1", "-n", f"{bios.number}:{first}:{layout.FIRST // sector - 1}",
                     "-t", f"{bios.number}:{bios.code}", "-c", f"{bios.number}:{bios.label}", disk)
        if self.boot_mode == "bios":
            self._mark_bootable()
        self._settle()
        for p in self.plan.parts:
            self._wait_for(part_path(disk, p.number))
        self._read_disk_id()

    def _partition_space(self) -> None:
        """The ten parts inside the space, added to the disk's own partition table (no new table)."""
        disk, sector = self.disk.path, self.disk.sector
        args = ["sgdisk"]
        for p in self.plan.parts:
            if p.kind != "bios":
                args += ["-n", f"{p.number}:{p.start // sector}:{p.end // sector - 1}", "-t", f"{p.number}:{p.code}",
                         "-c", f"{p.number}:{p.label}"]
        self.log.run(*args, disk)
        bios = self.plan.part("bios")
        self.log.run("sgdisk", "-a", "1", "-n", f"{bios.number}:{bios.start // sector}:{bios.end // sector - 1}",
                     "-t", f"{bios.number}:{bios.code}", "-c", f"{bios.number}:{bios.label}", disk)
        if self.boot_mode == "bios":
            self._mark_bootable()
        self._settle()
        for p in self.plan.parts:
            self._wait_for(part_path(disk, p.number))
        self._read_disk_id()

    def _read_disk_id(self) -> None:
        """The GPT id of the disk, read from the disk itself: the start-up looks for Blu AOS only there."""
        found = self.log.run("blkid", "-p", "-s", "PTUUID", "-o", "value", self.disk.path, check=False).strip().lower()
        if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", found):
            raise InstallError(self.step, f"the disk's partition table has no id ({found or 'none'})")
        self.disk_id = found
        self.log.write(f"  disk identity: {self.disk_id}, volume group {self.vg}")

    def _format(self) -> None:
        self.log.run("mkfs.vfat", "-F", "32", "-n", "BLUAOS", "-i", self.esp_uuid.replace("-", ""), self.part("boot"))
        for name in ("hash-a", "system-b", "hash-b", "swap"):
            self.log.run("wipefs", "-a", "-f", self.part(name), check=False)
        self._report(0.2)
        self.log.run("mkfs.ext4", "-q", "-F", "-L", "bluaos-recovery", "-m", "0", self.part("recovery"))
        self.log.run("mkfs.ext4", "-q", "-F", "-L", "bluaos-state", self.part("state"))
        self._report(0.4)
        pool = self.part("pool")
        self.log.run("pvcreate", "-ff", "-y", pool)
        self.log.run("vgcreate", "-y", self.vg, pool)
        self.log.run("lvcreate", "-y", "-W", "y", "-n", "models", "-L", f"{self.plan.models // layout.MIB}m", self.vg)
        self.log.run("lvcreate", "-y", "-W", "y", "-n", "data", "-L", f"{self.plan.data // layout.MIB}m", self.vg)
        self._report(0.6)
        self._wait_for(f"/dev/{self.vg}/models")
        self._wait_for(f"/dev/{self.vg}/data")
        self.log.run("mkfs.ext4", "-q", "-F", "-L", "bluaos-models", "-m", "0", f"/dev/{self.vg}/models")
        self.log.run("mkfs.ext4", "-q", "-F", "-L", "bluaos-data", "-m", "1", f"/dev/{self.vg}/data")

    def _system(self) -> None:
        self._copy(self.source.image, self.part("system-a"), self.source.image_size, report=True)
        size = os.stat(self.source.verity).st_size
        self._copy(self.source.verity, self.part("hash-a"), size)
        self.log.write(f"  copied {self.source.image_size} bytes of system and {size} bytes of hash tree")

    def _verify(self) -> None:
        self.log.run("veritysetup", "verify", self.part("system-a"), self.part("hash-a"), self.source.roothash,
                     timeout=3600)

    def _recovery(self) -> None:
        where = self._mount(self.part("recovery"), "recovery")
        factory = where / "factory"
        factory.mkdir(parents=True, exist_ok=True)
        # The copy just checked on the disk is the factory copy (read from the disk: quicker than the pendrive).
        self._copy(self.part("system-a"), str(factory / "system.erofs"), self.source.image_size, report=True)
        for source, name in ((self.source.verity, "system.verity"), (self.source.kernel, "vmlinuz"),
                             (self.source.initrd, "initrd")):
            self._copy(source, str(factory / name), os.stat(source).st_size)
        (factory / "roothash").write_text(self.source.roothash + "\n")
        (factory / "README").write_text("Blu AOS's factory copy of its system, as installed. The Recovery tool "
                                        "(not built yet) writes it back.\n")
        self._unmount(where)

    def _boot(self) -> None:
        where = self._mount(self.part("boot"), "boot")
        efi = Path(self.source.efi)
        for folder in ("EFI/BOOT", "EFI/bluaos", "EFI/ubuntu", "boot/grub/fonts", "boot/grub/bluaos", "bluaos/a"):
            (where / folder).mkdir(parents=True, exist_ok=True)
        files = {"EFI/BOOT/BOOTX64.EFI": efi / "shimx64.efi", "EFI/BOOT/grubx64.efi": efi / "grubx64.efi",
                 "EFI/BOOT/mmx64.efi": efi / "mmx64.efi", "EFI/bluaos/shimx64.efi": efi / "shimx64.efi",
                 "EFI/bluaos/grubx64.efi": efi / "grubx64.efi", "EFI/bluaos/mmx64.efi": efi / "mmx64.efi",
                 "boot/grub/fonts/unicode.pf2": Path(self.source.grub) / "unicode.pf2",
                 "boot/grub/bluaos/sky.png": Path(self.source.grub) / "sky.png",
                 "bluaos/a/vmlinuz": Path(self.source.kernel), "bluaos/a/initrd": Path(self.source.initrd)}
        for name, source in files.items():
            self._copy(str(source), str(where / name), source.stat().st_size)
        redirect = bootcfg.redirect_cfg(self.esp_uuid_text())
        for folder in ("EFI/ubuntu", "EFI/bluaos", "EFI/BOOT"):
            (where / folder / "grub.cfg").write_text(redirect)
        (where / "EFI/bluaos/BOOTX64.CSV").write_bytes(bootcfg.boot_csv())
        (where / "boot/grub/grub.cfg").write_text(bootcfg.main_cfg())
        (where / "boot/grub/grubenv").write_bytes(bootcfg.grubenv("a"))
        (where / "bluaos/a/boot.cfg").write_text(bootcfg.slot_cfg(self.source.roothash))
        (where / "bluaos/disk.cfg").write_text(bootcfg.disk_cfg(self.disk_id, self.vg))
        self._report(0.5)
        # BIOS: GRUB's first sector and its core, so the same disk also starts the older way; but not on a disk where
        # another system has a BIOS boot partition of its own outside the space (blu2's SSD): grub-install would put
        # its core into that one and the disk's first sector, both that system's. Its Legacy start stays as it was.
        others = self._others_bios_boot()
        if others:
            self.log.write(f"  another system's BIOS boot partition is on this disk ({', '.join(others)}): its first sector "
                           "and that partition are left as they are, so this disk starts Blu AOS by UEFI only")
        else:
            self.log.run("grub-install", "--target=i386-pc", f"--boot-directory={where / 'boot'}", "--no-floppy",
                         "--modules=part_gpt fat search_fs_uuid", self.disk.path)
        if self.boot_mode == "uefi" and self.portable():
            self.log.write("  a portable disk: no firmware entry is made or deleted; any computer starts it by "
                           "EFI/BOOT/BOOTX64.EFI")
        elif self.boot_mode == "uefi":
            self._efi_entry()
        self._unmount(where)

    def _others_bios_boot(self) -> list[str]:
        """In a space install: the BIOS boot partitions on the disk that are not inside the space (another system's)."""
        if self.space is None:
            return []
        try:
            listing = json.loads(self.log.run("lsblk", "-J", "-b", "-o", "PATH,TYPE,PARTTYPE,START,SIZE", self.disk.path,
                                              check=False) or "{}")
        except ValueError:
            return []
        found = []
        stack = list(listing.get("blockdevices") or [])
        while stack:
            entry = stack.pop(0)
            stack.extend(entry.get("children") or [])
            if entry.get("type") != "part" or str(entry.get("parttype") or "").lower() != BIOS_BOOT:
                continue
            try:
                start = int(entry["start"]) * 512
                end = start + int(entry["size"])
            except (KeyError, TypeError, ValueError):
                found.append(str(entry.get("path")))       # where it is cannot be read: left alone too
                continue
            if end <= self.space.start or start >= self.space.end:
                found.append(str(entry.get("path")))
        return found

    def portable(self) -> bool:
        """A disk on USB carried from computer to computer: no one computer's firmware is told about it."""
        return self.disk.transport == "usb"

    def _settings(self) -> None:
        state = self._mount(self.part("state"), "state")
        for folder in ("etc/upper", "etc/work", "var/upper", "var/work", "bluaos"):
            (state / folder).mkdir(parents=True, exist_ok=True)
        if self.basic_graphics:
            # No graphics chip Blu AOS can use: its pages are drawn in memory (see /etc/default/bluaos).
            (state / "etc/upper/default").mkdir(parents=True, exist_ok=True)
            (state / "etc/upper/default/bluaos").write_text(
                "# Written by the Blu AOS installer: this machine has basic graphics only.\nBLUAOS_REMOTE=1\n")
        if self.driver_config:
            (state / "etc/upper/modprobe.d").mkdir(parents=True, exist_ok=True)
            (state / "etc/upper/modprobe.d/bluaos-drivers.conf").write_text(self.driver_config)
        (state / "bluaos/installed.json").write_text(json.dumps({
            "installed": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "slot": "a",
            "roothash": self.source.roothash, "disk": self.disk.model, "disk_bytes": self.disk.size,
            "boot_mode": self.boot_mode, "basic_graphics": self.basic_graphics,
            "disk_id": self.disk_id, "volume_group": self.vg,
            "version": version.current().number, "build": version.current().build_id}, indent=2) + "\n")
        self._unmount(state)
        self._report(0.5)
        home = self._mount(f"/dev/{self.vg}/data", "data")
        os.chown(home, BLU_UID, BLU_GID)
        os.chmod(home, 0o750)
        for folder in HOME_FOLDERS:
            (home / folder).mkdir(exist_ok=True)
            os.chown(home / folder, BLU_UID, BLU_GID)
            os.chmod(home / folder, 0o755)
        self._unmount(home)

    def _models(self) -> None:
        """Blu's default models onto the models volume (HQ DECISIONS 30 Oct: they ship inside the image), each file's
        SHA-256 checked against the image's list as it is copied. An image without Blu has none: nothing to do."""
        if not self.source.models:
            self.log.write("  no models on this image (Blu AOS without Blu)")
            return
        listed = json.loads((Path(self.source.models) / "MANIFEST.json").read_text())
        files = [(folder, name, size, digest) for folder, entry in sorted(listed.items())
                 for name, (size, digest) in sorted(entry["files"].items())]
        total = sum(size for _, _, size, _ in files) or 1
        where = self._mount(f"/dev/{self.vg}/models", "models")
        done = 0
        for folder, name, size, digest in files:
            if "/" in folder or name.startswith("/") or ".." in Path(name).parts:
                raise InstallError(self.step, f"a model file outside its folder: {folder}/{name}")
            target = where / folder / name
            target.parent.mkdir(parents=True, exist_ok=True)
            got = self._copy_checked(str(Path(self.source.models) / folder / name), str(target), size,
                                     lambda n: self._report((done + n) / total))
            if got != digest:
                raise InstallError(self.step, f"{folder}/{name} did not read back as it should (SHA-256)")
            os.chmod(target, 0o644)
            done += size
        self.log.write(f"  {len(files)} model files, {total} bytes, each checked")
        self._unmount(where)

    def _copy_checked(self, source: str, target: str, size: int, report) -> str:
        """Copy `size` bytes, returning the SHA-256 of what was read."""
        digest = hashlib.sha256()
        done = 0
        with open(source, "rb", buffering=0) as reader, open(target, "wb") as writer:
            while done < size:
                chunk = reader.read(min(CHUNK, size - done))
                if not chunk:
                    raise InstallError(self.step, f"{source} ended after {done} of {size} bytes")
                digest.update(chunk)
                writer.write(chunk)
                done += len(chunk)
                if done % (64 * layout.MIB) < CHUNK:
                    report(done)
            writer.flush()
            os.fsync(writer.fileno())
        return digest.hexdigest()

    def _finish(self) -> None:
        if self.driver_key and self.boot_mode == "uefi":
            self._request_key()
        state = self._mount(self.part("state"), "state")
        self.log.write("== the installation is complete")
        self._copy(str(self.log.path), str(state / "bluaos" / "install.log"), self.log.path.stat().st_size)
        self._unmount(state)
        self.log.run("vgchange", "-an", self.vg, check=False)
        self.log.run("sync", check=False)

    def _request_key(self) -> None:
        """Ask the computer to accept Blu AOS's driver key at its next start: shim, the first thing it starts,
        then shows its own key screen once, where the code is typed (the installer's last page says how).
        Without it the computer still starts; only the driver signed with the key stays off."""
        code = "".join(secrets.choice("0123456789") for _ in range(8))
        hashed = self.log.run("mokutil", f"--generate-hash={code}", check=False,      # the code is the person's to
                              shown="mokutil --generate-hash=********").strip().splitlines()   # type: never logged
        if not hashed or not hashed[-1].startswith("$"):
            self.log.write("  the driver key could not be asked for: no password hash from mokutil")
            return
        hash_file = self.root / "run/bluaos/driver-key.hash"
        hash_file.parent.mkdir(parents=True, exist_ok=True)
        hash_file.write_text(hashed[-1] + "\n")
        self.log.run("mokutil", "--import", self.driver_key, "--hash-file", str(hash_file), check=False)
        listed = self.log.run("mokutil", "--list-new", check=False)
        if "Blu AOS" in listed:
            self.key_code = code
        else:
            self.log.write("  the driver key was not taken: the computer will not accept it at the next start")

    # --- after a failure ------------------------------------------------------------------------------------

    def clean(self) -> bool:
        """Leave no half-installed disk behind: let go of everything and erase the disk again. Says
        whether the disk is now empty."""
        self.log.step = "clean"
        self.log.write("== cleaning up after the failure")
        for where in reversed(list(self.mounted)):
            self.log.run("umount", "-l", str(where), check=False)
        self.mounted.clear()
        if not self.erased:
            self.log.write("  nothing on the disk had been changed")
            return True
        self.log.run("vgchange", "-an", self.vg, check=False)
        if self.space is not None:
            return clean_space(self.log, self.disk.path, self.disk.sector, self.space.start, self.space.end)
        ok = True
        try:
            self.log.run("wipefs", "-a", "-f", self.disk.path)
            self.log.run("sgdisk", "--zap-all", self.disk.path)
        except InstallError:
            ok = False
        self._settle()
        self.log.write("  the disk is empty again" if ok else "  the disk could NOT be emptied")
        return ok

    # --- helpers --------------------------------------------------------------------------------------------

    def esp_uuid_text(self) -> str:
        return f"{self.esp_uuid[:4]}-{self.esp_uuid[4:]}"

    def _read(self, name: str) -> str:
        try:
            return (self.root / name).read_text()
        except OSError:
            return ""

    def _settle(self) -> None:
        self.log.run("partx", "-u", self.disk.path, check=False)
        self.log.run("udevadm", "settle", "--timeout=30", check=False)

    def _wait_for(self, path: str, seconds: float = 20) -> None:
        waited = 0.0
        while not os.path.exists(path):
            if waited >= seconds:
                raise InstallError(self.step, f"{path} did not appear")
            self.log.run("udevadm", "settle", "--timeout=5", check=False)
            self.wait(0.5)
            waited += 0.5

    def _mark_bootable(self) -> None:
        """Some BIOSes start only a disk whose (protective) MBR entry is marked active."""
        with open(self.disk.path, "r+b") as disk:
            disk.seek(446)
            entry = bytearray(disk.read(16))
            if entry[4] == 0xEE:                  # the GPT's protective entry
                entry[0] = 0x80
                disk.seek(446)
                disk.write(bytes(entry))
                disk.flush()
                os.fsync(disk.fileno())
        self.log.write("  marked the protective MBR entry active (BIOS start)")

    def _copy(self, source: str, target: str, size: int, report: bool = False) -> None:
        """Copy `size` bytes; a read error (a block that fails its check) stops the step."""
        done = 0
        with open(source, "rb", buffering=0) as reader, open(target, "r+b" if os.path.exists(target) else "wb") as writer:
            while done < size:
                chunk = reader.read(min(CHUNK, size - done))
                if not chunk:
                    raise InstallError(self.step, f"{source} ended after {done} of {size} bytes")
                writer.write(chunk)
                done += len(chunk)
                if report and done % (64 * layout.MIB) < CHUNK:
                    self._report(done / size)
            writer.flush()
            os.fsync(writer.fileno())

    def _efi_entry(self) -> None:
        """The firmware's own boot entry, named Blu AOS. Firmware that refuses still starts the disk by its
        fallback path (EFI/BOOT/BOOTX64.EFI), so a refusal is written down, not a failure.

        The firmware's entries for the systems that were on the erased disk go too ("ubuntu", "Windows Boot
        Manager"): a customer never sees a system that is not there. Entries for other disks are left alone."""
        listing = self.log.run("efibootmgr", check=False)
        present = {word.lower() for word in self.log.run("lsblk", "-nrpo", "PARTUUID", check=False).split()}
        internal = []
        for line in self.log.run("lsblk", "-dnrpo", "NAME,TYPE,RM,TRAN", check=False).splitlines():
            fields = line.split()
            if (len(fields) >= 3 and fields[1] == "disk" and fields[2] == "0" and (fields[3:] or [""])[0] != "usb"
                    and not fields[0].startswith("/dev/zram")):
                internal.append(fields[0])
        only_disk = internal == [self.disk.path] and self.space is None
        for number, reason in stale_entries(listing, self.erased_parts, present, only_disk,
                                            others_kept=self.space is not None):
            self.log.write(f"  boot entry {number}: {reason}")
            self.log.run("efibootmgr", "--quiet", "--bootnum", number, "--delete-bootnum", check=False)
        self.log.run("efibootmgr", "--quiet", "--create", "--disk", self.disk.path,
                     "--part", str(self.plan.part("boot").number),
                     "--label", "Blu AOS", "--loader", "\\EFI\\bluaos\\shimx64.efi", check=False)


BIOS_BOOT = "21686148-6449-6e6f-744e-656564454649"     # the GPT type of a BIOS boot partition (GRUB's core)
_ENTRY = re.compile(r"^Boot([0-9A-Fa-f]{4})\*?\s+(.*?)(?:\t(.*))?$")
_PARTITION = re.compile(r"HD\(\d+,GPT,([0-9A-Fa-f-]{36}),", re.I)
_LOADER = re.compile(r"/\\EFI\\[^\\/]+\\\S*?\.efi", re.I)


def read_parts(log: Log, disk: str) -> dict[int, dict]:
    """The disk's partitions as its partition table has them now: number -> name, first byte, end byte, GPT id."""
    found = {}
    try:
        listing = json.loads(log.run("lsblk", "-J", "-b", "-o", "PATH,TYPE,PARTN,START,SIZE,PARTLABEL,PARTUUID", disk))
    except ValueError:
        return found

    def every(devices):
        # Without NAME among its columns lsblk lists the disk and its partitions side by side, not nested
        # (the 1.1.6.0 VM): either way, every entry is looked at.
        for device in devices or []:
            yield device
            yield from every(device.get("children"))
    for entry in every(listing.get("blockdevices")):
        if entry.get("type") != "part":
            continue
        try:
            number, start = int(entry["partn"]), int(entry["start"]) * 512
            found[number] = {"name": str(entry.get("partlabel") or ""), "start": start,
                             "end": start + int(entry["size"]), "uuid": str(entry.get("partuuid") or "").lower()}
        except (KeyError, TypeError, ValueError):
            continue
    return found


def clean_space(log: Log, disk: str, sector: int, start: int, end: int) -> bool:
    """After a failure in the Blu AOS space: take away Blu AOS's own partitions inside it (never another, never
    the disk), and put the "bluaos-space" placeholder back over the space. Says whether that worked."""
    ok = True
    parts = read_parts(log, disk)
    own = sorted(n for n, p in parts.items()
                 if p["name"].lower().startswith(OWN) and p["start"] >= start and p["end"] <= end)
    for number in own:
        log.run("wipefs", "-a", "-f", part_path(disk, number), check=False)
    try:
        if own:
            args = ["sgdisk"]
            for number in own:
                args += ["-d", str(number)]
            log.run(*args, disk)
        free = min(n for n in range(1, 129) if n not in parts or n in own)
        log.run("sgdisk", "-a", "1", "-n", f"{free}:{start // sector}:{end // sector - 1}", "-t", f"{free}:8301",
                "-c", f"{free}:{RESERVED}", disk)
    except InstallError:
        ok = False
    log.run("partx", "-u", disk, check=False)
    log.run("udevadm", "settle", "--timeout=30", check=False)
    log.write("  the Blu AOS space is empty again; nothing else on the disk was touched" if ok
              else "  the Blu AOS space could NOT be emptied; nothing else on the disk was touched")
    return ok


def stale_entries(listing: str, erased: set[str], present: set[str], only_disk: bool,
                  others_kept: bool = False) -> list[tuple[str, str]]:
    """Which of the firmware's boot entries (efibootmgr's listing) to delete, and why.

    - an old "Blu AOS" entry: a new one is made;
    - one whose partition was on the disk just erased: the system it started is gone;
    - one made by a system's installer (a partition and a loader under \\EFI\\, nothing of the firmware's own
      path before it) whose partition is on no disk at all, when the erased disk is the machine's only one:
      a system erased from this disk earlier, before anything kept note of its partitions.
    An entry whose partition is on a disk that is here, or that the firmware made for a device of its own
    (a USB pendrive, a network start), is never touched; nor is the entry this start came from. When the disk's
    other partitions were kept (`others_kept`), an older "Blu AOS" entry is touched only if it pointed at the
    space just replaced: it may be another disk's Blu AOS."""
    current = next((line.split(":", 1)[1].strip() for line in listing.splitlines() if line.startswith("BootCurrent:")), "")
    out = []
    for line in listing.splitlines():
        entry = _ENTRY.match(line)
        if entry is None:
            continue
        number, label, path = entry.group(1), entry.group(2).strip(), entry.group(3) or ""
        if number.upper() == current.upper():
            continue
        partition = _PARTITION.search(path)
        if label == "Blu AOS" and not others_kept:
            out.append((number, "an older Blu AOS entry, made again"))
            continue
        if partition is None:
            continue
        guid = partition.group(1).lower()
        if guid in erased:
            out.append((number, f"\"{label}\" was on the disk just erased"))
        elif guid not in present and only_disk and path.startswith("HD(") and _LOADER.search(path):
            out.append((number, f"\"{label}\" points at a partition on no disk, erased before"))
    return out

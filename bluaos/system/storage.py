"""The machine's real drives, for Files (bluaos.filesystem.StorageSource).

Every drive and partition is read from lsblk: what it is, how big, how full, which file system, and whose it is.
There are three kinds of drive, and what may be done with each is fixed here:

  own       on the disk Blu AOS runs from. Blu AOS's own partitions (its start-up, its two read-only copies of itself
            and their checks, recovery, state, swap, and the pool's models volume) are not the person's, and are not
            listed at all; the pool's Data volume is Home. When that disk is plugged in (the portable SSD), its other
            partitions, BLU_VERSION and BLU_FILES, are its own too, and mounted writable. Another system's partition
            on it (blu2's root and BOOT copy, on the SSD both start from) is not: it is held as a computer drive.
  usb       a drive plugged in: mounted writable, through udisks (which lets the person at the machine do that and
            no more), with nothing on it allowed to run; when it is pulled out it is simply no longer listed. Writable
            is an internal build's choice (the pre-release checklist).
  computer  this computer's own drive: an internal disk of the computer Blu AOS is started on that is not Blu AOS's
            own (Windows' partitions, when Blu AOS runs from the SSD on someone's PC). Read-only, always: the kernel
            holds it so, and root mounts its data partitions read-only (bluaos/system/computer_drives.py), never this.
            Only the person's data partitions are listed: not the computer's EFI, Microsoft reserved, Windows Recovery
            or maker's partitions, nor anything with no file system. A BitLocker drive is listed, locked.

On a machine Blu AOS was put on with scripts/install.sh, the area reserved for Blu AOS is listed as what it is. Nor is
the pool of another Blu AOS disk in the same computer listed (one this system uses nothing of).

Nothing here formats, partitions or resizes anything, and nothing of this computer's own is ever mounted by it. There
is nothing to call that would.
"""

import json
from pathlib import Path

from bluaos import reserved
from bluaos.filesystem import VOLUME_KINDS, Volume
from bluaos.system import computer_drives
from bluaos.system.run import have, run
from bluaos.system.watch import Watch

COLUMNS = ("NAME,PATH,TYPE,SIZE,FSTYPE,LABEL,PARTLABEL,PARTTYPE,PARTFLAGS,PTTYPE,MOUNTPOINTS,RM,HOTPLUG,TRAN,RO,FSAVAIL,"
           "MODEL,MAJ:MIN")
CONTAINERS = ("LVM2_member", "crypto_LUKS", "linux_raid_member", "swap")    # hold other things, or hold nothing of the user's
ROLES = {"/": "System", "/home": "Home", "/home/blu": "Home"}              # what the system's own are for
START_UP = ("/boot", "/boot/efi")                  # the system's start-up partitions: not the person's, not listed
MODELS = "/var/lib/bluaos/models"   # an installed Blu AOS's models volume (image/root/etc/fstab): Blu's, not listed
OWN = "bluaos-"                  # the installer's GPT names ("bluaos-system-a"); its pool holds the person's space
POOL = "bluaos-pool"
READ_ONLY = "ro,nosuid,nodev,noexec"
WRITABLE = "nosuid,nodev,noexec"                # a drive plugged in, and the portable SSD's own parts
BY_NATURE = ("iso9660", "udf", "squashfs", "erofs")    # file systems that are read-only whatever is asked
SYSTEM = ("/", "/home/blu", MODELS)            # where the running Blu AOS is: the disk holding these is its own
UDEV = Path("/run/udev/data")                  # what udev knows of a device: 62-bluaos-computer-drives.rules marks them
REST_AFTER = 12.0


def _number(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _plugged(node: dict) -> bool:
    return bool(node.get("hotplug")) or bool(node.get("rm")) or node.get("tran") == "usb"


class SystemStorage:
    def __init__(self, runner=run, tools=have, home: Path | None = None, background: bool = True, interval: float = 3.0,
                 mount_external: bool = True, mounts: Path = Path("/proc/self/mounts"), udev: Path = UDEV):
        self._run, self._have = runner, tools
        self._home = home
        self._mounts = mounts
        self._udev = udev
        self._mount_external = mount_external
        self._failed: set[str] = set()          # drives that would not mount: asked once, not every few seconds
        self._watch = Watch(self._read, interval, None, background, "blu-storage", eager=True, rest_after=REST_AFTER)

    def close(self) -> None:
        self._watch.close()

    def home(self) -> Path:
        return self._home or Path.home()

    def volumes(self) -> list[Volume]:
        return list(self._watch.get() or [])

    # --- reading ------------------------------------------------------------------------------------

    def _read(self) -> list[Volume]:
        volumes = self._lsblk()
        if self._mount_external and self._have("udisksctl"):
            # Only Blu AOS's own disk's parts and drives plugged in, never this computer's own (root's, read-only).
            waiting = [v for v in volumes if v.kind in ("own", "usb") and not v.role and v.filesystem and not v.mount
                       and not v.locked and v.id not in self._failed]
            for volume in waiting:
                options = READ_ONLY if volume.read_only else WRITABLE
                done = self._run("udisksctl", "mount", "--no-user-interaction", "-b", volume.id, "-o", options,
                                 timeout=20)
                if not done.ok:
                    self._failed.add(volume.id)
            if waiting:
                volumes = self._lsblk()
        present = {v.id for v in volumes}
        self._failed &= present                 # pulled out and put back: worth asking again
        return volumes

    def _marked(self, node: dict) -> bool:
        """Whether udev marked it as one of this computer's own drives (62-bluaos-computer-drives.rules)."""
        numbers = str(node.get("maj:min") or "")
        if not numbers:
            return False
        try:
            return "E:BLUAOS_DRIVE=computer" in (self._udev / f"b{numbers}").read_text(errors="replace").splitlines()
        except OSError:
            return False

    def _lsblk(self) -> list[Volume]:
        if not self._have("lsblk"):
            return []
        listing = self._run("lsblk", "-J", "-b", "-o", COLUMNS)
        if not listing.ok:
            return []
        try:
            devices = json.loads(listing.out).get("blockdevices", [])
        except (ValueError, AttributeError):
            return []
        area = str(reserved.path())
        found: list[Volume] = []
        read_only_mounts = self._read_only_mounts()

        def mounted_below(node: dict) -> list[str]:
            here = [m for m in (node.get("mountpoints") or []) if m]
            return here + [m for child in node.get("children") or [] for m in mounted_below(child)]

        def walk(node: dict, plugged: bool, own_disk: bool, table: str) -> None:
            kind, name = node.get("type", ""), str(node.get("name", ""))
            partlabel = str(node.get("partlabel") or "")
            if partlabel.startswith(OWN) and partlabel != POOL:
                return                          # Blu AOS's own, and what is made of it (the system it runs)
            if partlabel == POOL and not mounted_below(node):
                return                          # another Blu AOS disk's pool: this system uses nothing of it
            children = node.get("children") or []
            mounts = [m for m in (node.get("mountpoints") or []) if m]
            fstype = node.get("fstype") or ""
            if kind == "loop" and area not in mounts:
                return                          # a mounted image (a snap, say) is not a drive
            if kind == "rom" or name.startswith(("ram", "zram", "fd")) or MODELS in mounts:
                return                          # a DVD drive, memory, a floppy; Blu's models volume
            if any(m in START_UP for m in mounts):
                return                          # the system's start-up, not the person's
            is_area = area in mounts
            container = fstype in CONTAINERS
            # A disk with partitions is listed by its partitions (a pendrive written with an image carries the image's
            # file system on the disk itself as well as on its first partition).
            whole = kind == "disk" and bool(children)
            listable = (kind in ("part", "lvm", "crypt", "disk", "md") or kind.startswith("raid") or is_area) \
                and not container and not whole and (_number(node.get("size")) or 0) > 0
            if listable:
                volume = self._volume(node, plugged, own_disk, table, mounts, is_area, area, read_only_mounts)
                if volume is not None:
                    found.append(volume)
            for child in children:
                walk(child, plugged, own_disk, table)

        for device in devices:
            own_disk = any(m in SYSTEM for m in mounted_below(device))
            plugged = _plugged(device) and not self._marked(device)
            walk(device, plugged, own_disk, str(device.get("pttype") or ""))
        return sorted(found, key=lambda v: (VOLUME_KINDS.index(v.kind), v.locked, v.role != "home"))   # then disk order

    def _volume(self, node: dict, plugged: bool, own_disk: bool, table: str, mounts: list[str], is_area: bool,
                area: str, read_only_mounts: set[str]) -> Volume | None:
        """The drive as Local Storage shows it, or None when it is not the person's to see."""
        kind_of_node, fstype = node.get("type", ""), node.get("fstype") or ""
        mount = area if is_area else (mounts[0] if mounts else "")
        role = ROLES.get(mount, "")
        if is_area:
            kind = "reserved"
        elif own_disk and (role or plugged) and not self._marked(node):
            kind = "own"                        # the system itself, Home, and the portable SSD's own parts
        elif plugged and not self._marked(node):
            kind = "usb"
        else:
            kind = "computer"
        if kind == "computer" and not computer_drives.is_data(node, table):
            return None                         # this computer's start-up, Windows' and its maker's own, no file system
        if kind in ("own", "usb") and not role and computer_drives.is_system(node, table):
            return None                         # a drive's own start-up partition (an installer pendrive's EFI one)
        if kind == "own" and not role and not fstype:
            return None
        label = (node.get("label") or "").strip()
        if role and (not label or label.startswith(OWN)):
            label = role                        # "bluaos-data" is the installer's name for it; Home is the person's
        if not label and kind_of_node == "disk":
            label = (node.get("model") or "").strip()     # a whole drive with no label: what its maker calls it
        locked = computer_drives.is_locked(node)
        read_only = (bool(node.get("ro")) or is_area or kind == "computer" or fstype in BY_NATURE
                     or (bool(mount) and mount in read_only_mounts))
        return Volume(
            id=str(node.get("path") or f"/dev/{node.get('name', '')}"), label=label, filesystem=fstype,
            size=_number(node.get("size")) or 0, free=_number(node.get("fsavail")), kind=kind, mount=mount,
            read_only=read_only, role={"Home": "home", "System": "system"}.get(role, ""), locked=locked,
            portable=kind == "own" and plugged)

    def _read_only_mounts(self) -> set[str]:
        """Where something is mounted read-only (a drive of the system's own disk mounted so before)."""
        found = set()
        try:
            lines = self._mounts.read_text().splitlines()
        except OSError:
            return found
        for line in lines:
            fields = line.split()
            if len(fields) >= 4 and "ro" in fields[3].split(","):
                found.add(fields[1].replace("\\040", " "))
        return found

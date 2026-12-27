"""This computer's own drives: the internal disks of the computer Blu AOS is started on, when they are not Blu AOS's own
(Blu AOS run from its portable SSD on someone's PC, or a second disk inside the machine it is installed on), and
another system's partitions on Blu AOS's own disk, inside or on USB (Windows' beside Blu AOS's space; blu2's root and
BOOT copy on the SSD both start from).

They are read-only, always, for everything Blu AOS runs, root included:
  * the kernel holds them read-only from the moment they appear (62-bluaos-computer-drives.rules runs
    `blockdev --setro` on the disk and on each of its partitions), so no write reaches them however it is asked;
  * their data partitions are mounted read-only by root alone (bluaos-computer-drive@.service runs `mount` here),
    with options that keep even the mount itself from writing (no journal replayed, no log recovered);
  * the account Blu AOS runs as cannot mount them at all (install/polkit.rules gives it only drives plugged in).

Only the person's data partitions are shown (`is_data`). A computer's own system partitions are not: its EFI system
partition, Microsoft reserved, Windows Recovery and the makers' own (MYASUS and the like), anything with no file
system, and every other kind of partition that holds nothing of the person's. A BitLocker drive is shown, locked.

The same rules decide what Files lists (bluaos/system/storage.py) and what root mounts (`main`, below), so the two
can never disagree. As root: python3 -S -m bluaos.system.computer_drives mount|unmount NAME
"""

import json
import os
import subprocess
import sys
from pathlib import Path

MOUNTS = Path("/run/bluaos/computer")          # where root mounts them, one folder each, by kernel name
LOCKED = frozenset({"bitlocker"})              # shown, but nothing can be opened without its key
# What a person keeps files on, and the file system Linux reads it with.
READABLE = {"ntfs": "ntfs3", "exfat": "exfat", "vfat": "vfat", "ext2": "ext4", "ext3": "ext4", "ext4": "ext4",
            "btrfs": "btrfs", "xfs": "xfs", "f2fs": "f2fs", "hfsplus": "hfsplus", "iso9660": "iso9660", "udf": "udf"}
BASE = "ro,nosuid,nodev,noexec"
# Read-only is not enough for some file systems: they replay a journal or a log as they mount, which writes.
EXTRA = {"ext4": ",noload", "xfs": ",norecovery", "btrfs": ",rescue=nologreplay", "f2fs": ",norecovery",
         # Windows' hidden files (its bin, System Volume Information) stay hidden, as Windows shows them.
         "ntfs3": ",nohidden", "vfat": ",shortname=mixed,utf8"}

# GPT partition types that are a computer's own, never a person's files.
SYSTEM_TYPES = frozenset({
    "c12a7328-f81f-11d2-ba4b-00a0c93ec93b",    # EFI system partition
    "e3c9e316-0b5c-4db8-817d-f92df00215ae",    # Microsoft reserved
    "de94bba4-06d1-4d40-a16a-bfd50179d6ac",    # Windows Recovery (and the makers' own: MYASUS is one)
    "5808c8aa-7e8f-42e0-85d2-e1e90434cfb3",    # Windows LDM metadata
    "af9b60a0-1431-4f62-bc68-3311714a69ad",    # Windows LDM data
    "e75caf8f-f680-4cee-afa3-b001e56efc2d",    # Windows Storage Spaces
    "d3bfe2de-3daf-11df-ba40-e3a556d89593",    # Intel Rapid Start (hibernation)
    "21686148-6449-6e6f-744e-656564454649",    # BIOS boot
    "bc13c2ff-59e6-4262-a352-b275fd6f7172",    # Linux extended boot
    "0657fd6d-a4ab-43c4-84e5-0933c84b4f4f",    # Linux swap
    "e6d6d379-f507-44c2-a23c-238f2a3df928",    # Linux LVM
    "a19d880f-05fc-4d3b-a006-743f0f84911e",    # Linux RAID
    "ca7d7ccb-63ed-4c53-861c-1742536059cc",    # Linux LUKS
    "bfbfafe7-a34f-448a-9a5b-6213eb736c22",    # Lenovo boot
    "f4019732-066e-4e12-8273-346c5641494f",    # Sony boot
})
# MBR partition types of the same kinds: EFI, hidden and OEM ones, hibernation, extended, swap, LVM, RAID, LDM.
SYSTEM_MBR = frozenset({0x00, 0x05, 0x0F, 0x85, 0xEF, 0xEE, 0x27, 0x12, 0x84, 0xA0, 0xDE, 0x11, 0x14, 0x16, 0x17,
                        0x1B, 0x1C, 0x1E, 0x42, 0x82, 0x8E, 0xFD})
# GPT attributes Windows gives its own partitions: required by the platform, hidden, no drive letter.
SYSTEM_FLAGS = (1 << 0) | (1 << 62) | (1 << 63)
# Names the makers give their own partitions, on disks laid out before partition types said so.
SYSTEM_LABELS = frozenset({"system reserved", "recovery", "windows re tools", "winretools", "myasus", "hp_tools",
                           "hp_recovery", "lenovo_part", "lrs_esp", "dellutility", "dell utility"})
OWN = "bluaos-"                                 # Blu AOS's own GPT names: another Blu AOS disk's parts are not data


def _number(value: str | None) -> int | None:
    try:
        return int(str(value), 16) if str(value).lower().startswith("0x") else int(str(value))
    except (TypeError, ValueError):
        return None


def is_system(node: dict, table: str = "") -> bool:
    """A partition that is the computer's own (its start-up, Windows' reserved and recovery parts, a maker's tools),
    or Blu AOS's, never the person's. `table` is its disk's partition table ("gpt", "dos")."""
    kind = str(node.get("parttype") or "").lower()
    if str(node.get("partlabel") or "").startswith(OWN):
        return True
    if kind in SYSTEM_TYPES:
        return True
    if kind.startswith("0x") and _number(kind) in SYSTEM_MBR:
        return True
    flags = _number(node.get("partflags"))
    if (table or str(node.get("pttype") or "")) == "gpt" and flags is not None and flags & SYSTEM_FLAGS:
        return True
    return str(node.get("label") or "").strip().casefold() in SYSTEM_LABELS


def is_data(node: dict, table: str = "") -> bool:
    """A partition (or a whole disk with a file system and no partitions) that holds a person's files: shown, read-only,
    and opened if Linux can read it. A locked one (BitLocker) is data too: shown, and not opened."""
    fstype = str(node.get("fstype") or "").lower()
    return (fstype in READABLE or fstype in LOCKED) and not is_system(node, table)


def is_locked(node: dict) -> bool:
    return str(node.get("fstype") or "").lower() in LOCKED


def mount_options(fstype: str) -> tuple[str, str] | None:
    """(the file system to mount it as, its options): read-only, with nothing on it run, and nothing written even
    while it is mounted. None: Linux cannot read it, so it is shown and not opened."""
    kind = READABLE.get(str(fstype or "").lower())
    if kind is None:
        return None
    return kind, BASE + EXTRA.get(kind, "")


def mount_point(name: str) -> Path:
    return MOUNTS / name


# --- root's side: mounting one, read-only (bluaos-computer-drive@.service) -------------------------------------------

def _run(*argv: str) -> subprocess.CompletedProcess:
    return subprocess.run(list(argv), capture_output=True, text=True, timeout=60)


def _say(text: str) -> None:
    print(f"computer_drives: {text}", file=sys.stderr, flush=True)


def _installer(cmdline: str) -> bool:
    """The installer pendrive's own start: it is what writes a computer's internal disk, so nothing is done here."""
    return "bluaos.mode=install" in cmdline.split()


def _describe(device: str) -> tuple[dict, str] | None:
    done = _run("lsblk", "-J", "-b", "-o", "NAME,PATH,TYPE,FSTYPE,LABEL,PARTLABEL,PARTTYPE,PARTFLAGS,PTTYPE,RO",
                "--nodeps", device)
    try:
        node = json.loads(done.stdout)["blockdevices"][0]
    except (ValueError, KeyError, IndexError, TypeError):
        return None
    return node, str(node.get("pttype") or "")


def mount(name: str, cmdline: str) -> int:
    """Mount this computer's drive NAME read-only at /run/bluaos/computer/NAME, if it is a person's data and Linux can
    read it. Not a failure when it is not: it is simply not opened."""
    if _installer(cmdline) or "/" in name or name in ("", ".", ".."):
        return 0
    device = f"/dev/{name}"
    found = _describe(device)
    if found is None:
        _say(f"{device}: not there")
        return 0
    node, table = found
    if not is_data(node, table) or is_locked(node):
        return 0
    how = mount_options(node.get("fstype"))
    if how is None:
        return 0
    # The kernel holds it read-only (the udev rule); should that not have happened, it is done here, before anything.
    if _run("blockdev", "--getro", device).stdout.strip() != "1":
        _run("blockdev", "--setro", device)
        if _run("blockdev", "--getro", device).stdout.strip() != "1":
            _say(f"{device}: could not be made read-only, so it is not mounted")
            return 1
    where = mount_point(name)
    where.mkdir(parents=True, exist_ok=True)
    os.chmod(where, 0o755)
    kind, options = how
    done = _run("mount", "-t", kind, "-o", options, device, str(where))
    if done.returncode != 0:
        _say(f"{device}: not mounted ({(done.stderr or done.stdout).strip()})")
        try:
            where.rmdir()
        except OSError:
            pass
        return 0
    _say(f"{device} ({node.get('fstype')}) mounted read-only at {where}")
    return 0


def unmount(name: str) -> int:
    if "/" in name or name in ("", ".", ".."):
        return 0
    where = mount_point(name)
    if os.path.ismount(where):
        _run("umount", "--lazy", str(where))
    try:
        where.rmdir()
    except OSError:
        pass
    return 0


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[1] not in ("mount", "unmount"):
        print("usage: python3 -m bluaos.system.computer_drives mount|unmount NAME", file=sys.stderr)
        return 2
    if argv[1] == "unmount":
        return unmount(argv[2])
    try:
        cmdline = Path("/proc/cmdline").read_text()
    except OSError:
        cmdline = ""
    return mount(argv[2], cmdline)


if __name__ == "__main__":
    sys.exit(main(sys.argv))

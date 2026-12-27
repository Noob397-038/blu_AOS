"""How Blu AOS divides a disk: a fixed 64 GiB head, the same on every machine, and a flexible pool after it.

The layout is the design doc's (Decision 1). In disk order:

    1  bluaos-boot       1 GiB      FAT32, the EFI system partition: boot loaders, a kernel for each copy
    2  bluaos-system-a   19.75 GiB  system copy A: the read-only erofs image, checked by dm-verity
    3  bluaos-hash-a     0.25 GiB   A's hash tree
    4  bluaos-system-b   19.75 GiB  system copy B: the next version (updates), empty at first
    5  bluaos-hash-b     0.25 GiB
    6  bluaos-recovery   7 GiB      ext4: the factory copy of the system (Recovery itself comes later)
    7  bluaos-state      8 GiB      ext4: /var and this machine's own changes to /etc
    8  bluaos-swap       8 GiB      swap, encrypted with a new random key at every start
                         = 64 GiB, the reserve
    9  bluaos-pool       the rest   LVM: "models" (1.5 x memory, and at least what the pendrive's models need;
                                    at most a quarter of the disk; 24 GiB on a disk on USB), "data" (/home/blu:
                                    everything of the customer's), and 5% spare (at most 32 GiB)
   10  bluaos-bios       ~1 MiB     inside the disk's first MiB: GRUB's core for machines that start the
                                    BIOS way (the same disk starts both ways)

Development machines are not encrypted (State and Data are plain ext4) until the TPM work returns.
Sizes are GiB (1024^3 bytes).

The same ten parts also fit inside a space of their own on a disk that keeps everything else (plan_space): the
"bluaos-space" partition a portable SSD is prepared with, or an older Blu AOS's partitions. There the BIOS part
comes first in the space, the head after it on the next whole MiB, the pool to the space's end, and the parts
take the GPT numbers the disk's other partitions leave free.
"""

from dataclasses import dataclass

MIB = 1 << 20
GIB = 1 << 30

HEAD = (
    # (name, size in bytes, sgdisk type code, what it is)
    ("boot", 1 * GIB, "EF00", "vfat"),
    ("system-a", 19 * GIB + 768 * MIB, "8300", "erofs"),
    ("hash-a", 256 * MIB, "8300", "verity"),
    ("system-b", 19 * GIB + 768 * MIB, "8300", "erofs"),
    ("hash-b", 256 * MIB, "8300", "verity"),
    ("recovery", 7 * GIB, "8300", "ext4"),
    ("state", 8 * GIB, "8300", "ext4"),
    ("swap", 8 * GIB, "8200", "swap"),
)
RESERVE = sum(size for _, size, _, _ in HEAD)           # 64 GiB
FIRST = 1 * MIB                                         # partitions begin here; before it: the GPT, and GRUB's BIOS part
TAIL = 1 * MIB                                          # left at the end for the backup GPT
BIOS_LEAST = 512 * 1024                                 # GRUB's BIOS part in a space: at least this, up to the next MiB
EXTENT = 4 * MIB                                        # LVM's unit
LVM_SLACK = 16 * MIB                                    # the pool's own bookkeeping

MIN_DATA = 16 * GIB                                     # below this, Blu AOS has nowhere to keep a customer's work
MIN_MODELS = 1 * GIB
MODELS_FS = 1.10                    # the models' file system's own share, and what rounding takes
MODELS_ROOM = 1 * GIB               # room beyond the carried models: one of them updated in place
# A disk on USB (the portable SSD) is started on computers of every size, so its models space cannot follow the
# memory of the one it was installed from (1.1.8.0's SSD got 6 GiB from the VM's 4 GiB): it is fixed. In the SSD's
# 128 GiB Blu AOS space that leaves Home about 36 GiB.
PORTABLE_MODELS = 24 * GIB
MIN_DISK = FIRST + RESERVE + TAIL + MIN_MODELS + MIN_DATA + 2 * GIB    # about 82 GiB
PLANNED_DISK = 238 * GIB                                # a disk sold as 256 GB: what Blu AOS is planned for
SPARE_SHARE = 0.05
SPARE_MOST = 32 * GIB


@dataclass(frozen=True)
class Part:
    number: int
    name: str            # the GPT partition's name is "bluaos-" + this
    start: int           # bytes
    size: int            # bytes
    code: str            # sgdisk's type code
    kind: str            # vfat, erofs, verity, ext4, swap, lvm, bios

    @property
    def label(self) -> str:
        return f"bluaos-{self.name}"

    @property
    def end(self) -> int:
        return self.start + self.size


@dataclass(frozen=True)
class Plan:
    disk: int            # bytes: the disk, or the space (plan_space)
    parts: tuple[Part, ...]
    pool: int
    models: int
    data: int
    spare: int
    within: tuple[int, int] | None = None     # a space's first and end byte on its disk; None: the whole disk

    def part(self, name: str) -> Part:
        return next(p for p in self.parts if p.name == name)


class TooSmall(ValueError):
    """The disk cannot hold Blu AOS."""


def _down(value: int, unit: int) -> int:
    return value - value % unit


def _up(value: int, unit: int) -> int:
    return -(-value // unit) * unit


def fixed_models(transport: str) -> int | None:
    """The models space a disk gets whatever the memory: PORTABLE_MODELS for a disk on USB; None for a disk inside a
    computer, which keeps models_size's rule."""
    return PORTABLE_MODELS if transport == "usb" else None


def carried_room(carried: int) -> int:
    """The models space Blu's models on the pendrive need (`carried` bytes): themselves, a tenth for the file system,
    and 1 GiB to update one of them, in whole GiB. (1.2.30.7's first VM test: with 3.2 GiB of memory the rule of 1.5
    times the memory gave 5 GiB for 5.69 GiB of models, and the installation stopped at "Putting Blu's models in".)"""
    if carried <= 0:
        return 0
    return -(-int(carried * MODELS_FS + MODELS_ROOM) // GIB) * GIB


def models_size(disk: int, memory: int, carried: int = 0) -> int:
    """1.5 times the memory (a model must fit in it, with room for the next one), and never less than the models
    the pendrive carries need (carried_room); at most a quarter of the disk, in whole GiB."""
    wanted = max(-(-int(memory * 1.5) // GIB) * GIB, carried_room(carried))     # rounded up to a whole GiB
    return max(MIN_MODELS, min(wanted, _down(disk // 4, GIB)))


def plan(disk: int, memory: int, models: int | None = None, carried: int = 0) -> Plan:
    """The layout for a disk of `disk` bytes on a machine with `memory` bytes of RAM; `models` fixes the models
    space (fixed_models); `carried` is the size of the models the pendrive brings. Raises TooSmall."""
    if disk < MIN_DISK:
        raise TooSmall(disk)
    # GRUB's BIOS part: in the first MiB, placed there by the engine (it knows the sector size).
    return _lay(disk, FIRST, disk - TAIL, memory, range(1, len(HEAD) + 3), (0, FIRST), None, models, carried)


def plan_space(start: int, end: int, memory: int, numbers=None, models: int | None = None, carried: int = 0) -> Plan:
    """The layout inside the space from byte `start` to byte `end` of a disk whose other partitions stay,
    with the GPT numbers `numbers` (the first ten free ones); `models` and `carried` as for plan. Raises TooSmall."""
    if end - start < MIN_DISK:
        raise TooSmall(end - start)
    head = _up(start + BIOS_LEAST, MIB)
    return _lay(end - start, head, end, memory, numbers or range(1, len(HEAD) + 3), (start, head - start),
                (start, end), models, carried)


def _lay(room: int, head: int, end: int, memory: int, numbers, bios: tuple[int, int],
         within: tuple[int, int] | None, fixed: int | None = None, carried: int = 0) -> Plan:
    numbers = list(numbers)
    parts = []
    start = head
    for index, (name, size, code, kind) in enumerate(HEAD):
        parts.append(Part(numbers[index], name, start, size, code, kind))
        start += size
    pool = _down(end - start, MIB)
    parts.append(Part(numbers[len(HEAD)], "pool", start, pool, "8E00", "lvm"))
    parts.append(Part(numbers[len(HEAD) + 1], "bios", bios[0], bios[1], "EF02", "bios"))
    models = max(fixed, carried_room(carried)) if fixed is not None else models_size(room, memory, carried)
    spare = _down(min(int(pool * SPARE_SHARE), SPARE_MOST), EXTENT)
    data = _down(pool - LVM_SLACK - models - spare, EXTENT)
    if data < MIN_DATA:
        # A small disk: the models give way first (they can be made smaller), the customer's room does not.
        models = max(MIN_MODELS, _down(pool - LVM_SLACK - spare - MIN_DATA, GIB))
        data = _down(pool - LVM_SLACK - models - spare, EXTENT)
    if data < MIN_DATA or models < carried_room(carried):
        # ... but never below what the pendrive's models need: such a disk or space is refused here, at the check,
        # not half way through the installation ("Putting Blu's models in", as 1.2.30.7's on 4 GB did).
        raise TooSmall(room)
    return Plan(room, tuple(parts), pool, models, data, spare, within)


def least(memory: int, models: int | None = None, carried: int = 0) -> int:
    """The smallest disk or space (whole GiB) this layout accepts, for this memory, fixed models space and carried
    models: what the installer says a space that is too small would need."""
    room = -(-MIN_DISK // GIB) * GIB
    while room < 64 * 1024 * GIB:
        try:
            _lay(room, FIRST, room - TAIL, memory, range(1, len(HEAD) + 3), (0, FIRST), None, models, carried)
            return room
        except TooSmall:
            room += GIB
    return room


def tight(disk: int) -> bool:
    """Smaller than the disks Blu AOS is planned for: it works, with less room for the customer's files."""
    return disk < PLANNED_DISK

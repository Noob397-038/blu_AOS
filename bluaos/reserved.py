"""The reserved system area: the fixed 64 GB that Blu AOS lives in, and that nothing else may write to.

It is made by the install script (scripts/install.sh): a file of exactly that size holding a file
system of its own, mounted read-only at /opt/bluaos, owned by root, with Blu AOS inside it. The shell
and every app run as an ordinary account that has no right to write there, and a read-only mount
refuses even an account that has: the kernel enforces it, not the shell. An external drive cannot
reach it either: drives are mounted read-only, and nothing on them is ever run.

This module only looks: where the area is, whether it is there, and whether it really is protected.
Nothing here, or anywhere in Blu AOS, can change it, resize it, or make another: there is no
partitioning of any kind in Blu AOS.
"""

import os
from pathlib import Path

SIZE = 64 * 1024 ** 3
DEFAULT_PATH = "/opt/bluaos"
PATH_ENV = "BLUAOS_RESERVED"           # where the area is, if not at the usual place (for tests)


def path() -> Path:
    return Path(os.environ.get(PATH_ENV) or DEFAULT_PATH)


def inside(candidate: str | os.PathLike) -> bool:
    """Whether `candidate` is the area or anything in it (after following every link)."""
    try:
        real = Path(candidate).resolve()
        area = path().resolve()
    except OSError:
        return False
    return real == area or area in real.parents


def _mount_options(where: Path, mounts: Path) -> set[str] | None:
    """The options the file system mounted exactly at `where` has; None if nothing is mounted there."""
    found = None
    try:
        lines = mounts.read_text(errors="replace").splitlines()
    except OSError:
        return None
    for line in lines:
        fields = line.split()
        if len(fields) >= 4 and fields[1].replace("\\040", " ") == str(where):
            found = set(fields[3].split(","))       # the last one mounted there is the one in force
    return found


IMAGE_ROOT = "/dev/mapper/bluaos-root"    # a machine installed from the Blu AOS image: its read-only system


def _image_root(mounts: Path) -> set[str] | None:
    """The mount options of / when it is the image's checked, read-only system; None on any other machine."""
    try:
        lines = mounts.read_text(errors="replace").splitlines()
    except OSError:
        return None
    found = None
    for line in lines:
        fields = line.split()
        if len(fields) >= 4 and fields[1] == "/" :
            found = set(fields[3].split(",")) if fields[0] == IMAGE_ROOT else None
    return found


def state(mounts: Path = Path("/proc/mounts")) -> dict:
    """What the shell shows about the area.

    installed   Blu AOS's area exists on this machine (something is mounted at its path)
    protected   it is mounted read-only and this account cannot write to it
    size, used  its real size and what is in it, in bytes (the 64 GB it is meant to be, if it is not there)
    """
    where = path()
    options = _mount_options(where, mounts)
    image = _image_root(mounts) if options is None else None
    if image is not None:
        # Installed from the image: the reserve is the disk's 64 GiB head, and Blu AOS is the read-only
        # system in it (checked block by block), so the whole system is the protected area.
        try:
            stats = os.statvfs("/")
            used = stats.f_blocks * stats.f_frsize
        except OSError:
            used = 0
        return {"installed": True, "protected": "ro" in image and not os.access("/", os.W_OK),
                "path": str(where), "size": SIZE, "used": used, "intended": SIZE}
    installed = options is not None
    size, used = SIZE, 0
    if installed:
        try:
            stats = os.statvfs(where)
            size = stats.f_blocks * stats.f_frsize
            used = size - stats.f_bfree * stats.f_frsize
        except OSError:
            pass
    return {
        "installed": installed,
        "protected": installed and "ro" in (options or ()) and not os.access(where, os.W_OK),
        "path": str(where),
        "size": size,
        "used": used,
        "intended": SIZE,
    }

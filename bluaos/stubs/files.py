"""A stand-in for the machine's drives, for tests: the volumes it is told it has, and a folder to
be the user's own area. The files in that folder are real files (in a temporary place), so the
rules in bluaos.filesystem.FileService are tried on a real file system. The real one is
bluaos/system/storage.py.
"""

from pathlib import Path

from bluaos.filesystem import Volume

GiB = 1024 ** 3
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64       # enough of a picture to be taken for one


def sample_home() -> Path:
    """A user's area with a few things in it, in a temporary place: what a shell built in a test is given."""
    import tempfile
    home = Path(tempfile.mkdtemp(prefix="bluaos-home-"))
    (home / "Documents" / "Reports").mkdir(parents=True)
    (home / "Pictures").mkdir()
    (home / "Documents" / "notes.txt").write_text("Remember the milk.\n")
    (home / "Documents" / "Reports" / "q3.csv").write_text("quarter,total\nQ3,1200\n")
    (home / "Pictures" / "logo.png").write_bytes(PNG)
    (home / "todo.md").write_text("# To do\n")
    (home / "setup.sh").write_text("#!/bin/sh\necho hello\n")
    (home / ".secret").write_text("not for showing\n")
    return home


class StubStorage:
    def __init__(self, home: Path, volumes: list[Volume] | None = None):
        self._home = Path(home)
        self.shown = list(volumes) if volumes is not None else [
            Volume("/dev/sda2", "Home", "ext4", 200 * GiB, 150 * GiB, "own", str(self._home), role="home"),
            Volume("/dev/loop9", "Blu AOS", "ext4", 64 * GiB, 60 * GiB, "reserved", "/opt/bluaos", read_only=True),
            Volume("/dev/nvme0n1p3", "Windows", "BitLocker", 113 * GiB, None, "computer", "", read_only=True, locked=True),
        ]

    def home(self) -> Path:
        return self._home

    def volumes(self) -> list[Volume]:
        return list(self.shown)

    # --- simulation hooks -------------------------------------------------------------------------

    def plug_in(self, folder: Path, label: str = "USB STICK", device: str = "/dev/sdb1", size: int = 16 * GiB,
                read_only: bool = False, kind: str = "usb") -> Volume:
        """A drive is plugged in; `folder` is what is on it. Writable, as drives plugged in are (a read-only one is a
        stick with its switch on, or a disc); kind "own" for the portable SSD's own parts when Blu AOS runs from it."""
        volume = Volume(device, label, "vfat", size, size // 2, kind, str(folder), read_only=read_only,
                        portable=kind == "own")
        self.shown.append(volume)
        return volume

    def this_computers(self, folder: Path, label: str = "New Volume", device: str = "/dev/nvme0n1p4",
                       size: int = 130 * GiB) -> Volume:
        """One of this computer's own drives, mounted read-only (as root mounts them); `folder` is what is on it."""
        volume = Volume(device, label, "ntfs", size, size // 3, "computer", str(folder), read_only=True)
        self.shown.append(volume)
        return volume

    def pull_out(self, device: str = "/dev/sdb1") -> None:
        self.shown = [v for v in self.shown if v.id != device]

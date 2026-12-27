"""Logs onto the pendrive, to be brought back to us (there is no SSH on a Blu AOS machine).

The pendrive has a small writable part of its own, named BLUAOS_LOGS (image/iso.sh). Each saving is one
file in its folder bluaos-logs, named by date, time and what it is ("install-failed", "install-done",
"collected"): a .tar.xz of plain text files. Old ones go first if the part is getting full.

`collect()` gathers an installed machine's own logs, read-only: its system log (the journal, on State),
its install log, its display server's logs, and its boot set-up. Never its Wi-Fi passwords, the
owner's passphrase or the company's files.
"""

import io
import json
import os
import tarfile
import time
from pathlib import Path
from typing import Callable

from bluaos import version
from bluaos.system.run import Result, run

LABEL = "BLUAOS_LOGS"
FOLDER = "bluaos-logs"
KEEP_FREE = 12 * 1024 * 1024
JOURNAL_LINES = 300_000
TEXT_MOST = 8 * 1024 * 1024           # one text file at most this big (its end is what matters)
XORG_HEAD = 1024 * 1024               # ... but of the display server's log, its start as well


class LogPlace:
    """Where logs go: the pendrive's BLUAOS_LOGS part, or a pendrive copied file by file (FAT), itself."""

    def __init__(self, runner: Callable[..., Result] = run, mounts: str = "/run/bluaos", root: str = "/"):
        self._run = runner
        self.mounts = Path(mounts)
        self.root = Path(root)

    def device(self) -> str:
        medium = self._read("run/bluaos/medium-device")
        found = [line.strip() for line in self._run("blkid", "-t", f"LABEL={LABEL}", "-o", "device").out.splitlines()
                 if line.strip()]
        if not found:
            return ""
        disk = medium.rstrip("0123456789").rstrip("p") if medium and medium[-1:].isdigit() else medium
        same = [device for device in found if disk and device.startswith(disk)]
        return (same or found)[0]

    def _read(self, name: str) -> str:
        try:
            return (self.root / name).read_text().strip()
        except OSError:
            return ""

    def save(self, kind: str, files: dict[str, bytes]) -> str:
        """Write one bundle; returns where it went, as the person will find it ("BLUAOS_LOGS/bluaos-logs/..."),
        or "" if it could not be saved anywhere."""
        name = time.strftime("%Y-%m-%d-%H%M%S") + f"-{kind}.tar.xz"
        bundle = pack(files)
        device = self.device()
        if device:
            where = self.mounts / "logs"
            where.mkdir(parents=True, exist_ok=True)
            if self._run("mount", "-o", "rw,sync", device, str(where), timeout=20).ok:
                try:
                    if self._write(where, name, bundle):
                        return f"{LABEL}/{FOLDER}/{name}"
                finally:
                    self._run("umount", str(where), timeout=20)
        # A pendrive copied file by file (Rufus' "ISO" mode) is one FAT part: it is the place.
        medium = self.mounts / "medium"
        if medium.is_dir() and self._run("mount", "-o", "remount,rw", str(medium), timeout=20).ok:
            try:
                if self._write(medium, name, bundle):
                    return f"{FOLDER}/{name}"
            finally:
                self._run("mount", "-o", "remount,ro", str(medium), timeout=20)
        return ""

    @staticmethod
    def _write(where: Path, name: str, bundle: bytes) -> bool:
        folder = where / FOLDER
        try:
            folder.mkdir(exist_ok=True)
            older = sorted(folder.glob("*.tar.xz"))
            while older and _free(where) - len(bundle) < KEEP_FREE:
                older.pop(0).unlink()
            (folder / name).write_bytes(bundle)
            os.sync()
            return True
        except OSError:
            return False


def _free(where: Path) -> int:
    try:
        stats = os.statvfs(where)
    except OSError:
        return 0
    return stats.f_bavail * stats.f_frsize


def pack(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:xz", preset=6) as bundle:
        stamp = time.time()
        for name, data in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mtime = stamp
            info.mode = 0o644
            bundle.addfile(info, io.BytesIO(data))
    return out.getvalue()


def tail_bytes(data: bytes, most: int = TEXT_MOST, head: int = 0) -> bytes:
    """At most `most` bytes: the end, which is what matters, and (with `head`) that much of the start too."""
    if len(data) <= most:
        return data
    if head <= 0:
        return b"[... earlier lines left out ...]\n" + data[-most:]
    return data[:head] + b"\n[... lines left out ...]\n" + data[-(most - head):]


def session(runner: Callable[..., Result] = run, extra: dict[str, str] | None = None) -> dict[str, bytes]:
    """The installer session's own record: what it saw of the machine and what happened in it."""
    files: dict[str, bytes] = {}
    commands = {
        "session/journal.txt": ("journalctl", "-b", "--no-pager", "-o", "short-iso-precise"),
        "session/kernel.txt": ("journalctl", "-k", "-b", "--no-pager", "-o", "short-iso-precise"),
        "session/lsblk.json": ("lsblk", "-J", "-b", "-O"),
        "session/blkid.txt": ("blkid",),
        "session/efibootmgr.txt": ("efibootmgr", "-v"),
        "session/lspci.txt": ("lspci", "-nnk"),
        "session/ip.txt": ("ip", "-br", "address"),
        "session/nmcli.txt": ("nmcli", "-t", "device", "status"),
    }
    for name, argv in commands.items():
        done = runner(*argv, timeout=60)
        files[name] = tail_bytes((done.out + ("\n" + done.err if done.err else "")).encode("utf-8", "replace"))
    for name, path in (("session/cmdline.txt", "/proc/cmdline"), ("session/boot.log", "/run/bluaos/boot.log"),
                       ("session/install.log", "/run/bluaos/install.log"), ("session/meminfo.txt", "/proc/meminfo"),
                       ("session/drivers.json", "/run/bluaos/drivers.json"), ("session/clock.json", "/run/bluaos/clock.json"),
                       ("session/modprobe-drivers.conf", "/etc/modprobe.d/bluaos-drivers.conf")):
        try:
            files[name] = tail_bytes(Path(path).read_bytes())
        except OSError:
            pass
    files["session/version.txt"] = (version.current().for_logs + "\n").encode()
    files["session/clock.txt"] = clock().encode()
    for name, text in (extra or {}).items():
        files[name] = text.encode("utf-8", "replace")
    return files


def clock(rtc: Path = Path("/sys/class/rtc/rtc0")) -> str:
    """What the computer's clock said, beside the time the bundle's name was taken from: a hardware clock that
    is hours out (one set to local time, read as UTC) shows here, rather than only in names that sort wrongly."""
    lines = [f"system clock (UTC): {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime())}"]
    try:
        lines.append(f"hardware clock: {(rtc / 'date').read_text().strip()} {(rtc / 'time').read_text().strip()}")
    except OSError:
        lines.append("hardware clock: not readable")
    return "\n".join(lines) + "\n"


def collect(state: Path | None, data: Path | None, boot: Path | None,
            runner: Callable[..., Result] = run) -> dict[str, bytes]:
    """An installed machine's own logs, from its partitions mounted read-only (any of them may be None)."""
    files: dict[str, bytes] = {}

    def take(name: str, path: Path, head: int = 0) -> None:
        try:
            if path.is_file():
                files[name] = tail_bytes(path.read_bytes(), head=head)
        except OSError:
            pass

    if state is not None:
        journal = state / "var/upper/log/journal"
        if journal.is_dir():
            done = runner("journalctl", f"--directory={journal}", "--no-pager", "-o", "short-iso-precise",
                          "-n", str(JOURNAL_LINES), timeout=300)
            files["machine/journal.txt"] = tail_bytes((done.out + done.err).encode("utf-8", "replace"))
            boots = runner("journalctl", f"--directory={journal}", "--no-pager", "--list-boots", timeout=60)
            files["machine/boots.txt"] = boots.out.encode("utf-8", "replace")
        take("machine/install.log", state / "bluaos/install.log")
        take("machine/installed.json", state / "bluaos/installed.json")
        take("machine/default-bluaos", state / "etc/upper/default/bluaos")
        changed = sorted(str(p.relative_to(state / "etc/upper")) for p in (state / "etc/upper").rglob("*")) \
            if (state / "etc/upper").is_dir() else []
        files["machine/etc-changed.txt"] = ("\n".join(changed) + "\n").encode()   # names only: no passwords
    if data is not None:
        for log in sorted((data / ".local/share/xorg").glob("*.log*")) if (data / ".local/share/xorg").is_dir() else []:
            # Its start says which screens were there as it began; a long run can push that out of the end.
            take(f"machine/xorg/{log.name}", log, head=XORG_HEAD)
        settings = data / ".config/bluaos/settings.json"
        try:
            values = json.loads(settings.read_text())
            files["machine/settings.json"] = json.dumps(values, indent=2, sort_keys=True).encode()
        except (OSError, ValueError):
            pass
    if boot is not None:
        for name in ("boot/grub/grub.cfg", "boot/grub/grubenv", "bluaos/a/boot.cfg", "bluaos/b/boot.cfg",
                     "EFI/ubuntu/grub.cfg"):
            take(f"machine/boot/{name}", boot / name)
    return files

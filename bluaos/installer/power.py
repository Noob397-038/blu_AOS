"""Restarting or turning off the computer from the installer, with its pendrive in or already taken out.

The installer's own system runs from the pendrive, so once the pendrive is out nothing more can be read
from it: not systemctl, not the programs a clean shutdown would start. The done page tells the person
to take it out first, and then pressing Restart would leave the screen black for ever. So: while the
pendrive is in, the ordinary way (systemd stops everything and saves the logs); once it is out, the
disks are flushed and the kernel is asked straight away. By then there is nothing left to lose: the
installed disk was flushed and let go of before the done page came up.

Once Blu AOS is installed (the done page), nothing of the installer's own system is left to keep, and a clean
shutdown can stall for many minutes when the pendrive is out but its device is not (a reader or drive left without
its medium retries each read for minutes): so from the done page the kernel is asked at once, pendrive in or out.

The kernel's call is looked up now, at start, while the pendrive is still there to read it from.

But pressing Restart needs more than that call: the display server has to see the press and the installer has to
act on it, and both run from the pendrive. Copying Blu's models pushes parts of them out of memory; touched again
once the pendrive is out, such a part cannot be read back, the program is killed, the screen goes black and the
restart is never asked for (VM tests of 1.2.23.3 and 1.2.26.5). Nor is it only those two: systemd itself acts on the
pendrive's unplug, and dying of the same, it takes the whole system down (1.2.27.5's VM test). So when the
installation starts, and again on the done page, while the pendrive is surely in, everything the running programs
have mapped is read in and kept in memory (keep_for_restart): the installer's and the display server's first, then
systemd's, then the rest, up to half of the memory that is free.
"""

import ctypes
import mmap
import os
import stat
import subprocess
from pathlib import Path
from typing import Callable

MEDIUM_DEVICE = Path("/run/bluaos/medium-device")      # where the start-up wrote which device the pendrive is
COMMANDS = {"reboot": 0x01234567, "poweroff": 0x4321FEDC}   # the kernel's LINUX_REBOOT_CMD_RESTART and _POWER_OFF
DISPLAY_SERVERS = ("Xorg", "X")                         # the names the display server runs under (/proc/PID/comm)

try:
    _LIBC = ctypes.CDLL(None, use_errno=True)
    _KERNEL = _LIBC.reboot
    _LIBC.mmap.restype = ctypes.c_void_p
    _LIBC.mmap.argtypes = (ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                           ctypes.c_long)
    _LIBC.mlock.argtypes = (ctypes.c_void_p, ctypes.c_size_t)
    _LIBC.munmap.argtypes = (ctypes.c_void_p, ctypes.c_size_t)
except (OSError, AttributeError):
    _LIBC = _KERNEL = None

_MAP_FAILED = ctypes.c_void_p(-1).value
_KEPT: list[tuple[int, int]] = []       # what keep_for_restart locked in memory: kept until the computer restarts
_KEPT_FILES: dict[str, tuple[int, int]] = {}    # and which part of which file that is


def mapped_files(maps: str) -> dict[str, tuple[int, int]]:
    """The files a process has mapped, from its /proc/PID/maps: for each file, the part of it mapped, as (from, to)
    in bytes. Memory of its own ([heap], [stack], nameless) and files deleted since are left out."""
    files: dict[str, tuple[int, int]] = {}
    for line in maps.splitlines():
        fields = line.split(None, 5)
        if len(fields) < 6 or not fields[5].startswith("/") or fields[5].endswith(" (deleted)"):
            continue
        try:
            start, end = (int(part, 16) for part in fields[0].split("-"))
            offset = int(fields[2], 16)
        except ValueError:
            continue
        low, high = files.get(fields[5], (offset, offset + end - start))
        files[fields[5]] = (min(low, offset), max(high, offset + end - start))
    return files


def display_servers(proc: Path = Path("/proc")) -> list[int]:
    """The display server's process (or processes)."""
    found = []
    for entry in proc.iterdir() if proc.is_dir() else ():
        if entry.name.isdigit():
            try:
                if (entry / "comm").read_text().strip() in DISPLAY_SERVERS:
                    found.append(int(entry.name))
            except OSError:
                continue
    return found


def running(proc: Path = Path("/proc")) -> list[int]:
    """Every running process, the most needed first: this one (the installer), the display server, systemd, then the
    rest in the order they started."""
    first = [os.getpid(), *display_servers(proc), 1]
    rest = sorted(int(entry.name) for entry in (proc.iterdir() if proc.is_dir() else ()) if entry.name.isdigit())
    return list(dict.fromkeys(first + rest))


def memory_free(meminfo: Path = Path("/proc/meminfo")) -> int:
    """The memory available now (MemAvailable), in bytes; 0 if it cannot be read."""
    try:
        for line in meminfo.read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return 0


def keep_for_restart(pids: list[int] | None = None, proc: Path = Path("/proc"), libc=None,
                     meminfo: Path = Path("/proc/meminfo")) -> int:
    """Read in, and keep in memory until the computer restarts, every file the running programs have mapped (see the
    top of this file), the most needed first, up to half of the memory free now. Run while the pendrive is in; run
    again, it keeps only what is new. Returns how many bytes it newly kept; anything that cannot be kept is left as
    it is, and nothing here ever raises."""
    libc = libc or _LIBC
    if libc is None:
        return 0
    wanted: dict[str, tuple[int, int]] = {}
    for pid in pids if pids is not None else running(proc):
        try:
            maps = (proc / str(pid) / "maps").read_text()
        except OSError:
            continue
        for path, (low, high) in mapped_files(maps).items():
            known = wanted.get(path, (low, high))
            wanted[path] = (min(known[0], low), max(known[1], high))
    budget = memory_free(meminfo) // 2
    kept = 0
    for path, (low, asked) in wanted.items():
        done = _KEPT_FILES.get(path)
        if done and done[0] <= low and asked <= done[1]:
            continue                                    # kept already (by an earlier run)
        high = asked
        try:
            fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
        except OSError:
            continue
        try:
            info = os.fstat(fd)
            high = min(high, info.st_size)              # a mapping's last page may reach past the file's end
            if not stat.S_ISREG(info.st_mode) or high <= low or kept + high - low > budget:
                continue
            address = libc.mmap(None, high - low, mmap.PROT_READ, mmap.MAP_SHARED, fd, low)
            if address in (None, _MAP_FAILED):
                continue
            if libc.mlock(address, high - low) == 0:    # reads it all in, and keeps it there
                _KEPT.append((address, high - low))
                _KEPT_FILES[path] = (low, asked)
                kept += high - low
            else:
                libc.munmap(address, high - low)
        except (OSError, ValueError, ctypes.ArgumentError):
            continue
        finally:
            os.close(fd)                                # the mapping outlives the file being open
    return kept


def medium_present(record: Path = MEDIUM_DEVICE, blocks: Path = Path("/sys/class/block")) -> bool:
    """Whether the pendrive the installer runs from is still in. Without a record this is not the
    pendrive's own system (a test machine, say), and the ordinary way is the right one.

    Taken out, a pendrive's device usually goes; but some readers and USB bridges keep the device and only
    lose its medium (so does a virtual machine's eject), which leaves it there with a size of nothing."""
    try:
        device = record.read_text().strip()
    except OSError:
        return True
    if not device:
        return True
    path = Path(device)
    if not path.exists():
        return False
    try:
        return int((blocks / path.resolve().name / "size").read_text()) > 0
    except (OSError, ValueError):
        return True                         # its size cannot be read: the ordinary way


def power(action: str, run: Callable[..., object] = subprocess.run, kernel: Callable[[int], int] | None = None,
          present: Callable[[], bool] = medium_present, sync: Callable[[], None] = os.sync,
          at_once: bool = False) -> None:
    """`action` is "reboot" or "poweroff"; `at_once` when Blu AOS is installed and nothing is left to keep."""
    sync()
    if not at_once and present():
        try:
            done = run(["systemctl", action], check=False, timeout=30)
            if getattr(done, "returncode", 1) == 0:
                return
        except (OSError, subprocess.SubprocessError):
            pass                        # systemctl itself could not be started: the kernel, then
    call = kernel or _KERNEL
    if call is not None:
        call(COMMANDS[action])

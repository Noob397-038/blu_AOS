"""Restarting from the installer (bluaos/installer/power.py): the ordinary way while its pendrive is in,
straight through the kernel once it is out (setup 1.1.3.0's VM: taken out first, Restart left it black)."""

import ctypes
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from bluaos.installer import power


class Done:
    def __init__(self, code):
        self.returncode = code


class Recorder:
    def __init__(self, code=0, fails=False):
        self.calls, self.code, self.fails = [], code, fails

    def run(self, argv, **_):
        self.calls.append(("run", argv))
        if self.fails:
            raise FileNotFoundError(argv[0])
        return Done(self.code)

    def kernel(self, command):
        self.calls.append(("kernel", command))
        return 0

    def sync(self):
        self.calls.append(("sync",))


def press(action, recorder, present):
    power.power(action, run=recorder.run, kernel=recorder.kernel, present=lambda: present, sync=recorder.sync)
    return recorder.calls


class PowerTests(unittest.TestCase):
    def test_with_the_pendrive_in_systemd_does_it(self):
        self.assertEqual(press("reboot", Recorder(), True), [("sync",), ("run", ["systemctl", "reboot"])])

    def test_with_the_pendrive_out_the_kernel_restarts_at_once(self):
        self.assertEqual(press("reboot", Recorder(), False), [("sync",), ("kernel", power.COMMANDS["reboot"])])
        self.assertEqual(press("poweroff", Recorder(), False), [("sync",), ("kernel", power.COMMANDS["poweroff"])])

    def test_once_installed_the_kernel_restarts_at_once_even_with_the_pendrive_in(self):
        recorder = Recorder()
        power.power("reboot", run=recorder.run, kernel=recorder.kernel, present=lambda: True, sync=recorder.sync,
                    at_once=True)
        self.assertEqual(recorder.calls, [("sync",), ("kernel", power.COMMANDS["reboot"])])

    def test_when_systemctl_fails_or_cannot_start_the_kernel_still_does_it(self):
        for recorder in (Recorder(code=1), Recorder(fails=True)):
            self.assertEqual(press("reboot", recorder, True)[-1], ("kernel", power.COMMANDS["reboot"]))

    def test_the_kernels_own_numbers(self):
        self.assertEqual(power.COMMANDS, {"reboot": 0x01234567, "poweroff": 0x4321FEDC})

    def test_the_kernels_call_is_found_at_start(self):
        self.assertIsNotNone(power._KERNEL)

    def test_whether_the_pendrive_is_in_is_read_from_the_start_ups_record(self):
        with tempfile.TemporaryDirectory() as folder:
            record, device = Path(folder) / "medium-device", Path(folder) / "sdb1"
            record.write_text(f"{device}\n")
            self.assertFalse(power.medium_present(record))          # the device is gone: taken out
            device.write_text("")
            self.assertTrue(power.medium_present(record))
            self.assertTrue(power.medium_present(Path(folder) / "none"))   # not the pendrive's own system

    def test_a_device_left_with_no_medium_counts_as_taken_out(self):
        with tempfile.TemporaryDirectory() as folder:
            record, device, blocks = Path(folder) / "medium-device", Path(folder) / "sdb", Path(folder) / "block"
            record.write_text(f"{device}\n")
            device.write_text("")
            (blocks / "sdb").mkdir(parents=True)
            (blocks / "sdb" / "size").write_text("0\n")               # a reader with its card taken out
            self.assertFalse(power.medium_present(record, blocks))
            (blocks / "sdb" / "size").write_text("60088320\n")
            self.assertTrue(power.medium_present(record, blocks))

    def test_the_files_a_process_has_mapped_and_which_part(self):
        maps = "\n".join([
            "5600-5700 r--p 00000000 00:1f 11 /usr/bin/Xorg",
            "5700-5900 r-xp 00001000 00:1f 11 /usr/bin/Xorg",
            "5900-5a00 rw-p 00005000 00:1f 11 /usr/bin/Xorg",
            "7000-7100 rw-p 00000000 00:00 0 [heap]",
            "7100-7200 rw-p 00000000 00:00 0 ",
            "7200-7300 r--s 00000000 00:05 9 /memfd:pulseaudio (deleted)",
            "7300-7400 r--p 00002000 00:1f 12 /usr/share/fonts/a font.ttf",
            "garbage line",
        ])
        self.assertEqual(power.mapped_files(maps), {"/usr/bin/Xorg": (0, 0x5100),
                                                    "/usr/share/fonts/a font.ttf": (0x2000, 0x2100)})

    def test_the_display_server_is_found_by_its_name(self):
        with tempfile.TemporaryDirectory() as folder:
            for pid, name in ((1, "systemd"), (812, "Xorg"), (900, "python3")):
                (Path(folder) / str(pid)).mkdir()
                (Path(folder) / str(pid) / "comm").write_text(f"{name}\n")
            (Path(folder) / "self").mkdir()
            self.assertEqual(power.display_servers(Path(folder)), [812])
            self.assertEqual(power.display_servers(Path(folder) / "none"), [])

    def test_what_restart_needs_is_read_in_and_kept_while_the_pendrive_is_in(self):
        # 1.2.26.5's VM: with the pendrive out, Restart left the screen black; the programs on the screen
        # needed parts of themselves that copying the models had pushed out of memory.
        class Libc:
            def __init__(self, fail_lock=()):
                self.calls, self.fail_lock = [], fail_lock

            def mmap(self, address, length, prot, flags, fd, offset):
                self.calls.append(("mmap", os.readlink(f"/proc/self/fd/{fd}"), length, offset))
                return 0x10000 * len(self.calls)

            def mlock(self, address, length):
                self.calls.append(("mlock", length))
                return -1 if length in self.fail_lock else 0

            def munmap(self, address, length):
                self.calls.append(("munmap", length))

        with tempfile.TemporaryDirectory() as folder:
            proc = Path(folder) / "proc"
            lib, font = Path(folder) / "libQt6Gui.so", Path(folder) / "font.ttf"
            lib.write_bytes(b"q" * 0x5000)
            font.write_bytes(b"f" * 0x1800)                 # its last mapped page reaches past its end
            for pid, lines in ((10, [f"1000-3000 r-xp 00000000 08:01 5 {lib}", "4000-5000 rw-p 00000000 00:00 0 [heap]"]),
                               (20, [f"1000-2000 r--p 00004000 08:01 5 {lib}", f"6000-8000 r--p 00000000 08:01 6 {font}",
                                     f"9000-a000 r--p 00000000 08:01 7 {folder}/gone.so"])):
                (proc / str(pid)).mkdir(parents=True)
                (proc / str(pid) / "maps").write_text("\n".join(lines) + "\n")
            meminfo = Path(folder) / "meminfo"
            meminfo.write_text("MemTotal:  4000000 kB\nMemAvailable:  3000000 kB\n")
            power._KEPT_FILES.clear()
            self.addCleanup(power._KEPT_FILES.clear)
            libc = Libc()
            kept = power.keep_for_restart([10, 20, 30], proc=proc, libc=libc, meminfo=meminfo)
            self.assertEqual(kept, 0x5000 + 0x1800)
            self.assertEqual(libc.calls, [("mmap", str(lib), 0x5000, 0), ("mlock", 0x5000),
                                          ("mmap", str(font), 0x1800, 0), ("mlock", 0x1800)])
            libc = Libc()                                   # run again: only what is new
            self.assertEqual(power.keep_for_restart([10, 20], proc=proc, libc=libc, meminfo=meminfo), 0)
            self.assertEqual(libc.calls, [])
            power._KEPT_FILES.clear()
            libc = Libc(fail_lock=(0x1800,))                # memory that cannot be locked is let go again
            self.assertEqual(power.keep_for_restart([20], proc=proc, libc=libc, meminfo=meminfo), 0x1000)
            self.assertIn(("munmap", 0x1800), libc.calls)
            power._KEPT_FILES.clear()                       # never more than half of the memory free
            meminfo.write_text("MemAvailable:  12 kB\n")
            libc = Libc()
            self.assertEqual(power.keep_for_restart([20], proc=proc, libc=libc, meminfo=meminfo), 0x1000)
            self.assertEqual(libc.calls, [("mmap", str(lib), 0x1000, 0x4000), ("mlock", 0x1000)])   # not the font too
            power._KEPT_FILES.clear()
            class Refused(Libc):                            # no memory to map it into
                def mmap(self, *arguments):
                    return power._MAP_FAILED
            self.assertEqual(power.keep_for_restart([20], proc=proc, libc=Refused(), meminfo=meminfo), 0)

    def test_every_running_program_is_kept_the_most_needed_first(self):
        # 1.2.27.5's VM: the installer and the display server were kept, but systemd died of the same once the
        # pendrive was out, and took the whole system with it.
        with tempfile.TemporaryDirectory() as folder:
            for pid, name in ((1, "systemd"), (300, "systemd-udevd"), (812, "Xorg"), (900, "NetworkManager")):
                (Path(folder) / str(pid)).mkdir()
                (Path(folder) / str(pid) / "comm").write_text(f"{name}\n")
            self.assertEqual(power.running(Path(folder)), [os.getpid(), 812, 1, 300, 900])

    def test_the_memory_free_is_read_from_the_kernel(self):
        with tempfile.TemporaryDirectory() as folder:
            meminfo = Path(folder) / "meminfo"
            meminfo.write_text("MemTotal:  4000000 kB\nMemFree:  100 kB\nMemAvailable:  3000000 kB\n")
            self.assertEqual(power.memory_free(meminfo), 3000000 * 1024)
            self.assertEqual(power.memory_free(Path(folder) / "none"), 0)
            self.assertGreater(power.memory_free(), 0)

    def test_a_file_is_really_kept_in_memory(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder) / "data.bin"
            data.write_bytes(b"b" * 8192)
            (Path(folder) / "1").mkdir()
            (Path(folder) / "1" / "maps").write_text(f"1000-3000 r--p 00000000 08:01 5 {data}\n")
            locked = lambda: int(re.search(r"VmLck:\s+(\d+)", Path("/proc/self/status").read_text())[1])  # noqa: E731
            before = locked()
            self.assertEqual(power.keep_for_restart([1], proc=Path(folder)), 8192)
            self.assertEqual(locked() - before, 8)          # kB
            address, length = power._KEPT.pop()
            power._KEPT_FILES.pop(str(data))
            power._LIBC.munlock(ctypes.c_void_p(address), ctypes.c_size_t(length))
            power._LIBC.munmap(address, length)

    def test_the_installer_uses_it(self):
        from bluaos.installer import ui
        self.assertIs(ui.power_mod.power, power.power)
        self.assertIsInstance(subprocess.TimeoutExpired("x", 1), subprocess.SubprocessError)


if __name__ == "__main__":
    unittest.main()

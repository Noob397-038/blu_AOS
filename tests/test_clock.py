"""The hardware clock (bluaos/clock.py, bluaos-clock.service, image/configure.sh): read as the computer keeps it, local
time where Windows is, and never written. Setup 04: the ASUS's clock said 23:40 (Dhaka, as Windows keeps it) and
1.1.8.0 showed 05:40, six hours ahead, until Wi-Fi."""

import calendar
import configparser
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import qt_support  # noqa: F401
from bluaos import clock, regions
from bluaos.timekeeper import TimeKeeper

ROOT = Path(__file__).resolve().parents[1]
IMAGE = ROOT / "image"
MSR, DATA = "e3c9e316-0b5c-4db8-817d-f92df00215ae", "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"


def disk(children, **more):
    return {"name": "nvme0n1", "type": "disk", "rm": False, "hotplug": False, "tran": "nvme", "children": children, **more}


ASUS = disk([{"type": "part", "parttype": MSR}, {"type": "part", "parttype": DATA, "fstype": "BitLocker"},
             {"type": "part", "parttype": DATA, "fstype": "ntfs"}])
SSD = {"name": "sdb", "type": "disk", "rm": False, "hotplug": True, "tran": "usb", "children": [
    {"type": "part", "parttype": DATA, "fstype": "exfat"}, {"type": "part", "fstype": "LVM2_member"}]}
SYNCED = "Reference ID    : 5BBD5EB2 (91.189.94.178)\nStratum         : 3\nLeap status     : Normal\n"
UNSYNCED = "Reference ID    : 00000000 ()\nStratum         : 0\nLeap status     : Not synchronised\n"


def utc(*when) -> int:
    return calendar.timegm(when)


class WhichWayTheComputerKeepsItTests(unittest.TestCase):
    def test_a_computer_with_windows_on_an_internal_disk_keeps_it_in_local_time(self):
        self.assertTrue(clock.keeps_local_time([ASUS, SSD]))
        self.assertTrue(clock.keeps_local_time([disk([{"type": "part", "parttype": "0x7", "fstype": "ntfs"}], tran="sata")]))
        self.assertTrue(clock.keeps_local_time([disk([{"type": "part", "parttype": MSR}])]))   # Microsoft reserved alone

    def test_any_other_keeps_it_in_utc_and_a_windows_drive_plugged_in_says_nothing_of_the_computer(self):
        self.assertFalse(clock.keeps_local_time([SSD]))                                        # the Dell with Blu AOS
        self.assertFalse(clock.keeps_local_time([disk([{"type": "part", "fstype": "ext4"}])]))  # a Linux PC
        stick = {"name": "sdc", "type": "disk", "rm": True, "tran": "usb", "children": [{"type": "part", "fstype": "ntfs"}]}
        self.assertFalse(clock.keeps_local_time([stick]))
        self.assertFalse(clock.keeps_local_time([]))


class WhatTheHardwareClockMeansTests(unittest.TestCase):
    def test_dhaka_as_on_the_asus(self):
        seconds = utc(2026, 10, 26, 23, 40, 0)                         # the hardware clock's 23:40, read as UTC
        self.assertEqual(datetime.fromtimestamp(clock.meant(seconds, "Asia/Dhaka"), timezone.utc),
                         datetime(2026, 10, 26, 17, 40, tzinfo=timezone.utc))

    def test_summer_time_is_the_zones_own_on_that_day(self):
        self.assertEqual(seconds_off(utc(2026, 7, 1, 12, 0, 0), "Europe/London"), 3600)
        self.assertEqual(seconds_off(utc(2026, 12, 1, 12, 0, 0), "Europe/London"), 0)
        self.assertEqual(seconds_off(utc(2026, 1, 15, 9, 0, 0), "Asia/Kathmandu"), 5 * 3600 + 45 * 60)


def seconds_off(seconds: int, zone: str) -> int:
    return int(seconds - clock.meant(seconds, zone))


class SettingTheClockTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.rtc = self.base / "rtc0"
        self.rtc.mkdir()
        self.zone = self.base / "zone"
        self.record = self.base / "clock.json"
        self.set_to = []

    def apply(self, devices, chronyc=UNSYNCED, seconds=utc(2026, 10, 26, 23, 40, 0), now=None):
        (self.rtc / "since_epoch").write_text(f"{seconds}\n")
        run = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, chronyc, "")   # noqa: E731
        return clock.apply(devices, rtc=self.rtc, zone_file=self.zone, record=self.record, set_clock=self.set_to.append,
                           run=run, now=lambda: (now if now is not None else seconds + 0.25))

    def test_on_windows_the_system_clock_is_set_back_by_the_zones_offset_keeping_its_fraction(self):
        found = self.apply([ASUS])
        self.assertEqual(self.set_to, [utc(2026, 10, 26, 17, 40, 0) + 0.25])
        self.assertEqual((found["hardware_clock"], found["zone"], found["shifted"], found["set"]), ("local", "Asia/Dhaka", 21600, True))
        self.assertIn('"hardware_clock": "local"', self.record.read_text())

    def test_a_zone_chosen_again_reads_the_hardware_clock_afresh_not_twice_over(self):
        seconds = utc(2026, 10, 26, 23, 40, 0)
        self.apply([ASUS], seconds=seconds, now=seconds - 21600 + 0.5)    # set already (Dhaka), the network not in yet
        self.zone.write_text("Asia/Kolkata\n")
        self.apply([ASUS], seconds=seconds, now=seconds - 21600 + 0.5)
        self.assertEqual(self.set_to[-1], seconds - (5 * 3600 + 1800))

    def test_once_the_networks_time_is_in_the_hardware_clock_is_not_asked(self):
        found = self.apply([ASUS], chronyc=SYNCED)
        self.assertEqual(self.set_to, [])
        self.assertEqual(found["why"], "the network's time is in")

    def test_a_computer_that_keeps_utc_is_left_as_linux_read_it(self):
        found = self.apply([SSD])
        self.assertEqual(self.set_to, [])
        self.assertEqual(found["hardware_clock"], "utc")

    def test_no_hardware_clock_is_no_failure(self):
        found = clock.apply([ASUS], rtc=self.base / "none", zone_file=self.zone, record=self.record,
                            set_clock=self.set_to.append, run=lambda *a, **k: None)
        self.assertEqual((found["set"], self.set_to), (False, []))

    def test_chronyc_that_will_not_answer_is_no_networks_time(self):
        def broken(argv, **kw):
            raise FileNotFoundError("chronyc")
        self.assertFalse(clock.from_network(broken))
        self.assertTrue(clock.from_network(lambda argv, **kw: subprocess.CompletedProcess(argv, 0, SYNCED, "")))


class TheZoneTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.file = self.folder / "zone"

    def test_bangladesh_until_one_is_chosen_and_nothing_but_a_real_zone_is_taken(self):
        self.assertEqual(clock.zone(self.file), "Asia/Dhaka")
        self.assertEqual(clock.DEFAULT_ZONE, regions.DEFAULT_ZONE)
        for bad in ("../../etc/passwd", "/etc/passwd", "Asia/../../etc", "Nowhere/Atlantis", "", "Asia/Dhaka\nrm"):
            self.file.write_text(bad)
            self.assertEqual(clock.zone(self.file), "Asia/Dhaka", bad)
        self.file.write_text("Europe/Berlin\n")
        self.assertEqual(clock.zone(self.file), "Europe/Berlin")

    def test_the_shell_tells_it_the_zone_chosen_and_never_writes_a_bad_one(self):
        self.assertTrue(clock.remember_zone("Asia/Kolkata", self.file))
        self.assertEqual(self.file.read_text(), "Asia/Kolkata\n")
        self.assertFalse(clock.remember_zone("../../etc/shadow", self.file))
        self.assertEqual(self.file.read_text(), "Asia/Kolkata\n")
        self.assertFalse(clock.remember_zone("Asia/Dhaka", self.folder / "missing" / "zone"))   # a development copy

    def test_the_timekeeper_says_so_at_the_start_and_on_every_change(self):
        config = {"BLUAOS_CONFIG_DIR": tempfile.mkdtemp(prefix="bluaos-test-")}
        with mock.patch.object(clock, "ZONE_FILE", self.file), mock.patch.dict("os.environ", config):
            keeper = TimeKeeper()
            self.assertEqual(self.file.read_text().strip(), keeper.tz_id)
            keeper.set_timezone("Europe/London")
            self.assertEqual(self.file.read_text(), "Europe/London\n")


class NothingWritesTheHardwareClockTests(unittest.TestCase):
    def test_chrony_keeps_the_networks_time_without_copying_it_into_the_hardware_clock(self):
        configure = (IMAGE / "configure.sh").read_text()
        self.assertIn("sed -i '/^[[:space:]]*rtcsync/d' /etc/chrony/chrony.conf", configure)
        self.assertIn("chrony would still write the hardware clock", configure)

    def test_nothing_of_blu_aos_asks_timedated_or_hwclock(self):
        import re
        asked = re.compile(r"\bhwclock\b(?!file)|timedatectl|timedate1|set-local-rtc|systohc")
        for path in list((ROOT / "bluaos").rglob("*.py")) + list((ROOT / "image").rglob("*.sh")) + [ROOT / "scripts/install.sh"]:
            found = asked.search(path.read_text(errors="replace"))
            self.assertIsNone(found, f"{path}: {found.group(0) if found else ''}")

    def test_the_service_runs_at_every_start_before_the_time_is_read_and_again_when_the_zone_changes(self):
        service = configparser.ConfigParser(interpolation=None)
        service.read(IMAGE / "root/etc/systemd/system/bluaos-clock.service")
        for first in ("chrony.service", "bluaos.service", "bluaos-installer.service", "time-set.target"):
            self.assertIn(first, service["Unit"]["Before"])
        self.assertEqual(service["Service"]["ExecStart"], "/usr/bin/python3 -S -m bluaos.clock apply")
        self.assertEqual(service["Install"]["WantedBy"], "sysinit.target")
        path = configparser.ConfigParser(interpolation=None)
        path.read(IMAGE / "root/etc/systemd/system/bluaos-clock.path")
        self.assertEqual(path["Path"]["PathChanged"], str(clock.ZONE_FILE))
        configure = (IMAGE / "configure.sh").read_text()
        self.assertIn("bluaos-clock.service bluaos-clock.path", configure)
        self.assertIn("sysinit.target.wants/bluaos-clock.service", configure)
        self.assertIn("install -d -m 755 -o blu -g blu /var/lib/bluaos/clock", configure)


if __name__ == "__main__":
    unittest.main()

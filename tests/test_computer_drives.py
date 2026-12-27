"""This computer's own drives (bluaos/system/computer_drives.py, 62-bluaos-computer-drives.rules and its helper): which
are this computer's, that the kernel is told to hold them read-only, that only the person's data is shown, and that
root mounts it read-only with nothing written even as it mounts. Nothing at all on the installer pendrive's start."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import qt_support  # noqa: F401
from bluaos.system import computer_drives as drives

ROOT = Path(__file__).resolve().parents[1]
IMAGE = ROOT / "image"
HELPER = IMAGE / "root/usr/lib/bluaos/computer-drive"
RULES = IMAGE / "root/usr/lib/udev/rules.d/62-bluaos-computer-drives.rules"
UNIT = IMAGE / "root/etc/systemd/system/bluaos-computer-drive@.service"
ESP, MSR = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b", "e3c9e316-0b5c-4db8-817d-f92df00215ae"
DATA, WINRE = "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7", "de94bba4-06d1-4d40-a16a-bfd50179d6ac"
OWN_DISK = "08cb7e39-56e6-4cf5-a81b-065856778ebb"
INSTALLED = f"BOOT_IMAGE=/bluaos/vmlinuz root=off bluaos.root=disk bluaos.slot=a bluaos.disk={OWN_DISK} quiet"


class WhatIsThePersonsTests(unittest.TestCase):
    def node(self, parttype=DATA, fstype="ntfs", label="New Volume", flags="0x0", pttype="gpt", **more):
        return {"parttype": parttype, "fstype": fstype, "label": label, "partflags": flags, "pttype": pttype, **more}

    def test_windows_data_partitions_are_the_persons_and_its_own_are_not(self):
        self.assertTrue(drives.is_data(self.node()))
        self.assertTrue(drives.is_data(self.node(fstype="exfat", label="Photos")))
        self.assertTrue(drives.is_data(self.node(fstype="BitLocker", label="SIAM OS 8/17/2023")))
        self.assertTrue(drives.is_locked(self.node(fstype="BitLocker")))
        for system in (self.node(ESP, "vfat", "SYSTEM"), self.node(MSR, None, None), self.node(WINRE, "ntfs", "RECOVERY"),
                       self.node(WINRE, "vfat", "MYASUS", "0x8000000000000001")):
            self.assertFalse(drives.is_data(system), system)

    def test_windows_own_attributes_hide_a_partition_whatever_its_type(self):
        for flags in ("0x1", "0x4000000000000000", "0x8000000000000000"):
            self.assertTrue(drives.is_system(self.node(flags=flags)), flags)
        self.assertFalse(drives.is_system(self.node(flags="0x80", pttype="dos", parttype="0x7")))   # MBR's bootable flag

    def test_an_mbr_disks_hidden_oem_recovery_extended_and_empty_entries_are_not_the_persons(self):
        for code in ("0x27", "0x12", "0xde", "0x17", "0x84", "0x5", "0xf", "0xef", "0x0"):
            self.assertTrue(drives.is_system(self.node(parttype=code, pttype="dos")), code)
        for code in ("0x7", "0xc", "0xb", "0x83"):
            self.assertFalse(drives.is_system(self.node(parttype=code, pttype="dos", label="")), code)

    def test_names_the_makers_give_their_own_partitions(self):
        for label in ("System Reserved", "RECOVERY", "MYASUS", "HP_TOOLS", "LENOVO_PART"):
            self.assertTrue(drives.is_system(self.node(label=label)), label)

    def test_another_blu_aos_disks_parts_and_anything_without_a_file_system_are_not(self):
        self.assertFalse(drives.is_data(self.node(fstype="ext4", partlabel="bluaos-state")))
        self.assertFalse(drives.is_data(self.node(fstype=None)))
        self.assertFalse(drives.is_data(self.node(fstype="swap")))
        self.assertFalse(drives.is_data(self.node(fstype="LVM2_member")))

    def test_it_is_mounted_read_only_and_nothing_is_written_as_it_mounts(self):
        for fstype, (kind, options) in {"ntfs": ("ntfs3", "ro,nosuid,nodev,noexec,nohidden"),
                                        "ext4": ("ext4", "ro,nosuid,nodev,noexec,noload"),
                                        "xfs": ("xfs", "ro,nosuid,nodev,noexec,norecovery"),
                                        "btrfs": ("btrfs", "ro,nosuid,nodev,noexec,rescue=nologreplay"),
                                        "exfat": ("exfat", "ro,nosuid,nodev,noexec")}.items():
            self.assertEqual(drives.mount_options(fstype), (kind, options), fstype)
            self.assertTrue(options.startswith("ro,"))
        self.assertIsNone(drives.mount_options("BitLocker"))
        self.assertIsNone(drives.mount_options("apfs"))


class RootMountsItTests(unittest.TestCase):
    """mount(): what root runs for bluaos-computer-drive@NAME.service."""

    def setUp(self):
        self.where = Path(tempfile.mkdtemp())
        self.enterContext(mock.patch.object(drives, "MOUNTS", self.where))
        self.calls = []
        self.ro = "1"
        self.listing = ('{"blockdevices": [{"name": "nvme0n1p4", "path": "/dev/nvme0n1p4", "type": "part", "fstype": "ntfs",'
                        f' "label": "New Volume", "partlabel": "Basic data partition", "parttype": "{DATA}",'
                        ' "partflags": null, "pttype": "gpt", "ro": true}]}')

        def run(*argv):
            self.calls.append(argv)
            out = {"lsblk": self.listing, "blockdev": self.ro}.get(argv[0], "")
            if argv[:2] == ("blockdev", "--setro"):
                self.ro = "1"
            return subprocess.CompletedProcess(argv, 0, out, "")
        self.enterContext(mock.patch.object(drives, "_run", run))

    def test_a_data_partition_is_mounted_read_only_where_files_finds_it(self):
        self.assertEqual(drives.mount("nvme0n1p4", INSTALLED), 0)
        mounts = [c for c in self.calls if c[0] == "mount"]
        self.assertEqual(mounts, [("mount", "-t", "ntfs3", "-o", "ro,nosuid,nodev,noexec,nohidden", "/dev/nvme0n1p4",
                                   str(self.where / "nvme0n1p4"))])
        self.assertNotIn(("blockdev", "--setro", "/dev/nvme0n1p4"), self.calls)        # the kernel had it read-only already

    def test_one_the_kernel_was_not_holding_read_only_is_made_so_first(self):
        self.ro = "0"
        drives.mount("nvme0n1p4", INSTALLED)
        names = [c[:2] for c in self.calls]
        self.assertLess(names.index(("blockdev", "--setro")), names.index(("mount", "-t")))

    def test_nothing_is_mounted_on_the_installer_pendrives_start(self):
        self.assertEqual(drives.mount("nvme0n1p4", "root=off bluaos.root=live bluaos.mode=install quiet"), 0)
        self.assertEqual(self.calls, [])

    def test_a_locked_or_system_partition_is_not_mounted(self):
        for fstype, parttype in (("BitLocker", DATA), ("vfat", ESP), ("ntfs", WINRE)):
            self.calls.clear()
            self.listing = (f'{{"blockdevices": [{{"name": "x", "fstype": "{fstype}", "parttype": "{parttype}", "pttype": "gpt"}}]}}')
            drives.mount("nvme0n1p3", INSTALLED)
            self.assertFalse([c for c in self.calls if c[0] in ("mount", "blockdev")], fstype)

    def test_a_name_is_a_device_name_and_nothing_else(self):
        for name in ("../sda1", "", "..", "nvme0n1p4/../../etc"):
            self.assertEqual(drives.mount(name, INSTALLED), 0)
        self.assertEqual(self.calls, [])


class WhichAreThisComputersTests(unittest.TestCase):
    """The udev rule's helper, on a stand-in /sys: this computer's internal disks are; plugged drives, SD cards and Blu
    AOS's own disk's Blu AOS parts are not; and nothing is on the installer pendrive's start."""

    def setUp(self):
        self.sys = Path(tempfile.mkdtemp())
        self.cmdline = self.sys / "cmdline"
        self.cmdline.write_text(INSTALLED)

    def disk(self, path: str, parts: dict, removable="0", kind=None) -> str:
        folder = self.sys / path.lstrip("/")
        folder.mkdir(parents=True)
        (folder / "removable").write_text(removable + "\n")
        if kind:
            (folder / "device").mkdir()
            (folder / "device" / "type").write_text(kind + "\n")
        for name, partname in parts.items():
            (folder / name).mkdir()
            (folder / name / "partition").write_text("1\n")
            (folder / name / "uevent").write_text(f"DEVTYPE=partition\nPARTN=1\nPARTNAME={partname}\n")
        return path

    def ask(self, devpath: str, devtype: str, table: str = "", name: str = "", label: str = "") -> str:
        env = {"PATH": os.environ["PATH"], "SYSFS": str(self.sys), "CMDLINE": str(self.cmdline), "DEVPATH": devpath,
               "DEVTYPE": devtype, "ID_PART_TABLE_UUID": table, "ID_PART_ENTRY_NAME": name, "ID_FS_LABEL": label}
        done = subprocess.run(["/bin/sh", str(HELPER)], env=env, capture_output=True, text=True, timeout=10)
        return done.stdout.strip()

    def test_an_internal_disk_and_its_partitions_are_this_computers(self):
        nvme = self.disk("/devices/pci0000:00/0000:00:06.0/nvme/nvme0/nvme0n1", {"nvme0n1p3": "Basic data partition"})
        self.assertEqual(self.ask(nvme, "disk", "6b3b9f4e-0000-4000-8000-000000000000"), "computer")
        self.assertEqual(self.ask(f"{nvme}/nvme0n1p3", "partition", "6b3b9f4e-0000-4000-8000-000000000000"), "computer")

    def test_a_drive_on_usb_an_sd_card_and_removable_media_are_not(self):
        usb = self.disk("/devices/pci0000:00/0000:00:14.0/usb2/2-1/2-1:1.0/host6/target6:0:0/6:0:0:0/block/sdb",
                        {"sdb1": "Files"})
        self.assertEqual(self.ask(f"{usb}/sdb1", "partition", "1a2b"), "")
        card = self.disk("/devices/pci0000:00/0000:00:1e.6/mmc_host/mmc0/mmc0:aaaa/block/mmcblk0", {}, kind="SD")
        self.assertEqual(self.ask(card, "disk"), "")
        emmc = self.disk("/devices/pci0000:00/0000:00:1e.4/mmc_host/mmc1/mmc1:0001/block/mmcblk1", {}, kind="MMC")
        self.assertEqual(self.ask(emmc, "disk", "aa"), "computer")               # soldered in: this computer's own
        media = self.disk("/devices/pci0000:00/0000:00:17.0/ata1/host0/target0:0:0/0:0:0:0/block/sdc", {}, removable="1")
        self.assertEqual(self.ask(media, "disk"), "")

    def test_blu_aoss_own_disk_keeps_its_blu_aos_parts_and_only_its_other_partitions_are_this_computers(self):
        sata = self.disk("/devices/pci0000:00/0000:00:17.0/ata2/host1/target1:0:0/1:0:0:0/block/sda",
                         {"sda1": "Basic data partition", "sda5": "bluaos-state"})
        self.assertEqual(self.ask(sata, "disk", OWN_DISK.upper()), "")
        self.assertEqual(self.ask(f"{sata}/sda5", "partition", OWN_DISK, "bluaos-state"), "")
        self.assertEqual(self.ask(f"{sata}/sda1", "partition", OWN_DISK, "Basic data partition"), "computer")

    def test_on_an_ssd_on_usb_that_blu_aos_shares_with_another_system_the_other_systems_partitions_are_held(self):
        """blu2's SSD (HIKSEMI, on USB): blu2's start-up, root and BOOT copy are another system's, held read-only like
        this computer's own; Blu AOS's parts are its own, and the disk itself is not held (Blu AOS runs from it)."""
        ssd = self.disk("/devices/pci0000:00/0000:00:14.0/usb2/2-3/2-3:1.0/host7/target7:0:0/7:0:0:0/block/sda",
                        {"sda2": "BLU2EFI", "sda3": "blu2-root", "sda4": "BLU-INSTALL", "sda5": "bluaos-boot"})
        self.assertEqual(self.ask(ssd, "disk", OWN_DISK), "")
        self.assertEqual(self.ask(f"{ssd}/sda5", "partition", OWN_DISK, "bluaos-boot", "BLUAOS"), "")
        for part, name, label in (("sda2", "BLU2EFI", "BLU2EFI"), ("sda3", "blu2-root", "blu2-root"),
                                  ("sda4", "BLU-INSTALL", "BLUINSTALL")):
            self.assertEqual(self.ask(f"{ssd}/{part}", "partition", OWN_DISK, name, label), "computer", name)
        # Another disk on USB is still a drive plugged in.
        stick = self.disk("/devices/pci0000:00/0000:00:14.0/usb2/2-4/2-4:1.0/host8/target8:0:0/8:0:0:0/block/sdb",
                          {"sdb1": "Files"})
        self.assertEqual(self.ask(f"{stick}/sdb1", "partition", "1a2b", "Files", "HOLIDAY"), "")

    def test_the_portable_ssds_own_versions_and_files_stay_its_own(self):
        ssd = self.disk("/devices/pci0000:00/0000:00:14.0/usb2/2-1/2-1:1.0/host6/target6:0:0/6:0:0:0/block/sdb",
                        {"sdb2": "Blu AOS versions", "sdb3": "Files", "sdb11": "bluaos-pool"})
        self.assertEqual(self.ask(f"{ssd}/sdb2", "partition", OWN_DISK, "Blu AOS versions", "BLU_VERSION"), "")
        self.assertEqual(self.ask(f"{ssd}/sdb3", "partition", OWN_DISK, "Files", "BLU_FILES"), "")
        self.assertEqual(self.ask(f"{ssd}/sdb11", "partition", OWN_DISK, "bluaos-pool"), "")

    def test_without_a_disk_identity_a_disk_with_blu_aos_parts_is_taken_for_its_own(self):
        self.cmdline.write_text("root=off bluaos.root=disk bluaos.slot=a quiet")
        sata = self.disk("/devices/pci0000:00/0000:00:17.0/ata2/host1/target1:0:0/1:0:0:0/block/sda",
                         {"sda9": "bluaos-pool"})
        self.assertEqual(self.ask(sata, "disk", "1234"), "")
        other = self.disk("/devices/pci0000:00/0000:00:06.0/nvme/nvme0/nvme0n1", {"nvme0n1p1": "EFI system partition"})
        self.assertEqual(self.ask(other, "disk", "5678"), "computer")

    def test_nothing_is_this_computers_on_the_installer_pendrives_start_or_outside_an_installed_blu_aos(self):
        nvme = self.disk("/devices/pci0000:00/0000:00:06.0/nvme/nvme0/nvme0n1", {})
        for cmdline in ("root=off bluaos.root=live bluaos.mode=install quiet", "BOOT_IMAGE=/vmlinuz root=/dev/sda2 ro"):
            self.cmdline.write_text(cmdline)
            self.assertEqual(self.ask(nvme, "disk", "1"), "", cmdline)


class TheRuleTests(unittest.TestCase):
    def test_the_rule_holds_this_computers_drives_read_only_and_has_their_data_mounted_by_root(self):
        rules = RULES.read_text()
        self.assertIn('PROGRAM=="/usr/lib/bluaos/computer-drive", RESULT=="computer", ENV{BLUAOS_DRIVE}="computer"', rules)
        self.assertIn('RUN+="/usr/sbin/blockdev --setro $devnode"', rules)
        self.assertIn('ENV{SYSTEMD_WANTS}+="bluaos-computer-drive@%k.service"', rules)
        self.assertTrue(os.access(HELPER, os.X_OK))
        done = subprocess.run(["udevadm", "verify", "--no-style", str(RULES)], capture_output=True, text=True)
        if "Unknown command" not in done.stderr:
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_the_mount_service_is_roots_never_runs_on_the_installer_and_goes_with_its_drive(self):
        unit = UNIT.read_text()
        self.assertIn("ConditionKernelCommandLine=!bluaos.mode=install", unit)
        self.assertIn("BindsTo=dev-%i.device", unit)
        self.assertIn("ExecStart=/usr/bin/python3 -S -m bluaos.system.computer_drives mount %I", unit)
        self.assertNotIn("User=", unit)
        configure = (IMAGE / "configure.sh").read_text()
        self.assertIn("/usr/lib/bluaos/computer-drive", configure)

    def test_the_account_blu_aos_runs_as_may_mount_only_drives_plugged_in(self):
        code = "\n".join(line for line in (ROOT / "install/polkit.rules").read_text().splitlines()
                         if not line.strip().startswith("//"))
        self.assertIn('id === "org.freedesktop.udisks2.filesystem-mount"', code)
        for refused in ("filesystem-mount-system", "filesystem-mount-other-seat", "udisks2.modify", "udisks2.loop"):
            self.assertNotIn(refused, code)


if __name__ == "__main__":
    unittest.main()

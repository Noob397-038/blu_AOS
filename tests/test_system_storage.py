"""The real drive list (bluaos/system/storage.py): what lsblk says is understood, a drive plugged in is mounted
writable with nothing on it allowed to run, this computer's own drives show only the person's data and are never
mounted by the shell, and nothing is ever asked of the machine that would change a drive."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import qt_support  # noqa: F401
from machine import Tools
from bluaos import reserved
from bluaos.filesystem import FileService
from bluaos.system import storage
from bluaos.system.run import Result
from bluaos.system.storage import SystemStorage

GiB = 1024 ** 3


def part(name, kind="part", size=GiB, fstype=None, label=None, mounts=(None,), children=None, **more):
    node = {"name": name, "path": f"/dev/{name}", "type": kind, "size": size, "fstype": fstype, "label": label,
            "mountpoints": list(mounts), "rm": False, "hotplug": False, "tran": None, "ro": False, "fsavail": None, "model": None}
    node.update(more)
    if children is not None:
        node["children"] = children
    return node


LAPTOP = [
    part("loop0", "loop", 70 * 1024 ** 2, "squashfs", mounts=["/snap/core24/2124"], ro=True),
    part("zram0", "disk", 4 * GiB, "swap", mounts=["[SWAP]"]),
    part("sda", "disk", 931 * GiB, tran="sata", model="ST1000LM035", children=[
        part("sda1", size=1 * GiB, fstype="vfat", mounts=["/boot/efi"], fsavail=GiB - 6 * 1024 ** 2),
        part("sda2", size=2 * GiB, fstype="ext4", mounts=["/boot"], fsavail=int(1.6 * GiB)),
        part("sda3", size=928 * GiB, fstype="LVM2_member", children=[
            part("ubuntu--vg-ubuntu--lv", "lvm", 100 * GiB, "ext4", mounts=["/"], fsavail=83 * GiB, path="/dev/mapper/ubuntu--vg-ubuntu--lv"),
            part("ubuntu--vg-swap", "lvm", 4 * GiB, "swap", mounts=["[SWAP]"]),
        ]),
    ]),
]
STICK = part("sdb", "disk", 16 * GiB, tran="usb", rm=True, hotplug=True, model="Cruzer", children=[
    part("sdb1", size=16 * GiB, fstype="vfat", label="HOLIDAY", rm=True, hotplug=True)])


NO_MOUNTS = Path("/nonexistent/mounts")      # the tests' own mount table: nothing mounted read-only


def ssd(system: bool, mounted: tuple[str, str] = ("", "")) -> list[dict]:
    """The portable SSD as lsblk lists it: Blu AOS in its space (running from it, or not), BLU_VERSION, BLU_FILES."""
    usb = {"tran": "usb", "hotplug": True}
    data = ["/home/blu"] if system else [None]
    models = [storage.MODELS] if system else [None]
    return [part("sdb", "disk", 477 * GiB, model="HIKSEMI", **usb, children=[
        part("sdb1", size=GiB, fstype="vfat", label="BLUAOS", partlabel="bluaos-boot", mounts=["/boot/efi"] if system else [None], **usb),
        part("sdb2", size=128 * GiB, fstype="exfat", label="BLU_VERSION", partlabel="Blu AOS versions",
             mounts=[mounted[0] or None], **usb),
        part("sdb3", size=128 * GiB, fstype="exfat", label="BLU_FILES", partlabel="Files", mounts=[mounted[1] or None], **usb),
        part("sdb11", size=63 * GiB, fstype="LVM2_member", partlabel="bluaos-pool", **usb, children=[
            part("bluaos_5ace0001-models", "lvm", 16 * GiB, "ext4", mounts=models, ro=True, path="/dev/mapper/bluaos_5ace0001-models"),
            part("bluaos_5ace0001-data", "lvm", 44 * GiB, "ext4", label="bluaos-data", mounts=data, fsavail=40 * GiB,
                 path="/dev/mapper/bluaos_5ace0001-data")])])]


def lsblk(devices) -> str:
    return json.dumps({"blockdevices": devices})


WINDOWS = {"esp": "c12a7328-f81f-11d2-ba4b-00a0c93ec93b", "msr": "e3c9e316-0b5c-4db8-817d-f92df00215ae",
           "data": "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7", "recovery": "de94bba4-06d1-4d40-a16a-bfd50179d6ac"}


def asus(mounted: dict | None = None) -> dict:
    """The ASUS VivoBook 15's own disk as lsblk lists it (setup 04's File Manager video): Windows, C: BitLocker."""
    mounted = mounted or {}
    def windows(name, size, kind, fstype=None, label=None, flags="0x0"):
        where = mounted.get(name)
        return part(name, size=size, fstype=fstype, label=label, parttype=WINDOWS[kind], partflags=flags, pttype="gpt",
                    mounts=[where], fsavail=size // 3 if where else None, **{"maj:min": f"259:{name[-1]}"})
    return part("nvme0n1", "disk", 476 * GiB, tran="nvme", model="Micron_2210_MTFDHBA512QFD", pttype="gpt",
                **{"maj:min": "259:0"}, children=[
        windows("nvme0n1p1", 260 * 1024 ** 2, "esp", "vfat", "SYSTEM", "0x8000000000000000"),
        windows("nvme0n1p2", 16 * 1024 ** 2, "msr", flags="0x8000000000000000"),
        windows("nvme0n1p3", 113 * GiB, "data", "BitLocker", "SIAM OS 8/17/2023"),
        windows("nvme0n1p4", 131 * GiB, "data", "ntfs", "New Volume"),
        windows("nvme0n1p5", 96 * GiB, "data", "ntfs", "New Volume"),
        windows("nvme0n1p6", 136 * GiB, "data", "ntfs", "New Volume"),
        windows("nvme0n1p7", GiB, "recovery", "ntfs", "RECOVERY", "0x8000000000000001"),
        windows("nvme0n1p8", 200 * 1024 ** 2, "recovery", "vfat", "MYASUS", "0x8000000000000001")])


def pendrive() -> dict:
    """The Blu AOS installer pendrive (1.1.9.0's MBR-only layout): the image on the disk and on its first entry."""
    usb = {"tran": "usb", "hotplug": True, "rm": True, "pttype": "dos"}
    return part("sdc", "disk", 30 * GiB, "iso9660", "BLUAOS", model="v100w", **usb, children=[
        part("sdc1", size=2 * GiB, fstype="iso9660", label="BLUAOS", parttype="0x0", **usb),
        part("sdc2", size=8 * 1024 ** 2, fstype="vfat", label="BLUAOS_EFI", parttype="0xef", **usb),
        part("sdc3", size=64 * 1024 ** 2, fstype="vfat", label="BLUAOS_LOGS", parttype="0xe", **usb)])


class ReadingTests(unittest.TestCase):
    def storage(self, devices, udev: Path | None = None, **answers) -> SystemStorage:
        self.tools = Tools({"lsblk": lsblk(devices), **answers})
        return SystemStorage(self.tools, self.tools.have, background=False, mounts=NO_MOUNTS,
                             udev=udev or Path("/nonexistent/udev"))

    def shown(self, volumes) -> list[tuple]:
        return [(v.label, v.kind, v.read_only) for v in volumes]

    def test_a_dev_machines_system_is_its_own_and_its_start_up_partitions_are_not_listed(self):
        volumes = self.storage(LAPTOP).volumes()
        self.assertEqual([(v.id, v.label, v.kind, v.role) for v in volumes],
                         [("/dev/mapper/ubuntu--vg-ubuntu--lv", "System", "own", "system")])
        self.assertEqual((volumes[0].filesystem, volumes[0].size, volumes[0].free), ("ext4", 100 * GiB, 83 * GiB))

    def test_a_partitions_own_label_wins(self):
        devices = [part("sda", "disk", 500 * GiB, children=[part("sda1", size=500 * GiB, fstype="ext4", label="Archive", mounts=["/srv"], fsavail=GiB)])]
        self.assertEqual(self.storage(devices).volumes()[0].label, "Archive")

    def test_a_whole_drive_with_no_partitions_and_no_file_system_is_listed_only_when_plugged_in(self):
        blank = part("sdc", "disk", 250 * GiB, model="Blank SSD", tran="usb", hotplug=True)
        (volume,) = self.storage([blank], udisksctl="").volumes()
        self.assertEqual((volume.label, volume.filesystem, volume.free, volume.kind), ("Blank SSD", "", None, "usb"))
        self.assertEqual(self.tools.asked("udisksctl"), [])               # nothing to mount on it
        inside = part("sdd", "disk", 250 * GiB, model="Blank HDD", tran="sata")
        self.assertEqual(self.storage([inside]).volumes(), [])            # this computer's, with no file system

    def test_blu_aoss_own_partitions_and_its_models_volume_are_not_the_persons_and_are_not_listed(self):
        # An installed disk as lsblk shows it (the 1.1.3.0 VM listed "DM_verity_hash", "erofs" and the start-up's "BLUAOS").
        root = part("bluaos-root", "crypt", int(1.6 * GiB), "erofs", label="System", mounts=["/"], ro=True, fsavail=0)
        installed = [part("vda", "disk", 100 * GiB, children=[
            part("vda1", size=GiB, fstype="vfat", label="BLUAOS", partlabel="bluaos-boot", mounts=["/boot/efi"], fsavail=GiB),
            part("vda2", size=20 * GiB, fstype="erofs", partlabel="bluaos-system-a", children=[root]),
            part("vda3", size=256 * 1024 ** 2, fstype="DM_verity_hash", partlabel="bluaos-hash-a", children=[root]),
            part("vda4", size=20 * GiB, fstype="erofs", partlabel="bluaos-system-b"),
            part("vda5", size=256 * 1024 ** 2, fstype="DM_verity_hash", partlabel="bluaos-hash-b"),
            part("vda6", size=7 * GiB, fstype="ext4", label="bluaos-recovery", partlabel="bluaos-recovery"),
            part("vda7", size=8 * GiB, fstype="ext4", partlabel="bluaos-state", mounts=["/var/lib/bluaos"]),
            part("vda8", size=8 * GiB, fstype="swap", partlabel="bluaos-swap", mounts=["[SWAP]"]),
            part("vda9", size=92 * GiB, fstype="LVM2_member", partlabel="bluaos-pool", children=[
                part("bluaos-models", "lvm", 64 * GiB, "ext4", mounts=[storage.MODELS], ro=True, path="/dev/mapper/bluaos-models"),
                part("bluaos-data", "lvm", 28 * GiB, "ext4", label="bluaos-data", mounts=["/home/blu"], fsavail=27 * GiB,
                     path="/dev/mapper/bluaos-data")]),
            part("vda10", size=1024 ** 2, partlabel="bluaos-bios"),
        ])]
        floppy = part("fd0", "disk", 4096, rm=True)               # an empty floppy drive (the BIOS VM has one)
        volumes = self.storage([floppy] + installed + [STICK]).volumes()
        self.assertEqual([(v.id, v.label, v.kind, v.role) for v in volumes],
                         [("/dev/mapper/bluaos-data", "Home", "own", "home"), ("/dev/sdb1", "HOLIDAY", "usb", "")])
        self.assertFalse(volumes[0].portable)                     # on the computer's own disk: not "the SSD"
        self.assertIn("PARTLABEL", storage.COLUMNS)

    def test_blu_aos_running_from_the_portable_ssd_has_its_home_on_it_and_may_write_its_other_parts(self):
        volumes = self.storage(ssd(system=True), udisksctl="").volumes()
        self.assertEqual(self.shown(volumes), [("Home", "own", False), ("BLU_VERSION", "own", False), ("BLU_FILES", "own", False)])
        self.assertTrue(all(v.portable for v in volumes))         # Home is on the SSD: never "Internal"
        self.assertEqual(volumes[0].role, "home")
        # mounted writable, still with nothing on them allowed to run
        self.assertEqual(self.tools.asked("udisksctl"),
                         [("udisksctl", "mount", "--no-user-interaction", "-b", "/dev/sdb2", "-o", "nosuid,nodev,noexec"),
                          ("udisksctl", "mount", "--no-user-interaction", "-b", "/dev/sdb3", "-o", "nosuid,nodev,noexec")])

    def test_with_blu_aos_running_inside_the_ssd_is_a_drive_plugged_in_writable_and_its_blu_aos_is_not_listed(self):
        # The computer's own disk has Blu AOS and runs it; the portable SSD with its own Blu AOS is plugged in.
        inside = [part("vda", "disk", 100 * GiB, children=[
            part("vda1", size=GiB, fstype="vfat", partlabel="bluaos-boot", mounts=["/boot/efi"]),
            part("vda9", size=36 * GiB, fstype="LVM2_member", partlabel="bluaos-pool", children=[
                part("bluaos_0000aaaa-models", "lvm", 6 * GiB, "ext4", mounts=[storage.MODELS], ro=True),
                part("bluaos_0000aaaa-data", "lvm", 28 * GiB, "ext4", label="bluaos-data", mounts=["/home/blu"])])])]
        volumes = self.storage(inside + ssd(system=False), udisksctl="").volumes()
        self.assertEqual(self.shown(volumes), [("Home", "own", False), ("BLU_VERSION", "usb", False), ("BLU_FILES", "usb", False)])
        for call in self.tools.asked("udisksctl"):
            self.assertEqual(call[-1], "nosuid,nodev,noexec")

    def test_this_computers_own_drives_show_only_the_persons_data_read_only_and_a_bitlocker_drive_locked(self):
        mounted = {"nvme0n1p4": "/run/bluaos/computer/nvme0n1p4", "nvme0n1p5": "/run/bluaos/computer/nvme0n1p5"}
        volumes = self.storage([asus(mounted)] + ssd(system=True), udisksctl="").volumes()
        computer = [v for v in volumes if v.kind == "computer"]
        self.assertEqual([(v.id, v.label, v.filesystem, v.read_only, v.locked) for v in computer],
                         [("/dev/nvme0n1p4", "New Volume", "ntfs", True, False),
                          ("/dev/nvme0n1p5", "New Volume", "ntfs", True, False),
                          ("/dev/nvme0n1p6", "New Volume", "ntfs", True, False),
                          ("/dev/nvme0n1p3", "SIAM OS 8/17/2023", "BitLocker", True, True)])     # the locked one last
        # SYSTEM (EFI), the 16 MiB Microsoft reserved, RECOVERY and MYASUS: the computer's own, not shown at all
        self.assertFalse({"/dev/nvme0n1p1", "/dev/nvme0n1p2", "/dev/nvme0n1p7", "/dev/nvme0n1p8"} & {v.id for v in volumes})
        self.assertEqual(computer[0].mount, "/run/bluaos/computer/nvme0n1p4")
        self.assertEqual(computer[0].free, 131 * GiB // 3)
        # this computer's come first (Places lists Blu AOS's own); and nothing of this computer's is mounted by the shell
        self.assertEqual([v.kind for v in volumes], ["computer", "computer", "computer", "computer", "own", "own", "own"])
        self.assertFalse([call for call in self.tools.asked("udisksctl") if "nvme" in " ".join(call)])

    def test_what_udev_marked_as_this_computers_is_this_computers_whatever_lsblk_says(self):
        udev = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (udev / "b179:1").write_text("S:disk/by-id/mmc-X\nE:ID_FS_TYPE=ntfs\nE:BLUAOS_DRIVE=computer\n")
        emmc = part("mmcblk0", "disk", 64 * GiB, hotplug=True, pttype="gpt", **{"maj:min": "179:0"}, children=[
            part("mmcblk0p1", size=60 * GiB, fstype="ntfs", label="Windows", parttype=WINDOWS["data"], pttype="gpt",
                 hotplug=True, **{"maj:min": "179:1"})])
        (volume,) = self.storage([emmc], udev=udev, udisksctl="").volumes()
        self.assertEqual((volume.kind, volume.read_only), ("computer", True))
        self.assertEqual(self.tools.asked("udisksctl"), [])

    def test_on_an_ssd_blu_aos_shares_with_another_system_the_other_systems_partitions_are_never_mounted_writable(self):
        """blu2's SSD on USB, Blu AOS running from its space: blu2's root and BOOT copy are marked as another system's
        (computer-drive), so they are read-only and the shell asks udisks for nothing of them."""
        udev = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for numbers in ("8:3", "8:4"):
            (udev / f"b{numbers}").write_text("E:ID_FS_TYPE=ext4\nE:BLUAOS_DRIVE=computer\n")
        usb = {"tran": "usb", "hotplug": True, "pttype": "gpt"}
        linux = "0fc63daf-8483-4772-8e79-3d69d8477de4"
        disk = part("sda", "disk", 477 * GiB, model="HIKSEMI", **usb, **{"maj:min": "8:0"}, children=[
            part("sda1", size=1024 ** 2, parttype=WINDOWS["esp"].replace("c12a7328-f81f-11d2-ba4b-00a0c93ec93b",
                 "21686148-6449-6e6f-744e-656564454649"), **usb, **{"maj:min": "8:1"}),
            part("sda2", size=GiB // 2, fstype="vfat", label="BLU2EFI", partlabel="BLU2EFI", parttype=WINDOWS["esp"],
                 **usb, **{"maj:min": "8:2"}),
            part("sda3", size=330 * GiB, fstype="ext4", label="blu2-root", partlabel="blu2-root", parttype=linux,
                 **usb, **{"maj:min": "8:3"}),
            part("sda4", size=12 * GiB, fstype="vfat", label="BLUINSTALL", partlabel="BLU-INSTALL",
                 parttype=WINDOWS["data"], **usb, **{"maj:min": "8:4"}),
            part("sda5", size=GiB, fstype="vfat", label="BLUAOS", partlabel="bluaos-boot", mounts=["/boot/efi"], **usb),
            part("sda11", size=100 * GiB, fstype="LVM2_member", partlabel="bluaos-pool", **usb, children=[
                part("bluaos_5ace0002-models", "lvm", 8 * GiB, "ext4", mounts=[storage.MODELS], ro=True),
                part("bluaos_5ace0002-data", "lvm", 42 * GiB, "ext4", label="bluaos-data", mounts=["/home/blu"])])])
        volumes = self.storage([disk], udev=udev, udisksctl="").volumes()
        self.assertEqual([(v.label, v.kind, v.read_only) for v in volumes],
                         [("blu2-root", "computer", True), ("BLUINSTALL", "computer", True), ("Home", "own", False)])
        self.assertEqual(self.tools.asked("udisksctl"), [])

    def test_an_older_windows_disk_hides_its_system_reserved_and_recovery_partitions_by_type_and_name(self):
        disk = part("sda", "disk", 500 * GiB, tran="sata", pttype="dos", children=[
            part("sda1", size=500 * 1024 ** 2, fstype="ntfs", label="System Reserved", parttype="0x7", partflags="0x80"),
            part("sda2", size=400 * GiB, fstype="ntfs", label="", parttype="0x7"),
            part("sda3", size=GiB, fstype="ntfs", label="Restore", parttype="0x27"),
            part("sda4", size=1024, parttype="0x5"),
            part("sda5", size=90 * GiB, fstype="exfat", label="Photos", parttype="0x7")])
        volumes = self.storage([disk]).volumes()
        self.assertEqual([(v.id, v.label) for v in volumes], [("/dev/sda2", ""), ("/dev/sda5", "Photos")])
        self.assertTrue(all(v.kind == "computer" and v.read_only for v in volumes))

    def test_a_whole_internal_disk_with_a_file_system_of_its_own_is_this_computers(self):
        raw = part("sdb", "disk", 2000 * GiB, "ntfs", "Backup", tran="sata")
        (volume,) = self.storage([raw]).volumes()
        self.assertEqual((volume.label, volume.kind, volume.read_only), ("Backup", "computer", True))

    def test_the_installer_pendrive_shows_its_logs_part_only(self):
        volumes = self.storage([pendrive()], udisksctl="").volumes()
        self.assertEqual([(v.id, v.label, v.kind, v.read_only) for v in volumes], [("/dev/sdc3", "BLUAOS_LOGS", "usb", False)])

    def test_a_stick_that_is_read_only_by_nature_is_mounted_read_only(self):
        ubuntu = part("sde", "disk", 8 * GiB, tran="usb", hotplug=True, pttype="gpt", children=[
            part("sde1", size=3 * GiB, fstype="iso9660", label="Ubuntu-Server 26.04", parttype=WINDOWS["data"],
                 tran="usb", hotplug=True, pttype="gpt")])
        (volume,) = self.storage([ubuntu], udisksctl="").volumes()
        self.assertEqual((volume.kind, volume.read_only), ("usb", True))
        self.assertEqual(self.tools.asked("udisksctl")[0][-1], "ro,nosuid,nodev,noexec")

    def test_a_locked_drive_plugged_in_is_listed_and_never_mounted(self):
        togo = part("sdf", "disk", 32 * GiB, tran="usb", hotplug=True, children=[
            part("sdf1", size=32 * GiB, fstype="BitLocker", label="WORK", tran="usb", hotplug=True)])
        (volume,) = self.storage([togo], udisksctl="").volumes()
        self.assertEqual((volume.kind, volume.locked), ("usb", True))
        self.assertEqual(self.tools.asked("udisksctl"), [])

    def test_the_ssds_own_part_mounted_read_only_before_is_said_so(self):
        table = Path(self.enterContext(tempfile.TemporaryDirectory())) / "mounts"
        table.write_text("/dev/sdb2 /media/blu/BLU_VERSION exfat ro,nosuid,nodev,noexec 0 0\n"
                         "/dev/sdb3 /media/blu/BLU_FILES exfat rw,nosuid,nodev,noexec 0 0\n")
        tools = Tools({"lsblk": lsblk(ssd(system=True, mounted=("/media/blu/BLU_VERSION", "/media/blu/BLU_FILES")))})
        volumes = SystemStorage(tools, tools.have, background=False, mount_external=False, mounts=table).volumes()
        self.assertEqual([(v.label, v.read_only) for v in volumes[1:]], [("BLU_VERSION", True), ("BLU_FILES", False)])

    def test_the_reserved_area_is_marked_as_that(self):
        area = "/opt/bluaos-test-area"
        image = part("loop7", "loop", 64 * GiB, "ext4", mounts=[area], ro=True, fsavail=60 * GiB)
        with mock.patch.dict(os.environ, {reserved.PATH_ENV: area}):
            volumes = self.storage(LAPTOP + [image]).volumes()
        self.assertEqual([v.kind for v in volumes], ["own", "reserved"])
        self.assertEqual((volumes[-1].size, volumes[-1].read_only, volumes[-1].mount), (64 * GiB, True, area))

    def test_a_drive_plugged_in_is_usb_and_writable(self):
        tools = Tools({"lsblk": lsblk(LAPTOP + [STICK])})
        volume = SystemStorage(tools, tools.have, background=False, mount_external=False).volumes()[-1]
        self.assertEqual((volume.id, volume.label, volume.kind, volume.read_only, volume.mount), ("/dev/sdb1", "HOLIDAY", "usb", False, ""))

    def test_it_is_mounted_writable_with_nothing_on_it_allowed_to_run(self):
        mounted = json.loads(json.dumps(STICK))
        mounted["children"][0]["mountpoints"] = ["/media/blu/HOLIDAY"]
        listings = iter([lsblk(LAPTOP + [STICK]), lsblk(LAPTOP + [mounted])])
        storage = self.storage([], **{"udisksctl": "Mounted /dev/sdb1 at /media/blu/HOLIDAY"})
        self.tools.answers["lsblk"] = lambda argv: next(listings)
        volume = storage.volumes()[-1]
        self.assertEqual(self.tools.asked("udisksctl"), [("udisksctl", "mount", "--no-user-interaction", "-b", "/dev/sdb1", "-o", "nosuid,nodev,noexec")])
        self.assertEqual((volume.mount, volume.read_only), ("/media/blu/HOLIDAY", False))

    def test_a_drive_that_will_not_mount_is_asked_once_and_still_listed(self):
        storage = self.storage(LAPTOP + [STICK], udisksctl=Result(False, err="Error mounting: wrong fs type", code=1))
        self.assertEqual(storage.volumes()[-1].mount, "")
        storage.volumes()
        storage.volumes()
        self.assertEqual(len(self.tools.asked("udisksctl")), 1)

    def test_pulled_out_and_put_back_it_is_asked_again(self):
        storage = self.storage(LAPTOP + [STICK], udisksctl=Result(False, err="no", code=1))
        storage.volumes()
        self.tools.answers["lsblk"] = lsblk(LAPTOP)
        self.assertEqual(len(storage.volumes()), 1)                     # gone
        self.tools.answers["lsblk"] = lsblk(LAPTOP + [STICK])
        storage.volumes()
        self.assertEqual(len(self.tools.asked("udisksctl")), 2)

    def test_this_computers_drives_are_never_mounted_by_it(self):
        unmounted = [part("sda", "disk", 500 * GiB, children=[part("sda5", size=100 * GiB, fstype="ext4", label="Spare")])]
        storage = self.storage(unmounted + [asus()], udisksctl="")
        self.assertTrue(all(v.kind == "computer" for v in storage.volumes()))
        self.assertEqual(self.tools.asked("udisksctl"), [])

    def test_the_only_things_ever_run_are_a_listing_and_a_mount_of_a_drive_plugged_in(self):
        storage = self.storage(LAPTOP + [STICK, asus()] + ssd(system=True), udisksctl="")
        storage.volumes()
        for call in self.tools.calls:
            self.assertIn(call[0], ("lsblk", "udisksctl"))
            if call[0] == "udisksctl":
                self.assertEqual(call[1], "mount")
                self.assertIn(call[-1], (storage_module().READ_ONLY, storage_module().WRITABLE))
                self.assertRegex(call[4], r"^/dev/sdb")                 # the stick and the SSD, never nvme
        source = Path(storage.__class__.__module__.replace(".", "/") + ".py").read_text()
        for word in ("mkfs", "parted", "fdisk", "sgdisk", "wipefs", "resize2fs", "lvcreate", "dd if", '"rw', "setro", "setrw"):
            self.assertNotIn(word, source, word)

    def test_no_lsblk_or_nonsense_from_it_is_no_drives_and_no_error(self):
        self.assertEqual(SystemStorage(Tools(), Tools().have, background=False).volumes(), [])
        self.assertEqual(self.storage([], lsblk="not json").volumes(), [])
        self.assertEqual(self.storage([], lsblk=Result(False, err="boom", code=1)).volumes(), [])


def storage_module():
    return storage


class ThisMachineTests(unittest.TestCase):
    def test_this_machines_real_drives_and_real_home_can_be_read(self):
        real = SystemStorage(background=False, mount_external=False)
        self.addCleanup(real.close)
        volumes = real.volumes()
        self.assertTrue(volumes)
        root = next(v for v in volumes if v.mount == "/")
        stats = os.statvfs("/")
        # The system's own label stays when it has one of its own (blu2's root is "blu2-root"); else "System".
        own = subprocess.run(["findmnt", "-no", "LABEL", "/"], capture_output=True, text=True).stdout.strip()
        label = own if own and not own.startswith(storage.OWN) else "System"
        self.assertEqual((root.label, root.kind, root.role), (label, "own", "system"))
        self.assertAlmostEqual(root.free, stats.f_bavail * stats.f_frsize, delta=64 * 1024 ** 2)
        self.assertFalse(any(v.id.startswith("/dev/loop") for v in volumes if v.kind != "reserved"))
        service = FileService(real, trash=Path(tempfile.mkdtemp()))
        listing = service.list("home")
        self.assertTrue(listing["ok"])
        self.assertEqual(sorted(e["name"] for e in listing["entries"]),
                         sorted((n for n in os.listdir(Path.home()) if not n.startswith(".")), key=str))
        self.assertEqual(storage.READ_ONLY.split(",")[0], "ro")


if __name__ == "__main__":
    unittest.main()

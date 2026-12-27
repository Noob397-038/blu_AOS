"""The installer's logic (bluaos/installer): the disk layout, the look at the machine, what the boot loader
reads, the installation run against files that stand in for a disk, and logs for the pendrive."""

import io
import json
import os
import tarfile
import shutil
import tempfile
import unittest
from pathlib import Path

import qt_support  # noqa: F401
from bluaos import version
from bluaos.installer import bootcfg, engine, layout, logs
from bluaos.installer.machine import Disk, Machine, Space, blocking, disk_finding, find_space, size_text, space_finding
from bluaos.system.run import Result

GIB, MIB = layout.GIB, layout.MIB
DISK_ID = "0d15c0de-1111-2222-3333-444455556666"
ROOT = Path(__file__).resolve().parents[1]


class LayoutTests(unittest.TestCase):
    def test_the_head_is_64_gib_in_the_design_docs_order(self):
        self.assertEqual(layout.RESERVE, 64 * GIB)
        plan = layout.plan(1000 * 10**9, 4 * GIB)
        names = [p.name for p in plan.parts]
        self.assertEqual(names, ["boot", "system-a", "hash-a", "system-b", "hash-b", "recovery", "state", "swap", "pool", "bios"])
        sizes = {p.name: p.size for p in plan.parts}
        self.assertEqual(sizes["boot"], 1 * GIB)
        self.assertEqual(sizes["system-a"] + sizes["hash-a"], 20 * GIB)
        self.assertEqual(sizes["system-b"] + sizes["hash-b"], 20 * GIB)
        self.assertEqual((sizes["recovery"], sizes["state"], sizes["swap"]), (7 * GIB, 8 * GIB, 8 * GIB))

    def test_parts_follow_one_another_aligned_and_inside_the_disk(self):
        for disk in (layout.MIN_DISK, 256 * 10**9, 1000 * 10**9, 2000 * 10**9):
            plan = layout.plan(disk, 8 * GIB)
            ordered = [p for p in plan.parts if p.kind != "bios"]
            self.assertEqual(ordered[0].start, layout.FIRST)
            for before, after in zip(ordered, ordered[1:]):
                self.assertEqual(before.end, after.start)
            for p in ordered:
                self.assertEqual(p.start % MIB, 0, p.name)
            self.assertLessEqual(ordered[-1].end, disk - layout.TAIL)
            self.assertEqual(plan.part("pool").start, layout.FIRST + 64 * GIB)

    def test_the_pool_is_models_data_and_a_spare(self):
        plan = layout.plan(256 * 10**9, 32 * GIB)                  # the design doc's worked example
        self.assertEqual(plan.models, 48 * GIB)
        self.assertLessEqual(plan.spare, 32 * GIB)
        self.assertAlmostEqual(plan.spare / plan.pool, 0.05, places=2)
        self.assertLessEqual(plan.models + plan.data + plan.spare, plan.pool)
        self.assertAlmostEqual(plan.data / GIB, 117.7, delta=1.0)
        big = layout.plan(2000 * 10**9, 64 * GIB)
        self.assertEqual(big.models, 96 * GIB)
        self.assertEqual(big.spare, 32 * GIB)

    def test_models_follow_memory_but_never_take_more_than_a_quarter(self):
        self.assertEqual(layout.models_size(1000 * 10**9, int(3.7 * GIB)), 6 * GIB)
        self.assertEqual(layout.models_size(100 * GIB, 64 * GIB), 25 * GIB)
        self.assertGreaterEqual(layout.models_size(layout.MIN_DISK, 1 * GIB), layout.MIN_MODELS)

    def test_the_models_space_holds_the_models_the_pendrive_carries_whatever_the_memory(self):
        carried = int(5.69 * GIB)                                   # 1.2.30.7's eight models
        self.assertEqual(layout.models_size(100 * GIB, int(3.2 * GIB)), 5 * GIB)      # what stopped its first VM test
        self.assertEqual(layout.models_size(100 * GIB, int(3.2 * GIB), carried), 8 * GIB)
        self.assertEqual(layout.models_size(100 * GIB, 12 * GIB, carried), 18 * GIB)  # the memory's rule when larger
        self.assertEqual(layout.models_size(20 * GIB, 1 * GIB, carried), 5 * GIB)     # still at most a quarter
        plan = layout.plan(100 * GIB, int(3.2 * GIB), None, carried)
        self.assertGreaterEqual(plan.models, carried * layout.MODELS_FS)
        self.assertEqual(layout.plan(500 * GIB, 4 * GIB, layout.PORTABLE_MODELS, 30 * GIB).models, 34 * GIB)

    def test_a_disk_on_usb_gets_a_fixed_24_gib_models_space_whatever_the_memory(self):
        # The SSD's 128 GiB Blu AOS space: 1.1.8.0 sized it from the VM's 4 GiB (6 GiB of models); the ASUS has 16 GB.
        start, end = 1 * MIB, 1 * MIB + 128 * GIB
        for memory in (4 * GIB, 16 * GIB, 64 * GIB):
            plan = layout.plan_space(start, end, memory, [1, 4, 5, 6, 7, 8, 9, 10, 11, 12], layout.fixed_models("usb"))
            self.assertEqual(plan.models, 24 * GIB, memory)
            self.assertAlmostEqual(plan.data / GIB, 36.8, delta=0.3)              # Home takes the rest: about 36 GiB
            self.assertLessEqual(plan.models + plan.data + plan.spare + layout.LVM_SLACK, plan.pool)
        self.assertEqual(layout.plan(500 * 10**9, 4 * GIB, layout.fixed_models("usb")).models, 24 * GIB)   # erased too

    def test_a_disk_inside_a_computer_keeps_models_from_its_memory(self):
        for transport in ("nvme", "sata", "virtio", "mmc", ""):
            self.assertIsNone(layout.fixed_models(transport))
        self.assertEqual(layout.plan(1000 * 10**9, int(3.7 * GIB), layout.fixed_models("nvme")).models, 6 * GIB)

    def test_on_a_small_disk_on_usb_the_models_still_give_way_to_the_customers_room(self):
        plan = layout.plan(layout.MIN_DISK, 4 * GIB, layout.fixed_models("usb"))
        self.assertGreaterEqual(plan.data, layout.MIN_DATA)
        self.assertLess(plan.models, 24 * GIB)

    def test_a_disk_too_small_is_refused_and_a_small_one_is_only_tight(self):
        with self.assertRaises(layout.TooSmall):
            layout.plan(64 * GIB, 4 * GIB)
        with self.assertRaises(layout.TooSmall):
            layout.plan(layout.MIN_DISK - 1, 4 * GIB)
        plan = layout.plan(128 * 10**9, 4 * GIB)                    # a "128 GB" disk works, with less room
        self.assertGreaterEqual(plan.data, layout.MIN_DATA)
        self.assertTrue(layout.tight(128 * 10**9))
        self.assertFalse(layout.tight(256 * 10**9))

    def test_the_ten_parts_fit_inside_a_space_and_nothing_outside_it(self):
        start, end = 1 * MIB, 1 * MIB + 128 * GIB                     # the portable SSD's p1
        plan = layout.plan_space(start, end, 4 * GIB, [1, 4, 5, 6, 7, 8, 9, 10, 11, 12])
        self.assertEqual(plan.within, (start, end))
        self.assertEqual([p.name for p in plan.parts], ["boot", "system-a", "hash-a", "system-b", "hash-b", "recovery",
                                                       "state", "swap", "pool", "bios"])
        self.assertEqual([p.number for p in plan.parts], [1, 4, 5, 6, 7, 8, 9, 10, 11, 12])
        bios = plan.part("bios")
        self.assertEqual((bios.start, bios.end), (start, 2 * MIB))    # GRUB's BIOS part first, in the space
        ordered = [p for p in plan.parts if p.kind != "bios"]
        self.assertEqual(ordered[0].start, 2 * MIB)
        for before, after in zip(ordered, ordered[1:]):
            self.assertEqual(before.end, after.start)
        for part in plan.parts:
            self.assertGreaterEqual(part.start, start, part.name)
            self.assertLessEqual(part.end, end, part.name)
            self.assertEqual(part.start % MIB, 0, part.name)
        self.assertEqual(plan.part("pool").start, 2 * MIB + 64 * GIB)
        self.assertGreaterEqual(plan.data, layout.MIN_DATA)
        self.assertEqual(layout.plan(500 * 10**9, 4 * GIB).within, None)

    def test_a_space_under_the_minimum_is_refused(self):
        with self.assertRaises(layout.TooSmall):
            layout.plan_space(1 * MIB, 1 * MIB + layout.MIN_DISK - 1, 4 * GIB)
        layout.plan_space(1 * MIB, 1 * MIB + layout.MIN_DISK, 4 * GIB)
        # an older whole-disk Blu AOS's span begins at sector 34: its parts land where the first install put them
        old = layout.plan_space(34 * 512, 500 * 10**9 - layout.TAIL, 4 * GIB)
        self.assertEqual(old.part("boot").start, layout.FIRST)

    def test_the_partitions_are_named_for_the_start_up_system(self):
        plan = layout.plan(500 * 10**9, 4 * GIB)
        labels = {p.label for p in plan.parts}
        lib = (ROOT / "image/root/usr/lib/dracut/modules.d/90bluaos/bluaos-lib.sh").read_text()
        for label in ("bluaos-system-a", "bluaos-hash-a", "bluaos-state", "bluaos-swap", "bluaos-boot", "bluaos-pool"):
            self.assertIn(label, labels)
        self.assertIn('"system-$slot" "hash-$slot" state', lib)
        crypttab = (ROOT / "image/root/etc/crypttab").read_text()
        self.assertIn("/dev/disk/bluaos/swap", crypttab)          # this installation's own disk's (61-bluaos-own-disk)


def lsblk(*devices: dict) -> Result:
    return Result(True, json.dumps({"blockdevices": list(devices)}))


def device(path: str, size: int, **more) -> dict:
    return {"name": path.rsplit("/", 1)[-1], "path": path, "type": "disk", "size": size, "tran": "sata", "model": "Disk",
            "serial": "S1", "rm": False, "ro": False, "rota": False, "hotplug": False, "log-sec": 512, "children": [], **more}


class MachineTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        (self.root / "proc").mkdir()
        (self.root / "proc/meminfo").write_text("MemTotal:        3880000 kB\nMemFree: 1 kB\n")
        self.listing = lsblk(device("/dev/sda", 1000204886016, rota=True, children=[
            {"path": "/dev/sda1", "fstype": "vfat", "partlabel": "EFI system partition"},
            {"path": "/dev/sda3", "fstype": "ntfs", "label": "Windows"}]),
            device("/dev/sdb", 32 * 10**9, tran="usb", rm=True, children=[{"path": "/dev/sdb1", "fstype": "iso9660"}]),
            device("/dev/sr0", 1 * GIB, type="rom"), device("/dev/loop0", 2 * GIB, type="loop"),
            device("/dev/nvme0n1", 256 * 10**9, tran="nvme", children=[{"path": "/dev/nvme0n1p7", "partlabel": "bluaos-state",
                                                                        "fstype": "ext4"}]))

    def machine(self, medium: str = "/dev/sdb1") -> Machine:
        return Machine(root=str(self.root), runner=lambda *argv, **kw: self.listing, medium_device=medium)

    def test_bios_or_uefi_and_secure_boot(self):
        self.assertEqual(self.machine().boot_mode(), "bios")
        self.assertIsNone(self.machine().secure_boot())
        efivars = self.root / "sys/firmware/efi/efivars"
        efivars.mkdir(parents=True)
        self.assertEqual(self.machine().boot_mode(), "uefi")
        (efivars / "SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c").write_bytes(b"\x06\x00\x00\x00\x01")
        self.assertTrue(self.machine().secure_boot())
        (efivars / "SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c").write_bytes(b"\x06\x00\x00\x00\x00")
        self.assertFalse(self.machine().secure_boot())

    def test_memory_from_the_kernel(self):
        self.assertEqual(self.machine().memory(), 3880000 * 1024)

    def test_only_the_computers_own_disks_never_the_pendrive_or_a_plugged_in_drive(self):
        disks = self.machine().disks()
        self.assertEqual([d.path for d in disks], ["/dev/sda", "/dev/nvme0n1"])
        sda = disks[0]
        self.assertEqual(sda.contents, ("files", "windows"))
        self.assertTrue(sda.rotational)
        self.assertEqual(disks[1].contents, ("bluaos",))
        self.assertEqual(self.machine().installed().path, "/dev/nvme0n1")

    def test_the_pendrive_is_left_out_even_when_it_is_not_marked_removable(self):
        self.listing = lsblk(device("/dev/sda", 500 * 10**9), device("/dev/sdc", 16 * 10**9, children=[{"path": "/dev/sdc1"}]))
        self.assertEqual([d.path for d in self.machine(medium="/dev/sdc1").disks()], ["/dev/sda"])
        self.assertEqual([d.path for d in self.machine(medium="/dev/sdc").disks()], ["/dev/sda"])

    def test_wifi_and_a_hardware_switch(self):
        self.assertFalse(self.machine().wifi()["found"])
        (self.root / "sys/class/net/wlp1s0/wireless").mkdir(parents=True)
        (self.root / "sys/class/net/enp2s0").mkdir(parents=True)
        self.assertEqual(self.machine().wifi(), {"found": True, "interfaces": ["wlp1s0"], "blocked": False})
        switch = self.root / "sys/class/rfkill/rfkill0"
        switch.mkdir(parents=True)
        (switch / "type").write_text("wlan\n")
        (switch / "hard").write_text("1\n")
        self.assertTrue(self.machine().wifi()["blocked"])

    def graphics_card(self, name: str, driver: str, vendor: str) -> None:
        card = self.root / "sys/class/drm" / name / "device"
        card.mkdir(parents=True)
        (card / "vendor").write_text(vendor + "\n")
        os.symlink(f"/sys/bus/pci/drivers/{driver}", card / "driver")

    def test_graphics_a_real_chip_beats_a_picture_only_driver(self):
        self.assertTrue(self.machine().graphics()["basic"])
        self.graphics_card("card0", "simpledrm", "")
        self.assertTrue(self.machine().graphics()["basic"])
        self.graphics_card("card1", "i915", "0x8086")
        found = self.machine().graphics()
        self.assertEqual((found["driver"], found["vendor"], found["basic"]), ("i915", "Intel", False))

    def test_a_virtual_machines_graphics_are_basic(self):
        self.graphics_card("card0", "bochs-drm", "0x1234")
        self.assertTrue(self.machine().graphics()["basic"])

    def test_findings_stop_only_for_what_cannot_work(self):
        findings = {f.key: f for f in self.machine().findings()}
        self.assertEqual(findings["boot"].level, "ok")
        self.assertEqual(findings["memory"].level, "ok")                 # 3.7 GiB is a 4 GB machine
        self.assertEqual(findings["wifi"].level, "warn")
        self.assertEqual(findings["graphics"].level, "warn")
        self.assertEqual(findings["disk"].level, "warn")                 # the biggest is a spinning disk
        self.assertEqual(blocking(list(findings.values())), [])
        (self.root / "proc/meminfo").write_text("MemTotal:        1000000 kB\n")
        self.assertEqual({f.key for f in blocking(self.machine().findings())}, {"memory"})
        self.listing = lsblk()
        self.assertEqual({f.key for f in blocking(self.machine().findings())}, {"memory", "disk"})

    def test_the_machine_reads_how_much_the_pendrives_models_are(self):
        root = Path(tempfile.mkdtemp(prefix="bluaos-carried-"))
        self.addCleanup(shutil.rmtree, root, True)
        self.assertEqual(Machine(root=str(root), runner=lambda *a, **k: None, medium_device="").carried(), 0)
        (root / "run/bluaos/medium/models").mkdir(parents=True)
        (root / "run/bluaos/medium/models/MANIFEST.json").write_text(json.dumps(
            {"a-1": {"files": {"x": [3 * GIB, "0" * 64]}}, "b-1": {"files": {"y": [GIB, "0" * 64], "z": [5, "0" * 64]}}}))
        self.assertEqual(Machine(root=str(root), runner=lambda *a, **k: None, medium_device="").carried(), 4 * GIB + 5)

    def test_a_disk_row(self):
        small = Disk("/dev/sda", 64 * 10**9, "Tiny", "", "sata", False, 512, ())
        self.assertEqual(disk_finding(small, 4 * GIB).level, "stop")
        tight = Disk("/dev/sda", 128 * 10**9, "Small", "", "sata", False, 512, ())
        self.assertEqual(disk_finding(tight, 4 * GIB).note, "installer.check.disk_tight")
        good = Disk("/dev/nvme0n1", 512 * 10**9, "Fast", "", "nvme", False, 512, ())
        self.assertEqual(disk_finding(good, 4 * GIB).level, "ok")
        # The room it says is left for files is what the installation will leave: the pendrive's models planned for.
        vm = Disk("/dev/vda", 100 * GIB, "", "", "virtio", False, 512, ())
        alone, carrying = disk_finding(vm, int(3.2 * GIB)), disk_finding(vm, int(3.2 * GIB), int(5.69 * GIB))
        self.assertEqual((alone.params["data"], carrying.params["data"]), ("29 GiB", "26 GiB"))
        self.assertEqual(size_text(1000204886016), "1.0 TB (932 GiB)")
        self.assertEqual(size_text(256 * 10**9), "256 GB (238 GiB)")


class BootConfigTests(unittest.TestCase):
    def test_the_main_config_starts_the_slot_with_its_root_hash_and_no_text(self):
        text = bootcfg.main_cfg()
        for part in ("load_env --file /boot/grub/grubenv bluaos_slot", "source /bluaos/$bluaos_slot/boot.cfg",
                     "root=off bluaos.root=disk bluaos.slot=$bluaos_slot bluaos.roothash=$bluaos_roothash", "timeout_style=hidden",
                     "background_image /boot/grub/bluaos/sky.png", "set gfxpayload=keep", "quiet splash"):
            self.assertIn(part, text)
        self.assertNotIn("ubuntu", text.lower())

    def test_the_start_up_is_told_its_own_disk_and_volume_group(self):
        text = bootcfg.main_cfg()
        self.assertIn("if [ -f /bluaos/disk.cfg ]; then source /bluaos/disk.cfg; fi", text)   # none: no error on screen
        self.assertEqual(text.count("bluaos.disk=$bluaos_disk bluaos.vg=$bluaos_vg"), 2)     # both ways to start
        self.assertLess(text.index("set bluaos_disk="), text.index("source /bluaos/disk.cfg"))
        self.assertEqual(bootcfg.disk_cfg(DISK_ID, "bluaos_0a1b2c3d"),
                         f"set bluaos_disk={DISK_ID}\nset bluaos_vg=bluaos_0a1b2c3d\n")
        for disk_id, vg in (("not-a-guid", "bluaos_0a1b2c3d"), (DISK_ID, "bluaos"), (DISK_ID, "bluaos_0a1b; reboot")):
            with self.assertRaises(ValueError):
                bootcfg.disk_cfg(disk_id, vg)

    def test_the_owners_own_entries_are_kept_in_their_own_file_after_blu_aoss(self):
        # The HIKSEMI SSD (3 Nov 2026): an entry for an installer image on its BOOT partition, which an update's
        # rewrite of grub.cfg must not take away, and which must not change what starts.
        text = bootcfg.main_cfg()
        hook = "if [ -f /boot/grub/custom.cfg ]; then source /boot/grub/custom.cfg; fi"
        self.assertIn(hook, text)
        self.assertGreater(text.index(hook), text.rindex("menuentry "))      # after every Blu AOS entry
        self.assertIn("set default=0", text)
        self.assertIn("set timeout=0", text)

    def test_the_pendrive_and_the_disk_start_equally_quietly(self):
        pendrive = (ROOT / "image/grub/pendrive.cfg").read_text()
        self.assertIn(f'set bluaos_quiet="{bootcfg.QUIET}"', pendrive)
        self.assertIn("root=off bluaos.root=live bluaos.mode=install", pendrive)
        for word in ("rd.shell=0", "rd.emergency=reboot", "loglevel=0", "systemd.show_status=false", "splash"):
            self.assertIn(word, bootcfg.QUIET)

    def test_grubenv_is_exactly_one_block(self):
        block = bootcfg.grubenv("a")
        self.assertEqual(len(block), 1024)
        self.assertTrue(block.startswith(b"# GRUB Environment Block\nbluaos_slot=a\n"))
        with self.assertRaises(ValueError):
            bootcfg.grubenv("c")

    def test_slot_and_redirect(self):
        self.assertEqual(bootcfg.slot_cfg("ab12"), "set bluaos_roothash=ab12\n")
        with self.assertRaises(ValueError):
            bootcfg.slot_cfg("ab12; reboot")
        self.assertIn("search --no-floppy --fs-uuid --set=root 1A2B-3C4D", bootcfg.redirect_cfg("1A2B-3C4D"))
        csv = bootcfg.boot_csv().decode("utf-16-le")
        self.assertTrue(csv.startswith("﻿shimx64.efi,Blu AOS,"))


class FakeLog(engine.Log):
    """Records the commands instead of running them; answers the few whose output is read."""

    def __init__(self, path: str, fail: str = ""):
        super().__init__(path)
        self.commands: list[tuple[str, ...]] = []
        self.fail = fail
        self.answers: dict[str, str] = {}

    def run(self, *argv: str, check: bool = True, timeout: float = 600) -> str:
        self.commands.append(argv)
        self.write("$ " + " ".join(argv))
        if self.fail and argv[0] == self.fail:
            if check:
                raise engine.InstallError(self.step, f"{argv[0]}: failed on purpose")
            return ""
        answer = self.answers.get(argv[0], "")
        return answer(argv) if callable(answer) else answer


class EngineTests(unittest.TestCase):
    """The whole installation against plain files: the "disk" and its "partitions" are files in a folder,
    mounting is recorded only (the "mounted" folders are ordinary folders), and the boot partition's
    contents are written for real."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        base = Path(self.folder.name)
        self.base = base
        self.disk = Disk(str(base / "disk"), 500 * 10**9, "Test disk", "S", "sata", False, 512, ("windows",))
        image = base / "medium"
        image.mkdir()
        (image / "system.erofs").write_bytes(os.urandom(3 * engine.CHUNK + 123))
        (image / "system.verity").write_bytes(b"tree" * 100)
        (image / "vmlinuz").write_bytes(b"kernel")
        (image / "initrd").write_bytes(b"initrd")
        efi = base / "efi"
        efi.mkdir()
        for name in ("shimx64.efi", "grubx64.efi", "mmx64.efi"):
            (efi / name).write_bytes(name.encode())
        grub = base / "grub"
        grub.mkdir()
        (grub / "unicode.pf2").write_bytes(b"font")
        (grub / "sky.png").write_bytes(b"png")
        self.source = engine.Source(image=str(image / "system.erofs"), image_size=3 * engine.CHUNK + 123,
                                    verity=str(image / "system.verity"), roothash="0123abcd", kernel=str(image / "vmlinuz"),
                                    initrd=str(image / "initrd"), efi=str(efi), grub=str(grub))
        # The disk and every partition exist as files; LVM's volumes too.
        mbr = bytearray(512)
        mbr[446 + 4] = 0xEE
        Path(self.disk.path).write_bytes(bytes(mbr))
        for number in range(1, 11):
            Path(engine.part_path(self.disk.path, number)).write_bytes(b"")
        self.progress: list[tuple[str, float]] = []
        self.chowned: list[tuple[str, int, int]] = []
        chown = os.chown
        os.chown = lambda path, uid, gid: self.chowned.append((str(path), uid, gid))
        self.addCleanup(setattr, os, "chown", chown)

    def make(self, fail: str = "", boot_mode: str = "uefi", basic: bool = False) -> tuple[engine.Engine, FakeLog]:
        log = FakeLog(str(self.base / "install.log"), fail)
        log.answers["blkid"] = DISK_ID + "\n"                   # the disk's GPT id, read once it is partitioned
        made = engine.Engine(self.disk, 4 * GIB, self.source, log, boot_mode=boot_mode, basic_graphics=basic,
                             progress=lambda step, done: self.progress.append((step, done)),
                             target=str(self.base / "target"), root=str(self.base), wait=lambda seconds: None)
        made._wait_for = lambda path, seconds=20: None
        return made, log

    def test_a_whole_installation(self):
        made, log = self.make(basic=True)
        made.run()
        names = [c[0] for c in log.commands]
        self.assertLess(names.index("wipefs"), names.index("sgdisk"))
        self.assertLess(names.index("sgdisk"), names.index("mkfs.vfat"))
        self.assertLess(names.index("vgcreate"), names.index("lvcreate"))
        self.assertLess(names.index("veritysetup"), names.index("grub-install"))
        layout_call = next(c for c in log.commands if c[0] == "sgdisk" and "-o" in c)
        self.assertIn("1:2048:2099199", layout_call)                      # 1 MiB in, 1 GiB long, in 512-byte sectors
        self.assertIn("1:bluaos-boot", layout_call)
        self.assertIn("9:8E00", layout_call)
        bios = next(c for c in log.commands if c[0] == "sgdisk" and "-a" in c)
        self.assertIn("10:34:2047", bios)
        self.assertIn(("veritysetup", "verify", engine.part_path(self.disk.path, 2), engine.part_path(self.disk.path, 3),
                       "0123abcd"), log.commands)
        grub = next(c for c in log.commands if c[0] == "grub-install")
        self.assertEqual(grub[-1], self.disk.path)
        self.assertIn("--target=i386-pc", grub)
        efi = [c for c in log.commands if c[0] == "efibootmgr" and "--create" in c]
        self.assertEqual(len(efi), 1)
        self.assertIn("\\EFI\\bluaos\\shimx64.efi", efi[0])
        # copy A is the pendrive's image, byte for byte; the factory copy too
        system = Path(engine.part_path(self.disk.path, 2)).read_bytes()
        self.assertEqual(system, Path(self.source.image).read_bytes())
        boot = self.base / "target/boot"
        self.assertEqual((boot / "EFI/BOOT/BOOTX64.EFI").read_bytes(), b"shimx64.efi")
        self.assertEqual((boot / "EFI/bluaos/grubx64.efi").read_bytes(), b"grubx64.efi")
        self.assertIn(made.esp_uuid_text(), (boot / "EFI/ubuntu/grub.cfg").read_text())
        self.assertEqual((boot / "bluaos/a/boot.cfg").read_text(), "set bluaos_roothash=0123abcd\n")
        self.assertEqual(len((boot / "boot/grub/grubenv").read_bytes()), 1024)
        self.assertEqual((boot / "bluaos/a/vmlinuz").read_bytes(), b"kernel")
        recovery = self.base / "target/recovery/factory"
        self.assertEqual((recovery / "system.erofs").read_bytes(), Path(self.source.image).read_bytes())
        state = self.base / "target/state"
        self.assertIn("BLUAOS_REMOTE=1", (state / "etc/upper/default/bluaos").read_text())
        self.assertEqual(json.loads((state / "bluaos/installed.json").read_text())["roothash"], "0123abcd")
        self.assertIn("the installation is complete", (state / "bluaos/install.log").read_text())
        for folder in ("Documents", "Downloads", "Pictures"):
            self.assertIn((str(self.base / "target/data" / folder), 1000, 1000), self.chowned)
        self.assertEqual(self.progress[-1], ("finish", 1.0))
        seen = []
        for step, _ in self.progress:
            if not seen or seen[-1] != step:
                seen.append(step)
        self.assertEqual(seen, list(engine.STEPS))
        fractions = [done for _, done in self.progress]
        self.assertEqual(fractions, sorted(fractions))                     # the bar only ever goes forward
        self.assertEqual(Path(self.disk.path).read_bytes()[446], 0)       # UEFI start: the MBR entry is left as it is

    def test_the_firmware_forgets_the_systems_that_were_on_the_erased_disk(self):
        # Setup 02: after an erase and install the boot menu still listed "Ubuntu" and "Windows Boot Manager".
        made, log = self.make()

        def lsblk(argv):
            if self.disk.path in argv:        # the disk itself, before the erase
                return (f"{self.disk.path} disk \n{self.disk.path}1 part 376823ab-f81e-4c0e-8f17-c2b4bc12ae14\n"
                        f"{self.disk.path}2 part 11111111-2222-3333-4444-555555555555\n")
            if "-dnrpo" in argv:
                return f"{self.disk.path} disk 0 sata\n/dev/sdz disk 1 usb\n/dev/sdy disk 0 nvme\n"
            return "dd17788e-bcb1-418c-945e-23ccc045ee08\n2abe8e62-6213-4198-a6c9-9e3cc971c446\n" \
                   "99999999-8888-7777-6666-555555555555\n"
        log.answers["lsblk"] = lsblk
        log.answers["efibootmgr"] = (
            "BootCurrent: 0000\nBootOrder: 0005,0004,0001,0000\n"
            "Boot0000* EFI USB Device (ADATA   USB Flash Drive)\tPciRoot(0x0)/Pci(0x1d,0x0)/USB(0,0)/USB(0,0)/HD(2,GPT,2abe8e62-6213-4198-a6c9-9e3cc971c446,0x355aa0,0x4000)RC\n"
            "Boot0001* Windows Boot Manager\tHD(1,GPT,376823ab-f81e-4c0e-8f17-c2b4bc12ae14,0x800,0x32000)/\\EFI\\Microsoft\\Boot\\bootmgfw.efi5749\n"
            "Boot0002* Fedora\tHD(1,GPT,99999999-8888-7777-6666-555555555555,0x800,0x32000)/\\EFI\\fedora\\shimx64.efi\n"
            "Boot0004* Ubuntu\tHD(1,GPT,139e5c41-b7f8-4593-b319-1ebd870236cb,0x800,0x219800)/\\EFI\\ubuntu\\shimx64.efi\n"
            "Boot0005* Blu AOS\tHD(1,GPT,dd17788e-bcb1-418c-945e-23ccc045ee08,0x800,0x200000)/\\EFI\\bluaos\\shimx64.efi\n")
        made.run()
        deleted = [c[3] for c in log.commands if c[0] == "efibootmgr" and "--delete-bootnum" in c]
        # Windows was on the erased disk: gone. Fedora is on another disk that is here: kept. The pendrive: kept.
        # Ubuntu points at no disk, but this machine has another internal disk, so it might be that one's: kept.
        self.assertEqual(sorted(deleted), ["0001", "0005"])
        self.assertIn("was on the disk just erased", Path(log.path).read_text())

    def test_entries_for_partitions_on_no_disk_go_only_when_the_erased_disk_is_the_only_one(self):
        listing = ("BootCurrent: 0003\n"
                   "Boot0003* EFI USB Device (ADATA   USB Flash Drive)\tPciRoot(0x0)/Pci(0x1d,0x0)/USB(0,0)/USB(1,0)/HD(2,GPT,2abe8e62-6213-4198-a6c9-9e3cc971c446,0x355aa0,0x4000)RC\n"
                   "Boot0002* Hard Drive\tBBS(HD,Hard Drive,0x500)feff00\n"
                   "Boot0004* Ubuntu\tHD(1,GPT,139e5c41-b7f8-4593-b319-1ebd870236cb,0x800,0x219800)/\\EFI\\ubuntu\\shimx64.efi\n"
                   "Boot0006* USB stick\tPciRoot(0x0)/Pci(0x14,0x0)/USB(2,0)/HD(1,GPT,77777777-8888-7777-6666-555555555555,0x800,0x1000)/\\EFI\\BOOT\\BOOTX64.EFI\n")
        self.assertEqual(engine.stale_entries(listing, set(), set(), True),
                         [("0004", '"Ubuntu" points at a partition on no disk, erased before')])
        self.assertEqual(engine.stale_entries(listing, set(), set(), False), [])
        # the entry this start came from is never deleted, whatever it points at
        self.assertEqual(engine.stale_entries(listing, {"2abe8e62-6213-4198-a6c9-9e3cc971c446"}, set(), False), [])

    def test_a_bios_start_marks_the_disk_active_and_makes_no_firmware_entry(self):
        made, log = self.make(boot_mode="bios")
        made.run()
        self.assertEqual(Path(self.disk.path).read_bytes()[446], 0x80)
        self.assertFalse([c for c in log.commands if c[0] == "efibootmgr"])
        self.assertTrue([c for c in log.commands if c[0] == "grub-install"])

    def test_a_disk_with_4096_byte_sectors(self):
        self.disk = Disk(self.disk.path, self.disk.size, "4Kn", "", "nvme", False, 4096, ())
        made, log = self.make()
        made.run()
        bios = next(c for c in log.commands if c[0] == "sgdisk" and "-a" in c)
        self.assertIn("10:6:255", bios)

    def test_a_failure_after_the_erase_leaves_the_disk_empty_not_half_installed(self):
        made, log = self.make(fail="veritysetup")
        with self.assertRaises(engine.InstallError) as raised:
            made.run()
        self.assertEqual(raised.exception.step, "verify")
        log.commands.clear()
        self.assertTrue(made.clean())
        self.assertIn(("wipefs", "-a", "-f", self.disk.path), log.commands)
        self.assertIn(("sgdisk", "--zap-all", self.disk.path), log.commands)
        self.assertIn("the disk is empty again", Path(log.path).read_text())

    def test_each_installation_has_its_own_disk_identity(self):
        made, log = self.make()
        made.run()
        self.assertRegex(made.vg, r"^bluaos_[0-9a-f]{8}$")
        self.assertNotEqual(made.vg, self.make()[0].vg)                 # a new one for every installation
        self.assertIn(("vgcreate", "-y", made.vg, engine.part_path(self.disk.path, 9)), log.commands)
        self.assertIn(("blkid", "-p", "-s", "PTUUID", "-o", "value", self.disk.path), log.commands)
        boot = self.base / "target/boot"
        self.assertEqual((boot / "bluaos/disk.cfg").read_text(), f"set bluaos_disk={DISK_ID}\nset bluaos_vg={made.vg}\n")
        installed = json.loads((self.base / "target/state/bluaos/installed.json").read_text())
        self.assertEqual((installed["disk_id"], installed["volume_group"]), (DISK_ID, made.vg))

    def test_another_disks_blu_aos_and_its_volume_group_are_left_alone(self):
        # The SSD installed from a computer that has Blu AOS inside (and an older one, from before disk identities).
        made, log = self.make()
        log.answers["pvs"] = "  /dev/sdz11 bluaos_1234abcd\n  /dev/sdy9 bluaos\n"
        made.run()
        self.assertFalse([c for c in log.commands if c[0] == "vgchange" and c[-1] in ("bluaos_1234abcd", "bluaos")])
        self.assertFalse([c for c in log.commands if any("/dev/sdz" in a or "/dev/sdy" in a for a in c)])

    def test_a_disk_whose_partition_table_has_no_id_is_not_installed_half(self):
        made, log = self.make()
        log.answers["blkid"] = ""
        with self.assertRaises(engine.InstallError) as raised:
            made.run()
        self.assertEqual(raised.exception.step, "partition")
        self.assertTrue(made.clean())

    def test_a_failure_before_the_erase_touches_nothing(self):
        made, log = self.make()
        log.answers["pvs"] = f"  /dev/sdz2 {made.vg}\n"          # another disk has this very name: nothing is touched
        with self.assertRaises(engine.InstallError) as raised:
            made.run()
        self.assertEqual(raised.exception.step, "prepare")
        log.commands.clear()
        self.assertTrue(made.clean())
        self.assertFalse([c for c in log.commands if c[0] in ("wipefs", "sgdisk")])

    def test_when_the_disk_cannot_be_emptied_it_says_so(self):
        made, log = self.make(fail="grub-install")
        with self.assertRaises(engine.InstallError):
            made.run()
        log.fail = "sgdisk"
        self.assertFalse(made.clean())

    def test_a_short_image_is_a_failure_of_the_copy(self):
        self.source = engine.Source(**{**self.source.__dict__, "image_size": 10 * engine.CHUNK})
        made, _ = self.make()
        with self.assertRaises(engine.InstallError) as raised:
            made.run()
        self.assertEqual(raised.exception.step, "system")

    def with_models(self, damage: bool = False) -> Path:
        """A medium that carries Blu's default models (models/MANIFEST.json), as an image with Blu inside does."""
        import hashlib
        models = self.base / "medium/models"
        (models / "Qwen3.5-2B-Q4_K_M-1").mkdir(parents=True)
        (models / "piper-voice-1/espeak-ng-data").mkdir(parents=True)
        files = {"Qwen3.5-2B-Q4_K_M-1/model.gguf": os.urandom(engine.CHUNK + 5),
                 "piper-voice-1/espeak-ng-data/phontab": b"phonemes"}
        listed: dict = {}
        for rel, data in files.items():
            (models / rel).write_bytes(data)
            folder, name = rel.split("/", 1)
            digest = hashlib.sha256(data).hexdigest()
            listed.setdefault(folder, {"files": {}})["files"][name] = [len(data), "0" * 64 if damage else digest]
        (models / "MANIFEST.json").write_text(json.dumps(listed))
        self.source = engine.Source(**{**self.source.__dict__, "models": str(models)})
        return models

    def test_blus_default_models_go_onto_the_models_volume_each_checked(self):
        self.with_models()
        made, log = self.make()
        made.run()
        where = self.base / "target/models"
        self.assertEqual((where / "piper-voice-1/espeak-ng-data/phontab").read_bytes(), b"phonemes")
        self.assertEqual((where / "Qwen3.5-2B-Q4_K_M-1/model.gguf").stat().st_size, engine.CHUNK + 5)
        self.assertIn(("mount", f"/dev/{made.vg}/models", str(where)), log.commands)
        self.assertIn("2 model files", Path(self.base / "install.log").read_text())

    def test_the_models_volume_is_planned_for_what_the_pendrive_carries(self):
        models = self.with_models()
        self.assertEqual(engine.carried_models(self.source), engine.CHUNK + 5 + len(b"phonemes"))
        listed = json.loads((models / "MANIFEST.json").read_text())
        listed["Qwen3.5-2B-Q4_K_M-1"]["files"]["model.gguf"][0] = 9 * GIB          # as if the set were 9 GiB
        (models / "MANIFEST.json").write_text(json.dumps(listed))
        made, _ = self.make()                                                    # on a machine with 4 GiB
        self.assertEqual(made.plan.models, layout.carried_room(9 * GIB + len(b"phonemes")))
        self.assertGreater(made.plan.models, layout.models_size(made.plan.disk, 4 * GIB))
        self.assertEqual(engine.carried_models(engine.Source(**{**self.source.__dict__, "models": ""})), 0)

    def test_a_model_that_does_not_read_back_stops_the_installation(self):
        self.with_models(damage=True)
        made, _ = self.make()
        with self.assertRaises(engine.InstallError) as raised:
            made.run()
        self.assertEqual(raised.exception.step, "models")

    def test_partition_names(self):
        self.assertEqual(engine.part_path("/dev/sda", 2), "/dev/sda2")
        self.assertEqual(engine.part_path("/dev/nvme0n1", 2), "/dev/nvme0n1p2")
        self.assertEqual(engine.part_path("/dev/mmcblk0", 10), "/dev/mmcblk0p10")

    def test_the_log_runs_real_commands_and_writes_them_down(self):
        log = engine.Log(str(self.base / "real.log"))
        self.assertEqual(log.run("echo", "hello").strip(), "hello")
        with self.assertRaises(engine.InstallError):
            log.run("false")
        self.assertEqual(log.run("/nonexistent/tool", check=False), "")
        text = (self.base / "real.log").read_text()
        self.assertIn("$ echo hello", text)
        self.assertIn("(exit 1)", text)


class LogsTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.base = Path(self.folder.name)

    def test_a_bundle_is_plain_text_files_in_a_tar_xz(self):
        bundle = logs.pack({"a.txt": b"one", "dir/b.txt": b"two"})
        with tarfile.open(fileobj=io.BytesIO(bundle), mode="r:xz") as opened:
            self.assertEqual(sorted(opened.getnames()), ["a.txt", "dir/b.txt"])
            self.assertEqual(opened.extractfile("dir/b.txt").read(), b"two")

    def test_saved_on_the_pendrives_logs_part(self):
        calls = []

        def runner(*argv, **kw):
            calls.append(argv)
            if argv[0] == "blkid":
                return Result(True, "/dev/sdb3\n/dev/sdc3\n")
            return Result(True)
        (self.base / "run/bluaos").mkdir(parents=True)
        (self.base / "run/bluaos/medium-device").write_text("/dev/sdc1\n")
        place = logs.LogPlace(runner=runner, mounts=str(self.base / "mounts"), root=str(self.base))
        self.assertEqual(place.device(), "/dev/sdc3")                      # the part on the same pendrive
        saved = place.save("install-failed", {"x.txt": b"x"})
        self.assertTrue(saved.startswith("BLUAOS_LOGS/bluaos-logs/") and saved.endswith("-install-failed.tar.xz"), saved)
        written = list((self.base / "mounts/logs/bluaos-logs").glob("*.tar.xz"))
        self.assertEqual(len(written), 1)
        self.assertIn(("umount", str(self.base / "mounts/logs")), calls)

    def test_with_no_logs_part_and_no_writable_pendrive_it_says_so(self):
        place = logs.LogPlace(runner=lambda *argv, **kw: Result(False), mounts=str(self.base / "m"), root=str(self.base))
        self.assertEqual(place.save("collected", {"x": b"x"}), "")

    def test_collect_takes_logs_and_never_secrets(self):
        state = self.base / "state"
        (state / "bluaos").mkdir(parents=True)
        (state / "bluaos/install.log").write_text("installed\n")
        (state / "etc/upper/NetworkManager/system-connections").mkdir(parents=True)
        (state / "etc/upper/NetworkManager/system-connections/Home.nmconnection").write_text("psk=secret\n")
        (state / "etc/upper/netplan").mkdir(parents=True)
        (state / "etc/upper/netplan/90-NM-x.yaml").write_text("password: secret\n")
        (state / "var/upper/log/journal").mkdir(parents=True)
        data = self.base / "data"
        (data / ".local/share/xorg").mkdir(parents=True)
        (data / ".local/share/xorg/Xorg.0.log").write_text("X started\n")
        (data / ".config/bluaos").mkdir(parents=True)
        (data / ".config/bluaos/settings.json").write_text('{"language": "bn"}')
        (data / ".config/bluaos/owner.json").write_text('{"hash": "secret"}')
        boot = self.base / "boot"
        (boot / "boot/grub").mkdir(parents=True)
        (boot / "boot/grub/grub.cfg").write_text("menuentry\n")
        files = logs.collect(state, data, boot, runner=lambda *argv, **kw: Result(True, "journal lines\n"))
        self.assertEqual(files["machine/journal.txt"], b"journal lines\n")
        self.assertEqual(files["machine/install.log"], b"installed\n")
        self.assertEqual(files["machine/xorg/Xorg.0.log"], b"X started\n")
        self.assertIn(b'"language": "bn"', files["machine/settings.json"])
        self.assertIn(b"system-connections/Home.nmconnection", files["machine/etc-changed.txt"])
        everything = b"".join(files.values())
        self.assertNotIn(b"secret", everything)

    def test_a_long_log_keeps_its_end(self):
        data = b"x" * 100 + b"END"
        self.assertTrue(logs.tail_bytes(data, 10).endswith(b"xxxxxxxEND"))
        self.assertEqual(logs.tail_bytes(b"short", 10), b"short")

    def test_a_long_display_log_keeps_its_start_too(self):
        # Setup 01: the display server's log outgrew the limit, and with its start went which screens were there.
        data = b"START" + b"x" * 100 + b"END"
        kept = logs.tail_bytes(data, 20, head=5)
        self.assertTrue(kept.startswith(b"START") and kept.endswith(b"END"), kept)
        data_dir = self.base / "data"
        (data_dir / ".local/share/xorg").mkdir(parents=True)
        (data_dir / ".local/share/xorg/Xorg.0.log").write_bytes(b"Output HDMI-1 connected\n" + b"y" * (logs.TEXT_MOST + 10))
        files = logs.collect(None, data_dir, None, runner=lambda *argv, **kw: Result(True))
        self.assertTrue(files["machine/xorg/Xorg.0.log"].startswith(b"Output HDMI-1 connected"))
        self.assertLessEqual(len(files["machine/xorg/Xorg.0.log"]), logs.TEXT_MOST + 64)

    def test_every_bundle_says_which_blu_aos_and_what_the_clock_said(self):
        files = logs.session(runner=lambda *argv, **kw: Result(True))
        self.assertEqual(files["session/version.txt"].decode().strip(), version.current().for_logs)
        rtc = self.base / "rtc"
        rtc.mkdir()
        (rtc / "date").write_text("2026-10-21\n")
        (rtc / "time").write_text("07:46:05\n")
        said = logs.clock(rtc)
        self.assertIn("hardware clock: 2026-10-21 07:46:05", said)
        self.assertIn("system clock (UTC): ", said)
        self.assertIn("not readable", logs.clock(self.base / "none"))


if __name__ == "__main__":
    unittest.main()


# --- Installing in a Blu AOS space: the portable SSD (ssd-setup.sh) and an older Blu AOS ----------------------

SSD_BYTES = 512110190592
P1, P2, P3 = (1 * MIB, 1 * MIB + 128 * GIB), (1 * MIB + 128 * GIB, 1 * MIB + 256 * GIB), (1 * MIB + 256 * GIB, 1 * MIB + 384 * GIB)
OLD_NUMBERS = [1, 4, 5, 6, 7, 8, 9, 10, 11, 12]


def part_entry(path: str, number: int, span: tuple[int, int], name: str, label: str = "", uuid: str = "") -> dict:
    return {"path": f"{path}{number}", "type": "part", "partn": number, "start": span[0] // 512,
            "size": span[1] - span[0], "partlabel": name, "label": label, "partuuid": uuid,
            "fstype": "exfat" if label else ""}


def ssd_children(path: str) -> list[dict]:
    return [part_entry(path, 1, P1, "bluaos-space"),
            part_entry(path, 2, P2, "Blu AOS versions", "BLU_VERSION"), part_entry(path, 3, P3, "Files", "BLU_FILES")]


class SpaceMachineTests(unittest.TestCase):
    """Finding a Blu AOS space: on any disk but the pendrive, a USB one too; never with a stranger inside it."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        (self.root / "proc").mkdir()
        (self.root / "proc/meminfo").write_text("MemTotal:        3880000 kB\n")
        self.listing = lsblk(device("/dev/sda", 1000204886016, rota=True),
                             device("/dev/sdb", SSD_BYTES, tran="usb", hotplug=True, model="HIKSEMI",
                                    children=ssd_children("/dev/sdb")),
                             device("/dev/sdc", 32 * 10**9, tran="usb", rm=True, children=[{"path": "/dev/sdc1", "partn": 1,
                                    "start": 0, "size": 1000, "partlabel": "bluaos-space"}]))

    def machine(self) -> Machine:
        return Machine(root=str(self.root), runner=lambda *argv, **kw: self.listing, medium_device="/dev/sdc1")

    def test_the_portable_ssds_reserved_space(self):
        spaces = self.machine().spaces()
        self.assertEqual(len(spaces), 1)                         # never the pendrive's, whatever it is called
        space = spaces[0]
        self.assertEqual(space.disk.path, "/dev/sdb")
        self.assertEqual((space.start, space.end), P1)
        self.assertEqual((space.own, space.kept, space.kind), ((1,), (2, 3), "reserved"))
        self.assertEqual(space.kept_names, ("BLU_VERSION", "BLU_FILES"))
        self.assertEqual(space.numbers(10), OLD_NUMBERS)
        self.assertEqual([d.path for d in self.machine().disks()], ["/dev/sda"])   # erasing it is still never offered

    def blu2_ssd(self, medium_name="BLU-INSTALL", space_end=None) -> None:
        """blu2's SSD after the plan of 5 Nov: BIOS boot, BLU2EFI, blu2-root, the installer's BOOT, the space; with the
        owner's Windows disk inside the computer."""
        mib = MIB
        p = {1: (1 * mib, 2 * mib, "", ""), 2: (2 * mib, 514 * mib, "BLU2EFI", "BLU2EFI"),
             3: (514 * mib, 514 * mib + 330 * GIB, "blu2-root", "blu2-root"),
             4: (514 * mib + 330 * GIB, 514 * mib + 342 * GIB, medium_name, "BLUINSTALL"),
             5: (514 * mib + 342 * GIB, space_end or SSD_BYTES - mib, "bluaos-space", "")}
        children = [part_entry("/dev/sdb", n, (a, b), name, label) for n, (a, b, name, label) in p.items()]
        self.listing = lsblk(device("/dev/nvme0n1", 512 * 10**9, tran="nvme", model="KINGSTON SKC3000S512G"),
                             device("/dev/sdb", SSD_BYTES, tran="usb", hotplug=True, model="HIKSEMI", children=children))

    def space_only(self) -> None:
        (self.root / "run/bluaos/medium/bluaos").mkdir(parents=True, exist_ok=True)
        (self.root / "run/bluaos/medium/bluaos/space-only").write_text("")

    def test_from_the_ssds_own_boot_partition_only_its_space_is_offered_never_the_nvme(self):
        self.blu2_ssd()
        machine = Machine(root=str(self.root), runner=lambda *argv, **kw: self.listing, medium_device="/dev/sdb4")
        self.assertEqual([d.path for d in machine.disks()], ["/dev/nvme0n1"])     # without the marker: offered!
        self.space_only()
        self.assertEqual(machine.disks(), [])                                     # with it: no disk, ever
        [space] = machine.spaces()                                                # the medium's own disk's space
        self.assertEqual((space.disk.path, space.own, space.kept), ("/dev/sdb", (5,), (1, 2, 3, 4)))
        self.assertEqual(space.kept_names, ("BLU2EFI", "blu2-root", "BLUINSTALL"))  # the unnamed BIOS boot: not ", ..."
        disk = next(f for f in machine.findings() if f.key == "disk")
        self.assertEqual((disk.level, disk.note), ("ok", "installer.check.space"))
        self.assertEqual(machine.medium_disk(), "/dev/sdb")

    def test_a_medium_inside_the_space_or_named_as_blu_aos_own_is_never_in_a_space(self):
        self.space_only()
        self.blu2_ssd(medium_name="bluaos-boot")                                   # would be taken with the space
        machine = Machine(root=str(self.root), runner=lambda *argv, **kw: self.listing, medium_device="/dev/sdb4")
        self.assertEqual(machine.spaces(), [])
        self.blu2_ssd()
        machine = Machine(root=str(self.root), runner=lambda *argv, **kw: self.listing, medium_device="/dev/sdb5")
        self.assertEqual(machine.spaces(), [])                                     # it started from the space itself

    def test_a_space_too_small_for_the_pendrives_models_is_refused_at_the_check(self):
        carried = int(5.69 * GIB)
        self.assertEqual(layout.least(16 * GIB, layout.PORTABLE_MODELS, carried), 90 * GIB)
        with self.assertRaises(layout.TooSmall):                                  # 1.2.31.7 laid 2 GiB of models here
            layout.plan_space(0, 85 * GIB, 16 * GIB, None, layout.PORTABLE_MODELS, carried)
        layout.plan_space(0, 85 * GIB, 16 * GIB, None, layout.PORTABLE_MODELS)    # nothing carried: it fits
        ssd = Disk("/dev/sdb", SSD_BYTES, "HIKSEMI", "", "usb", False, 512, ())
        small = Space(ssd, 0, 85 * GIB, (5,), (), (), "reserved")
        finding = space_finding(small, 16 * GIB, carried)
        self.assertEqual((finding.level, finding.params["need"]), ("stop", size_text(90 * GIB)))

    def test_an_older_blu_aos_is_a_space_too(self):
        plan = layout.plan_space(*P1, 4 * GIB, OLD_NUMBERS)
        children = [part_entry("/dev/sdb", p.number, (p.start, p.end), p.label) for p in plan.parts]
        children += ssd_children("/dev/sdb")[1:]
        found = find_space(device("/dev/sdb", SSD_BYTES, tran="usb", children=children))
        self.assertEqual(found[:4], (P1[0], plan.part("pool").end, tuple(OLD_NUMBERS), (2, 3)))
        self.assertEqual(found[5], "bluaos")

    def test_no_space_when_another_partition_lies_inside_it_or_a_place_cannot_be_read(self):
        children = ssd_children("/dev/sdb") + [part_entry("/dev/sdb", 4, P3, "bluaos-hash-a")]
        self.assertIsNone(find_space(device("/dev/sdb", SSD_BYTES, children=children)))   # Files lies in between
        self.assertIsNone(find_space(device("/dev/sdb", SSD_BYTES, children=[{"path": "/dev/sdb1", "partlabel": "bluaos-space"}])))
        self.assertIsNone(find_space(device("/dev/sda", 500 * 10**9, children=[part_entry("/dev/sda", 1, P2, "Windows")])))

    def test_with_only_the_ssd_the_disk_row_is_its_space(self):
        self.listing = lsblk(device("/dev/sdb", SSD_BYTES, tran="usb", hotplug=True, model="HIKSEMI",
                                    children=ssd_children("/dev/sdb")))
        disk = next(f for f in self.machine().findings() if f.key == "disk")
        self.assertEqual((disk.level, disk.note), ("ok", "installer.check.space"))
        small = Space(Disk("/dev/sdb", SSD_BYTES, "HIKSEMI", "", "usb", False, 512, ()), 1 * MIB, 64 * GIB, (1,), (2,), (), "reserved")
        self.assertEqual(space_finding(small, 4 * GIB).level, "stop")

    def test_a_computer_whose_own_disk_is_too_small_is_installed_on_through_the_ssds_space(self):
        # A Windows PC's 24 GiB disk (or an eMMC) inside, the SSD on USB: its space fits, so the check does not stop.
        self.listing = lsblk(device("/dev/sda", 24 * GIB, model="QEMU HARDDISK"),
                             device("/dev/sdb", SSD_BYTES, tran="usb", hotplug=True, model="HIKSEMI",
                                    children=ssd_children("/dev/sdb")))
        machine = self.machine()
        disk = next(f for f in machine.findings() if f.key == "disk")
        self.assertEqual((disk.level, disk.note), ("ok", "installer.check.space"))
        self.assertIn("HIKSEMI", disk.value)
        self.assertEqual(disk_finding(machine.disks()[0], machine.memory()).level, "stop")    # erasing it still refused
        self.listing = lsblk(device("/dev/sda", 24 * GIB, model="QEMU HARDDISK"))               # and with no SSD: stopped
        disk = next(f for f in self.machine().findings() if f.key == "disk")
        self.assertEqual((disk.level, disk.note), ("stop", "installer.check.disk_small"))
        self.listing = lsblk(device("/dev/sda", 1000204886016, rota=True),                      # a big disk inside: as before
                             device("/dev/sdb", SSD_BYTES, tran="usb", hotplug=True, children=ssd_children("/dev/sdb")))
        disk = next(f for f in self.machine().findings() if f.key == "disk")
        self.assertEqual((disk.level, disk.note), ("warn", "installer.check.disk_slow"))


class FakeTable:
    """A disk's partition table, as the engine's sgdisk commands change it and lsblk -J reads it."""

    def __init__(self, disk: Disk, children: list[dict]):
        self.disk = disk
        self.parts = {c["partn"]: {"name": c["partlabel"], "start": c["start"] * 512, "end": c["start"] * 512 + c["size"],
                                   "label": c.get("label", ""), "uuid": c.get("partuuid", ""),
                                   "type": c.get("parttype", "")} for c in children}
        self.whole_disk = []                          # anything done to the disk as a whole

    def sgdisk(self, argv) -> None:
        args = list(argv[1:-1])
        while args:
            flag = args.pop(0)
            if flag in ("-o", "--zap-all", "--clear"):
                self.whole_disk.append(flag)
            elif flag == "-d":
                del self.parts[int(args.pop(0))]
            elif flag == "-n":
                number, first, last = (int(x) for x in args.pop(0).split(":"))
                assert number not in self.parts, f"partition {number} exists"
                for other in self.parts.values():
                    assert not (other["start"] < (last + 1) * self.disk.sector and other["end"] > first * self.disk.sector), \
                        f"partition {number} overlaps {other['name']}"
                self.parts[number] = {"name": "", "start": first * self.disk.sector, "end": (last + 1) * self.disk.sector,
                                      "label": "", "uuid": f"{number:08d}-0000-0000-0000-000000000000"}
            elif flag == "-c":
                number, name = args.pop(0).split(":", 1)
                self.parts[int(number)]["name"] = name
            elif flag in ("-t", "-a"):
                args.pop(0)

    def lsblk(self, argv) -> str:
        """As the real lsblk answers the engine's columns (no NAME): the disk and its partitions side by side."""
        if "-J" not in argv:
            return ""
        parts = [{"path": engine.part_path(self.disk.path, n), "type": "part", "partn": n, "start": p["start"] // 512,
                  "size": p["end"] - p["start"], "partlabel": p["name"], "partuuid": p["uuid"],
                  "parttype": p.get("type", "")} for n, p in sorted(self.parts.items())]
        disk = {"path": self.disk.path, "type": "disk", "partn": None, "start": None, "size": self.disk.size,
                "partlabel": None, "partuuid": None}
        return json.dumps({"blockdevices": [disk] + parts})


class SpaceEngineTests(unittest.TestCase):
    """Installing in the Blu AOS space against files: the partitions it keeps are files with someone's things in
    them, and stay exactly as they were through a first install, a reinstall and a failure half way."""

    def setUp(self):
        EngineTests.setUp(self)                         # the same stand-in pendrive, boot files and disk folder
        self.disk = Disk(self.disk.path, SSD_BYTES, "HIKSEMI", "0000000000000000", "usb", False, 512, ())
        for number in range(1, 13):
            Path(engine.part_path(self.disk.path, number)).write_bytes(b"")
        self.mine = {2: b"version store: BluAOS-1.1.5.0", 3: b"photos of the family"}
        for number, things in self.mine.items():
            Path(engine.part_path(self.disk.path, number)).write_bytes(things)

    def table(self, children: list[dict]) -> FakeTable:
        self.fake = FakeTable(self.disk, children)
        return self.fake

    def make_space(self, space: Space, fail: str = "", boot_mode: str = "uefi") -> tuple[engine.Engine, FakeLog]:
        log = FakeLog(str(self.base / "install.log"), fail)
        log.answers["blkid"] = DISK_ID + "\n"
        log.answers["lsblk"] = self.fake.lsblk
        log.answers["sgdisk"] = lambda argv: self.fake.sgdisk(argv) or ""
        made = engine.Engine(self.disk, 4 * GIB, self.source, log, boot_mode=boot_mode, space=space,
                             progress=lambda step, done: self.progress.append((step, done)),
                             target=str(self.base / "target"), root=str(self.base), wait=lambda seconds: None)
        made._wait_for = lambda path, seconds=20: None
        return made, log

    def ssd_space(self, own=(1,), kind="reserved") -> Space:
        return Space(self.disk, *P1, tuple(own), (2, 3), ("BLU_VERSION", "BLU_FILES"), kind)

    def assert_kept(self, log: FakeLog) -> None:
        """p2 and p3: in the table where they were, their contents as they were, never named in a command."""
        self.assertEqual(self.fake.whole_disk, [])
        self.assertEqual(self.fake.parts[2]["name"], "Blu AOS versions")
        self.assertEqual((self.fake.parts[2]["start"], self.fake.parts[2]["end"]), P2)
        self.assertEqual((self.fake.parts[3]["start"], self.fake.parts[3]["end"]), P3)
        for number, things in self.mine.items():
            self.assertEqual(Path(engine.part_path(self.disk.path, number)).read_bytes(), things)
            self.assertFalse([c for c in log.commands if engine.part_path(self.disk.path, number) in c])
        self.assertFalse([c for c in log.commands if c[0] == "wipefs" and c[-1] == self.disk.path])
        self.assertFalse([c for c in log.commands if "--zap-all" in c or "-o" in c and c[0] == "sgdisk"])

    def test_a_first_install_in_the_ssds_space(self):
        self.table(ssd_children(self.disk.path))
        made, log = self.make_space(self.ssd_space())
        made.run()
        self.assert_kept(log)
        self.assertIn(("sgdisk", "-d", "1", self.disk.path), log.commands)
        layout_call = next(c for c in log.commands if c[0] == "sgdisk" and "1:bluaos-boot" in c)
        self.assertIn("1:4096:2101247", layout_call)                   # 2 MiB in, 1 GiB long
        self.assertIn("11:8E00", layout_call)
        bios = next(c for c in log.commands if c[0] == "sgdisk" and "-a" in c)
        self.assertIn("12:2048:4095", bios)                            # GRUB's BIOS part: the space's first MiB
        for number, part in self.fake.parts.items():
            if number not in (2, 3):
                self.assertTrue(part["name"].startswith("bluaos-"))
                self.assertGreaterEqual(part["start"], P1[0])
                self.assertLessEqual(part["end"], P1[1])
        self.assertEqual(Path(engine.part_path(self.disk.path, 4)).read_bytes(), Path(self.source.image).read_bytes())
        self.assertFalse([c for c in log.commands if c[0] == "efibootmgr"])      # portable: no computer's entries
        self.assertIn("any computer starts it by EFI/BOOT/BOOTX64.EFI", Path(log.path).read_text())
        self.assertTrue((self.base / "target/boot/EFI/BOOT/BOOTX64.EFI").is_file())
        self.assertEqual(next(c for c in log.commands if c[0] == "grub-install")[-1], self.disk.path)
        # the SSD is on USB: its models space is the fixed one, not 1.5 x the 4 GiB of the computer it was made on
        models = next(c for c in log.commands if c[:5] == ("lvcreate", "-y", "-W", "y", "-n") and c[5] == "models")
        self.assertEqual(models[models.index("-L") + 1], f"{24 * 1024}m")
        self.assertIn("a portable disk: its models space is fixed", Path(log.path).read_text())

    def test_beside_another_systems_bios_boot_partition_the_legacy_start_is_left_alone(self):
        # blu2's SSD: its own 1 MiB BIOS boot partition, outside the space. grub-install would write its core there
        # and the disk's first sector: neither is done, and the disk starts Blu AOS by UEFI.
        theirs = {**part_entry(self.disk.path, 13, (P3[1], P3[1] + MIB), "bios"), "parttype": engine.BIOS_BOOT}
        self.table(ssd_children(self.disk.path) + [theirs])
        made, log = self.make_space(self.ssd_space())
        made.run()
        self.assert_kept(log)
        self.assertFalse([c for c in log.commands if c[0] == "grub-install"])
        self.assertIn("another system's BIOS boot partition is on this disk", Path(log.path).read_text())
        self.assertEqual((self.fake.parts[13]["start"], self.fake.parts[13]["name"]), (P3[1], "bios"))
        self.assertTrue((self.base / "target/boot/EFI/BOOT/BOOTX64.EFI").is_file())     # UEFI's start is all there

    def test_a_reinstall_over_the_older_blu_aos_in_the_space(self):
        plan = layout.plan_space(*P1, 4 * GIB, OLD_NUMBERS)
        old = [part_entry(self.disk.path, p.number, (p.start, p.end), p.label, uuid=f"0ld{p.number:05d}-0000-0000-0000-000000000000")
               for p in plan.parts]
        self.table(old + ssd_children(self.disk.path)[1:])
        made, log = self.make_space(self.ssd_space(OLD_NUMBERS, "bluaos"))
        log.answers["pvs"] = f"  {engine.part_path(self.disk.path, 11)} bluaos_01dd15c0\n  /dev/vda9 bluaos_0000aaaa\n"
        made.run()
        self.assert_kept(log)
        removed = next(c for c in log.commands if c[0] == "sgdisk" and "-d" in c)
        self.assertEqual(sorted(int(x) for x in removed[2:-1:2]), OLD_NUMBERS)
        self.assertEqual(sorted(self.fake.parts), [1, 2, 3] + OLD_NUMBERS[1:])
        self.assertIn("0ld00001-0000-0000-0000-000000000000", made.erased_parts)
        # the older Blu AOS's own volume group, on its pool in the space, is let go; the new one has its own name
        self.assertLess(log.commands.index(("vgchange", "-an", "bluaos_01dd15c0")), log.commands.index(("sgdisk", *removed[1:])))
        self.assertEqual((self.base / "target/boot/bluaos/disk.cfg").read_text(),
                         f"set bluaos_disk={DISK_ID}\nset bluaos_vg={made.vg}\n")

    def test_a_failure_half_way_empties_only_the_space_and_puts_its_placeholder_back(self):
        self.table(ssd_children(self.disk.path))
        made, log = self.make_space(self.ssd_space(), fail="veritysetup")
        with self.assertRaises(engine.InstallError) as raised:
            made.run()
        self.assertEqual(raised.exception.step, "verify")
        self.assertTrue(made.clean())
        self.assert_kept(log)
        self.assertEqual(sorted(self.fake.parts), [1, 2, 3])
        self.assertEqual(self.fake.parts[1]["name"], "bluaos-space")
        self.assertEqual((self.fake.parts[1]["start"], self.fake.parts[1]["end"]), P1)
        self.assertIn("the Blu AOS space is empty again", Path(log.path).read_text())

    def test_the_partitions_are_read_side_by_side_or_nested(self):
        self.table(ssd_children(self.disk.path))
        log = FakeLog(str(self.base / "read.log"))
        flat = self.fake.lsblk(["lsblk", "-J"])
        nested = json.loads(flat)
        nested["blockdevices"][0]["children"] = nested["blockdevices"][1:]
        for answer in (flat, json.dumps({"blockdevices": nested["blockdevices"][:1]})):
            log.answers["lsblk"] = answer
            parts = engine.read_parts(log, self.disk.path)
            self.assertEqual(sorted(parts), [1, 2, 3])
            self.assertEqual((parts[1]["name"], parts[1]["start"], parts[1]["end"]), ("bluaos-space", *P1))

    def test_a_table_changed_since_it_was_chosen_is_not_touched(self):
        self.table(ssd_children(self.disk.path) + [part_entry(self.disk.path, 4, (P3[1], P3[1] + GIB), "bluaos-hash-a")])
        made, log = self.make_space(self.ssd_space())
        with self.assertRaises(engine.InstallError) as raised:
            made.run()
        self.assertEqual(raised.exception.step, "prepare")
        self.assertTrue(made.clean())
        self.assertFalse([c for c in log.commands if c[0] in ("wipefs", "sgdisk")])
        self.assertEqual(sorted(self.fake.parts), [1, 2, 3, 4])

    def test_a_space_on_an_internal_disk_keeps_another_disks_blu_aos_entry(self):
        self.disk = Disk(self.disk.path, SSD_BYTES, "Inside", "", "sata", False, 512, ())
        children = [part_entry(self.disk.path, 1, (MIB, 101 * MIB), "EFI system partition", uuid="e0000000-0000-0000-0000-000000000000"),
                    part_entry(self.disk.path, 2, (101 * MIB, 101 * MIB + 128 * GIB), "bluaos-space",
                               uuid="5ace0000-0000-0000-0000-000000000000")]
        self.table(children)
        space = Space(self.disk, 101 * MIB, 101 * MIB + 128 * GIB, (2,), (1,), ("EFI system partition",), "reserved")
        made, log = self.make_space(space)
        log.answers["efibootmgr"] = (
            "BootCurrent: 0000\n"
            "Boot0003* Blu AOS\tHD(1,GPT,77777777-0000-0000-0000-000000000000,0x800,0x200000)/\\EFI\\bluaos\\shimx64.efi\n"
            "Boot0004* Blu AOS\tHD(2,GPT,5ace0000-0000-0000-0000-000000000000,0x800,0x200000)/\\EFI\\bluaos\\shimx64.efi\n")
        made.run()
        deleted = [c[3] for c in log.commands if c[0] == "efibootmgr" and "--delete-bootnum" in c]
        self.assertEqual(deleted, ["0004"])                             # the replaced space's; the other disk's stays
        create = next(c for c in log.commands if c[0] == "efibootmgr" and "--create" in c)
        self.assertEqual(create[create.index("--part") + 1], "2")       # the boot part took the first free number
        self.assertEqual(self.fake.parts[1]["name"], "EFI system partition")

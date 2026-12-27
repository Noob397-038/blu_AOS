"""The drivers beyond Linux's own (bluaos/drivers.py and the PC driver set, image/drivers): which device gets
which driver, what the start-up writes for modprobe, how Secure Boot and Blu AOS's driver key decide wl, and
the installer's side of it (its check row, and asking the computer to accept the key)."""

import json
import os
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import qt_support  # noqa: F401
from bluaos import drivers, i18n
from bluaos.installer import engine, layout
from bluaos.installer.machine import Disk, Machine, drivers_finding

ROOT = Path(__file__).resolve().parents[1]
SETS = ROOT / "image/drivers"

NVIDIA_OPEN = {"2584": "NVIDIA GeForce RTX 3050", "2d04": "NVIDIA GeForce RTX 5060"}
NVIDIA_CLOSED = {"2584": "NVIDIA GeForce RTX 3050", "1c81": "NVIDIA GeForce GTX 1050", "139b": "NVIDIA GeForce GTX 960M"}


def module(name: str, *depends: str) -> dict:
    return {"name": name, "file": name.replace("_", "-") + ".ko", "depends": list(depends), "signer": "x"}


NVIDIA_MODULES = [module("nvidia"), module("nvidia_modeset", "video", "nvidia"),
                  module("nvidia_drm", "drm_ttm_helper", "nvidia_modeset"), module("nvidia_uvm", "nvidia")]
SET = {
    "set": "pc", "kernel": "7.0.0-30-generic", "key": "keys/bluaos-drivers.der",
    "drivers": [
        {"id": "nvidia", "kind": "graphics", "name": "NVIDIA 580", "vendor": "10de", "classes": ["0300", "0302"],
         "when": "main-screen", "replaces": ["nouveau", "nova_core"],
         "load": ["nvidia", "nvidia_modeset", "nvidia_drm", "nvidia_uvm"], "options": {"nvidia_drm": "modeset=1 fbdev=1"},
         "variants": [{"id": "open", "dir": "nvidia-open", "second_chip": True, "signed_by": "canonical", "devices": NVIDIA_OPEN,
                       "modules": NVIDIA_MODULES},
                      {"id": "closed", "dir": "nvidia-closed", "signed_by": "canonical", "devices": NVIDIA_CLOSED,
                       "modules": NVIDIA_MODULES}]},
        {"id": "wl", "kind": "wifi", "name": "Broadcom wl", "vendor": "14e4", "classes": ["0280"], "when": "any",
         "replaces": ["b43", "b43legacy", "brcmsmac"], "load": ["wl"],
         "variants": [{"id": "wl", "dir": "wl", "signed_by": "bluaos", "devices": {"4365": "BCM43142 802.11b/g/n"},
                       "modules": [module("wl", "cfg80211", "lib80211")]}]},
    ]}

INTEL = ("0000:00:02.0", "8086", "5916", "030000")
AMD = ("0000:05:00.0", "1002", "15d8", "030000")


class Fixture(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name) / "root"
        self.set_folder = Path(self.folder.name) / "set"
        (self.set_folder / "keys").mkdir(parents=True)
        (self.set_folder / "set.json").write_text(json.dumps(SET))
        self.certificate = b"0\x82\x03\x10BLU-AOS-DRIVER-KEY-DER"
        (self.set_folder / "keys/bluaos-drivers.der").write_bytes(self.certificate)

    def pci(self, slot: str, vendor: str, device: str, cls: str, main: bool = False, driver: str = "") -> None:
        folder = self.root / "sys/bus/pci/devices" / slot
        folder.mkdir(parents=True)
        (folder / "vendor").write_text(f"0x{vendor}\n")
        (folder / "device").write_text(f"0x{device}\n")
        (folder / "class").write_text(f"0x{cls}\n")
        if cls.startswith("03"):
            (folder / "boot_vga").write_text("1\n" if main else "0\n")
        if driver:
            (folder / "driver").symlink_to(f"../../../bus/pci/drivers/{driver}")

    def uefi(self, secure: bool) -> None:
        efivars = self.root / "sys/firmware/efi/efivars"
        efivars.mkdir(parents=True, exist_ok=True)
        (efivars / drivers.SECURE_BOOT).write_bytes(b"\x06\x00\x00\x00" + (b"\x01" if secure else b"\x00"))

    def chosen(self) -> list[drivers.Choice]:
        return drivers.decide(self.root, self.set_folder)[1]


class ChoosingTests(Fixture):
    def test_a_desktops_newer_nvidia_card_gets_nvidias_open_module(self):
        self.pci("0000:01:00.0", "10de", "2584", "030000", main=True)
        [choice] = self.chosen()
        self.assertEqual((choice.driver, choice.variant, choice.state), ("nvidia", "open", "chosen"))
        self.assertEqual(choice.name, "NVIDIA GeForce RTX 3050")

    def test_a_geforce_10_card_gets_the_closed_module(self):
        self.pci("0000:01:00.0", "10de", "1c81", "030000", main=True)
        [choice] = self.chosen()
        self.assertEqual((choice.variant, choice.state), ("closed", "chosen"))

    def test_a_card_too_old_for_nvidias_driver_keeps_nouveau(self):
        self.pci("0000:01:00.0", "10de", "128b", "030000", main=True)     # GeForce GT 710: NVIDIA's 470, gone
        [choice] = self.chosen()
        self.assertEqual((choice.state, choice.reason), ("open", "not-supported"))
        self.assertNotIn("blacklist nouveau", drivers.modprobe_config(SET, self.chosen(), self.set_folder))

    def test_a_laptops_second_chip_keeps_nouveau_which_switches_it_off(self):
        self.pci(*INTEL, main=True)
        self.pci("0000:01:00.0", "10de", "139b", "030200")                 # GTX 960M, a 3D controller
        [choice] = self.chosen()
        self.assertEqual((choice.state, choice.reason), ("open", "second-chip"))
        self.pci(*AMD)                                                     # whatever else is there
        self.assertEqual([c.state for c in self.chosen()], ["open"])

    def test_a_newer_card_beside_the_processors_graphics_gets_nvidias_open_module_for_blu_engine(self):
        self.pci(*AMD, main=True)                                          # the monitor on the processor's graphics
        self.pci("0000:01:00.0", "10de", "2584", "030000")                 # RTX 3050 beside it (blu2-like desktop)
        [choice] = self.chosen()
        self.assertEqual((choice.variant, choice.state), ("open", "chosen"))
        self.assertIn("blacklist nouveau", drivers.modprobe_config(SET, self.chosen(), self.set_folder))

    def test_with_no_main_chip_marked_the_only_graphics_chip_is_the_main_one(self):
        self.pci("0000:01:00.0", "10de", "1c81", "030000", main=False)
        [choice] = self.chosen()
        self.assertEqual(choice.state, "chosen")

    def test_two_cards_get_one_build_that_serves_both(self):
        self.pci("0000:01:00.0", "10de", "2584", "030000", main=True)
        self.pci("0000:02:00.0", "10de", "1c81", "030000")
        self.assertEqual({c.variant for c in self.chosen() if c.state == "chosen"}, {"closed"})

    def test_intel_and_amd_graphics_and_other_devices_are_linuxs_alone(self):
        self.pci(*INTEL, main=True)
        self.pci(*AMD)
        self.pci("0000:03:00.0", "10ec", "8168", "020000")                 # Realtek ethernet
        self.pci("0000:04:00.0", "14e4", "4353", "028000")                 # BCM43224: brcmsmac drives it
        self.assertEqual([c.state for c in self.chosen()], ["open"])
        self.assertEqual(self.chosen()[0].reason, "not-supported")

    def test_broadcom_wl_without_secure_boot_or_on_a_bios_pc(self):
        self.pci("0000:02:00.0", "14e4", "4365", "028000")
        self.assertEqual([c.state for c in self.chosen()], ["chosen"])     # a BIOS start
        self.uefi(secure=False)
        self.assertEqual([c.state for c in self.chosen()], ["chosen"])

    def test_with_secure_boot_wl_waits_for_the_key_to_be_accepted(self):
        self.pci("0000:02:00.0", "14e4", "4365", "028000")
        self.uefi(secure=True)
        [choice] = self.chosen()
        self.assertEqual(choice.state, "needs-key")
        # Not tried (the kernel would refuse it), but kept chosen: once the PC accepted the key, the next
        # start has it from the beginning.
        drivers.load(SET, [choice], runner=lambda argv: self.fail(argv))
        self.assertEqual(choice.state, "needs-key")
        self.assertIn("install wl ", drivers.modprobe_config(SET, [choice], self.set_folder))
        mok = self.root / "sys/firmware/efi/mok-variables"
        mok.mkdir(parents=True)
        (mok / "MokListRT").write_bytes(b"\xa1\x59\xc0\xa5" + self.certificate + b"\x00" * 16)
        self.assertEqual([c.state for c in self.chosen()], ["chosen"])

    def test_nvidias_modules_need_no_key_they_are_signed_by_canonical(self):
        self.pci("0000:01:00.0", "10de", "2584", "030000", main=True)
        self.uefi(secure=True)
        self.assertEqual([c.state for c in self.chosen()], ["chosen"])

    def test_secure_boot_from_the_firmwares_variable(self):
        self.assertIsNone(drivers.secure_boot(self.root))
        self.uefi(secure=False)
        self.assertFalse(drivers.secure_boot(self.root))
        self.uefi(secure=True)
        self.assertTrue(drivers.secure_boot(self.root))


class StartUpTests(Fixture):
    def test_the_modprobe_config_says_where_the_modules_are_and_keeps_nouveau_off(self):
        self.pci("0000:01:00.0", "10de", "2584", "030000", main=True)
        config = drivers.modprobe_config(SET, self.chosen(), self.set_folder)
        self.assertIn("blacklist nouveau\nblacklist nova_core\n", config)
        open_path = self.set_folder / "modules/nvidia-open"
        self.assertIn(f"install nvidia /usr/sbin/insmod {open_path}/nvidia.ko $CMDLINE_OPTS\n", config)
        self.assertIn(f"install nvidia_drm /usr/sbin/modprobe -a drm_ttm_helper nvidia_modeset && "
                      f"/usr/sbin/insmod {open_path}/nvidia-drm.ko $CMDLINE_OPTS\n", config)
        self.assertIn("options nvidia_drm modeset=1 fbdev=1\n", config)
        self.assertNotIn("nvidia-closed", config)

    def test_nothing_chosen_means_no_config_at_all(self):
        self.pci(*INTEL, main=True)
        self.assertEqual(drivers.modprobe_config(SET, self.chosen(), self.set_folder), "")
        config = Path(self.folder.name) / "etc/modprobe.d/bluaos-drivers.conf"
        config.parent.mkdir(parents=True)
        config.write_text("# an earlier PC's choice\nblacklist nouveau\n")
        self.assertTrue(drivers.keep_config("", config))
        self.assertFalse(config.exists())                    # the card went: nouveau is free again
        self.assertFalse(drivers.keep_config("", config))

    def test_a_device_linuxs_own_driver_already_has_changes_at_the_next_start(self):
        self.pci("0000:01:00.0", "10de", "1c81", "030000", main=True, driver="nouveau")
        config, out = Path(self.folder.name) / "x.conf", Path(self.folder.name) / "drivers.json"
        with unittest.mock.patch("sys.stdout"):
            drivers.boot(self.root, self.set_folder, config, out, runner=lambda argv: self.fail(argv))
        [choice] = drivers.read_status(out)["choices"]
        self.assertEqual((choice["state"], choice["detail"]), ("next-start", "nouveau"))
        self.assertIn("blacklist nouveau", config.read_text())     # kept: the next start has it from the beginning

    def test_a_device_already_on_its_chosen_driver_is_fine(self):
        self.pci("0000:01:00.0", "10de", "1c81", "030000", main=True, driver="nvidia")
        calls = []
        with unittest.mock.patch("sys.stdout"):
            drivers.boot(self.root, self.set_folder, Path(self.folder.name) / "x.conf", Path(self.folder.name) / "d.json",
                         runner=lambda argv: calls.append(argv) or (0, ""))
        self.assertEqual(calls[0], ["/usr/sbin/modprobe", "nvidia"])

    def test_the_installer_writes_this_pcs_choice_for_the_new_disk(self):
        self.pci("0000:02:00.0", "14e4", "4365", "028000", driver="bcma-pci-bridge")
        self.uefi(secure=True)                                   # wl waits for the key, but is kept chosen
        config = drivers.config_for_disk(self.root, self.set_folder)
        self.assertIn("blacklist b43\n", config)
        self.assertIn("install wl /usr/sbin/modprobe -a cfg80211 lib80211 && /usr/sbin/insmod", config)

    def test_a_start_writes_the_config_loads_in_order_and_records_it(self):
        self.pci("0000:01:00.0", "10de", "1c81", "030000", main=True)
        self.pci("0000:02:00.0", "14e4", "4365", "028000")
        calls = []
        config, out = Path(self.folder.name) / "run/modprobe.d/x.conf", Path(self.folder.name) / "run/bluaos/drivers.json"
        with unittest.mock.patch("sys.stdout"):
            result = drivers.boot(self.root, self.set_folder, config, out, runner=lambda argv: calls.append(argv) or (0, ""))
        self.assertEqual(calls, [["/usr/sbin/modprobe", m] for m in ("nvidia", "nvidia_modeset", "nvidia_drm", "nvidia_uvm", "wl")])
        self.assertIn("blacklist b43\n", config.read_text())
        self.assertEqual([c["state"] for c in json.loads(out.read_text())["choices"]], ["loaded", "loaded"])
        self.assertEqual(result["set"], "pc")
        self.assertEqual(drivers.read_status(out)["choices"][0]["variant"], "closed")

    def test_a_driver_the_kernel_refuses_is_recorded_and_the_rest_carry_on(self):
        self.pci("0000:01:00.0", "10de", "1c81", "030000", main=True)
        self.pci("0000:02:00.0", "14e4", "4365", "028000")

        def runner(argv):
            return (1, "modprobe: ERROR: could not insert 'nvidia_drm': Key was rejected by service") \
                if argv[1] == "nvidia_drm" else (0, "")
        out = Path(self.folder.name) / "drivers.json"
        with unittest.mock.patch("sys.stdout"):
            drivers.boot(self.root, self.set_folder, Path(self.folder.name) / "x.conf", out, runner=runner)
        states = {c["driver"]: (c["state"], c["detail"]) for c in drivers.read_status(out)["choices"]}
        self.assertEqual(states["nvidia"][0], "failed")
        self.assertIn("Key was rejected", states["nvidia"][1])
        self.assertEqual(states["wl"], ("loaded", ""))

    def test_an_image_without_a_driver_set_starts_with_linuxs_own(self):
        out = Path(self.folder.name) / "drivers.json"
        config = Path(self.folder.name) / "x.conf"
        with unittest.mock.patch("sys.stdout"):
            drivers.boot(self.root, Path(self.folder.name) / "none", config, out, runner=lambda argv: self.fail(argv))
        self.assertFalse(config.exists())
        self.assertEqual(drivers.read_status(out)["choices"], [])

    def test_the_unit_never_holds_back_the_systems_own_start(self):
        unit = (ROOT / "image/root/etc/systemd/system/bluaos-drivers.service").read_text()
        # After the devices are found (the disk's volumes wait for them, with a time limit), before the screen.
        self.assertIn("After=systemd-udev-trigger.service", unit)
        self.assertNotIn("Before=systemd-udev-trigger.service", unit)
        self.assertNotIn("DefaultDependencies=no", unit)
        self.assertIn("Before=bluaos.service bluaos-installer.service", unit)
        self.assertIn("ExecCondition=/usr/lib/bluaos/drivers-needed", unit)
        self.assertIn("ExecStart=/usr/bin/python3 -S -m bluaos.drivers boot", unit)
        self.assertIn("WantedBy=multi-user.target", unit)
        self.assertEqual(drivers.CONFIG, Path("/etc/modprobe.d/bluaos-drivers.conf"))   # on State: it lasts
        with unittest.mock.patch("sys.stdout"):
            self.assertEqual(drivers.main(["drivers", "nonsense"]), 2)


class DriversNeededTests(Fixture):
    """/usr/lib/bluaos/drivers-needed: Python starts only on a PC with a device by one of the set's makers."""

    SCRIPT = ROOT / "image/root/usr/lib/bluaos/drivers-needed"

    def needed(self) -> bool:
        (self.set_folder / "vendors").write_text("10de\n14e4\n")
        env = {**os.environ, "BLUAOS_ROOT": str(self.root), "BLUAOS_DRIVERS_SET": str(self.set_folder)}
        return subprocess.run(["sh", str(self.SCRIPT)], env=env).returncode == 0

    def test_an_intel_and_realtek_pc_needs_nothing(self):
        self.pci(*INTEL, main=True)
        self.pci("0000:03:00.0", "10ec", "8168", "020000")
        self.assertFalse(self.needed())

    def test_an_nvidia_or_broadcom_device_or_an_earlier_choice_does(self):
        self.pci("0000:02:00.0", "14e4", "4365", "028000")
        self.assertTrue(self.needed())

    def test_an_earlier_choice_is_looked_at_again(self):
        self.pci(*INTEL, main=True)
        (self.root / "etc/modprobe.d").mkdir(parents=True)
        (self.root / "etc/modprobe.d/bluaos-drivers.conf").write_text("blacklist nouveau\n")
        self.assertTrue(self.needed())

    def test_the_script_is_executable(self):
        self.assertTrue(os.access(self.SCRIPT, os.X_OK))


class DriverSetTests(unittest.TestCase):
    """The PC driver set as image/drivers/pc.sh builds it (its settings; the build checks the modules)."""

    def setUp(self):
        self.settings = json.loads((SETS / "pc.json").read_text())

    def test_nvidia_open_first_and_both_builds_signed_by_canonical(self):
        nvidia = next(d for d in self.settings["drivers"] if d["id"] == "nvidia")
        self.assertEqual([v["id"] for v in nvidia["variants"]], ["open", "closed"])
        self.assertEqual({v["signed_by"] for v in nvidia["variants"]}, {"canonical"})
        self.assertEqual(nvidia["when"], "main-screen")
        self.assertIn("nouveau", nvidia["replaces"])
        self.assertEqual(nvidia["load"][0], "nvidia")

    def test_wl_is_signed_with_blu_aoss_key_and_keeps_brcmsmacs_cards_open(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("manifest", SETS / "manifest.py")
        manifest = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(manifest)
        wl = next(d for d in self.settings["drivers"] if d["id"] == "wl")
        [variant] = wl["variants"]
        self.assertEqual(variant["signed_by"], "bluaos")
        listed = manifest.listed_devices(SETS / variant["devices_from"]["path"])
        self.assertIn("4365", listed)                         # BCM43142, common in 2013-2015 laptops
        self.assertIn("43b1", listed)                         # BCM4352
        self.assertNotIn("4353", listed)                      # BCM43224 and BCM43225: brcmsmac drives them
        self.assertNotIn("4357", listed)
        self.assertEqual(listed["4365"], "BCM43142 802.11b/g/n")
        # Broadcom's bus drivers would take the card before wl could: they are kept off it too.
        self.assertEqual(wl["replaces"], ["b43", "b43legacy", "brcmsmac", "bcma", "ssb"])

    def test_the_driver_key_never_goes_into_the_repository_or_the_image(self):
        build = (ROOT / "image/build.sh").read_text()
        self.assertIn("KEYS=$WORK/keys", build)
        script = (SETS / "pc.sh").read_text()
        self.assertIn('install -m 644 "$IN/key/drivers.der" "$SET/keys/bluaos-drivers.der"', script)
        self.assertNotIn('"$SET/keys/drivers.key"', script)
        self.assertFalse(list(ROOT.glob("**/*.key")))

    def test_nvidias_own_blacklist_of_nouveau_is_taken_out(self):
        self.assertIn("nvidia-graphics-drivers.conf", (SETS / "pc.sh").read_text())


class InstallerTests(Fixture):
    def status(self, *choices: dict) -> dict:
        return {"set": "pc", "secure_boot": True, "choices": list(choices)}

    def test_the_check_row(self):
        self.assertEqual(drivers_finding({}).value, "installer.check.drivers_none")
        self.assertEqual(drivers_finding(self.status({"driver": "nvidia", "state": "open", "name": "GT 710"})).level, "ok")
        loaded = drivers_finding(self.status({"driver": "nvidia", "variant": "closed", "state": "loaded", "name": "GTX 1050"}))
        self.assertEqual((loaded.level, loaded.value), ("ok", "GTX 1050 (nvidia, closed)"))
        key = drivers_finding(self.status({"driver": "wl", "variant": "wl", "state": "needs-key", "name": "BCM43142"}))
        self.assertEqual((key.level, key.note), ("warn", "installer.check.drivers_key"))
        failed = drivers_finding(self.status({"driver": "wl", "state": "failed", "name": "BCM43142"}))
        self.assertEqual(failed.note, "installer.check.drivers_failed")
        for text in ("installer.check.drivers", "installer.check.drivers_none", "installer.check.drivers_key",
                     "installer.check.drivers_failed", "installer.done.key"):
            self.assertTrue(i18n.tr(text, "en") and i18n.tr(text, "bn") != i18n.tr(text, "en"), text)

    def test_the_machine_reads_this_starts_choices_and_wants_the_key_only_when_needed(self):
        machine = Machine(root=str(self.root), runner=lambda *a, **k: None, medium_device="")
        self.assertEqual(machine.driver_key(), "")
        status = self.root / "run/bluaos/drivers.json"
        status.parent.mkdir(parents=True)
        status.write_text(json.dumps(self.status({"driver": "wl", "variant": "wl", "state": "needs-key", "name": "BCM43142"})))
        set_here = self.root / "usr/lib/bluaos/drivers"
        set_here.mkdir(parents=True)
        (set_here / "set.json").write_text(json.dumps(SET))
        self.assertEqual(machine.driver_key(), "/usr/lib/bluaos/drivers/keys/bluaos-drivers.der")
        self.assertEqual(machine.drivers()["choices"][0]["state"], "needs-key")
        self.assertEqual(drivers_finding(machine.drivers()).level, "warn")
        self.assertEqual(drivers_finding(self.status({"driver": "nvidia", "variant": "open", "state": "next-start",
                                                      "name": "RTX 3050"})).level, "ok")


class DiskChoiceTests(unittest.TestCase):
    def test_the_choice_goes_onto_the_new_disks_state(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name)
        state = base / "target/state"

        class Log(engine.Log):
            def run(self, *argv, check=True, timeout=600):
                return ""
        disk = Disk("/dev/sda", 500 * 10**9, "Disk", "", "sata", False, 512, ())
        made = engine.Engine(disk, 4 * layout.GIB, engine.Source("", 0, "", "", "", "", "", ""), Log(str(base / "log")),
                             target=str(base / "target"), root=str(base), driver_config="blacklist nouveau\n")
        made._mount = lambda device, name, *options: (base / "target" / name).mkdir(parents=True, exist_ok=True) or base / "target" / name
        made._unmount = lambda where: None
        made.step = "settings"
        os_chown, os.chown = os.chown, lambda *a: None
        self.addCleanup(setattr, os, "chown", os_chown)
        made._settings()
        self.assertEqual((state / "etc/upper/modprobe.d/bluaos-drivers.conf").read_text(), "blacklist nouveau\n")


class KeyRequestTests(unittest.TestCase):
    """The installer asks the computer to accept Blu AOS's driver key (mokutil), on a UEFI start only."""

    def make(self, boot_mode: str, answer: str) -> tuple[engine.Engine, list]:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name)
        calls = []

        class Log(engine.Log):
            def run(self, *argv, check=True, timeout=600, shown=None):
                calls.append(argv)
                self.write("$ " + (shown if shown is not None else " ".join(argv)))
                return answer if argv[0] == "mokutil" else ""
        disk = Disk("/dev/sda", 500 * 10**9, "Disk", "", "sata", False, 512, ())
        made = engine.Engine(disk, 4 * layout.GIB, engine.Source("", 0, "", "", "", "", "", ""), Log(str(base / "log")),
                             boot_mode=boot_mode, root=str(base), target=str(base / "target"),
                             driver_key="/usr/lib/bluaos/drivers/keys/bluaos-drivers.der")
        return made, calls

    def test_the_key_is_asked_for_with_an_eight_digit_code(self):
        made, calls = self.make("uefi", "[key 1]\nSubject: CN=Blu AOS driver key (development)\n$6$salt$hash")
        made._request_key()
        self.assertRegex(made.key_code, r"^[0-9]{8}$")
        self.assertEqual(calls[0], ("mokutil", f"--generate-hash={made.key_code}"))
        self.assertNotIn(made.key_code, made.log.path.read_text())     # the person types it: it is never in the log
        self.assertEqual(calls[1][:3], ("mokutil", "--import", "/usr/lib/bluaos/drivers/keys/bluaos-drivers.der"))
        self.assertEqual(calls[1][3], "--hash-file")
        self.assertEqual(Path(calls[1][4]).read_text(), "$6$salt$hash\n")

    def test_when_mokutil_does_not_take_it_there_is_no_code_to_show(self):
        made, _ = self.make("uefi", "")
        made._request_key()
        self.assertEqual(made.key_code, "")


if __name__ == "__main__":
    unittest.main()

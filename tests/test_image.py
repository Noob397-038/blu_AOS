"""The installer image's own parts (image/): the start-up module that finds and checks the system, the
boot splash, the boot loader's configuration, the units and set-up of the machine, and the fallback
screen. The start-up module is run here for real, with stand-ins for the commands it calls."""

import configparser
import os
import re
import stat
import subprocess
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

import qt_support  # noqa: F401
from bluaos import fallback, i18n
from bluaos.installer import bootcfg

ROOT = Path(__file__).resolve().parents[1]
IMAGE = ROOT / "image"
MODULE = IMAGE / "root/usr/lib/dracut/modules.d/90bluaos"
SCREEN = IMAGE / "root/usr/lib/bluaos/screen"
SHELL_SCRIPTS = [*IMAGE.glob("*.sh"), *IMAGE.glob("drivers/*.sh"), SCREEN, *MODULE.glob("bluaos-*.sh"),
                 ROOT / "scripts/kiosk.sh", ROOT / "scripts/session.sh"]

# Each stand-in writes its name and arguments to $CALLS; a few do a little more (see live/disk set-ups).
STUB = """#!/bin/sh
echo "$(basename "$0") $*" >> "$CALLS"
case "$(basename "$0")" in
    blkid) [ "$1" = "-t" ] && exit 2; echo /dev/fake1 ;;
    losetup) echo /dev/loop9 ;;
    mount)
        for last; do :; done
        case "$*" in *"/dev/fake1 "*) mkdir -p "$last/bluaos"; for f in system.erofs system.verity; do : > "$last/bluaos/$f"; done
                                       echo cafe > "$last/bluaos/roothash" ;; esac
        [ -n "${FAIL_MOUNT-}" ] && case "$*" in *"$FAIL_MOUNT"*) exit 32 ;; esac ;;
    veritysetup) [ -n "${FAIL_VERITY-}" ] && exit 1 ;;
esac
exit 0
"""


def unit(path: Path) -> configparser.ConfigParser:
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    parser.optionxform = str
    parser.read_string(path.read_text())
    return parser


class ScriptsAreSoundTests(unittest.TestCase):
    def test_every_shell_script_parses(self):
        for script in SHELL_SCRIPTS:
            done = subprocess.run(["sh", "-n", str(script)], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, f"{script}: {done.stderr}")
        done = subprocess.run(["bash", "--noprofile", "--norc", "-n", str(MODULE / "module-setup.sh")],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_scripts_that_run_are_executable(self):
        for script in [*IMAGE.glob("*.sh"), SCREEN, *MODULE.glob("*.sh")]:
            self.assertTrue(script.stat().st_mode & stat.S_IXUSR, script)


class BuildVersionTests(unittest.TestCase):
    """The build reads its own number from its record, also when the record holds the Blu build inside."""

    def built_version(self, record: str) -> str:
        text = (IMAGE / "build.sh").read_text()
        function = re.search(r"^built_version\(\) \{.*?^\}", text, re.S | re.M).group(0)
        with tempfile.TemporaryDirectory() as out:
            Path(out, "version.json").write_text(record + "\n")
            done = subprocess.run(["sh", "-c", function + "\nbuilt_version"], env={**os.environ, "OUT": out},
                                  capture_output=True, text=True)
        return done.stdout.strip()

    def test_blu_inside_does_not_change_the_builds_number(self):
        record = ('{"version": "1.2.22.2", "channel": "Internal", "commit": "955ef77", "date": "2026-10-31", '
                  '"blu": {"version": "1.3.0.2", "commit": "6398a66"}}')
        self.assertEqual(self.built_version(record), "1.2.22.2")
        self.assertEqual(self.built_version('{"version": "1.1.20.0", "channel": "Internal", "commit": "edba974", '
                                            '"date": "2026-10-29"}'), "1.1.20.0")


class StartUpModuleTests(unittest.TestCase):
    """bluaos-lib.sh, run by sh with every command it calls replaced by a stand-in."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        bin_dir = self.base / "bin"
        bin_dir.mkdir()
        for name in ("blkid", "mount", "umount", "losetup", "veritysetup", "udevadm", "e2fsck", "plymouth", "sleep"):
            (bin_dir / name).write_text(STUB)
            (bin_dir / name).chmod(0o755)
        self.calls = self.base / "calls"
        self.newroot = self.base / "sysroot"
        (self.newroot / "etc").mkdir(parents=True)
        (self.newroot / "etc/fstab").write_text("/dev/mapper/bluaos-data /home/blu ext4 defaults 0 2\n")
        (self.newroot / "etc/crypttab").write_text("cryptswap /dev/disk/by-partlabel/bluaos-swap /dev/urandom swap\n")
        (self.newroot / "etc/machine-id").write_text("")
        self.env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "CALLS": str(self.calls), "BLUAOS_RUN": str(self.base / "run"),
                    "BLUAOS_DEV": str(self.base / "dev"), "BLUAOS_WAIT": "2", "BLUAOS_TEST": "1",
                    "BLUAOS_STOP_WAIT": "0", "ENV": "", "HOME": str(self.base)}

    def run_lib(self, call: str, **env) -> subprocess.CompletedProcess:
        script = f'. "{MODULE / "bluaos-lib.sh"}"; {call}'
        return subprocess.run(["sh", "-c", script], capture_output=True, text=True, env={**self.env, **env}, timeout=30)

    def called(self) -> list[str]:
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def test_the_pendrive_system_is_checked_and_layered_in_memory(self):
        done = self.run_lib(f'bluaos_live "{self.newroot}"')
        self.assertEqual(done.returncode, 0, done.stderr)
        calls = self.called()
        verity = next(c for c in calls if c.startswith("veritysetup"))
        self.assertEqual(verity, "veritysetup open /dev/loop9 bluaos-live /dev/loop9 cafe")
        overlay = next(c for c in calls if "-t overlay" in c)
        self.assertTrue(overlay.endswith(str(self.newroot)), overlay)
        self.assertLess(calls.index(verity), calls.index(overlay))
        self.assertIn(f"-t erofs -o ro {self.base}/dev/mapper/bluaos-live", next(c for c in calls if "-t erofs" in c))
        # the installer's own session touches no disk by itself
        self.assertNotIn("bluaos-data", (self.newroot / "etc/fstab").read_text())
        self.assertEqual((self.newroot / "etc/crypttab").read_text(), "")
        # a restart that cannot finish once the pendrive is out is forced soon (reboot.target's own action)
        for target in ("reboot", "poweroff"):
            dropin = (self.newroot / f"etc/systemd/system/{target}.target.d/bluaos-live.conf").read_text()
            self.assertIn("JobTimeoutSec=45s", dropin)
            self.assertIn(f"JobTimeoutAction={target}-immediate", dropin)
        self.assertRegex((self.newroot / "etc/machine-id").read_text(), r"^[0-9a-f]{32}\n$")
        self.assertEqual((self.base / "run/medium-device").read_text().strip(), "/dev/fake1")

    def test_a_damaged_pendrive_says_so_on_the_screen(self):
        done = self.run_lib(f'bluaos_live "{self.newroot}"', FAIL_VERITY="1")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("plymouth display-message --text=bluaos:medium-damaged", self.called())
        self.assertFalse([c for c in self.called() if "-t overlay" in c])

    def test_no_pendrive_keeps_looking_and_says_so(self):
        (self.base / "bin/blkid").write_text(f'#!/bin/sh\necho "blkid $*" >> "{self.calls}"\nexit 2\n')
        done = self.run_lib(f'bluaos_live "{self.newroot}"', BLUAOS_WAIT="25")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("plymouth display-message --text=bluaos:medium-missing", self.called())

    def test_no_pendrive_asks_for_another_port_and_never_waits_for_ever(self):
        # Setup 02: on one USB port Linux never saw the pendrive, and the start-up waited with no limit.
        (self.base / "bin/blkid").write_text(f'#!/bin/sh\necho "blkid $*" >> "{self.calls}"\nexit 2\n')
        done = self.run_lib(f'bluaos_live "{self.newroot}"', BLUAOS_WAIT="1000", BLUAOS_PORT_AFTER="30",
                            BLUAOS_GIVE_UP="40")
        self.assertNotEqual(done.returncode, 0)
        said = [c for c in self.called() if c.startswith("plymouth display-message")]
        self.assertEqual(said, ["plymouth display-message --text=bluaos:medium-missing",
                                "plymouth display-message --text=bluaos:medium-port",
                                "plymouth display-message --text=bluaos:medium-gone"])
        self.assertIn("no pendrive after 30s", (self.base / "run/boot.log").read_text())

    def test_a_pendrive_moved_to_another_port_is_found(self):
        # blkid finds nothing for the first 35 tries, then the pendrive (moved) is there.
        counter = self.base / "tries"
        (self.base / "bin/blkid").write_text(
            f'#!/bin/sh\necho "blkid $*" >> "{self.calls}"\nn=$(cat "{counter}" 2>/dev/null || echo 0)\n'
            f'echo $((n + 1)) > "{counter}"\n[ "$n" -lt 70 ] && exit 2\n[ "$1" = "-t" ] && exit 2\necho /dev/fake1\n')
        done = self.run_lib(f'bluaos_live "{self.newroot}"', BLUAOS_WAIT="1000", BLUAOS_PORT_AFTER="30",
                            BLUAOS_GIVE_UP="300")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("plymouth display-message --text=bluaos:medium-port", self.called())
        self.assertNotIn("plymouth display-message --text=bluaos:medium-gone", self.called())
        self.assertIn("pendrive found after", (self.base / "run/boot.log").read_text())

    def disk_parts(self) -> None:
        """This installation's own parts, as 61-bluaos-own-disk.rules links them (never another disk's)."""
        labels = self.base / "dev/disk/bluaos"
        labels.mkdir(parents=True)
        for name in ("system-a", "hash-a", "state"):
            (labels / name).write_text("")

    def test_an_installed_machine_checks_its_copy_and_keeps_etc_and_var_on_state(self):
        self.disk_parts()
        done = self.run_lib(f'bluaos_disk "{self.newroot}" a 0123abcd')
        self.assertEqual(done.returncode, 0, done.stderr)
        calls = self.called()
        labels = f"{self.base}/dev/disk/bluaos"
        self.assertIn(f"veritysetup open {labels}/system-a bluaos-root {labels}/hash-a 0123abcd", calls)
        self.assertIn(f"mount -t erofs -o ro {self.base}/dev/mapper/bluaos-root {self.newroot}", calls)
        self.assertIn(f"mount -t ext4 -o nosuid,nodev {labels}/state {self.newroot}/state", calls)
        for folder in ("etc", "var"):
            wanted = (f"mount -t overlay -o lowerdir={self.newroot}/{folder},upperdir={self.newroot}/state/{folder}/upper,"
                      f"workdir={self.newroot}/state/{folder}/work bluaos-{folder} {self.newroot}/{folder}")
            self.assertIn(wanted, calls)
        self.assertRegex((self.newroot / "etc/machine-id").read_text(), r"^[0-9a-f]{32}\n$")

    def test_a_machine_keeps_its_identity(self):
        self.disk_parts()
        (self.newroot / "etc/machine-id").write_text("0" * 32 + "\n")
        self.run_lib(f'bluaos_disk "{self.newroot}" a 0123abcd')
        self.assertEqual((self.newroot / "etc/machine-id").read_text(), "0" * 32 + "\n")

    def test_a_damaged_copy_or_no_root_hash_is_said_never_a_console(self):
        self.disk_parts()
        done = self.run_lib(f'bluaos_disk "{self.newroot}" a 0123abcd', FAIL_VERITY="1")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("plymouth display-message --text=bluaos:system-damaged", self.called())
        self.calls.unlink()
        self.run_lib(f'bluaos_disk "{self.newroot}" a ""')
        self.assertIn("plymouth display-message --text=bluaos:system-damaged", self.called())
        self.calls.unlink()
        self.run_lib(f'bluaos_disk "{self.newroot}" c 0123abcd')
        self.assertIn("plymouth display-message --text=bluaos:system-damaged", self.called())

    def test_a_missing_disk_or_state_is_said(self):
        done = self.run_lib(f'bluaos_disk "{self.newroot}" a 0123abcd')
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("plymouth display-message --text=bluaos:disk-missing", self.called())
        self.disk_parts()
        self.calls.unlink()
        self.run_lib(f'bluaos_disk "{self.newroot}" a 0123abcd', FAIL_MOUNT="disk/bluaos/state")
        self.assertIn("plymouth display-message --text=bluaos:state-damaged", self.called())

    def test_the_module_claims_its_root_and_installs_what_it_calls(self):
        setup = (MODULE / "module-setup.sh").read_text()
        for tool in ("veritysetup", "blkid", "losetup", "mount", "e2fsck", "udevadm", "od"):
            self.assertIn(tool, setup)
        for module in ("erofs", "overlay", "dm-verity", "iso9660", "vfat", "usb_storage", "nvme", "ahci", "uas"):
            self.assertIn(module, setup)
        self.assertIn("live|disk)", (MODULE / "bluaos-cmdline.sh").read_text())
        self.assertIn("getarg bluaos.root=", (MODULE / "bluaos-cmdline.sh").read_text())
        self.assertIn("rootok=1", (MODULE / "bluaos-cmdline.sh").read_text())


class OwnDiskTests(unittest.TestCase):
    """61-bluaos-own-disk.rules and its helper: /dev/disk/bluaos/<part> only for this installation's own disk."""

    HELPER = IMAGE / "root/usr/lib/bluaos/own-disk"
    RULES = IMAGE / "root/usr/lib/udev/rules.d/61-bluaos-own-disk.rules"
    OWN = "0d15c0de-1111-2222-3333-444455556666"

    def ask(self, cmdline: str, *argv: str) -> subprocess.CompletedProcess:
        with tempfile.NamedTemporaryFile("w", suffix=".cmdline", delete=False) as line:
            line.write(cmdline + "\n")
        self.addCleanup(os.unlink, line.name)
        return subprocess.run(["sh", str(self.HELPER), *argv], capture_output=True, text=True, timeout=10,
                              env={"PATH": os.environ["PATH"], "CMDLINE": line.name})

    def test_only_the_own_disks_parts_and_the_own_volume_groups_volumes_are_linked(self):
        line = f"root=off bluaos.root=disk bluaos.disk={self.OWN} bluaos.vg=bluaos_0a1b2c3d quiet"
        mine = self.ask(line, "part", self.OWN, "bluaos-state")
        self.assertEqual((mine.returncode, mine.stdout), (0, "disk/bluaos/state\n"))
        self.assertEqual(self.ask(line, "part", self.OWN.upper(), "bluaos-system-a").stdout, "disk/bluaos/system-a\n")
        self.assertNotEqual(self.ask(line, "part", "5ace0000-0000-0000-0000-000000000000", "bluaos-state").returncode, 0)
        self.assertNotEqual(self.ask(line, "part", self.OWN, "Files").returncode, 0)
        self.assertEqual(self.ask(line, "volume", "bluaos_0a1b2c3d", "data").stdout, "disk/bluaos/data\n")
        self.assertNotEqual(self.ask(line, "volume", "bluaos_99999999", "data").returncode, 0)     # another disk's Home
        self.assertNotEqual(self.ask(line, "volume", "bluaos_0a1b2c3d", "spare").returncode, 0)

    def test_without_a_disk_identity_any_blu_aos_is_taken_as_before(self):
        line = "root=off bluaos.root=disk bluaos.disk= bluaos.vg= quiet"     # an installation from before, or no disk.cfg
        self.assertEqual(self.ask(line, "part", "5ace0000-0000-0000-0000-000000000000", "bluaos-state").stdout,
                         "disk/bluaos/state\n")
        self.assertEqual(self.ask(line, "volume", "bluaos", "models").stdout, "disk/bluaos/models\n")
        self.assertNotEqual(self.ask(line, "volume", "bluaos_0a1b2c3d", "models").returncode, 0)

    def test_the_rule_runs_after_the_partitions_are_named_and_goes_into_the_start_up_system(self):
        rules = self.RULES.read_text()
        self.assertIn('PROGRAM=="/usr/lib/bluaos/own-disk part $env{ID_PART_TABLE_UUID} $env{ID_PART_ENTRY_NAME}"', rules)
        self.assertIn('PROGRAM=="/usr/lib/bluaos/own-disk volume $env{DM_VG_NAME} $env{DM_LV_NAME}"', rules)
        self.assertEqual(rules.count('SYMLINK+="%c"'), 2)
        self.assertGreater(self.RULES.name, "60-persistent-storage.rules")
        self.assertTrue(self.HELPER.stat().st_mode & stat.S_IXUSR)
        setup = (MODULE / "module-setup.sh").read_text()
        self.assertIn("inst_rules 61-bluaos-own-disk.rules", setup)
        self.assertIn("inst_simple /usr/lib/bluaos/own-disk", setup)
        self.assertNotIn("by-partlabel", (MODULE / "bluaos-lib.sh").read_text())


class MessagesTests(unittest.TestCase):
    def codes(self) -> set[str]:
        used = set()
        for path in (MODULE / "bluaos-lib.sh", SCREEN):
            text = path.read_text()
            used |= set(re.findall(r"bluaos_(?:say|stop) ([a-z-]+)", text))
            used |= set(re.findall(r"\bsay ([a-z-]+)$", text, re.M))
        return used

    def test_every_message_the_machine_can_show_exists_in_both_languages(self):
        codes = self.codes()
        self.assertTrue({"medium-missing", "medium-port", "medium-gone", "medium-damaged", "system-damaged", "disk-missing", "state-damaged",
                         "data-missing", "display", "restarting"} <= codes, codes)
        for code in codes:
            for language in ("en", "bn"):
                self.assertTrue(i18n.STRINGS[f"boot.message.{code}"][language])

    def test_the_pictures_are_drawn_for_every_message_and_the_splash(self):
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run(["python3", str(IMAGE / "render.py"), folder], capture_output=True, text=True,
                                  env={**os.environ, "QT_QPA_PLATFORM": "offscreen"}, timeout=120)
            self.assertEqual(done.returncode, 0, done.stderr)
            drawn = {p.name for p in Path(folder, "plymouth").iterdir()}
            script = (IMAGE / "plymouth/bluaos.script").read_text()
            for name in re.findall(r'Image\("([a-z.]+)"\)', script):
                self.assertIn(name, drawn)
            for code in self.codes():
                self.assertIn(f"msg-{code}.png", drawn)
            self.assertTrue(Path(folder, "grub/sky.png").stat().st_size > 1000)

    def test_the_splash_holds_where_the_shell_carries_on(self):
        script = (IMAGE / "plymouth/bluaos.script").read_text()
        self.assertIn("HOLD = 1.5;", script)
        self.assertIn("BLUAOS_BOOT_FROM=1.5", (ROOT / "scripts/session.sh").read_text())
        self.assertIn('if (mode == "shutdown" || mode == "reboot")', script)

    def test_the_held_picture_goes_once_the_shell_is_up(self):
        with tempfile.TemporaryDirectory() as folder:
            mark = Path(folder) / "shown"
            with unittest.mock.patch.dict(os.environ, {"BLUAOS_SHOWN_MARK": str(mark)}):
                fallback.mark_shown()
                self.assertTrue(mark.exists())
                started = time.monotonic()
                fallback.hold(10)
                self.assertLess(time.monotonic() - started, 5)
        session = (ROOT / "scripts/session.sh").read_text()
        self.assertIn("python3 -m bluaos.fallback hold 120", session)
        self.assertLess(session.index("xrandr --auto"), session.index("python3 -m bluaos.fallback hold"))
        self.assertIn("fallback.mark_shown", (ROOT / "bluaos/__main__.py").read_text())
        self.assertIn("fallback.mark_shown", (ROOT / "bluaos/installer/__main__.py").read_text())

    def test_the_fallback_screen(self):
        self.assertTrue(fallback.known("restarting"))
        self.assertFalse(fallback.known("logs"))
        self.assertFalse(fallback.known("nonsense"))
        screen = fallback.FallbackScreen("display")
        lines = [text for text, _, _ in screen.lines()]
        self.assertEqual(lines[0], i18n.tr("boot.message.display", "en"))
        self.assertEqual(lines[1], i18n.tr("boot.message.display", "bn"))
        self.assertIn("Collect logs", lines[2])
        screen.resize(800, 450)
        self.assertFalse(screen.grab().isNull())


class BootLoaderTests(unittest.TestCase):
    def test_the_pendrive_starts_the_installer_quietly_with_a_way_to_basic_graphics(self):
        text = (IMAGE / "grub/pendrive.cfg").read_text()
        self.assertIn("linux /bluaos/vmlinuz root=off bluaos.root=live bluaos.mode=install $bluaos_quiet", text)
        self.assertIn("initrd /bluaos/initrd", text)
        self.assertIn("nomodeset", text)
        self.assertIn("timeout_style=hidden", text)
        self.assertIn("background_image /boot/grub/bluaos/sky.png", text)
        self.assertNotIn("ubuntu", text.lower())
        iso = (IMAGE / "iso.sh").read_text()
        self.assertIn('cp "$HERE/grub/pendrive.cfg" "$TREE/boot/grub/grub.cfg"', iso)
        self.assertIn("-V BLUAOS", iso)
        self.assertIn('BLUAOS_LABEL=BLUAOS', (MODULE / "bluaos-lib.sh").read_text())
        self.assertIn("BLUAOS_LOGS", iso)

    def test_nothing_is_asked_of_grub_that_secure_boot_refuses(self):
        for text in ((IMAGE / "grub/pendrive.cfg").read_text(), bootcfg.main_cfg()):
            self.assertIn('if [ "$grub_platform" = "pc" ]; then insmod all_video; else insmod efi_gop; fi', text)
            # Secure Boot on: no font from disk, and the menu on the computer's own text screen (setup 02: GRUB's
            # built-in font drew its frame and arrows as empty boxes)
            self.assertIn("terminal_output console", text)
            self.assertIn("    loadfont /boot/grub/fonts/unicode.pf2\n", text)
            self.assertNotIn("\ninsmod all_video", text)
            self.assertNotIn("\nloadfont", text)
            self.assertNotIn("\nterminal_output gfxterm", text)
            self.assertIn("    background_image /boot/grub/bluaos/sky.png\n    clear", text)   # or the sky is never painted
        redirect = (IMAGE / "grub/efi-partition.cfg").read_text()
        self.assertIn("search --no-floppy --file --set=root /.disk/info", redirect)
        self.assertIn('"$HERE/grub/efi-partition.cfg" ::/boot/grub/grub.cfg', (IMAGE / "iso.sh").read_text())

    def test_the_sessions_are_switched_on_or_the_build_stops(self):
        configure = (IMAGE / "configure.sh").read_text()
        self.assertIn("systemctl enable bluaos.service bluaos-installer.service bluaos-drivers.service bluaos-clock.service "
                      "bluaos-clock.path \\\n    bluaos-update.path bluaos-update-commit.service bluaos-apps.path\n", configure)
        self.assertIn("is not switched on", configure)
        for wants in ("multi-user.target.wants/bluaos-drivers.service", "sysinit.target.wants/nftables.service",
                      "paths.target.wants/bluaos-update.path", "multi-user.target.wants/bluaos-update-commit.service",
                      "paths.target.wants/bluaos-apps.path", "multi-user.target.wants/ModemManager.service",
                      "multi-user.target.wants/tlp.service", "multi-user.target.wants/thermald.service"):
            self.assertIn(wants, configure)

    def test_both_ways_of_starting_and_secure_boot(self):
        iso = (IMAGE / "iso.sh").read_text()
        self.assertIn("-b /boot/grub/i386-pc/eltorito.img", iso)        # BIOS
        self.assertIn("-e '--interval:appended_partition_2:all::'", iso)  # UEFI
        for name in ("bootx64.efi", "grubx64.efi", "mmx64.efi"):         # Ubuntu's signed shim and GRUB, as they are
            self.assertIn(name, iso)
        self.assertIn('python3 "$HERE/pendrive-layout.py" "$ISO.new"', iso)   # one MBR, every firmware reads it
        self.assertIn('mkfs.vfat -F 16 -s 2 -C -n BLUAOS_EFI', iso)       # not FAT12 at the edge of FAT16


def load_layout():
    import importlib.util
    spec = importlib.util.spec_from_file_location("pendrive_layout", IMAGE / "pendrive-layout.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PendriveForEveryFirmwareTests(unittest.TestCase):
    """image/pendrive-layout.py on small images laid out as xorriso lays out the pendrive since 1.1.9.0: an MBR and
    nothing else (entry 1 active, type 0x00, over the ISO 9660 image; 0xEF, the EFI system partition; 0x0E, BLUAOS_LOGS),
    and on the ways 1.1.8.0's and other layouts differ from it."""

    SECTORS = 4096
    ISO, ESP, LOGS = (0, 1024), (1024, 512), (1536, 2048)     # (first LBA, sectors)

    def setUp(self):
        self.layout = load_layout()
        self.path = Path(tempfile.mkdtemp()) / "bluaos.iso"

    def make(self, entries=None, gpt=False, esp_label="BLUAOS_EFI", logs=True, boot_code=True):
        import struct
        image = bytearray(self.SECTORS * 512)
        if boot_code:
            image[0:440] = bytes(range(256)) + bytes(184)                           # GRUB's boot code
        if entries is None:
            entries = [(0x80, 0x00, *self.ISO), (0x00, 0xEF, *self.ESP), (0x00, 0x0E, *self.LOGS)]
        for i, (flag, kind, first, count) in enumerate(entries):
            image[446 + 16 * i:462 + 16 * i] = bytes((flag, 0, 2, 0, kind, 0xFE, 0xFF, 0xFF)) + struct.pack("<II", first, count)
        image[510:512] = b"\x55\xaa"
        volume = 16 * 2048
        image[volume:volume + 6] = b"\x01CD001"
        image[volume + 80:volume + 84] = struct.pack("<I", self.ISO[1] // 4)          # in 2048-byte blocks
        if gpt:
            image[512:520] = b"EFI PART"

        def fat16(lba, label):
            at = lba * 512
            image[at + 43:at + 54] = label.ljust(11).encode()
            image[at + 54:at + 62] = b"FAT16   "
            image[at + 510:at + 512] = b"\x55\xaa"
        fat16(self.ESP[0], esp_label)
        if logs:
            fat16(self.LOGS[0], "BLUAOS_LOGS")
        self.path.write_bytes(bytes(image))

    def problems(self) -> list[str]:
        return self.layout.check(str(self.path))

    def test_the_mbr_only_layout_every_firmware_reads_alike(self):
        self.make()
        self.assertEqual(self.problems(), [])
        done = subprocess.run(["python3", str(IMAGE / "pendrive-layout.py"), str(self.path)], capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stderr), (0, ""))

    def test_1_1_8_0s_hybrid_mbr_and_any_gpt_are_refused(self):
        hybrid = [(0x00, 0xEE, 1, 63), (0x80, 0x00, 0, 1), (0x00, 0xEF, *self.ESP), (0x00, 0x0E, *self.LOGS)]
        self.make(hybrid, gpt=True)
        found = " ".join(self.problems())
        for words in ("0xEE entry", "GPT header", "not exactly one active entry"):
            self.assertIn(words, found)
        self.make(gpt=True)
        self.assertEqual(self.problems(), ["a GPT header is there (LBA 1 or the last LBA)"])

    def test_bios_needs_its_boot_code_and_one_active_entry_over_the_image(self):
        self.make(boot_code=False)
        self.assertIn("no boot code", " ".join(self.problems()))
        self.make([(0x00, 0x00, *self.ISO), (0x00, 0xEF, *self.ESP), (0x00, 0x0E, *self.LOGS)])
        self.assertIn("not exactly one active entry", " ".join(self.problems()))
        self.make([(0x80, 0x00, 64, 960), (0x00, 0xEF, *self.ESP), (0x00, 0x0E, *self.LOGS)])
        self.assertIn("not type 0x00 from LBA 0", " ".join(self.problems()))
        self.make([(0x80, 0x83, *self.ISO), (0x00, 0xEF, *self.ESP), (0x00, 0x0E, *self.LOGS)])
        self.assertIn("not type 0x00 from LBA 0", " ".join(self.problems()))
        self.make([(0x80, 0x00, 0, 512), (0x00, 0xEF, *self.ESP), (0x00, 0x0E, *self.LOGS)])
        self.assertIn("the ISO 9660 image is 1024", " ".join(self.problems()))

    def test_the_efi_system_partition_and_the_logs_must_be_where_the_mbr_says(self):
        self.make(esp_label="NO NAME")
        self.assertIn("not FAT16 BLUAOS_EFI", " ".join(self.problems()))
        self.make(logs=False)
        self.assertIn("BLUAOS_LOGS", " ".join(self.problems()))
        self.make([(0x80, 0x00, *self.ISO), (0x00, 0x0E, *self.LOGS)])
        self.assertIn("not one EFI system partition entry", " ".join(self.problems()))

    def test_entries_that_overlap_or_run_past_the_end_are_refused_as_uefi_firmware_refuses_them(self):
        self.make([(0x80, 0x00, *self.ISO), (0x00, 0xEF, *self.ESP), (0x00, 0x0E, 1400, 2048)])
        self.assertIn("overlap", " ".join(self.problems()))
        self.make([(0x80, 0x00, *self.ISO), (0x00, 0xEF, *self.ESP), (0x00, 0x0E, 1536, 8192)])
        self.assertIn("past the image's end", " ".join(self.problems()))

    def test_iso_sh_makes_the_mbr_only_layout_checks_it_and_the_hybrid_is_gone(self):
        iso = (IMAGE / "iso.sh").read_text()
        for option in ("-append_partition 2 0xef", "-append_partition 3 0x0e", "-iso_mbr_part_type 0x00",
                       "--mbr-force-bootable", "-partition_offset 0", "--grub2-mbr"):
            self.assertIn(option, iso)
        for gone in ("-appended_part_as_gpt", "--protective-msdos-label", "hybrid-mbr.py", "28732ac11ff8d211"):
            self.assertNotIn(gone, iso)
        self.assertIn('python3 "$HERE/pendrive-layout.py" "$ISO.new" || fail', iso)
        self.assertIn("::/EFI/boot/bootx64.efi", iso)                      # what the firmware starts, in the finished image
        self.assertFalse((IMAGE / "hybrid-mbr.py").exists())


class WhatAPcNeedsTests(unittest.TestCase):
    """What a real PC needs beyond the shell: a firewall, mobile data, power saving, every script's fonts."""

    def test_nothing_from_outside_may_open_a_connection(self):
        rules = (IMAGE / "root/etc/nftables.conf").read_text()
        self.assertIn("flush ruleset", rules)
        self.assertIn("type filter hook input priority filter; policy drop;", rules)
        self.assertIn("type filter hook forward priority filter; policy drop;", rules)
        self.assertIn("ct state established,related accept", rules)
        self.assertIn('iif "lo" accept', rules)
        self.assertIn("udp sport 67 udp dport 68 accept", rules)                      # an address from DHCP
        self.assertIn("nd-neighbor-solicit", rules)                                    # IPv6 works
        accepted = [line.strip() for line in rules.splitlines() if line.strip().endswith("accept")]
        self.assertFalse([line for line in accepted if "dport" in line and "68" not in line and "546" not in line],
                         "a port open to the outside")

    def test_mobile_data_connects_with_the_sims_operators_settings(self):
        profile = configparser.ConfigParser(interpolation=None)
        profile.read(IMAGE / "root/usr/lib/NetworkManager/system-connections/bluaos-mobile.nmconnection")
        self.assertEqual(profile["connection"]["type"], "gsm")
        self.assertEqual(profile["connection"]["autoconnect"], "true")
        self.assertNotIn("interface-name", profile["connection"])                      # any modem
        self.assertEqual(profile["gsm"]["auto-config"], "true")                         # APN from the provider list
        self.assertEqual(profile["gsm"]["home-only"], "true")                           # no roaming unless switched on
        self.assertIn("chmod 600 /usr/lib/NetworkManager/system-connections/*.nmconnection", (IMAGE / "configure.sh").read_text())

    def test_on_battery_power_is_saved_but_connections_stay_awake(self):
        tlp = (IMAGE / "root/etc/tlp.d/50-bluaos.conf").read_text()
        for setting in ("USB_EXCLUDE_WWAN=1", "USB_EXCLUDE_PHONE=1", "USB_EXCLUDE_BTUSB=1"):
            self.assertIn(setting, tlp)

    def test_the_image_has_what_a_pc_needs(self):
        build = (IMAGE / "build.sh").read_text()
        for package in ("thermald", "tlp", "nftables", "modemmanager", "mobile-broadband-provider-info",
                        "usb-modeswitch", "usb-modeswitch-data", "usbmuxd", "usb.ids", "fonts-noto-core",
                        "fonts-noto-color-emoji"):
            self.assertRegex(build, rf"\b{re.escape(package)}\b", package)
        self.assertNotIn("power-profiles-daemon", build)                                # TLP does it; they fight
        self.assertIn('STAGES="tools base packages drivers blu config boot system iso update"', build)


class VirtualMachineTests(unittest.TestCase):
    def test_bluvm_needs_nothing_installed_by_hand_and_starts_a_blank_disk(self):
        script = (ROOT / "scripts/vm.sh").read_text()
        done = subprocess.run(["sh", "-n", str(ROOT / "scripts/vm.sh")], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('PACKAGES="cage qemu-system-x86 qemu-system-gui ovmf seabios"', script)
        self.assertIn("sudo apt-get install -y --no-install-recommends", script)
        self.assertIn('truncate -s 256G "$DIR/disk.img"', script)
        self.assertIn("OVMF_VARS_4M.ms.fd", script)                       # Secure Boot on
        self.assertIn("exec cage --", script)
        self.assertNotIn("-vnc", script)
        self.assertNotIn("/", "bluvm")                                    # what is typed has no slash in it


class MachineSetUpTests(unittest.TestCase):
    def test_the_shell_and_the_installer_never_run_on_the_same_start(self):
        shell = unit(IMAGE / "root/etc/systemd/system/bluaos.service")
        installer = unit(IMAGE / "root/etc/systemd/system/bluaos-installer.service")
        self.assertEqual(shell["Unit"]["ConditionKernelCommandLine"], "!bluaos.mode=install")
        self.assertEqual(installer["Unit"]["ConditionKernelCommandLine"], "bluaos.mode=install")
        self.assertEqual(shell["Service"]["User"], "blu")
        self.assertEqual(installer["Service"]["User"], "root")
        for service in (shell, installer):
            self.assertIn("plymouth-quit.service", service["Unit"]["Conflicts"])
            self.assertEqual(service["Service"]["Restart"], "always")
        self.assertIn("kiosk.sh --installer", installer["Service"]["ExecStart"])
        self.assertNotIn("--dev", (IMAGE / "root/etc/systemd/system/bluaos.service").read_text())

    def test_no_console_no_terminal_no_login_anywhere(self):
        configure = (IMAGE / "configure.sh").read_text()
        for masked in ("getty@.service", "autovt@.service", "serial-getty@.service", "emergency.service",
                       "rescue.service", "debug-shell.service"):
            self.assertIn(masked, configure)
        self.assertIn("/usr/lib/bluaos/no-terminal", configure)
        self.assertIn("passwd --lock root", configure)
        logind = (IMAGE / "root/etc/systemd/logind.conf.d/50-bluaos.conf").read_text()
        self.assertIn("NAutoVTs=0", logind)
        self.assertIn("CrashShell=no", (IMAGE / "root/etc/systemd/system.conf.d/50-bluaos.conf").read_text())
        self.assertIn("kernel.printk = 0", (IMAGE / "root/etc/sysctl.d/99-bluaos-console.conf").read_text())

    def test_nothing_laid_in_from_the_repository_is_writable_by_anyone_but_root(self):
        # 1.1.8.0's image had /, /etc and /usr at 0775 and its own files at 0664: the repository's modes, carried in by cp -a.
        configure = (IMAGE / "configure.sh").read_text()
        laid_in = configure.index('cp -a "$IMAGE/root/." /')
        self.assertLess(laid_in, configure.index("chmod go-w /\n"))
        self.assertIn('chmod go-w "/${path#./}"', configure)
        self.assertIn("find . -mindepth 1 \\( -type d -o -type f \\) -print", configure)
        self.assertFalse([p for p in (IMAGE / "root").rglob("*") if " " in p.name])     # the loop reads one path a line

    def test_the_blu_account_has_a_fixed_number(self):
        configure = (IMAGE / "configure.sh").read_text()
        self.assertIn("useradd --uid 1000 --gid 1000", configure)
        self.assertIn("--shell /usr/sbin/nologin", configure)

    def test_the_system_names_itself_blu_aos(self):
        configure = (IMAGE / "configure.sh").read_text()
        self.assertIn('PRETTY_NAME="Blu AOS"', configure)
        self.assertIn("Theme=bluaos", configure)
        self.assertIn("rm -rf /usr/share/plymouth/themes/ubuntu-text", configure)

    def test_nothing_of_development_goes_into_the_image(self):
        build = (IMAGE / "build.sh").read_text()
        self.assertIn("tar --exclude=__pycache__ --exclude='*.pyc' -cf - bluaos screens scripts install sdk README.md NOTICE.md", build)
        self.assertNotIn(" tests", build.split("tar --exclude")[1].split("\n")[0])

    def test_the_image_has_every_package_the_install_script_asks_for(self):
        install = (ROOT / "scripts/install.sh").read_text()
        build = (IMAGE / "build.sh").read_text()
        wanted = set()
        for name in ("PACKAGES_SCREEN", "PACKAGES_SHELL", "PACKAGES_MEDIA", "PACKAGES_MACHINE", "PACKAGES_NETWORK"):
            wanted |= set(re.search(rf'^{name}="([^"]*)"', install, re.M).group(1).split())
        for package in wanted:
            self.assertRegex(build, rf"\b{re.escape(package)}\b", package)

    def test_disks_parts_are_attached_but_the_pendrive_session_attaches_none(self):
        fstab = (IMAGE / "root/etc/fstab").read_text()
        self.assertIn("/dev/disk/bluaos/data     /home/blu", fstab)
        self.assertIn("/dev/disk/bluaos/models   /var/lib/bluaos/models", fstab)
        self.assertIn("cryptswap  /dev/disk/bluaos/swap ", (IMAGE / "root/etc/crypttab").read_text())
        self.assertIn("nosuid,nodev,noexec,nofail", fstab)
        self.assertIn("/var/lib/bluaos/models  ext4   ro,", fstab)
        self.assertIn("printf '# The Blu AOS installer: nothing of the disk is mounted.", (MODULE / "bluaos-lib.sh").read_text())

    def test_the_screens_failure_codes_agree(self):
        kiosk = (ROOT / "scripts/kiosk.sh").read_text()
        session = (ROOT / "scripts/session.sh").read_text()
        screen = SCREEN.read_text()
        self.assertIn("DISPLAY_FAILED=3", kiosk)
        self.assertIn("SHELL_FAILED=4", session)
        self.assertIn("DISPLAY_FAILED=3", screen)
        self.assertIn("SHELL_FAILED=4", screen)
        self.assertIn("/run/bluaos/safe-graphics", kiosk)
        self.assertIn('touch "$RUN/safe-graphics"', screen)
        self.assertIn("-config bluaos-safe.conf", kiosk)
        self.assertTrue((IMAGE / "root/etc/X11/bluaos-safe.conf").is_file())

    def test_the_installed_disk_starts_as_quietly_as_the_pendrive(self):
        self.assertIn("rd.shell=0", bootcfg.QUIET)
        self.assertIn("splash", bootcfg.QUIET)



class UpdateImageTests(unittest.TestCase):
    """What updates need in the image: the two units, on; the folders; the key's public half and never its private
    one; the package made at the end of a build, only where the key is."""

    def test_the_update_units_run_on_an_installed_disk_only(self):
        units = IMAGE / "root/etc/systemd/system"
        path = (units / "bluaos-update.path").read_text()
        self.assertIn("PathChanged=/var/lib/bluaos/update/request.json", path)
        for name in ("bluaos-update.service", "bluaos-update-commit.service"):
            unit = (units / name).read_text()
            self.assertIn("ConditionKernelCommandLine=bluaos.root=disk", unit, name)     # never on the pendrive
            self.assertIn("ExecStart=/usr/bin/python3 -m bluaos.update ", unit, name)
            self.assertIn("NoNewPrivileges=yes", unit, name)
        self.assertIn("Type=exec", (units / "bluaos-update-commit.service").read_text())  # it waits; the start does not

    def test_the_folders_the_shell_and_the_updater_share_and_do_not(self):
        tmpfiles = (IMAGE / "root/etc/tmpfiles.d/bluaos.conf").read_text()
        for line in ("d /var/lib/bluaos/update        0755 blu  blu  -", "d /var/lib/bluaos/update-state  0700 root root -",
                     "d /run/bluaos/update            0755 root root -", "d /run/bluaos/session           0755 blu  blu  -"):
            self.assertIn(line, tmpfiles)
        configure = (IMAGE / "configure.sh").read_text()
        self.assertIn("install -d -m 755 -o blu -g blu /var/lib/bluaos/update\n", configure)
        self.assertIn("install -d -m 700 -o root -g root /var/lib/bluaos/update-state\n", configure)

    def test_signatures_are_checked_with_what_the_image_has(self):
        build = (IMAGE / "build.sh").read_text()
        self.assertRegex(build, r"ADD_SHELL=\"[^\"]*\bpython3-cryptography\b")
        self.assertRegex((ROOT / "scripts/install.sh").read_text(), r'PACKAGES_SHELL="[^"]*\bpython3-cryptography\b')
        self.assertTrue((ROOT / "bluaos/data/update-key.pub").read_text().startswith("-----BEGIN PUBLIC KEY-----"))

    def test_apps_find_lxml_and_pillow_in_the_system(self):
        build, install = (IMAGE / "build.sh").read_text(), (ROOT / "scripts/install.sh").read_text()
        for package in ("python3-lxml", "python3-pil", "poppler-utils"):
            self.assertRegex(build, rf'ADD_APPS="[^"]*\b{package}\b')
            self.assertRegex(install, rf'PACKAGES_APPS="[^"]*\b{package}\b')
        self.assertIn("$ADD_BLU $ADD_APPS)", build)

    def test_the_package_is_made_at_the_end_of_a_build_only_where_the_key_is(self):
        build = (IMAGE / "build.sh").read_text()
        self.assertIn('STAGES="tools base packages drivers blu config boot system iso update"', build)
        stage = build.split("stage_update() {")[1].split("\n}\n")[0]
        self.assertIn("key=$(update_key)", stage)
        self.assertIn("keys/update-signing.pem", build.split("update_key() {")[1].split("}")[0])
        self.assertIn('if [ ! -f "$key" ]; then', stage)          # elsewhere: no key, no package, the build goes on
        self.assertIn("update-package.py", stage)
        self.assertNotIn("keys", (IMAGE / "build.sh").read_text().split("tar --exclude")[1].split("\n")[0])


    def test_a_build_signed_with_a_test_key_carries_that_key_and_says_so(self):
        """blu2's builds (Siam, 4 Nov 2026): signed with its own TEST key, whose public half the image then carries."""
        import os, shutil, subprocess, tempfile
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        folder = Path(tempfile.mkdtemp(prefix="bluaos-testkey-"))
        self.addCleanup(shutil.rmtree, folder, True)
        test = folder / "test.pem"
        test.write_bytes(Ed25519PrivateKey.generate().private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        build = (IMAGE / "build.sh").read_text()
        functions = build[build.index("update_key() {"):build.index("# The build's own number")]
        script = f"REPO={ROOT}\n{functions}key_kind\n"
        def kind(key):
            done = subprocess.run(["sh", "-c", script], capture_output=True, text=True, env={**os.environ, "BLUAOS_UPDATE_KEY": str(key)})
            return done.stdout.strip()
        self.assertEqual(kind(test), "test")
        self.assertEqual(kind(folder / "none.pem"), "none")
        stage = build.split("stage_blu() {")[1].split("\n}\n")[0]
        self.assertIn('"$ROOT/opt/bluaos/bluaos/data/update-key.pub"', stage)
        self.assertIn('keyfield=\', "key": "test"\'', build)


if __name__ == "__main__":
    unittest.main()


class BluServicesTests(unittest.TestCase):
    def test_every_one_of_blus_services_is_enabled_whatever_the_bundle_carries(self):
        # 1.2.33.7 enabled four services by name and left out blu-reach: Blu's mail never ran on the ASUS (6 Nov).
        configure = (ROOT / "image" / "configure.sh").read_text()
        blu_part = configure[configure.index("if [ -d /opt/blu ]"):]
        blu_part = blu_part[: blu_part.index("\nfi\n")]
        self.assertIn("ls blu-*.service", blu_part)
        self.assertIn("systemctl enable $units", blu_part)
        self.assertIn('systemctl is-enabled --quiet "$unit"', blu_part)
        self.assertNotRegex(blu_part, r"systemctl enable blu-[a-z]+\.service")

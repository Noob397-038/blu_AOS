"""What turns a machine into a Blu AOS machine: the service that starts Blu AOS on its screen, the
system files beside it, and the script that installs them.

The script itself changes a whole machine and is not run here. What is: every file it installs
(checked by the tools that will read them, where this machine has them), its two harmless ways of
running (--check and --stage), and the promises the files make to each other and to the shell.
"""

import configparser
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from bluaos import reserved, theme
from bluaos.system.processes import ESSENTIAL_UNITS, STOPPABLE_UNITS

REPO = Path(__file__).resolve().parent.parent
INSTALL = REPO / "install"
INSTALLER = REPO / "scripts" / "install.sh"
KIOSK = REPO / "scripts" / "kiosk.sh"
SESSION = REPO / "scripts" / "session.sh"
NETPLAN_GENERATOR = Path("/usr/lib/systemd/system-generators/netplan")
NETPLAN_CONFIGURE = Path("/usr/libexec/netplan/configure")

PLACES = {
    "etc/systemd/system/bluaos.service": ("bluaos.service", 0o644),
    "etc/systemd/system/opt-bluaos.mount": ("opt-bluaos.mount", 0o644),
    "etc/X11/xorg.conf.d/10-bluaos.conf": ("xorg.conf", 0o644),
    "etc/polkit-1/rules.d/49-bluaos.rules": ("polkit.rules", 0o644),
    "etc/udev/rules.d/90-bluaos.rules": ("udev.rules", 0o644),
    "etc/default/grub.d/99-bluaos.cfg": ("grub.cfg", 0o644),
    "etc/netplan/90-bluaos.yaml": ("netplan.yaml", 0o600),
}


def unit(name: str) -> configparser.RawConfigParser:
    """A systemd unit file, read the way systemd reads it (a key may be given more than once)."""
    parser = configparser.RawConfigParser(strict=False, interpolation=None, dict_type=_Gathering, comment_prefixes=("#",))
    parser.optionxform = str
    parser.read_string((INSTALL / name).read_text())
    return parser


class _Gathering(dict):
    """Keeps every value of a key that is repeated, joined by spaces."""

    def __setitem__(self, key, value):
        if key in self and isinstance(value, list) and isinstance(self[key], list):
            value = [" ".join(self[key] + value)]
        super().__setitem__(key, value)


def run(*argv, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, timeout=60, **kwargs)


class ScriptsTests(unittest.TestCase):
    def test_every_script_is_sound_shell(self):
        for script in (INSTALLER, KIOSK, SESSION, REPO / "scripts" / "remote.sh"):
            done = run("sh", "-n", str(script))
            self.assertEqual(done.returncode, 0, f"{script.name}: {done.stderr}")
            self.assertTrue(os.access(script, os.X_OK), script.name)

    def test_the_session_starts_the_shell_with_no_developer_switches(self):
        text = SESSION.read_text()
        starts = [line.strip() for line in text.splitlines() if line.strip().startswith("python3 -m")]
        self.assertEqual(starts, ["python3 -m bluaos.fallback hold 120 2>/dev/null &", 'python3 -m "$PROGRAM"',
                                  "python3 -m bluaos.fallback restarting 2>/dev/null"])
        self.assertIn("PROGRAM=bluaos\n", text)                       # the shell, unless the installer is asked for
        self.assertIn("PROGRAM=bluaos.installer\n", text)
        for switch in ("--dev", "--setup", "--no-boot"):
            self.assertNotIn(switch, text + KIOSK.read_text() + (INSTALL / "bluaos.service").read_text())

    def test_the_session_starts_the_shell_again_when_it_stops(self):
        text = SESSION.read_text()
        self.assertIn("while :; do", text)
        self.assertLess(text.index("while :; do"), text.index('python3 -m "$PROGRAM"'))

    def test_what_shows_before_the_first_frame_is_the_shells_own_background(self):
        self.assertIn(f"xsetroot -solid '{theme.BACKGROUND}'", SESSION.read_text())

    def test_this_screen_is_the_machines_own_unless_an_administrator_says_otherwise(self):
        """The graphics card draws it; BLUAOS_REMOTE=1 in /etc/default/bluaos is the way round a card that will not."""
        said = lambda env: run("sh", "-c", "eval \"$(grep '^export BLUAOS_REMOTE' \"$1\")\"; echo $BLUAOS_REMOTE",   # noqa: E731
                               "sh", str(SESSION), env={"PATH": os.environ["PATH"], **env}).stdout.strip()
        self.assertEqual(said({}), "0")
        self.assertEqual(said({"BLUAOS_REMOTE": "1"}), "1")
        self.assertEqual(unit("bluaos.service")["Service"]["EnvironmentFile"], "-/etc/default/bluaos")

    def test_the_display_server_is_on_the_first_screen_for_this_account_only(self):
        text = KIOSK.read_text()
        for part in ("vt1", "-keeptty", "-nolisten tcp", "-auth", "mcookie", "\"$XINIT\" /bin/sh $SESSION"):
            self.assertIn(part, text)
        self.assertNotIn("sudo", text + SESSION.read_text())


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.unit = unit("bluaos.service")

    def test_systemd_accepts_it(self):
        if not shutil.which("systemd-analyze"):
            self.skipTest("no systemd-analyze here")
        for name in ("bluaos.service", "opt-bluaos.mount"):
            done = run("systemd-analyze", "verify", str(INSTALL / name))
            ours = [line for line in (done.stdout + done.stderr).splitlines() if name in line]
            self.assertEqual(ours, [], name)

    def test_it_runs_as_an_ordinary_account_never_root(self):
        service = self.unit["Service"]
        self.assertEqual((service["User"], service["Group"]), ("blu", "blu"))
        self.assertEqual(service["PAMName"], "login")                 # a real session: the screen, sound and drives are its own

    def test_it_takes_the_first_screen_and_no_login_prompt_shares_it(self):
        self.assertEqual(self.unit["Service"]["TTYPath"], "/dev/tty1")
        self.assertEqual(self.unit["Unit"]["Conflicts"], "getty@tty1.service")
        self.assertIn("getty@tty1.service", self.unit["Unit"]["After"])
        self.assertIn("systemctl mask getty@tty1.service", INSTALLER.read_text())

    def test_it_is_started_again_whenever_it_stops_and_never_given_up_on(self):
        self.assertEqual(self.unit["Service"]["Restart"], "always")
        self.assertEqual(self.unit["Unit"]["StartLimitIntervalSec"], "0")
        self.assertLessEqual(int(self.unit["Service"]["RestartSec"]), 2)

    def test_it_starts_with_the_machine(self):
        self.assertEqual(self.unit["Install"]["WantedBy"], "multi-user.target")
        self.assertIn("systemctl enable bluaos.service", INSTALLER.read_text())

    def test_it_runs_from_the_reserved_space_and_waits_for_it(self):
        self.assertEqual(self.unit["Service"]["ExecStart"], f"/bin/sh {reserved.DEFAULT_PATH}/scripts/kiosk.sh")
        self.assertEqual(self.unit["Service"]["WorkingDirectory"], reserved.DEFAULT_PATH)
        self.assertEqual(self.unit["Unit"]["RequiresMountsFor"], reserved.DEFAULT_PATH)

    def test_a_tap_on_a_touchpad_is_a_click(self):
        text = (INSTALL / "xorg.conf").read_text()
        touchpad = text[text.index('Section "InputClass"'):]
        self.assertRegex(touchpad, r'MatchIsTouchpad\s+"on"')
        self.assertRegex(touchpad, r'Driver\s+"libinput"')
        self.assertRegex(touchpad, r'Option\s+"Tapping"\s+"on"')

    def test_no_key_leaves_the_screen_for_a_console(self):
        text = (INSTALL / "xorg.conf").read_text()
        self.assertRegex(text, r'Option\s+"DontVTSwitch"\s+"true"')
        self.assertRegex(text, r'Option\s+"DontZap"\s+"true"')
        self.assertEqual(text.count('Section "'), text.count("EndSection"))


class ReservedSpaceTests(unittest.TestCase):
    def setUp(self):
        self.mount = unit("opt-bluaos.mount")["Mount"]
        self.script = INSTALLER.read_text()

    def test_it_is_exactly_64_gib_everywhere(self):
        self.assertEqual(int(re.search(r"^AREA_BYTES=(\d+)", self.script, re.M).group(1)), reserved.SIZE)
        self.assertEqual(reserved.SIZE, 64 * 1024 ** 3)

    def test_it_is_attached_where_the_shell_looks_for_it(self):
        self.assertEqual(self.mount["Where"], reserved.DEFAULT_PATH)
        self.assertEqual(re.search(r"^AREA=(\S+)", self.script, re.M).group(1), reserved.DEFAULT_PATH)
        image = re.search(r"^IMAGE_DIR=(\S+)", self.script, re.M).group(1) + "/system.img"
        self.assertEqual(self.mount["What"], image)

    def test_it_is_attached_read_only_and_nothing_in_it_gets_special_rights(self):
        options = self.mount["Options"].split(",")
        for option in ("ro", "nosuid", "nodev", "loop"):
            self.assertIn(option, options)
        self.assertNotIn("rw", options)

    def test_the_installer_checks_that_it_really_is_read_only(self):
        self.assertIn('fail "Blu AOS\'s system space is attached, but not read-only"', self.script)

    def test_only_root_can_reach_the_file_it_is_kept_in(self):
        self.assertIn('install -d -m 700 -o root -g root "$IMAGE_DIR"', self.script)
        self.assertIn('chmod 600 "$IMAGE.new"', self.script)
        self.assertIn('chown -R root:root "$WORK"', self.script)

    def test_it_is_only_ever_writable_somewhere_else_with_bluaos_stopped(self):
        fill = self.script[self.script.index("fill_space() {"):self.script.index("put_system_files() {")]
        self.assertLess(fill.index("systemctl stop bluaos.service"), fill.index("mount -o loop,rw"))
        self.assertIn('mount -o loop,rw,nosuid,nodev "$IMAGE" "$WORK"', fill)
        self.assertFalse('rw "$AREA"' in self.script or "remount" in self.script)

    def test_nothing_partitions_or_formats_a_drive(self):
        """The area is a file: no tool that changes a drive's layout is so much as named."""
        for tool in ("parted", "fdisk", "sfdisk", "sgdisk", "gdisk", "mkpart", "wipefs", "lvcreate", "lvextend",
                     "lvresize", "pvcreate", "vgextend", "resize2fs", "growpart", "/dev/sd", "/dev/nvme", "dd if="):
            self.assertFalse(tool in self.script, tool)
        made = re.findall(r"^\s*mkfs\S*.*$", self.script, re.M)
        self.assertEqual(len(made), 1)
        self.assertIn('"$IMAGE.new"', made[0])                         # the one file system made is the one inside the file

    def test_the_account_has_no_way_to_become_an_administrator(self):
        self.assertIn("--shell /usr/sbin/nologin", self.script)
        for word in ("sudoers", "NOPASSWD", "chpasswd", "passwd -", "-aG sudo"):
            self.assertFalse(word in self.script, word)
        groups = re.search(r"for group in ([a-z ]+); do", self.script).group(1).split()
        self.assertEqual(sorted(groups), ["audio", "bluetooth", "netdev", "plugdev", "render", "video"])


class InstallerTests(unittest.TestCase):
    def test_help_says_how_to_use_it(self):
        done = run(str(INSTALLER), "--help")
        self.assertEqual(done.returncode, 0)
        for part in ("--check", "--uninstall", "sudo scripts/install.sh"):
            self.assertIn(part, done.stdout)

    def test_an_option_it_does_not_know_stops_it_before_anything(self):
        done = run(str(INSTALLER), "--partition")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("unknown option", done.stderr)

    def test_check_looks_and_changes_nothing(self):
        done = run(str(INSTALLER), "--check")
        self.assertIn(done.returncode, (0, 1))                         # ready, or not: either is an answer
        self.assertIn("nothing is changed", done.stdout)
        self.assertRegex(done.stdout, r"Ready\.|Not ready:")

    def test_stage_writes_every_system_file_to_its_place_and_nothing_else(self):
        with tempfile.TemporaryDirectory() as folder:
            done = run(str(INSTALLER), "--stage", folder)
            self.assertEqual(done.returncode, 0, done.stderr)
            found = {str(p.relative_to(folder)): p for p in Path(folder).rglob("*") if p.is_file()}
            self.assertEqual(sorted(found), sorted(PLACES))
            for place, (name, mode) in PLACES.items():
                self.assertEqual(found[place].read_bytes(), (INSTALL / name).read_bytes(), place)
                self.assertEqual(stat.S_IMODE(found[place].stat().st_mode), mode, place)

    def test_every_file_in_install_is_installed_and_every_one_installed_exists(self):
        self.assertEqual(sorted(p.name for p in INSTALL.iterdir()), sorted(name for name, _mode in PLACES.values()))

    def test_what_it_copies_is_all_there_and_leaves_the_tests_and_history_behind(self):
        release = re.search(r'^RELEASE="([^"]+)"', INSTALLER.read_text(), re.M).group(1).split()
        self.assertEqual(release, ["bluaos", "screens", "scripts", "install", "README.md"])
        for item in release:
            self.assertTrue((REPO / item).exists(), item)

    def test_it_asks_before_it_starts_and_needs_an_administrator(self):
        text = INSTALLER.read_text()
        self.assertIn("Go on? [y/N]", text)
        self.assertLess(text.index('[ "$(id -u)" -eq 0 ] || fail'), text.index("\ninstall_packages\n"))
        self.assertLess(text.index("Go on? [y/N]"), text.index("\ninstall_packages\n"))

    def test_it_installs_the_part_that_carries_sound_over_bluetooth(self):
        packages = re.search(r'^PACKAGES_MACHINE="([^"]+)"', INSTALLER.read_text(), re.M).group(1).split()
        self.assertIn("pipewire-audio", packages)          # it depends on libspa-0.2-bluetooth and pipewire-alsa
        for needed in ("bluez", "pipewire", "pipewire-pulse", "wireplumber", "pulseaudio-utils"):
            self.assertIn(needed, packages)

    def test_network_manager_is_told_to_try_the_way_out(self):
        # Without it NetworkManager never says "portal", and a network that wants signing in to looks like one that works.
        self.assertIn('PACKAGES_NETWORK="network-manager network-manager-config-connectivity-ubuntu"', INSTALLER.read_text())

    def test_it_leaves_ssh_alone(self):
        text = INSTALLER.read_text()
        code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith(("#", "say ")))
        self.assertFalse("ssh" in code.lower())

    def test_the_network_is_not_taken_over_until_the_restart(self):
        text = INSTALLER.read_text()
        self.assertIn("systemctl mask --runtime NetworkManager.service", text)
        for word in ("netplan apply", "netplan try", "enable --now NetworkManager", "restart NetworkManager"):
            self.assertFalse(word in text, word)

    def test_uninstall_takes_back_every_file_and_the_login_prompt(self):
        text = INSTALLER.read_text()
        undo = text[text.index("uninstall() {"):text.index("# --- which of them to do")]
        for part in ("systemctl disable --now bluaos.service", "systemctl unmask getty@tty1.service",
                     'system_files | while read -r name dest mode; do rm -f "$dest"; done', "update-grub"):
            self.assertIn(part, undo)
        done = "\n".join(line for line in undo.splitlines() if not line.lstrip().startswith("say "))
        self.assertFalse("deluser" in done or "userdel" in done)      # the account and its files are left; it only says how
        self.assertFalse("$IMAGE" in done)                             # and so is the reserved space


class QuietStartTests(unittest.TestCase):
    def read(self, before: str = "") -> dict:
        script = f'GRUB_CMDLINE_LINUX_DEFAULT="{before}"\n. "{INSTALL / "grub.cfg"}"\n' \
                 'printf "%s\\n%s\\n%s\\n" "$GRUB_TIMEOUT_STYLE" "$GRUB_TIMEOUT" "$GRUB_CMDLINE_LINUX_DEFAULT"\n'
        style, timeout, line = run("sh", "-c", script).stdout.splitlines()
        return {"style": style, "timeout": timeout, "line": line.split()}

    def test_no_menu_and_no_text(self):
        got = self.read()
        self.assertEqual((got["style"], got["timeout"]), ("hidden", "0"))
        for word in ("quiet", "loglevel=0", "systemd.show_status=false", "vt.global_cursor_default=0"):
            self.assertIn(word, got["line"])
        self.assertNotIn("splash", got["line"])                        # the system's own splash names the system

    def test_what_the_machine_already_needed_to_start_is_kept(self):
        self.assertEqual(self.read("nomodeset crashkernel=512M")["line"][:2], ["nomodeset", "crashkernel=512M"])

    def test_the_brightness_rule_is_one_udev_accepts(self):
        if not shutil.which("udevadm") or run("udevadm", "verify", "--help").returncode != 0:
            self.skipTest("no udevadm verify here")
        done = run("udevadm", "verify", str(INSTALL / "udev.rules"))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


@unittest.skipUnless(shutil.which("node"), "no JavaScript engine here to run the rules with")
class PermissionRulesTests(unittest.TestCase):
    """The rules are run for real, by a JavaScript engine, against a stand-in for polkit."""

    HARNESS = """
        const fs = require("fs");
        let rule = null;
        const polkit = { Result: { YES: "yes", NO: "no", NOT_HANDLED: "-" }, addRule: (f) => { rule = f; } };
        new Function("polkit", fs.readFileSync(process.argv[1], "utf8"))(polkit);
        const cases = JSON.parse(fs.readFileSync(0, "utf8"));
        console.log(JSON.stringify(cases.map(([user, id, details]) =>
            rule({ id, lookup: (k) => (details || {})[k] }, { user }))));
    """

    def ask(self, *cases) -> list[str]:
        done = run("node", "-e", self.HARNESS, str(INSTALL / "polkit.rules"), input=json.dumps(cases))
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_power_the_network_and_plugged_in_drives_are_bluaos_to_ask_for(self):
        self.assertEqual(self.ask(
            ["blu", "org.freedesktop.login1.power-off"], ["blu", "org.freedesktop.login1.reboot-multiple-sessions"],
            ["blu", "org.freedesktop.login1.suspend"], ["blu", "org.freedesktop.NetworkManager.network-control"],
            ["blu", "org.freedesktop.NetworkManager.settings.modify.system"],
            ["blu", "org.freedesktop.udisks2.filesystem-mount"]), ["yes"] * 6)

    def test_nothing_is_granted_to_anyone_else(self):
        self.assertEqual(self.ask(["siam", "org.freedesktop.login1.power-off"],
                                  ["root", "org.freedesktop.systemd1.manage-units", {"unit": "cups.service", "verb": "stop"}],
                                  ["blue", "org.freedesktop.NetworkManager.network-control"]), ["-"] * 3)

    def test_the_machines_own_drives_and_everything_unnamed_stay_refused(self):
        self.assertEqual(self.ask(
            ["blu", "org.freedesktop.udisks2.filesystem-mount-system"], ["blu", "org.freedesktop.udisks2.modify-device"],
            ["blu", "org.freedesktop.udisks2.loop-setup"], ["blu", "org.freedesktop.udisks2.filesystem-take-ownership"],
            ["blu", "org.freedesktop.policykit.exec"], ["blu", "org.freedesktop.systemd1.manage-unit-files"],
            ["blu", "org.freedesktop.login1.set-reboot-to-firmware-setup"]), ["-"] * 7)

    def test_a_service_can_be_stopped_or_restarted_but_not_a_protected_one(self):
        units = "org.freedesktop.systemd1.manage-units"
        self.assertEqual(self.ask(["blu", units, {"unit": "cups.service", "verb": "stop"}],
                                  ["blu", units, {"unit": "cups.service", "verb": "restart"}]), ["yes", "yes"])
        protected = ["bluaos.service", "systemd-logind.service", "dbus.service", "dbus-broker.service", "polkit.service",
                     "user@1000.service", "getty@tty2.service", "ssh.service", "NetworkManager.service", "init.scope"]
        self.assertEqual(self.ask(*(["blu", units, {"unit": name, "verb": verb}] for name in protected
                                    for verb in ("stop", "restart"))), ["no"] * (2 * len(protected)))
        self.assertEqual(self.ask(["blu", units, {"unit": "cups.service", "verb": "start"}],
                                  ["blu", units, {"unit": "cups.service", "verb": "reload"}], ["blu", units]), ["no"] * 3)

    def test_the_firewall_the_module_loader_and_any_unnamed_service_stay_refused(self):
        """The final test's audit (28 Oct 2026): stopping nftables flushed the firewall, and "restart" starts an
        inactive unit, so restarting modprobe@X loaded kernel module X as root. Only the named few may be touched."""
        units = "org.freedesktop.systemd1.manage-units"
        refused = ["nftables.service", "modprobe@loop.service", "modprobe@drm.service", "blk-availability.service",
                   "apparmor.service", "chronyd-restricted.service", "iscsid.service", "kdump-tools.service",
                   "lxd-installer.service", "anything-at-all.service", "cups.socket", "local-fs.target"]
        self.assertEqual(self.ask(*(["blu", units, {"unit": name, "verb": verb}] for name in refused
                                    for verb in ("stop", "restart"))), ["no"] * (2 * len(refused)))
        allowed = ["bluetooth.service", "ModemManager.service", "chrony.service"]
        self.assertEqual(self.ask(*(["blu", units, {"unit": name, "verb": "restart"}] for name in allowed)),
                         ["yes"] * len(allowed))


class PermissionRulesListTests(unittest.TestCase):
    def test_the_rules_protect_the_same_services_as_task_manager(self):
        text = (INSTALL / "polkit.rules").read_text()
        listed = re.search(r"var BLUAOS_PROTECTED = \[(.*?)\];", text, re.S).group(1)
        self.assertEqual(tuple(re.findall(r'"([^"]+)"', listed)), ESSENTIAL_UNITS)
        listed = re.search(r"var BLUAOS_STOPPABLE = \[(.*?)\];", text, re.S).group(1)
        self.assertEqual(tuple(re.findall(r'"([^"]+)"', listed)), STOPPABLE_UNITS)

    def test_they_are_written_for_the_account_the_service_runs_as(self):
        self.assertIn('subject.user !== "blu"', (INSTALL / "polkit.rules").read_text())
        self.assertIn("ACCOUNT=blu", INSTALLER.read_text())


@unittest.skipUnless(NETPLAN_GENERATOR.exists() and NETPLAN_CONFIGURE.exists(), "netplan is not on this machine")
class NetworkHandOverTests(unittest.TestCase):
    """netplan itself is run, in a folder of its own, on a network as the Ubuntu installer leaves one."""

    INSTALLED = """network:
  version: 2
  renderer: networkd
  ethernets:
    enp3s0:
      dhcp4: true
  wifis:
    wlp2s0:
      dhcp4: true
      access-points:
        "Office":
          password: "correct horse battery"
"""

    def generate(self, with_bluaos: bool) -> list[str]:
        root = Path(tempfile.mkdtemp(prefix="bluaos-netplan-"))
        self.addCleanup(shutil.rmtree, root, True)
        (root / "etc/netplan").mkdir(parents=True)
        (root / "etc/netplan/00-installer-config.yaml").write_text(self.INSTALLED)
        if with_bluaos:
            shutil.copy(INSTALL / "netplan.yaml", root / "etc/netplan/90-bluaos.yaml")
        for file in (root / "etc/netplan").iterdir():
            file.chmod(0o600)
        dirs = [str(root / "run/systemd" / name) for name in ("generator", "generator.early", "generator.late")]
        for folder in dirs:
            Path(folder).mkdir(parents=True)
        made = run(str(NETPLAN_GENERATOR), "--root-dir", str(root), *dirs)
        self.assertEqual(made.returncode, 0, made.stderr)
        made = run(str(NETPLAN_CONFIGURE), "--root-dir", str(root))
        self.assertEqual(made.returncode, 0, made.stderr)
        return sorted(str(p.relative_to(root / "run")) for p in (root / "run").rglob("*") if p.is_file() or p.is_symlink())

    def test_before_it_the_network_is_networkds(self):
        made = self.generate(with_bluaos=False)
        self.assertIn("systemd/network/10-netplan-enp3s0.network", made)
        self.assertFalse([p for p in made if p.startswith("NetworkManager/")])

    def test_with_it_every_network_already_set_up_goes_to_networkmanager_as_it_is(self):
        made = self.generate(with_bluaos=True)
        self.assertIn("NetworkManager/system-connections/netplan-enp3s0.nmconnection", made)
        self.assertIn("NetworkManager/system-connections/netplan-wlp2s0-Office.nmconnection", made)     # the Wi-Fi it was on, password and all
        self.assertFalse([p for p in made if p.startswith("systemd/network/")])
        self.assertFalse([p for p in made if "netplan-wpa-" in p])                                      # and nothing else holds the radio

    def test_with_it_networkmanager_runs_the_wired_port_so_a_cable_connects_by_itself(self):
        """Ubuntu's NetworkManager leaves every wired port alone unless netplan says otherwise
        (/usr/lib/NetworkManager/conf.d/10-globally-managed-devices.conf). The file netplan writes in its
        place is what hands them over; a port nobody set up then gets a connection of its own when a cable goes in."""
        made = self.generate(with_bluaos=True)
        self.assertIn("NetworkManager/conf.d/10-globally-managed-devices.conf", made)
        self.assertNotIn("NetworkManager/conf.d/10-globally-managed-devices.conf", self.generate(with_bluaos=False))


if __name__ == "__main__":
    unittest.main()

# Blu AOS

**A Linux-based operating system designed for AI agents, not people, as its primary users. This repository is the OS layer: the shell, the installer image and the update system.**

![Blu AOS dashboard](docs/screenshots/dashboard.webp)

*The control hub of Blu AOS, rendered from this code (a sandbox run with stand-in data, not a mock-up).*

## What is here

- **A full-screen shell, no desktop underneath.** Written in Python with PyQt6; each app is its own web view with its own bridge to the machine and no other.
- **Real readings, nothing invented.** Wi-Fi, Bluetooth, sound, battery, processes, files, performance and system info come from the machine itself. A part the hardware lacks is hidden. A test runs the whole shell on a machine with nothing at all.
- **Bangla and English throughout**, including Avro phonetic typing.
- **Signed apps and signed updates.** Apps arrive as `.bluapp` packages checked with Ed25519 before install, and run sandboxed. The system updates the same way.
- **First-boot setup, lock screen, repair unlock, notifications**, and an installer image build.
- **About 72,000 lines of Python** across the shell and its tests, with 98 test modules.

| | |
|---|---|
| ![System Info](docs/screenshots/system-info.webp) | ![Performance](docs/screenshots/performance.webp) |
| ![File Manager](docs/screenshots/file-manager.webp) | ![Settings](docs/screenshots/settings.webp) |

![Blu Meet](docs/screenshots/blu-meet.webp)

## The Blu AOS family

| Repository | Role |
|---|---|
| **blu_AOS** (this one) | The OS layer |
| [blu-agent-framework](https://github.com/Noob397-038/blu-agent-framework) | Blu, the agent the OS is built for |
| [blu-ecosystem-apps](https://github.com/Noob397-038/blu-ecosystem-apps) | Apps and the signed package tools |
| [blu-ecosystem-appserver](https://github.com/Noob397-038/blu-ecosystem-appserver) | The catalogue server behind the App Library |

## Run it

Needs Ubuntu 26.04 (Python 3.14), PyQt6 and PyQt6-WebEngine. The Engineering reference below has the install, run, test and image-build steps.

**Status.** In active development, internal builds only. Source is published here for viewing. &copy; 2026 OceanBlu Technologies & Ventures Ltd. All rights reserved, see [NOTICE.md](NOTICE.md). I led the build of Blu AOS at OceanBlu.

Part of the [Blu AOS showcase](https://github.com/Noob397-038/blu-aos-showcase).

---

## Engineering reference: Blu AOS shell

The native frame of Blu AOS (Agentic Operating System): the one thing the user sees on top of Ubuntu Server.
Blu is the agent that lives in it. On disk and in code the name is `bluaos`.
A fullscreen window you can't leave, laid out as the founder's design package (Blu_AOS_Implementation) has it: the rail of apps on the left, the top bar across the rest of the top, and the
home screen (the dashboard) under it: a cell's nucleus, drawn as a textbook draws it, with this computer's four meters round it, and Blu's
areas (Organization, Schedule, Social, Mail, News), which are empty until they are connected, and Music, which
plays. Organization, System Info, Performance, Processes, File Manager, the Browser, Music, the Voice Assistant, the
App Library and Settings are the apps; each opens in a window of its own inside the frame. The top bar has the search, the clock, the
machine's readings, a status area that opens quick settings, and a bell that opens notifications. A first-boot
setup wizard runs once, a boot animation plays at the start, and the rail's power control sleeps, switches off or
restarts the machine.

## Install on a machine

On a fresh **Ubuntu Server 26.04** (a PC with a screen, keyboard and mouse, and an internet connection
for the packages), copy this folder to it (`git clone`, `scp` or a USB stick) and run one command:

```
sudo scripts/install.sh
```

It asks once before it starts (`--yes` skips the question), takes a few minutes, and ends by telling you
to restart. After `sudo reboot` the machine starts straight into Blu AOS: no boot menu, no text, no login
prompt, no terminal, no desktop. First it shows the boot animation, then the first-boot setup, then the shell.
Every start after that ends on the locked screen, which the owner's device password opens.

```
scripts/install.sh --check            # change nothing: is this machine ready, and if not, why
sudo scripts/install.sh --reboot      # install, then restart by itself
sudo scripts/install.sh               # run again later: puts the newer copy of Blu AOS in
sudo scripts/install.sh --uninstall   # give the machine its ordinary login back
```

What it does, in order (`scripts/install.sh` says the same at its top; every step can be run again):

1. **Installs what Blu AOS runs on**: the display server (Xorg, with no desktop and no window manager), Qt,
   and the system services the shell talks to: NetworkManager, BlueZ, PipeWire (with the part that carries
   sound to and from a Bluetooth headset), UDisks, UPower, polkit.
2. **Makes the account Blu AOS runs as**, `blu`: an ordinary account with no password and no shell, so
   nobody can sign in as it and it can never become an administrator. `/home/blu` is the user's area
   that Files shows.
3. **Reserves Blu AOS's system space** (see below), puts Blu AOS in it, and attaches it read-only at `/opt/bluaos`.
4. **Installs `bluaos.service`** (`install/bluaos.service`), which starts Blu AOS on the first screen as soon
   as the system is up, and takes the login prompt off that screen.
5. **Makes the start quiet**: GRUB shows no menu, the kernel and systemd print nothing
   (`install/grub.cfg`), and cloud-init, which writes on the screen at every start, is switched off.
6. **Hands the network to NetworkManager at the next start** (`install/netplan.yaml`). Networks already
   set up on the machine, a Wi-Fi password included, are carried over as they are. Nothing about the
   network changes while the installer runs, so a connection it is being run over is not dropped.

**SSH is left exactly as it is.** It is the way back in: Blu AOS's screen has no terminal, and no key
combination leaves it (`install/xorg.conf`). To see why something did not start:
`ssh` in, then `journalctl -u bluaos -b`.

**If Blu AOS stops, it starts again.** The session script starts the shell again on the same screen
(`scripts/session.sh`); if it cannot stay up, systemd starts a whole fresh session, display server
included (`Restart=always`, and it never gives up).

What the `blu` account may ask the system for without a password is listed in one file,
`install/polkit.rules`: sleep, power off and restart; the network; attaching a plugged-in drive; stopping
or restarting a service that is not a protected one. Everything else stays refused.

### Blu AOS's reserved system space

Blu AOS lives in a fixed **64 GiB** area with a file system of its own. It is a file of exactly that size
on the system drive (`/var/lib/bluaos/system.img`, readable by root alone), attached **read-only** at
`/opt/bluaos` (`install/opt-bluaos.mount`). **No drive is repartitioned or reformatted**, and there is
no partitioning, formatting or mounting feature anywhere in Blu AOS, in its screens or behind them.

Nothing outside Blu AOS can write to it, and this is enforced by the kernel, not by the shell hiding it:

- it is attached read-only, so a write is refused whichever account asks, the shell's own included;
- the file behind it belongs to root, and the `blu` account has no way to become root;
- a drive that is plugged in is attached with nothing on it runnable (`nosuid,nodev,noexec`), writable (an
  internal build's choice: `the pre-release checklist`): Files can rename and delete there (for good: the bin is in
  the user's area), and so on the portable SSD's own BLU_VERSION and BLU_FILES when Blu AOS runs from it. Files
  has no path that leads into the area (`bluaos/reserved.py`, `FileService._resolve`);
- this computer's own drives (the internal disks of a PC Blu AOS is started on from its SSD) are read-only,
  always: the kernel holds them so (`62-bluaos-computer-drives.rules`), root mounts only their data partitions,
  read-only, and the shell's account cannot mount them at all. Their system partitions (EFI, Microsoft reserved,
  Windows Recovery, the maker's own) are not shown; a BitLocker drive is shown locked
  (`bluaos/system/computer_drives.py`).

Only `scripts/install.sh`, run by an administrator, puts a new copy of Blu AOS in it, and it does so with
Blu AOS stopped and the area attached somewhere nothing else looks. Files and Settings > About show the area
as reserved system space, with whether it really is protected, and nothing to change it by. If it is ever
found attached writable, a security notification says so.

### Before showing it to anyone

**The installer has not been run on real hardware.** It was written and checked on the development
laptop, which has no spare machine, no virtual machine and no administrator access to try it with. What
was checked: every file it installs is read by the tool that will use it (systemd, udev, netplan, a
JavaScript engine for the polkit rules), and `--check` and `--stage` run (`tests/test_install.py`). What
was not: the packages installing, the display server starting on a real graphics card, sound, and the
quiet start. **Run it on the machine and restart it at least once before the day it matters**, with SSH
working first so there is a way back in.

### Waiting for a test machine

There is no machine to try any of this on yet. Everything below is written and passes its tests against
scripted tool output, and **none of it has run on real hardware**. This is the list to walk when there is
a machine:

| what | what has to be seen working |
| --- | --- |
| The installer | the packages install, the machine restarts straight into the shell, the start is quiet |
| The display server | it starts as the `blu` account on the first screen; the integrated graphics draws the apps' pages |
| Sleep and the lock | sleep from the menu, a closed lid and waking each show the locked screen first; the password opens it |
| A second screen | plugged in, it shows the same picture within a few seconds; each of the four arrangements from Settings and with Super+P; extended, a window sent across is drawn and used there, and the keyboard follows the screen that was clicked; locked, the second screen shows nothing; a projector with other sizes shows the picture scaled to fit; a third is left off |
| Scale | a dense laptop panel starts at the right size without being asked; the scale chosen in Settings is used after "Start again now"; everything is sharp, the apps' pages included |
| Starting locked | switched on, restarted, or the shell started again after stopping: the boot animation ends on the locked screen, never on the shell |
| The developer's terminal | after the repair unlock, "Open" beside Terminal gives a shell prompt as `blu`; what is typed appears, in English and with Ctrl+C, the arrows and Tab doing what they do in any terminal; `nano`, `less` and `journalctl` draw properly; "Close terminal", "End session", locking the machine and the 30 minutes running out each end the shell and whatever it started (`ps` from SSH shows nothing left); `journalctl -u bluaos` has a line for each opening and closing |
| Wi-Fi | the list shows every network in range, the strongest first; joining, leaving, a wrong password |
| Wi-Fi beyond a password | an office or university network joins with a username and a password, and a wrong one is said as that; a network that hides its name joins by typing it; on a hotel's or a café's network the sign-in notice appears, its page opens in the Browser, and the notice goes once signed in |
| Wired network | plugging a cable in connects it by itself and the status area shows it; pulling it out clears it |
| Bluetooth | looking finds devices; a headset, a speaker and a mouse pair, connect and come back by themselves; forgetting |
| Bluetooth sound | a paired headset or speaker appears as an output and plays |
| Microphone | the built-in one is used; with none, a Bluetooth headset is switched to its headset profile and used; then USB, a webcam, the jack; with nothing, the "no microphone" icon |
| Microphone switch | off as Blu AOS starts (and after an update); the top bar's button turns it on, lit and marked; kept after a restart; a noisy microphone moves the nucleus not at all, and Settings › Sound says it sends only noise |
| Keys | volume, mute, microphone mute and brightness keys move their levels |
| Touchpad | a tap is a click |
| Keyboard layouts | Super+Space switches between English and Bangla and what is typed changes with it, in the shell and in the apps' pages; Ctrl+C and the like still work in Bangla; a keyboard plugged in afterwards keeps the layouts; with Probhat in use, a password box still types English |
| Sound, brightness, battery, plugged-in drives | as the tests script them |

Known not to work yet, and not waiting on a machine: pairing a Bluetooth device that shows or asks for a
code (that needs an agent to answer BlueZ for this machine); checking the certificate of a Wi-Fi
network that asks for a username, and such networks set up any other way than PEAP with MSCHAPv2;
printing and scanning.

If the screen stays black after the restart: `ssh` in and read `journalctl -u bluaos -b`. If the display
server says it may not use the screen, `sudo apt install xserver-xorg-legacy`, put
`allowed_users=anybody` and `needs_root_rights=yes` in `/etc/X11/Xwrapper.config`, and
`sudo systemctl restart bluaos`. If the shell comes up but the apps' pages are blank or slow, the
graphics card is not cooperating: `echo BLUAOS_REMOTE=1 | sudo tee /etc/default/bluaos`, then
`sudo systemctl restart bluaos`, has the pages drawn without it. `sudo scripts/install.sh --uninstall`
and a restart always give the ordinary login back.

**Not enough room.** The installer needs 64 GiB free (plus 4 GiB to spare) where `/var/lib` is, and stops
before changing anything if there is less. Ubuntu Server's installer often leaves most of the drive
unused; an administrator can give it to the system (`sudo lvextend -r -l +100%FREE /dev/ubuntu-vg/ubuntu-lv`)
and run the installer again. Blu AOS never does this itself.

## The installer image

`image/build.sh` builds one bootable image, `~/bluaos-build/out/bluaos-A.B.C.D.iso` (named by its version,
`docs/VERSIONING.md`; `out/bluaos.iso` points at the newest), from Ubuntu Server
26.04.1's own installer image (default: the newest `ubuntu-*-live-server-amd64.iso` in `$HOME`). Its
minimal base system, kernel and signed boot loaders are used as they are; what Blu AOS runs on comes
from Ubuntu's archive. It needs no administrator rights: the system is put together in a user namespace
(`bwrap`) with `fakeroot` keeping the owners, so it runs on the development laptop. Stages (`--from
STAGE` builds again from one, `--until STAGE` stops after one, `--clean` from the start): tools, base,
packages, drivers, blu, config, boot, system, iso. A first build takes about an hour on the laptop (downloads, then compressing the system);
after a change to Blu AOS, `image/build.sh --from blu` takes about 20 minutes.

Write the image to a pendrive byte for byte (balenaEtcher, or Rufus in "DD image" mode). It starts on
UEFI machines with Secure Boot on or off (Ubuntu's own shim, GRUB and kernel, signed) and on BIOS
machines. The pendrive has an MBR and nothing else, as Debian's installer images have: the image itself (active, type
0x00), the EFI system partition (0xEF) and BLUAOS_LOGS (0x0E), and no GPT, so every firmware reads the same table
(`image/pendrive-layout.py` checks it, or the build stops). With the partitions in a GPT alone, as in Ubuntu's own
image, a 2015 Dell with InsydeH2O firmware listed the pendrive in UEFI mode but did not start it (setup 01); with
1.1.8.0's hybrid MBR (a partial 0xEE beside them), an ASUS VivoBook 15 never listed it at all (setup 04). From the first picture there is only Blu AOS: the boot loader shows the boot animation's sky,
the boot splash plays the card's arrival (`image/plymouth/`), and the installer carries the same
animation on. Hold Shift or tap Esc while it starts for a menu with basic graphics. With Secure Boot on,
the menu is drawn by the computer's own text screen: the signed GRUB loads no font from disk, and its built-in
one has no frame lines or arrows (setup 02 saw them as empty boxes).

**Versions.** Every build is a version, `Blu AOS A.B.C.D · Internal` (`docs/VERSIONING.md`): a new build
number is taken each time Blu AOS is put into an image (the `blu` stage), whether the build then works or not,
and written into it (`/opt/bluaos/version.json`, read by `bluaos/version.py`). The boot screen says
`Blu AOS 1`, the installer's first and last screens and Settings > About the whole version (About the build
ID too: the commit and the day), and every log bundle and install log everything. `image/store.sh A.B.C.D`
puts a build into the version store, a 200 GiB space of its own at `/srv/bluaos/Versions` (outside the
repository and every image and build), where nothing is overwritten or deleted; `image/store.sh --to-ssd
A.B.C.D` copies a stored version to the second store on the portable SSD (`/srv/bluaos-ssd/Versions`).

**Finding the pendrive.** A computer can start from the pendrive and then not see it (setup 02: one of a
laptop's USB ports; it was found at once on the other). The start-up looks for it, says after 20 seconds that it
is looking, after 45 asks for it in another USB port (and finds it there), and after 5 minutes says so and
starts the computer again: it never waits for ever.

The installer (`bluaos/installer/`) looks at the machine first and stops, saying why, only for what
cannot work (no disk, a disk under about 82 GiB, under 1.5 GiB of memory); slow or small is said and it
carries on. It asks once before erasing, naming the disk (another system on it is said to be one, never named: no
other system's name is shown anywhere). It lays the disk out as the design doc says
(`bluaos/installer/layout.py`: a 64 GiB head of boot, system A and B with their hash trees, Recovery,
State and swap, then an LVM pool for models and data) and copies the read-only system into slot A,
checked block by block with dm-verity. If anything fails after the erase, the disk is erased again
(never half-installed) and the full log is saved on the pendrive's own `BLUAOS_LOGS` part, in
`bluaos-logs/`. Started on a machine that has Blu AOS already, it also offers **Collect logs**, which
saves that machine's logs there.

Where a disk has a **Blu AOS space** (the `bluaos-space` partition a portable SSD is prepared with, or an older
Blu AOS's `bluaos-*` partitions), the installer asks first how to install: **Install in the Blu AOS space**
(Bangla: "Blu AOS-এর জন্য রাখা জায়গায় ইনস্টল করুন") or **Erase and install**. The first erases nothing
else: the ten parts go inside exactly that space, the disk's other partitions are never named in a command,
there is no new partition table and no erase of the disk, and a failure takes away only Blu AOS's own
partitions and puts `bluaos-space` back (`engine.clean_space`). It refuses a space under about 82 GiB, and
it is offered on a USB disk too. Blu AOS on a USB disk is portable: it starts by the removable path
(`EFI/BOOT/BOOTX64.EFI`, and GRUB in the MBR and its BIOS part for the older way), and no computer's
firmware entries are made or deleted for it. The portable SSD itself is prepared by
`~/bluaos-build/ssd-setup.sh` (outside the repository): p1 `bluaos-space`, p2 and p3 exFAT, 128 GiB each.

The installed machine starts the read-only system from slot A (`image/root/usr/lib/dracut/modules.d/90bluaos`);
`/etc` and `/var` keep their changes on State, `/home/blu` is the Data volume. Every installation has a disk
identity of its own: the GPT id of its disk and a volume group named for it alone (`bluaos_<8 hex>`), written in
`bluaos/disk.cfg` on the boot partition and passed by GRUB to the start-up (`bluaos.disk=`, `bluaos.vg=`). Only
that disk's parts are linked as `/dev/disk/bluaos/<part>` (`image/root/usr/lib/udev/rules.d/61-bluaos-own-disk.rules`),
which the start-up, `/etc/fstab` and `/etc/crypttab` use, so two Blu AOS disks in one computer (a portable SSD
plugged into a machine with Blu AOS inside) each start their own system; the installer leaves another disk's
Blu AOS and its volume group alone, and Files does not list another Blu AOS's pool. On a UEFI start the
installer makes the firmware's "Blu AOS" entry and deletes the entries of the systems that were on the
erased disk ("ubuntu", "Windows Boot Manager"): those whose partition was on it, and, when it is the machine's
only disk, those an installer made for a partition that is on no disk at all. Entries for other disks that are
there, and the firmware's own (a USB pendrive), are never touched. It has no login prompt,
no console and no terminal (the repair screen's developer terminal is off: `/usr/lib/bluaos/no-terminal`),
no development switches and no test data. When Blu AOS cannot start, the boot splash or Blu AOS's own
screen says so (`image/root/usr/lib/bluaos/screen`, `bluaos/fallback.py`) and it starts again. A new version
arrives as an update into the other system copy (see **Updates**); signing the boot and the Recovery tool come later.

To try it in a virtual machine on this laptop's own screen (no desktop, no VNC), type `bluvm` at the
laptop itself, logged in on its screen (`scripts/vm.sh`, installed as `~/.local/bin/bluvm`). The first
time it installs what it needs (cage, QEMU and its firmware: it asks for the password once). It starts
the image from a blank 256 GB virtual disk, UEFI with Secure Boot on (`bluvm bios` the older way,
`bluvm new` from a blank disk again). Ctrl+Alt+G lets go of the keyboard and mouse.

**Drivers beyond Linux's own** come as a separate driver set (`image/drivers/`): `pc.sh` builds the one
for ordinary PCs, and Blu's own machines will get a set of their own (`BLUAOS_DRIVERS=<set>`). On the
machine it is `/usr/lib/bluaos/drivers` (`set.json` and the modules), and `bluaos/drivers.py`
(`bluaos-drivers.service`) picks from it at every start, on the pendrive and on the installed machine,
once the system has found its devices (never holding that back: the disk's volumes wait for them). What
it chose is kept in `/etc/modprobe.d/bluaos-drivers.conf` on State, so the next start has it from the
very beginning, and the installer writes it onto the new disk; a PC whose hardware changed gets the new
choice at once where Linux's own driver has not taken the device yet, else from the next start. On a PC
with no NVIDIA or Broadcom device it does not run at all (`/usr/lib/bluaos/drivers-needed`).
`/run/bluaos/drivers.json` says what it chose, and the installer's check lists it. Where Linux's own
driver is enough, it keeps the device.

| driver | for | why not Linux's own | with Secure Boot on |
| --- | --- | --- | --- |
| NVIDIA 580 (580.173.02), open kernel module | NVIDIA cards from GeForce 16/20 on, when one draws the main screen | nouveau is slow and has no power management on these cards; the newest work only with NVIDIA's | loads: built and signed by Canonical |
| NVIDIA 580, closed kernel module | Maxwell and Pascal cards (GeForce GTX 750, the 900s and the 10s), when one draws the main screen | the same | loads: linked on the build machine from Canonical's parts, checked against Canonical's sums, with Canonical's signatures |
| Broadcom wl 6.30.223.271 | 17 Broadcom Wi-Fi cards (`image/drivers/pc-wl.ids`), common in HP and Dell laptops of 2008 to 2016 | b43 needs firmware no one may pass on; brcmsmac does not drive these | refused until the PC accepts Blu AOS's driver key: the installer asks for it, and at the next start the PC's own key screen asks once for an 8-digit code that the installer's last page shows. When it loads, the kernel logs one warning ("unpatched return thunk"): Broadcom's code is built without the kernel's check that adds that protection to its returns, as in Ubuntu's own wl package |

A laptop's second NVIDIA chip (beside Intel or AMD graphics that draw the screen) and older cards
(Kepler and before, such as the GeForce GT 710 and GT 730) keep nouveau. Started without UEFI, or with Secure Boot off, wl loads with no key. With wl, Broadcom's own bus drivers
are kept off too (as Debian does), so a laptop old enough to have Broadcom's BCM4401 wired network as well
loses that.
NVIDIA's libraries sit beside Mesa's and are used only on a card NVIDIA's driver runs. Cheap USB Wi-Fi
adapters need nothing extra: their drivers are in Linux 7.0 (Realtek's 8188, 8192, 8811, 8812, 8821,
8822 and 8852 chips, MediaTek's MT7601 and MT76), and usb-modeswitch turns one that shows itself as a
driver CD into a Wi-Fi adapter. Blu AOS's driver key is made on the build machine, kept in
`~/bluaos-build/keys` and never in the repository; it is a development key until the signing step.

Also on the image for real PCs: a firewall (`image/root/etc/nftables.conf`: nothing from outside may
open a connection, and nothing passes through); mobile data through USB modem dongles (ModemManager,
usb-modeswitch, and a connection that takes the operator's settings from the SIM:
`image/root/usr/lib/NetworkManager/system-connections/bluaos-mobile.nmconnection`); internet from a
phone by cable (Android's USB tethering and an iPhone's Personal Hotspot, through usbmuxd), which shows
as a wired network; power saving on battery (TLP, `image/root/etc/tlp.d/50-bluaos.conf`) and Intel's
thermald; and fonts for Bangla, English, Arabic, Hindi and emoji on web pages (Noto, and Noto Color
Emoji).

**Blocked: no customer machine ships until these are done.**

- Security updates. Blu AOS's update system (see **Updates**) brings a whole new version from an update server
  on the local network only: there is no update service yet, so a machine away from it gets none, for anything
  in it: kernel, browser engine, drivers.
- Signing (step 11). The root hash sits in an unsigned boot loader file, so dm-verity catches damage, not
  a deliberate change; Blu AOS's driver key is a development key.
- State and Data are not encrypted, and the two repair values are development placeholders.

None of this has run on a real machine yet: it was built and tested on the development laptop only,
in virtual machines.

## What is real, and what is not yet

Started for real (`python3 -m bluaos`, which is what the installed machine runs), every part of the shell
talks to the machine it is on. **Nothing shown is invented.** Where the machine has no such thing, the
part is hidden or says so.

| part | where it comes from |
| --- | --- |
| Wi-Fi: every network in range, the strongest first, each with its signal; connect (a password, or a username and a password), one that is not listed, disconnect, on/off; whether it wants signing in to | NetworkManager (`nmcli`). An adapter it does not run (before Blu AOS is installed: netplan with systemd-networkd) is read from the kernel and shown as it is: on, and what it is connected to, with nothing to change it by. There the other networks cannot be listed, and Settings says so: looking for them is the network service's to do, and the kernel remembers only the one it is on |
| Wired network: whether a cable is in and the network up, and how fast | `/sys/class/net`, and NetworkManager where it runs the port. Nothing switches it: a cable connects by itself |
| Bluetooth: adapter, on/off; paired devices, connect, forget; looking for new devices and pairing | BlueZ over D-Bus, `/dev/rfkill`, and `bluetoothctl` for the looking. Pairing is the kind that needs no code (a headset, a speaker, a mouse); a device that shows or asks for one is refused, and the screen says so |
| Sound: volume, mute, output device | PipeWire/PulseAudio (`pactl`), or ALSA (`amixer`) |
| Microphone: which input is heard through, mute, level | The same two. The machine's own microphone when it has one, else a Bluetooth headset, else anything else that can hear (USB, a webcam, a headset in the jack); one chosen by hand in Settings is used instead. With none at all the status area shows a "no microphone" icon |
| Volume, mute, microphone-mute and brightness keys | handled by the shell itself (there is no desktop underneath), with the level shown on the screen as it moves |
| Brightness | `/sys/class/backlight`, or the login session; hidden on a machine with no backlight |
| Airplane mode | switches Wi-Fi and Bluetooth off together and brings back the ones that were on; hidden with no radio, or with one that cannot be switched off from here |
| Cellular | shown only if NetworkManager lists a modem |
| Battery | `/sys/class/power_supply`: on battery or mains, charge, time remaining; hidden on a machine with none |
| Load, memory, network, storage cards | `/proc` and `statvfs` |
| Processes | processes from `/proc`, services from systemd; stop and restart really do |
| Files | drives from `lsblk`, the user's own folder, plugged-in drives through UDisks; this computer's own drives read-only, mounted by root |
| Music | Home's Music folder and BLU_FILES/Music on the SSD; played by Blu AOS's sound process (GStreamer, `bluaos/sound.py`), which can also hear what the computer plays, for the nucleus |
| Reserved system space | `/proc/mounts` and `statvfs` |
| Notifications | raised by the machine about itself: storage nearly full, battery low, a failed service, the reserved space unprotected |
| System Info | the device's own figures: storage, memory, uptime, temperature, version |
| Performance | the four meters and their last two minutes, the processor's clock and heat, a fan, the power drawn, a graphics card's load: each only where the machine has it |
| Organization, Voice Assistant, and the home screen's Schedule, Social, Mail, News | nothing yet: each says it is to be connected later |
| Screen size | the monitor, through `xrandr` |
| Keyboard layouts | XKB's own, loaded with `xkbcomp` and switched through libX11: English (US) and Bangla (Probhat) come with the machine; any other is added as a pack. Bangla (Avro Phonetic) is typed by sound on English's keys, by Avro's own engine |
| Power | systemd: sleep, power off, restart |
| Repair unlock | the customer's device security key and our developer's repair code together; development placeholders for now (see below). It opens a terminal on the machine (a real shell, as the account Blu AOS runs as); the Recovery tool is not built |
| Lock | a machine that has an owner starts locked, and one that has been asleep wakes locked, however it was put to sleep (systemd-logind says when); the owner's passphrase from setup opens it |
| First-boot setup | language and region, network, company, owner, tour |
| Browser | real pages; downloads go to the user's Downloads folder |

Every one of these fails quietly when the hardware or the service is missing: a tool that is not
installed, a bus that does not answer, a folder that is not there. `tests/test_bare_machine.py` runs the
whole shell on a machine with nothing at all, and nothing may fail or be left blank.

**Not real yet**, and so not shown:

- **Blu itself.** The presence on the stage is drawn, and stays idle: there is no voice, no model and no
  agent runtime behind it. (`--dev` keys 1 to 5 show its states.)
- **System Info beyond Device**: the licence, Blu's agents and departments, connections to other
  services, security events, backups, updates and the audit trail have no service behind them. Their
  tabs are hidden (`SystemMachineSource.sections`). No product number is shown, because none has been issued.
- **App Library**: there is no catalogue service, so the app is not in the sidebar (`NoCatalogue`).
- **First-boot setup**: activation, voice enrolment, the model preset, connections and the backup
  destination are not offered, for the same reason. The owner's passphrase is kept only as a salted
  hash; it is the device password the locked screen asks for.
- **Scheduled jobs**: Processes lists none; it does not read systemd timers.
- **Browser**: no organisation policy is applied (nothing is blocked by one), and saved logins last
  until the shell stops, because there is no keyring behind them.
- **Notifications from Blu** (approvals, what an agent did) do not exist until agents do.
- **Multi-user**: one account, one person.

The stand-ins in `bluaos/stubs/` hold invented data for the tests and for building a screen away from a
real machine. Nothing in the normal start uses them (`bluaos/__main__.py: machine()`; a test checks it).
The one exception is on purpose: `--dev` leaves the machine's power alone.

## Run

```
sudo apt install python3-pyqt6 python3-pyqt6.qtwebengine   # or: pip install -r requirements.txt
python3 -m bluaos --dev
```

Run it as a normal user; QtWebEngine (Chromium) refuses to start as root.

This is how to run it while working on it. A machine that Blu AOS is installed on runs `python3 -m bluaos`
with no switches at all (see [Install on a machine](#install-on-a-machine)). `--dev` starts locked like
any other start: once setup has made an owner, the device password is asked for at every run.

Without `--dev` the shell is fully locked and nothing in it responds to the keyboard.
The only ways out are from outside: Ctrl+C in the terminal that launched it, or
`pkill -f "python3 -m bluaos"` from another TTY.

With `--dev`:

| key            | does                                                          |
| -------------- | ------------------------------------------------------------- |
| `1` … `5`      | set Blu's state: idle, listening, thinking, speaking, working |
| `Ctrl+Shift+Q` | quit                                                          |
| any key, or a click | skip the boot animation                                  |

**Under `--dev` the power menu leaves the machine alone.** Sleep, Power off and Reboot still ask, and
Power off and Reboot still play the shutdown screen, but nothing is sent to the system: Power off ends
the shell, Reboot plays the boot animation again, Sleep only says so on stderr. Without `--dev` they
are real (`systemctl suspend`, `poweroff`, `reboot`).

`python3 -m bluaos --setup` runs the first-boot wizard again, whether or not it has been completed
(it does not clear the completed flag, so the next normal start goes straight to the shell).
`--no-boot` starts without the boot animation.

## Viewing it from another computer

`scripts/remote.sh` runs the shell on a virtual screen served by a real VNC server (TigerVNC's `Xvnc`),
so any VNC viewer can use it, with mouse and keyboard. It takes the same arguments as `python3 -m bluaos`.

```
sudo apt install tigervnc-standalone-server    # once, on the Blu AOS machine
scripts/remote.sh --dev                        # on the Blu AOS machine; Ctrl+C stops it
ssh -L 5900:localhost:5900 <user>@<bluaos-ip>  # on the other computer
```

then connect the viewer to `localhost:5900`. The server listens on localhost only and has no password, so
the SSH login is the protection; there is nothing to firewall. `BLUAOS_VNC_SIZE` (default `1920x1080`),
`BLUAOS_VNC_PORT` (`5900`) and `BLUAOS_VNC_DISPLAY` (`:9`) change the screen, port and display. The size is
only where the screen starts: a viewer that resizes the desktop to its own window is followed, and
Settings > Display changes it.

The script sets `BLUAOS_REMOTE=1`, which tells the shell its screen is being watched over a network (see
**Performance**). Set it yourself if you start the shell on a VNC screen some other way.

(Qt's own built-in VNC platform was tried and dropped: it only speaks the oldest protocol version and
crashes modern viewers.)

## Tests

```
python3 -m unittest discover tests
```

Every piece of work has tests, and the full suite must pass before every commit. The UI
tests run headless (Qt's `offscreen` platform) with the real QtWebEngine, so they need no
display. They use a throwaway settings directory and never touch `~/.config/bluaos`.

**After cloning, enable the pre-commit hook** (git does not carry hook configuration in a clone):

```
git config core.hooksPath .githooks
```

The hook in `.githooks/pre-commit` runs the full suite and aborts the commit if anything fails.

## Layout

```
bluaos/                    the native frame: Python / PyQt6
  __main__.py              entry point
  theme.py                 background + the one accent (+ the clock's, the boot's and the shutdown's palettes); the only place colours live
  fonts.py                 the bundled typefaces (Inter, and Noto Sans Bengali for Bangla), loaded for native widgets; web screens load the same files
  icons.py                 the icons: the drawn set (apps, power, status) and the line set, painted natively and handed to every web screen
  svg.py                   just enough SVG to paint the drawn icons at any size
  paths.py                 SVG path data as a QPainterPath (both icon sets are written in it)
  data/icons/              the icon set: fourteen SVGs, one colour each
  data/fonts/              Inter and Noto Sans Bengali, Regular / Medium / SemiBold / Bold each, and their licences (SIL OFL 1.1)
  data/avro/               Avro Phonetic's engine: Ubuntu's ibus-avro JavaScript, unchanged (MPL-2.0; scripts/fetch-avro.sh, SHA256SUMS)
  settings.py              settings that survive a restart (JSON in ~/.config/bluaos/)
  preferences.py           Preferences: the language and Blu's accent colour, validated and saved
  i18n.py                  every user-facing string, in English and Bangla
  bridge.py                SettingsBridge: what web screens can read and change, over QWebChannel
  sysinfo.py               OS / kernel / CPU / memory for Settings > About
  version.py               which Blu AOS this is: A.B.C.D, channel, build ID (docs/VERSIONING.md), from version.json
  filesystem.py            Files: the StorageSource interface, FileService (confinement, preview, rename, the bin)
  reserved.py              Blu AOS's reserved system space: where it is and whether it is protected (it only looks)
  tasks.py                 Processes: the TaskSource interface, TaskService (what may be stopped, and what is protected)
  battery.py               The battery: BatterySource, SystemBatterySource (/sys/class/power_supply), NoBattery
  control.py               System Info: the MachineSource interface, ControlService (audit, restore, confirm)
  notifications.py         Notifications: the NotificationSource interface, NotificationService (nothing clears unacted)
  controls.py              Quick controls (Wi-Fi, wired, Bluetooth and pairing, sound, the microphone, airplane mode, brightness, cellular): ControlsSource, ControlsService
  microphone.py            The microphone switch: off unless turned on, and kept (the one switch Blu will use too)
  lock.py                  Locking: LockService (the device password opens it; guessing is slowed down)
  repair.py                The repair unlock: RepairService (two secrets, both or nothing; the session and the terminal it opens), and the development placeholders that must never ship
  terminal.py              The developer's terminal: Screen (what a shell has said, every escape sequence obeyed), and what a Terminal is
  keyboard.py              The keyboard's layouts: KeyboardSource, KeyboardService (which are on, which is in use, added packs)
  avro.py                  Avro Phonetic: ibus-avro's engine run in Qt's JavaScript engine (the words for what was typed; the picks kept)
  display.py               The screens: DisplaySource, XrandrDisplaySource, DisplayService (best fit, then what was chosen; a second screen; the scale)
  browser.py               Browser: addresses, policy, bookmarks, history, permissions, logins, agent mode
  power.py                 Power: the PowerSource interface, SystemPowerSource (systemd), PowerService (confirm first)
  collector.py             Python's garbage collected on the main thread, between events (never in the middle of one)
  fallback.py              Blu AOS's own screen while the shell is started again (Qt widgets only)
  tags.py                  a song's own title, artist and album, from its tags; and the junk download sites leave in names
  updatepkg.py             the update package: its manifest, signature and files; making one and checking one
  update.py                the updater, as root: a package from the update server into the other system copy, the trial start kept or not
  updates.py               Settings › Updates, the shell's side: what it asks the updater, what it shows (UpdateService)
  data/update-key.pub      the public half of the update key (the private half is the build laptop's alone)
  installer/               the installer pendrive's installer: machine check, disk layout, the installation, logs, screens
  system/                  the real machine: what bluaos/__main__.py hands the shell
    run.py                 run a tool: never raises, gives up after a few seconds, C locale; busctl and nmcli helpers
    watch.py               Watch: read something slow on a thread of its own, keep the last answer
    controls.py            SystemControlsSource: NetworkManager, the wired port, BlueZ, the mixer, which microphone, the backlight, rfkill
    processes.py           SystemTaskSource: processes from /proc, services from systemd
    storage.py             SystemStorage: drives from lsblk, the home folder, plugged-in drives through UDisks
    alerts.py              SystemNotificationSource: what the machine has to say about itself
    keyboard.py            XkbKeyboardSource: the X server's keyboard (xkbcomp loads the layouts, libX11 switches between them)
    terminal.py            PtyTerminal: a shell on a terminal of its own, and the ending of it and all it started
    repair.py              MachineTools: what a repair session reaches on this machine (the terminal, one at a time)
    machine.py             SystemMachineSource: the System Info's device figures
    setup.py               SystemSetupSource: first-boot setup's real steps
  stubs/                   stand-ins with invented data, for the tests and for work away from a real machine
    files.py               StubStorage: a few drives and a small home folder (in a temporary place); a drive to plug in
    tasks.py               StubTaskSource: invented processes and services that can be stopped and restarted
    control.py             StubMachineSource: real device figures, invented licence/agents/backups/history
    keyboard.py            StubKeyboardSource: a keyboard that takes the layouts it is given and remembers which is in use
    notifications.py       StubNotificationSource: a few invented notifications
    controls.py            StubControlsSource: radios, a wired port, a mixer, a microphone, devices nearby, a backlight and a modem, in memory
    display.py             StubDisplaySource: a monitor with modes that changes when asked
    browser.py             StubPolicySource (a few blocked sites), StubVaultSource (logins, in memory)
    power.py               StubPowerSource: remembers what it was asked and leaves the machine alone
  timekeeper.py            TimeKeeper: the selected timezone, "now", and the per-second tick
  regions.py               timezones -> countries (from the system tz database), week start
  calendars.py             regional calendar systems, converted from a Gregorian date
  data/bikram_sambat.csv   Nepal's month lengths (from nepali-datetime, MIT)
  metrics.py               CPU, memory, network and storage, sampled from /proc
  hardware.py              what System Info says the machine is: its maker, processor, graphics, memory, drive, network, heat
  sensors.py               the processor's clock and heat, a fan, the power drawn, a graphics card's load: None where there is none
  state.py                 BluState: idle / listening / thinking / speaking / working
  shell/
    window.py              ShellWindow: fullscreen, frameless, locked; assembles the rest
    home.py                Home: the dashboard (the HUD: the nucleus, its four Meters and the lines of state; Music, live; Blu's other areas, empty until connected)
    nucleus.py             Nucleus: the home screen's centre, a cell's nucleus, each part named by its anatomy (the nucleolus is Blu); it moves with the computer's sound
    backdrop.py            the design's glow, grid and mark behind the locked screen, the repair screen and the installer
    topbar.py              TopBar: the search, the bell, the clock, the readings the machine has, the status area and the keyboard's layout
    typing.py              Typing: Bangla by sound (Avro) in every box, and English in password boxes; Avro's list of words
    sidebar.py             Sidebar: one list of apps (list, grid or categories; sorted as chosen), and the power block at its foot
    scroll.py              ScrollPane: what both side panels are; a thin bar that shows under the pointer
    flyout.py              Flyout (a panel that opens from the frame and closes on a click elsewhere), MenuFlyout
    quick_panel.py         QuickPanel: a tile for each control, and sliders for sound and brightness
    level_hint.py          LevelHint: what a volume or brightness key just did, shown for a moment
    lock.py                LockScreen: the locked screen, over the whole shell, asking for the device password
    second_stage.py        SecondStage: a second screen with room of its own: the nucleus behind its app windows, the locked face when locked
    notice.py              Notice: what the machine says for a moment, at the top right (a second screen connected)
    repair.py              RepairScreen: the two secrets asked for together, the repair session they open, and its terminal
    terminal.py            TerminalView: the terminal drawn in fixed-width letters, and what each key is to a shell
    sleep_watch.py         SleepWatch: when the machine is about to sleep and when it has woken (logind, or the clocks)
    notification_panel.py  NotificationPanel: what is waiting, each with its own action
    app_window.py          AppWindow: an app's window (title bar, minimise / maximise / close, drag, resize)
    windows.py             WindowLayer (the clear sheet over the stage), WindowManager (open, front, minimised, maximised), Ghost
    confirm.py             ConfirmDialog: the question put over the whole shell before a power action
    boot.py                BootAnimation: the "blu AOS" card, as in the reference video
    shutdown.py            ShutdownAnimation: the heads-up panel with Blu in a ring, closing to a line
    cards.py               the fonts, colours and gliding values the painted parts share
    calendar_flyout.py     CalendarFlyout: timezone picker + month grid, opens from the clock
    screen_host.py         ScreenHost: the QWebEngineView that hosts web screens
    browser_surface.py     BrowserSurface: the Browser's tabs, one web view each, laid under its chrome
tests/                     python3 -m unittest discover tests
screens/                   web content: HTML/CSS/JS, no Python
  blank/index.html         an empty screen: the template for new ones
  settings/index.html      Settings: network, Bluetooth, sound, display, timezone, language, appearance, updates, about
  files/index.html        Files: Local Storage, the user's area, preview in a sandbox, rename, delete, the bin
  task_manager/index.html Processes: processes and services, stop and restart
  control_panel/index.html System Info: the machine's state (device, licence, operations, ...)
  performance/index.html  Performance: this computer's readings, the last two minutes of each, and the globe
  organization/index.html Organization: Blu's area for the company's departments, empty until connected
  voice/index.html        Voice Assistant: empty until connected
  browser/index.html       Browser chrome: tabs, address bar, prompts, bookmarks, history, privacy
  _shared/                 app.css (type, spacing, every shared control) and app.js (bridge, formatting, icons)
install/                   the system files of an installed machine (scripts/install.sh puts each in its place)
  bluaos.service           starts Blu AOS on the first screen, as the account "blu", and again whenever it stops
  opt-bluaos.mount         attaches the reserved system space read-only at /opt/bluaos
  xorg.conf                no key combination leaves the screen; no blanking
  polkit.rules             what the "blu" account may ask the system for without a password
  udev.rules               lets that account set the backlight
  grub.cfg                 a start with no menu and no text
  netplan.yaml             hands the network to NetworkManager
image/                     the installer image (see "The installer image")
  build.sh                 the build, stage by stage, with no administrator rights
  packages.sh, configure.sh, initrd.sh, iso.sh   its stages that run inside the system, and the .iso
  render.py                draws the boot pictures with the shell's own code
  store.sh                 puts a build into the version store (/srv/bluaos/Versions), and copies one to the SSD
  store-sync.py            gives a version already on the SSD what it lacks, and records only added to (no image, package or sum replaced)
  update-key.py            makes the update signing key, once, outside every repository
  update-package.py        makes a version's update package from its .iso, signed, and checks it as a Blu AOS would
  update-server.py         the update server: the store's checked packages, to the local network only
  grub/pendrive.cfg        the pendrive's boot loader configuration
  plymouth/                the boot splash theme
  root/                    files laid into the system as they are: units, the start-up module, settings
scripts/
  install.sh               fresh Ubuntu Server to a Blu AOS machine, in one command (--check, --uninstall)
  fetch-avro.sh            takes Avro's engine from Ubuntu's ibus-avro package into bluaos/data/avro, unchanged
  kiosk.sh, session.sh     what bluaos.service runs: the display server, then the shell, restarted if it stops
  vm.sh                    the installer image in a virtual machine on this computer's own screen ("bluvm")
  remote.sh                the shell on a virtual screen, served over VNC
  perf.sh, perf.py         measure it there: frames, waits, processor use, what is sent (see Performance)
  vnc_probe.py             the minimal viewer perf.py attaches
.githooks/pre-commit       runs the full test suite before every commit
```

## The shell's layout

```
┌─ rail ─────┬─ top bar ─────────────────────────────────────────────────────────────────────┐
│ ▣ Blu AOS  │ [search  Ctrl K] ▦ 🔔 ⚙          date  time  ↓↑ net  °C  (wifi bt sound ⌄) EN │
│ Dashboard  ├─ home screen ───────────────────────────────────────────┬─ Organization ─────┤
│ Organization│  STATUS · UPTIME · BLU          ╭─────────╮           │   connect later    │
│ System Info│  CPU  ◔ 14%                     │ nucleus │  NETWORK ◯ │                    │
│ Performance│  RAM  ◔ 54%                     ╰─────────╯  STORAGE ◔ ├─ Schedule ─────────┤
│ Processes  │   ┌─ File Manager ─────── – □ × ┐  (an app, in its      │   connect later    │
│ …          │   └──────────────────────────────┘   window)            │                    │
│ owner      ├─ Music ────────┬─ Social ───────┬─ Mail ─────────┬─ News ─────────────────────┤
│ Power      │ connect later  │ connect later  │ connect later  │ connect later              │
└────────────┴────────────────┴────────────────┴────────────────┴────────────────────────────┘
```

- **One size, scaled.** Everything is the design's size at 1920 x 1080 times one number worked out from the
  screen (`ShellWindow._rescale`: the smaller of width / 1920 and height / 1080, kept between 0.82 and 1.4),
  and the home screen's panels share out whatever shape is left, 16:9, 16:10 or wider, with no bars.
- **Rail.** Blu AOS's mark, the Dashboard (the home screen), then one list of every app in the design's order.
  Two buttons at its head change it: **view** (a list, a grid of icons, or the list under category headings)
  and **sort** (as Blu AOS sets them out, name A to Z or Z to A, recently used, most used). Both choices, and
  what has been used, are remembered. Clicking an app opens its window, or brings it back and to the front if
  it is already open; a mark at its edge says it is open (a short one: minimised) and the one in front is
  highlighted. At the foot are the owner's name (from first-boot setup) and **Power** (see below). The list
  scrolls by itself when the screen is too short; the power block never scrolls away.
- **Windows.** One window an app, inside the frame: the rail and the top bar stay beside it. A title bar with
  minimise, maximise and close; drag the title bar to move, the frame to resize, double-click the title bar to
  maximise. Several can be open; the one last used is in front. A minimised window keeps running and returns
  from the rail. **Closing a window ends its app**, its web process with it (its memory, its sound, its network):
  the Browser's every tab and download too, so the next window starts afresh with one new tab (history, bookmarks,
  logins and the sites' own storage are kept on disk). Music is the one that goes on playing; the dashboard's Music
  plays, pauses and skips it. **Maximise is the whole
  screen**, over the rail and the top bar too; they come back over the window while the pointer is at the
  screen's left or top edge. The nucleus rests while nothing of it can be seen.
- **Home screen.** A cell's nucleus, alone in the middle of the HUD, drawn as a classic textbook nucleus in thin
  glowing lines of the accent's blue, never larger than the design's 350 across (1.1.16.0; rings round it before,
  the globe before that). A double membrane, outer and inner close together, with seven pores through both (the
  outer one turning into the inner at each) and small dots on the outer one; the nucleoplasm, filled with the
  nuclear reticulum, a fine net of dotted threads with small nodes where they meet; and one dense, granular,
  glowing nucleolus a little off the middle. Each part is named by its anatomy: the nucleolus is Blu, the agent (lit
  by what Blu is doing); the outer and the inner membrane are the security wall (their status: the firewall); the
  nuclear pores, the nucleoplasm and the nuclear reticulum say "function: connect later", to be given theirs one by
  one. Pointing at a part (or tapping it) lights it and dims the rest, and a note outside the nucleus, clear of the
  meters and with a line to the part, says its name, function and status. It moves with whatever the computer plays
  (Music, a video in the Browser, any app) and, while the microphone is on, whatever the microphone hears above its
  steady background (a noisy microphone moves it not at all): quiet sound is lifted so that quiet music or a speaking voice move it clearly, and loud sound still moves
  it more, never wildly; and how loud it really is decides how dramatic: a quiet song clearly, a loud one
  dramatically. It moves as liquid light (1.1.16.0): the nucleolus is soft, its edge rippling like a liquid; it swells
  with the sound and bursts on every beat, throwing a splash of glowing sparks that drift out through the nucleoplasm
  and fade; a strong beat sends a shock ring out from it, and where the ring reaches the membranes a ripple runs round
  them both ways, each pore glowing as it passes. The envelope is as alive: it breathes in and out with the loudness,
  waves run round it (wide and slow with the bass, fine and quick with the highs), it flexes outward on every beat and
  springs back a little past rest, its line thickening and its glow rising with the sound, its pores opening and
  flaring on a beat and the ribosomes on it bouncing; the two membranes move together but not alike, so the double
  membrane stays two. The reticulum's threads sway and flow, carried with the envelope and pushed aside as the
  nucleolus swells and as a ring goes through, and its nodes flash with the music, the more the higher the sound: on a
  beat every part answers at once. A voice in the microphone moves the nucleolus and the envelope as it speaks (its
  syllables kick them, but send no ring): how Blu will speak. In silence it is still but for a slow breath. Nothing
  in it is pushed about (1.1.18.0): the sound is smoothed before it moves anything (up in about a tenth of a second,
  let go in about half), a beat is a round pulse, and every part hangs on a damped spring of its own, so it floats
  and breathes rather than jerks; its sparks are few and slow. How many frames a second it really draws shows in
  Settings › Sound and goes to the journal once a minute while it moves. Its colours are the accent's own family. Round it are the processor, the
  memory, the storage and a fourth meter: a separate graphics card's load
  where the machine has one that says it, else the network. Each is a ring, a figure and the last two minutes.
  Three lines at its top left say the system's state, how long it has been up and what Blu is doing. Blu's
  areas say they are to be connected later and show nothing made up.
- **Top bar.** The search (Ctrl K) finds apps and Settings' pages; the grid button opens the App Library's list
  of apps, the bell the notifications, the cog Settings. On the right the date and time (click for the
  calendar), the network's speed, and the processor's temperature, a fan's speed and the power drawn, each only
  where the machine can say it; then the microphone (one press turns it on or off; lit, with a warm light at its
  corner, while it is on), the status area and the keyboard's layout. Where the bar is too narrow for
  everything, the search narrows and the readings go, the least needed first; it never makes the screen wider.
- **Reduced motion** (Settings > Appearance) stops the nucleus and every animation in the apps.
- During first-boot setup the wizard has the whole area below the top bar and nothing else is shown.

## Status and quick settings

The status area shows an icon for each of Wi-Fi, the wired network, Bluetooth, sound, airplane mode,
brightness and cellular **while it is on and has something to say**, the way a phone does: Wi-Fi once it
is connected, the wired network while a cable is in, airplane mode only while it is on, cellular never on
a machine with no modem. Switch something off and its icon goes.

**The microphone is off unless it is turned on** (1.1.18.0), and stays as it is left, through a restart
and an update (`bluaos/microphone.py`). Off, nothing in Blu AOS hears it: the machine's input is muted and
the sound process never opens its microphone ear. Settings › Sound, quick settings, the top bar's own
microphone button and the keyboard's microphone key all turn the one switch, and Blu will too when it needs
the voice. The status area speaks of the microphone only when the machine has nothing to hear through: a
"no microphone" icon of its own, so nobody talks to a machine that cannot hear. Which input is used is decided in one place
(`SystemControlsSource._microphone`): the machine's own, else a Bluetooth headset (switched to its headset
profile if it is only playing), else anything else that can hear.

**The keyboard's own keys work**: volume up and down, mute, microphone mute and brightness. The shell
handles them whatever has the keyboard (`LEVEL_KEYS` in `bluaos/shell/window.py`), and a small plate near
the foot of the screen shows the level as it moves (`bluaos/shell/level_hint.py`).

### Keyboard layouts

One layout is in use at a time, and **Super+Space switches between English and Bangla**, wherever the
typing is (the shell, an app's page, the Setup Wizard, a web page in the Browser, the locked screen): from
English to the layout last typed in besides it, and back. The top bar shows which is in use at the end of the
status area, on the left ("EN"; "বাং" for Avro, "প্র" for Probhat; filled while it is not English), the plate
at the foot of the screen names it as it changes, and Settings > Language lists them: which are on, which is
in use, and which can be added. Pressing the top bar's button switches too, or, with more than two on, lists
them to choose from. **English (US), Bangla (Avro Phonetic) and Bangla (Probhat) come with the machine** and
are all on; Avro is the one Super+Space goes to until another is chosen. It always starts in English.

- **Avro Phonetic: Bangla typed by how it sounds.** "ami" is আমি. The word is shown in the text as it is
  typed, underlined, with Avro's list of words for it beneath (what was typed at the top): Space, Enter or
  Tab put the word in, ↑ and ↓ pick another (and that one is offered first for it from then on, kept in
  `~/.config/bluaos/avro.json`), Backspace takes a letter off, Esc puts in what was typed as typed, in
  English, and a click on a word puts that one in. A click elsewhere, Ctrl, Alt or Super put the word in
  first, and then do what they do.
- **The engine is Avro's own, not ours**: ibus-avro's (Sarim Khan and OmicronLab, MPL-2.0), the JavaScript
  of Ubuntu's `ibus-avro` package exactly as it is (`bluaos/data/avro`, checked against `SHA256SUMS`;
  `scripts/fetch-avro.sh` takes it again). It runs in Qt's own JavaScript engine, which the shell has
  anyway (`bluaos/avro.py`); IBus, gjs and its preferences window are not used. It is loaded the first time
  Avro is switched to (a fifth of a second, about 50 MB), and finds a word's suggestions in 20 to 70 ms on
  the i3 laptop.
- **It is done for the whole shell at once**, the way an input method is (`bluaos/shell/typing.py`): a key
  is taken where it first arrives, before any window or page has it, and the word goes to whatever has the
  keyboard as Qt's own input-method events, so the shell's boxes, the apps' pages, the Setup Wizard and any
  web page in the Browser all get it the same way and none of them needs to know. Where nothing takes text
  (a button, a page with no box in it), the keys are left alone, so a page's own shortcuts still work.
  Avro is English to the keyboard: it takes none of XKB's four places, and it works over VNC too.
- **The shell asks for the keyboard itself.** On the machine's own screen there is no window manager to
  give it the keyboard, and the X server's own way (keys go to the window under the pointer) is one Qt does
  not count: the boxes still got their keys, but Qt said no window was active, and an input method could not
  reach a web page. Once it is on the screen the shell asks the X server for the keyboard, until it has it.
  The typing layer also finds the box from the window a key arrives at, so it does not depend on that.
  Both are tried with real key presses on a private X server in the tests (`tests/x_typing.py`).
- **A password box always types English**, whichever layout is in use; so does a box for an email address,
  a web address or a number. Qt says what a box takes (a password box is "hidden text" in Qt's boxes and in
  web pages alike): Avro leaves those alone, and a fixed layout's keys (Probhat's, or a pack's) are turned
  into the keys English has at the same place (asked of the keyboard itself, through libX11). The locked
  screen says so while Bangla is in use.
- **The fixed layouts are Linux's own** (XKB's, from `xkb-data`): nothing is mapped here. The rules are
  `KeyboardService` (`bluaos/keyboard.py`); the machine is `XkbKeyboardSource` (`bluaos/system/keyboard.py`).
- All of the fixed layouts that are on are handed to the X server together, as XKB groups, the way a desktop
  does it (`xkbcomp` loads them, one call through libX11 switches). English is always among them, and
  always first: that is what keeps Ctrl+C a Ctrl+C while Bangla is in use. At most four are on at once
  (Avro not counted).
- A layout is tried on a file before the screen is given it. `xkbcomp` exits as if all were well when it
  cannot read a layout and goes on without it, which would leave a keyboard with no letters on it.
- A keyboard plugged in afterwards arrives with the machine's plain layout; the shell hands the layouts
  over again when one appears (it watches `/dev/input`).
- **More layouts can be added as packs**, and that is all that is built of "downloadable layouts": a
  folder with `layout.json` (`id`, `name`, `native`, `short`, `file`, and `variant` if the file holds
  several) and one XKB symbols file. `KeyboardService.install(folder)` checks it (it is read, never run;
  XKB has to be able to compile it) and keeps a copy in `~/.config/bluaos/layouts/`, after which it is
  listed like any other; `remove(id)` takes it away. Nothing fetches packs yet, and nothing checks who
  made one: both belong to the catalogue on our servers, which is not built.
- Known limits: a page that moves the keyboard to another box of the same kind by itself, from a script,
  while a word is half typed, gets that word in both boxes (one moved by a click, Tab or to a password box
  is handled). Over VNC a fixed layout changes but the typing does not: a VNC viewer sends finished
  characters, not key presses, so Probhat has to be tried on a keyboard plugged into the machine.

Pressing the area opens **quick settings**: a tile for each control (its icon, its name, and what it is
doing: the network, the device, the level), which switches it when pressed, and a slider each for sound
and brightness. A tile's arrow opens the part of the **Settings** app that has the rest of it: the
panel is the shortcut, Settings is the detail (the networks in range and joining one, the wired network,
Bluetooth devices and pairing a new one, the sound output, the microphone and what is heard through, the
screen's resolution).

The rules are in `ControlsService` (`bluaos/controls.py`), which the status area, the panel and Settings
all go through, so they cannot disagree:

- Airplane mode takes every radio down and remembers which were up; leaving it brings back exactly those.
  Wi-Fi and Bluetooth can be put back on in the air; the modem cannot.
- Volume all the way down is muted, and unmuting from nothing comes back audible. The screen is never
  turned all the way down. "Dimmed" lowers the brightness and remembers where to come back to.
- A control is lit in its icon's own colour, never in Blu's.

**Wi-Fi beyond a shared password** (Settings > Network):

- **A network that asks for a username** (802.1X: an office's, a university's) is listed as "Secured, with
  a username" and asks for both. It is joined as PEAP with MSCHAPv2 inside, which is how almost all of
  them are set up; a wrong username or password is said as that. **The network's certificate is not
  checked**: there is nowhere yet to say which authority an organisation's network should be signed by,
  so a made-up network of the same name could be handed the password. That has to be closed before
  machines go to places with such networks.
- **A network that does not announce its name** is joined by typing it ("Join a network that isn't
  listed"): its name, and a password, or a username and a password, if it asks for them.
- **A network that wants signing in to** (a hotel's, a café's) is connected and lets nothing through.
  NetworkManager tries the way out every few minutes and says when it meets a sign-in page instead; Wi-Fi
  then reads "connected, not signed in", a notification says so, and both open the network's page in the
  Browser. The page is asked for over plain http on purpose (`SIGN_IN_ADDRESS`), so that the network can
  answer with its own. That check is NetworkManager's own, to an Ubuntu server
  (`network-manager-config-connectivity-ubuntu`, which the installer adds).

**They are the machine's own** (`bluaos/system/controls.py`): NetworkManager for Wi-Fi and the modem, BlueZ
for Bluetooth, PipeWire/PulseAudio or ALSA for sound, the kernel's backlight for brightness. A control
the machine does not have gets no tile, no slider and no icon, and Settings says what is missing in its
place. A machine with none of them has a panel that says so. Wi-Fi that NetworkManager does not run is
still the machine's: the kernel says the adapter is there and what it is on, so it is shown, with its
switch dead and a line saying that it cannot be changed from here (`Control.can_change`). The battery (`bluaos/battery.py`) is shown
after the icons, with its charge, whether it is charging, and the time remaining; a machine with no
battery shows none. Each source reads the machine on a thread of its own (`bluaos/system/watch.py`), so a
tool that is slow to answer never holds up a frame.

## Notifications

Notifications is not an app. The bell in the top bar shows how many are waiting (in the failure colour
while a security event is among them) and opens a panel listing them, newest first.

**A notification stays until it is acted on.** Seeing it does nothing to it, and there is nothing that
sweeps the list clean. What can be done is on the notification itself, and doing it clears it:

| kind                        | what clears it                                                    |
| --------------------------- | ----------------------------------------------------------------- |
| an approval                 | **Approve** or **Decline**                                        |
| one that leads somewhere    | **Open** the app it is about; pressing the notification does the same |
| anything else (a security event, say) | **Got it**                                              |

Pressing a notification only ever opens: nothing is decided by a stray click. The rule is in
`NotificationService.act`, which refuses anything not offered for that notification, so nothing can be
cleared unseen whatever asks.

What is in the list is **what the machine has to say about itself** (`bluaos/system/alerts.py`): storage
nearly full (opens Files), the battery low while running on it, a system service that failed (opens Task
Manager), Blu AOS's reserved space found unprotected (a security event), a Wi-Fi network that wants signing in
to (opens its page in the Browser). One that was dealt with comes back
only if the condition went away and then returned. Approvals and what Blu's agents did will join them
when agents exist; until then none are made up.

## The screen's size

The shell is drawn for **1920x1080** and fits anything from 1280x720 up; below that the side panels
scroll rather than anything being cut off.

- **First run.** It looks at the monitor and picks the best fit: the monitor's own size for anything
  up to 2560x1440; a 4K panel gets 1920x1080 (every dot doubled, as sharp as its own, and readable);
  with nothing to go on, 1920x1080. The choice is remembered.
- **Settings > Display** lists the standard sizes this screen can show and switches to the one chosen.
  A real monitor is only offered modes it has; a VNC screen takes any of them.
- **The screen always has the last word.** If it changes size by itself (a VNC viewer that resizes the
  desktop to its window, another monitor) the shell follows at once, and Settings shows what it is.
  A screen that cannot be changed from here (Wayland, no `xrandr`) is said to be so.

`python3 -m bluaos` uses `xrandr` when there is an X display; `ShellWindow` built anywhere else is
given a screen it can only read, so a test cannot change a monitor's mode.

### Two screens, and no more

There is one **main** screen (the one the shell is laid out for) and at most one **second**. What the
second is for is one of four things, chosen in Settings > Screens, from its tile in quick settings, or with
**Super+P**, which goes through them from anywhere:

| | |
| --- | --- |
| Main screen only | the second is switched off |
| Duplicate | both show the same picture |
| Extend | the second is room of its own, beside the main one (to the right, or the left if it stands there) |
| Second screen only | the shell is on the second, and the main one is switched off |

Any more that are plugged in are left off, and Settings says so.

- **When a second screen connects.** The first one ever connected shows the same picture; after that, the mode
  last used. Settings > Screens can say otherwise ("When a second screen connects": as it was last used,
  duplicate, extend, second screen only, main screen only); a screen there as the shell starts counts as
  connected. A notice at the top right names it, by what it says it is (its EDID: "AOC 22V2WG5"), and the mode
  in use, with a button to change it.
- **Settings > Screens** has, always, what a newly connected screen is for, and the one connected now: the four,
  and for Extend which side it stands on, greyed out until there is a second screen. The screens themselves
  are listed while there are two.
- **Quick settings** has a tile for it beside Wi-Fi and Bluetooth, only while a second screen is connected:
  pressing it goes to the next of the four, its arrow lists them.
- **Extend.** The top bar, the apps and Blu stay on the main screen. The second has the home screen's centre for
  its background, the nucleus, moving as it does there (`bluaos/shell/second_stage.py`), and **app windows
  are sent to it**: with the arrow in a window's title bar (there only while there is another screen), or by
  dragging the window across by its title bar and letting go there. A maximised window dragged by its title
  bar comes back to its own size under the pointer and goes too (setup 02: a maximised window would not move,
  so nothing could be taken across). A window there is used as it is here; opening its app from the sidebar
  brings it forward where it is. When the second screen goes, or stops being room of its own, its windows come
  back to the main screen.
- **A second screen is no way round the lock.** While the machine is locked, or the repair screen is up,
  the windows on the second screen are out of sight and it shows the locked screen's face: the clock, the
  padlock, and that the main screen is where it opens.
- The main screen is the machine's own panel if it has one, else the first the machine lists; Settings >
  Screens can make the other one the main one, and that is remembered while it stays plugged in.
- Duplicated, a second screen that has the main one's size shows it as it is; one that has not (a
  projector) shows it scaled to fit (`xrandr --same-as … --scale-from`).
- Super+P is also the way back from an arrangement that left nothing to see (a "second screen only" whose
  second screen stays dark): it needs no screen to be read. Pulled out while it was the only one in use, the
  main screen comes back on by itself.
- A monitor plugged in or pulled out while the shell is running is noticed within a few seconds (from
  the kernel's own list of what is plugged in, `/sys/class/drm`) and arranged as chosen; a few seconds later
  the shell looks again, and arranges them again if the arrangement did not take (`DisplayService.holds()`:
  setup 01's monitor stayed dark). The screens are read from what the display server knows (`xrandr
  --current`); the monitors themselves are asked (`--query`, which re-reads every one's EDID, and makes some
  blink) only when one came or went. Setup 01's display server had been asked 2,224 times in an evening.
- `DisplayService.plan()` says which is which, `settle()` puts them so; the machine is
  `XrandrDisplaySource.arrange()`. Where windows live is `WindowManager` (`send`, `set_second`).
- Not here yet: choosing the second screen's own size while it is extended (it has its own best), putting
  it above, and a top bar or apps of its own.

### Scale

A dense panel (a small laptop screen with a great many dots) would draw the shell too small to read at
its own size. The shell is then **drawn larger and just as sharp**, by a factor Qt is given before it
starts (`QT_SCALE_FACTOR`): 100, 125, 150, 175 or 200%.

- **Automatic** works it out from how many dots the glass has to the inch (`auto_scale`): nothing up to
  170, then the smallest factor that brings it back under that, and never so much that the shell is left
  less room than 1600x900. A 24 inch or a 14 inch 1920x1080 screen stays at 100%; a 14 inch 2880x1800
  one gets 150%. A monitor that does not say how large it is stays at 100%.
- Settings > Display offers the factors this screen has room for (never below 1280x720 of room).
- **Qt takes the factor only as it starts**, so a new one is used the next time the shell starts, and
  Settings says so. On an installed machine the session starts the shell again whenever it stops
  (`BLUAOS_SESSION=1`, set by `scripts/session.sh`), so Settings offers to do that there and then; open
  apps close. Anywhere else it waits for the next start.
- A lower resolution on the same glass is the older way to the same end, and is still there.

## Performance

The nucleus moves all day, so what one frame of it costs is what the shell costs on a 4 GB machine with Intel
graphics.

- **What does not move is drawn once.** The nucleoplasm with both membranes and the pores (one picture), the
  reticulum still, the nucleolus's grains and light, and each glow (a spark, a node's flash, a pore's light) are
  pictures made when the size or the accent changes; a frame lays them down. What moves is drawn in lines a pixel
  wide (a wider one costs ten times as much) and the reticulum's dots as small squares (a round dot that size costs
  forty times as much), its places worked out thirty times a second while it sways; the envelope's points from
  tables made once per size. On this laptop's i3-7020U a frame costs about 1.9 ms in silence (15 a second) and about
  6.3 ms with loud music, its splash, rings, ripples and the envelope flexing (60 a second); only the square it stands
  in is drawn again. A machine on which a frame costs more than 8.5 ms gets it half as often while it moves, by itself,
  and full pace again once it keeps up. Which part is under the pointer is one
  pixel of a picture of the parts, each in its own shade.
- **Nothing hidden is drawn, or heard.** Under a maximised window, the lock screen or the boot and shutdown
  pictures the nucleus stops, and the computer's sound is not listened to; with reduced motion it stands still.
  The sound is heard in Blu AOS's sound process (GStreamer's level and spectrum, in C), only while it shows.
  A second screen's nucleus is drawn half as often.
- **Nothing behind a window is drawn for it.** A window's content and a panel's middle are solid and
  say so; shadows are drawn once and cut into corners and edges; moving a window repaints where its
  shadow was and is, not the home screen.
- **A screen watched over VNC** (`BLUAOS_REMOTE=1`) has no graphics card that is any use, so the apps'
  pages are drawn in memory instead (several times quicker there, and only what changed is sent), and
  the nucleus is drawn at half its pace (30 frames a second while it moves), because every frame is a picture to send.
- The web engine is started before the shell is shown, not when the first app is asked for.

`scripts/perf.sh` measures it on a VNC screen of its own with a viewer attached: frames a second, how
long the shell's thread was ever kept from answering, processor use of the shell, the pages and the VNC
server, megabits sent, and how long an app takes to open. `scripts/perf.sh <path>` measures another
checkout, for a before and after.

## Power

**Power** in the sidebar opens upwards into **Sleep**, **Power off** and **Reboot**. Each one asks first,
in a card over the whole shell; Cancel has the keyboard, Escape and a click outside mean no.

- Nothing reaches the machine without that yes, and the rule is in `PowerService`, not only in the
  dialog: `perform(action)` refuses with `confirmation_required` unless `confirm=True`.
- Sleep suspends at once. Power off and Reboot play the shutdown screen first and act when it ends;
  the screen then stays black until the machine goes.
- If the machine refuses (no permission, no systemd) the shell comes back and says so, with what the
  system said. It is never left on a black screen.
- `ShellWindow` is given a stand-in (`StubPowerSource`) unless it is handed the real machine, so a shell
  built in a test or a script cannot switch anything off. `python3 -m bluaos` passes `SystemPowerSource`
  (`systemctl suspend / poweroff / reboot`), and the stand-in under `--dev`.

### Locked

**A machine that has an owner starts locked, and one that has been asleep wakes locked.** The locked screen covers the whole shell (nothing of it
shows through, and no key or click reaches anything beneath), says that the machine is locked and whose
it is, and asks for the **device password**: the owner's passphrase made in first-boot setup, kept only
as a salted hash (`SystemSetupSource.check_owner`). Super+L locks by hand.

- **Starting.** Switched on, restarted, or the shell started again after it stopped: the shell is locked
  before its first frame (`lock_at_start`, which `python3 -m bluaos` always passes, with `--dev` too: a
  developer's machine holds a password like any other). The boot
  animation plays over the locked screen and ends on it. This holds whatever is beneath: if setup is to
  run again on a machine that already has an owner, the password is asked for first, so nobody makes a
  new owner over the old one.
- **Sleeping.** It goes up **before** the machine sleeps, so it is what is there on waking. Sleep from the power menu
  locks first. A sleep the shell did not ask for (a closed lid, an idle timer) is announced by
  systemd-logind, and the shell holds logind's leave to delay sleep for the instant locking takes
  (`bluaos/shell/sleep_watch.py`). Where there is no such bus, the kernel's clocks say afterwards that the
  machine has slept, and it is locked then.
- Guessing is slowed down: after five wrong passwords the next try waits 30 seconds, and twice as long
  each time after, up to five minutes (`bluaos/lock.py`).
- A machine with no owner yet (setup not finished) is not locked: a lock nobody could open would be worse
  than none.
- It keeps a person at the machine's keyboard out. It does not protect the drive: until the lockdown work
  the drive is not encrypted, and whoever takes it out can read it.
- Only a shell started for real listens to the machine for this; one built in a test or a script does not.

### Repair unlock

**Not the screen lock.** The screen lock is the owner's, and the device password opens it. The repair
unlock is the way into a machine's repair tools, and **it takes two people**: the customer's *device
security key* and our developer's *repair code*, given together. Either one alone does nothing: no tool
opens, and a wrong try says only that it did not open, never which of the two was wrong. So a customer
cannot open a repair session without us, and we cannot open one on their machine without them.

- **The repair screen** covers everything, the locked screen included, and is reached from the locked
  screen ("Repair", at its foot) or with Ctrl+Alt+Shift+R. Putting it away leaves what was beneath as it
  was: a repair session does not open a locked machine, and locking the machine ends a repair session.
- **What it opens** is the Recovery tool and a developer's session. The developer's session is **a
  terminal on the machine itself** (below). **The Recovery tool is not built yet**: it comes with the
  system image, and an opened session says so. **A factory reset is not behind it**: a customer
  must always be able to wipe their own machine without us.
- A session closes by itself after 30 minutes. Guessing is slowed down: after three wrong tries the next
  waits a minute, and twice as long each time after, up to an hour. The repair code is treated as a
  one-time code: what checks it is told when it has opened a session, so that a real one is good once.
- The rules are `RepairService` (`bluaos/repair.py`); the screen is `bluaos/shell/repair.py`.

**The developer's terminal.** An open repair session lists "Terminal", with "Open" beside it. It is a real
shell (`/bin/bash`, or `/bin/sh` where there is none) on a terminal of its own, and it takes the whole
screen under a strip that says whose rights it has and how long the session has left. There is no other
way to a terminal on the machine: nothing starts one except an open repair session, and that takes both
secrets.

- **It ends with the session.** "Close terminal", "End session", the 30 minutes running out, locking the
  machine (sleep included) and the shell stopping each end the shell *and everything it started*: what
  is left of its session is killed, whether or not it listened. Leaving the repair screen with "Back"
  does not: the session is still open, and so is its terminal, until one of those happens.
- **It runs as the account Blu AOS runs as** (`blu`), with that account's rights and no more. It can
  look at the machine and at the account's files; **it cannot change the system**, because that account
  is not an administrator and has no `sudo`. The terminal that can is the one in recovery mode proper,
  which comes with the system image.
- **None of the account's start-up files are read** (`.profile`, `.bashrc`): this is the way in when
  something is wrong, and a file in the account's folder must not be able to keep it shut or run before
  the first command.
- **Every opening and closing is written to the journal** (`journalctl -u bluaos`): a shell was open on
  this machine, and when. What was typed in it is not recorded.
- Every key is the shell's while it is open (Escape, Tab, Ctrl+C; the developer keys `1` to `5` are
  digits there). The shell's own stay the shell's: Super+Space changes the keyboard layout, Super+L
  locks. Shift+PageUp, or the wheel, reads back what has gone by; Ctrl+Shift+V pastes.
- It is `TERM=xterm-256color`, and keeps that promise closely enough for bash, `nano`, `vi`, `less`,
  `top`, `journalctl` and `systemctl`. It does not report the mouse, select or copy text, give wide
  (Chinese, Japanese, Korean) letters two cells, or lay lines out again when its size changes.
- The screen is `Screen` (`bluaos/terminal.py`, no Qt in it), the shell is `PtyTerminal`
  (`bluaos/system/terminal.py`), the widget is `TerminalView` (`bluaos/shell/terminal.py`), and what
  hands a session its terminal is `MachineTools` (`bluaos/system/repair.py`). A shell built in a test or
  a script is given no tools at all, so none can start a shell on the machine.

**The two secrets are development placeholders, and this copy must never ship.** They are fixed, written
in the clear in `bluaos/repair.py` (and nowhere else: a test checks), and the same on every machine, so
one leak would open every machine there is. Until they are replaced by a key made for each machine and
a real one-time code, and deleted from the code:

- `python3 -m bluaos --release-check` fails and says why. A release build runs it first.
- `scripts/install.sh` says at every step that the copy carries development keys, and refuses to
  install at all with `BLUAOS_RELEASE=1`.
- The machine carries a security notification at every start, the shell writes it to the journal as it
  starts, and the repair screen has a red band across it.
- None of these is to be quieted. The cause is to be removed.

## Boot and shutdown

Both are painted natively, cover the whole window, and are alone on screen while they play.

- **Boot** reproduces the reference video (`blu AOS`): a sky that falls to night, the glass card with
  its cut corner and the "blu AOS" wordmark, and two soft five-sided rings, arriving and leaving in the
  video's order and timing over five seconds; then the picture fades and the shell is underneath.
  `timeline(t)` in `bluaos/shell/boot.py` is the whole sequence; its colours are the `BOOT_*` palette in
  `theme.py`. They are the brand's and do not follow the accent.
- **Shutdown** is a heads-up panel in the manner of the reference console: a fine grid, a bracketed
  frame with a notch in its top edge, and a lit ring with marks and counter-turning arcs around the
  word **Blu**. A charge arc runs down, the arcs slow, and the picture closes to a line and a point,
  like a tube switching off. `timeline(t)` in `bluaos/shell/shutdown.py`; the `HUD_*` palette.

## The look

Since the new design (the founder's Blu_AOS_Implementation package, its `design/tokens.json`), everything is
drawn in its language: the canvas #030A12, panels #071625 with #16344D borders and 12 px corners, the accent
#139BFF, its soft #65C5FF, success, warning and danger from the tokens, Inter for words and figures, Noto Sans
Bengali for Bangla, IBM Plex Mono where a key or code is shown. The screens the package designed (the dashboard,
Performance, Processes, File Manager, System Info, the Browser, Organization and the Voice Assistant) follow
its PNGs; the ones it does not have (Settings, the App Library, the Setup Wizard, the lock screen, the repair
screen, the installer, the panels and questions over the shell) are drawn in the same language. Each was checked
against the design by a design-review agent before it was committed.

- **Type.** Inter, Noto Sans Bengali and IBM Plex Mono are bundled (`bluaos/data/fonts`, each with its SIL Open
  Font License, `SOURCES` saying where each file came from and its checksum), so the shell looks the same on a
  machine with nothing but DejaVu installed, and Bangla is drawn in Bangla, never as boxes. Native widgets get
  them from `bluaos/fonts.py`; web screens load the same files in `app.css`. Figures are Inter's, evenly spaced.
- **Icons.** Lucide (`bluaos/data/lucide`, ISC licence, unchanged from Lucide's own package, fetched and checked
  by `scripts/fetch-lucide.sh`; a test checks the files still match their sums). `bluaos/icons.py` turns them
  into path data and maps the shell's names onto them; native code paints them with `icons.paint`, web screens
  with `icon("name")`, and a card's icon in its disc with `art("name")`. The old drawn set in `bluaos/data/icons`
  is kept only where a painted picture of a control is still asked for. No icon is a font glyph.
- **Data.** Only this machine's own readings (`bluaos/metrics.py`, `bluaos/sensors.py`, `bluaos/hardware.py`):
  a reading the machine does not give (a fan, a separate graphics card, the power drawn on mains) is not shown
  at all, never made up. Blu's areas (Organization, Schedule, Social, Mail, News, the Voice Assistant)
  are there, empty, and say they are to be connected later; Music is the person's own music.
- **Backdrop.** The screens that cover everything (locked, repair, the installer) share the dashboard's glow
  and grid from `bluaos/shell/backdrop.py`.
- **Apps.** `screens/_shared/app.css` is the one place a button, a field, a card, a table, a badge, a dialog and
  an empty list are styled, with their hover, focus and pressed states. A screen's own `<style>` is only what is
  particular to it. Colours come from the shell's `--blu-*` variables; the accent stays Blu's.
- **Reduced motion** (Settings > Appearance) stops the nucleus, the Performance page's globe and every
  animation in the apps; the system's own "reduce motion" does the same in the pages.
- **Not changed:** the boot animation, the brand's own reference video (`bluaos/shell/boot.py`), and the
  boot screen's messages drawn over it.
- Screens that poll re-read their data every few seconds but rebuild only what changed, so nothing flickers
  under the pointer.

## Settings

| section    | what it does                                                                        |
| ---------- | ----------------------------------------------------------------------------------- |
| Network    | airplane mode; Wi-Fi: the networks in range, joining one (a new secured one asks for its password, or for a username and a password), joining one that is not listed, and the way to a sign-in page; the wired network; mobile data and roaming |
| Bluetooth  | on or off; the devices, to connect and disconnect                                   |
| Sound      | mute, volume, and which output plays; the microphone; what Blu AOS hears, live (the computer's sound and the microphone, their devices) |
| Display    | the screen's resolution; the scale everything is drawn at; with two screens, which is the main one and what the second is for (main only, duplicate, extend, second only); brightness and dimming |
| Timezone   | search all timezones and pick one; the same choice as the calendar's picker, which stays |
| Language   | English or বাংলা; the choice is saved. The keyboard's layouts: which are on, which is being typed in, and adding or removing one |
| Appearance | Blu's accent colour: six presets or any `#RRGGBB` that stands out on the dark background |
| Updates    | which Blu AOS runs; the update server's address; check, download and install a new version, which starts at the next start (see **Updates**) |
| About      | Blu AOS version (`Blu AOS 1.1.3.0 · Internal`) and build ID, host, CPU, cores, memory, architecture, kernel; never the system underneath, and nothing the machine does not say |

The first four are quick settings in full (see **Status and quick settings**); a change in either shows
in the other at once. The language applies to Settings, the sidebar, the two panels, the card titles and the stage label. The clock face,
the calendar (month and weekday names) and Blu's own wording are not translated yet.
Bangla needs a Bengali font on the machine (`sudo apt install fonts-noto-core` or
`fonts-beng`); without one it shows as empty boxes.

## Updates

A new version of Blu AOS arrives whole, as an **update package** (`bluaos-A.B.C.D.update`, `bluaos/updatepkg.py`):
the version's system image, its hash tree, its kernel and start-up system, and a manifest of their sizes and
SHA-256 sums, signed with Blu AOS's update key. The key is the build laptop's alone (`image/update-key.py` made it
once, in `~/bluaos-build/keys`, readable only by its owner, never in any repository); its public half,
`bluaos/data/update-key.pub`, is built into every Blu AOS. `image/build.sh` makes each version's package beside
its image, and `image/store.sh` keeps both in the version store (`docs/VERSIONING.md`).

**The update server** (`python3 image/update-server.py`, on the build laptop) offers what is in the store:
`/v1/index.json` lists every package that checks as a Blu AOS checks one (signature, sizes, every sum), and
`/v1/packages/bluaos-A.B.C.D.update` serves it. It is plain HTTP on port 8470, answers only computers on the
local network, and serves nothing else (an internal build's choice: `the pre-release checklist`).

**Settings › Updates** shows which Blu AOS runs and takes the server's address, typed by whoever updates: the box
is empty until then (nothing is built in, nothing filled in by itself), keeps the last address saved, and can be
changed at any time (`192.168.1.33`, or `http://192.168.1.33:8470`). The update server says on starting which
address to type ("Type this in Settings › Updates: 192.168.1.33"), and one that cannot be reached is named: "Can't
reach 192.168.1.33: check the address and that the update server is running." **Check for updates** asks the server; **Download and install** writes the newer
version into the system copy that is not running (A or B), checking every byte against the signed manifest as it
comes and the written copy against its root hash after; then **Restart to update**. Everything in Home, the
settings and the apps are kept: they are on State and Data, which an update never touches. The page can be left
while it downloads, and the download can be cancelled.

The shell never does any of it itself: it writes what it asks to `/var/lib/bluaos/update/request.json`, and
`bluaos-update.service` (`bluaos/update.py`, as root, started by `bluaos-update.path`) does it, trusting nothing in
the request but which of three things is asked; what it says back is `/run/bluaos/update/status.json`. A package
is refused when its signature is not Blu AOS's key's, when a file differs from the manifest, when it is not newer
than the version that runs, or when it is for another generation of Blu AOS; a refused one is never started.

**The new version is started once, on trial.** GRUB starts it at the next start and clears the trial before it
does (`bluaos/installer/bootcfg.py`), so if it cannot start, the start after is the old version again (the kernel
restarts by itself 10 seconds after a crash). `bluaos-update-commit.service` keeps the new version only once its
shell is up (`/run/bluaos/session/ready`); if the shell is not up within 10 minutes it restarts the computer, into
the old version. The old version then says in Settings › Updates that the update did not start and it went back.

## Files

At the top, **Local Storage**, grouped by whose each drive is, each with its label, size, free space and file
system (`lsblk`): **This computer** (the internal disks of a PC Blu AOS is started on: their data partitions only,
read-only always, a BitLocker one shown locked; their system partitions are not shown), **Blu AOS's own disk**
(named the SSD when Blu AOS runs from the portable SSD; Home, BLU_VERSION and BLU_FILES; its models space is not
listed), and **USB drives** plugged in. There is no partitioning or formatting in Blu AOS.

Below it, **the real contents of the user's own area** (the home folder of the account the shell runs as),
with folders to go into and a trail back.

| | |
| --- | --- |
| Open | a preview in a sandboxed, script-less frame. Text and images only: txt, md, csv, json, log, png, jpg, gif, webp, checked by name *and* contents |
| Everything else | never opened: `.sh`, `.exe`, `.pdf`, `.svg`, `.html` ... |
| Rename | asks for the new name; refuses one that is taken or would leave the folder |
| Delete | asks first, then moves to the **bin**. From the bin a file can be put back, or deleted for good (asked again) |
| Plugged-in drives | appear by themselves and go when pulled out. Attached with nothing on them runnable, and writable (an internal build's choice: `the pre-release checklist`): rename and delete work there too, for good (the bin is in Home). So are the SSD's BLU_VERSION and BLU_FILES |
| This computer's drives | only their data partitions, mounted read-only by root (`bluaos/system/computer_drives.py`); their files open and download, nothing is written |

The rules live in `FileService` (`bluaos/filesystem.py`), not in the storage: every path is resolved and
checked to be inside the place it was asked for (no `..`, no link leading out, no hidden file), nothing
leads into Blu AOS's reserved space, and an operation names a file by an id the service made, not by a path
the page chose. Previews are returned as inert data; the page escapes text and puts images in
`<iframe sandbox="">` with a `default-src 'none'` policy. Nothing is handed to the system to open.

The real storage is `bluaos/system/storage.py`. Download never overwrites, never follows a symlink, and
strips path components from the name (`DownloadSink`).

## Music

Music plays the person's own music: the mp3, m4a/aac, flac, wav and ogg files in Home's Music folder and, while the
portable SSD is plugged in, in BLU_FILES/Music. It is browsed by folder (folders first, then tracks, titled by
by their own tags, read by `bluaos/tags.py`: ID3 in mp3, the iTunes atoms in m4a, Vorbis comments in flac, ogg and
opus, RIFF INFO in wav; the file's name only where a song has no title, without a leading track number; and without
the web addresses download sites leave in names and tags, "(www.SongsLover.com)"); a track plays with the rest of its folder
after it, or a folder plays whole, in order or shuffled. Play and pause, previous (from the start again after
three seconds), next, seek, volume, shuffle and repeat (off, all, this track); the volume, shuffle and repeat are
kept in `settings.json`.

| | |
| --- | --- |
| Where it plays | a process of its own, `python3 -m bluaos.sound` (GStreamer's playbin, to PulseAudio/PipeWire), that the shell keeps: closing the Music app's window does not stop the music. If the process stops it is started again, at most three times a minute |
| What it can reach | only the two Music folders: every id is a folder and a path inside it, resolved and refused if it leads out (a link included) |
| The dashboard | the dock's Music area says what is playing and how far in, with previous, play/pause and next, which play the same player as the app's; anywhere else on it opens Music. With nothing playing it says so |
| Keys | the keyboard's play/pause, next, previous and stop keys are Music's, whatever has the keyboard |
| The computer's sound | the same process hears what the computer plays (the default output's monitor) and what its microphone hears (the default input), with GStreamer's `level` and `spectrum`, fifty times a second, only while the nucleus or Settings › Sound's levels are on the screen: loudness, bass, mids, highs, each beat, and the microphone's own share (a voice). Only how loud: nothing is recorded or sent. Settings › Sound, "What Blu AOS hears", shows each live, with its device, as whom and through what sound server it is heard, or why it is not |

`bluaos/music.py` (the library, the queue and its service), `bluaos/sound.py` (the player), `screens/music/` (the
app), `MusicBridge` in `bluaos/bridge.py`.

## Processes

What is really running: **processes** read from `/proc` (name, state, CPU, memory, whose it is) and
**services** read from systemd (name, state, CPU and memory from the service's own accounts), refreshed
every two seconds, with a filter.

**Stop** and **Restart** really do: a process is asked to end (and is the same process that was listed,
not another that took its number); a service is stopped or restarted through systemd. Both ask first.
What the account may not do is said plainly ("not permitted"), not hidden.

**Blu AOS's own processes are marked Protected** and cannot be stopped from here: the shell, everything it
started, and the session it runs in, up to the display server. So are the services the machine stands on
(systemd's own, D-Bus, the network, the login service ...). The same list is enforced a second time
outside the shell, in `install/polkit.rules`, so the page is not the only thing in the way.

The rules are in `TaskService` (`bluaos/tasks.py`); the machine is `bluaos/system/processes.py`.

## System Info

Settings is what the user prefers; System Info is what the machine is doing. This is a
single-user build: there are no staff, seats or departments of people here (they return
with multi-user).

| section        | shows / does                                                                          |
| -------------- | ------------------------------------------------------------------------------------- |
| Device         | disk, memory, uptime, temperature, Blu AOS version, product number                      |
| Licence        | activation status, plan, renewal, and what is included                                |
| Blu Operations | Blu's departments and installed agents (enable / disable), and scheduled jobs         |
| Connections    | Slack, Mail, Meta, WhatsApp: connect and revoke                                       |
| Security       | device lock status and tamper events                                                  |
| Backup         | status and history, run now, restore                                                  |
| Updates        | system and agents: apply, and roll back to the previous version                       |
| Audit          | who, what, when, newest first; restore a change within 7 days                         |

The header counts what needs a look (tamper events, a failed latest backup, a licence that
isn't active). Rules, in `ControlService`:

- Every change is audited. A change that can be reversed records how, and can be restored for 7 days.
- A **revoked connection cannot be restored** (access has to be authorised again), nor can a
  backup restore or something an agent did; the audit says "can't be undone" instead of offering a button.
- **Restoring a backup** replaces what is on the machine, so it needs an explicit confirmation
  at the service, not just in the page.
- Scheduled jobs are the Processes's jobs: one list, two views.
- Disabling a department switches its agents off without losing each agent's own setting.

**On a real machine only Device is shown** (`bluaos/system/machine.py`): its figures are read from the
machine each time, and temperature shows "No sensor" where there is none. The other seven sections are
built and tested against the stand-in (`bluaos/stubs/control.py`), but have no service behind them yet, so
their tabs are left out instead of showing something invented. A source says which sections it really has
(`sections()`), and the header counts only what is shown.

## App Library

Agents and departments Blu can install, browsed by category. Each entry shows its name, what it
does, the access it asks for (in words), its price or "Included", whether it is installed, and
its **signature state** and signer. Install, update, remove; **Update all**, and roll back one
package or the whole last "update all". Rules, in `LibraryService`:

- **Offline is stated plainly**: a banner says the library needs a connection and what still
  works (what is installed, removing, rolling back, which are local). It never shows an empty page.
- **Only a verified signature installs.** An unsigned or badly signed package is listed with its
  state and the reason, and the service refuses it (the check is repeated at install time, against the
  catalogue's own record, not the page's).
- A **priced package needs its price confirmed**; included ones don't ask.
- A **department brings its agents**, and removing it removes only the ones it brought. If any of
  its agents can't be installed, nothing is.
- Update all carries on past one that fails and reports updated / skipped / failed. Every update
  keeps the version it replaced, so it can be rolled back.

**There is no catalogue service yet, so on a real machine the App Library is not offered at all**: it is
not in the sidebar (`NoCatalogue` in `bluaos/library.py`). The screen and its rules are built and tested
against an invented catalogue (`bluaos/stubs/library.py`).

## First-boot setup

Runs once, before anything else: the sidebar and the bell are off and no other screen opens until
it is finished. Steps: language and region, network, activation key, company name and logo, owner
account, voice enrolment, model preset (default, or advanced to choose), connections, backup
destination, a short tour. Finishing writes `setup_complete` to the settings file; the shell
shows the wizard while that is absent, or with `--setup`.

- **Only connections and the tour are skippable.** Activation and the network have an explicit
  "carry on without" path, recorded as such (the System Info's Licence tab keeps saying
  "not activated"), so a failure is never a dead end. Every activation failure says what to do
  next. Voice can be passed over only when there is no microphone.
- The activation key and the owner's passphrase go to the source and are not kept or returned.
- The default model is the largest preset the machine can hold; a preset that doesn't fit is
  refused. A read-only drive can't be the backup destination; one on this disk is allowed with a
  warning. A logo must be a real PNG or JPEG under 512 KiB (an SVG can carry script).
- Progress is not saved between restarts yet: the flag is written only at the end.

**On a real machine the wizard has the five steps with something real to do** (`bluaos/system/setup.py`):
language and region, network (the Wi-Fi networks NetworkManager finds; a machine that is already on a
network, by cable say, has nothing to do there), company (the name and logo are kept in Blu AOS's settings
folder), owner (the name is kept; the passphrase only as a salted scrypt hash that this account alone can
read), and the tour. Activation, voice, the model preset, connections and backup are built and tested
against the stand-in (`bluaos/stubs/setup.py`), and are not offered until there is something behind them:
a source says which steps it has (`steps()`).

## Plugging in the real thing

Each part of the shell asks a *source* for the machine, through an interface. The real ones are in
`bluaos/system/` (and `bluaos/battery.py`, `bluaos/power.py`, `bluaos/display.py`), and
`bluaos/__main__.py: machine()` is the one place that hands them to the shell. A `ShellWindow` built
anywhere else, in a test or a script, is given the stand-ins in `bluaos/stubs/`, which cannot touch the
machine and show the same thing every time.

| interface | the real one | what it asks |
| --- | --- | --- |
| `controls.ControlsSource` | `system.controls.SystemControlsSource` | `nmcli`, `busctl` (BlueZ), `pactl`/`amixer`, `/sys/class/backlight`, `/dev/rfkill` |
| `battery.BatterySource` | `battery.SystemBatterySource` | `/sys/class/power_supply` |
| `tasks.TaskSource` | `system.processes.SystemTaskSource` | `/proc`, `systemctl`, cgroups |
| `filesystem.StorageSource` | `system.storage.SystemStorage` | `lsblk`, `udisksctl`, the home folder |
| `notifications.NotificationSource` | `system.alerts.SystemNotificationSource` | `statvfs`, the battery, `systemctl --failed`, the reserved space |
| `control.MachineSource` | `system.machine.SystemMachineSource` | `/proc`, `/sys/class/thermal`, `statvfs` |
| `setup.SetupSource` | `system.setup.SystemSetupSource` | the controls source, `/proc/net/route`, the settings folder |
| `display.DisplaySource` | `display.XrandrDisplaySource` | `xrandr` |
| `power.PowerSource` | `power.SystemPowerSource` | `systemctl suspend`, `poweroff`, `reboot` |
| `library.LibrarySource` | `library.NoCatalogue` | nothing: there is no catalogue service |
| `browser.PolicySource`, `VaultSource` | `browser.NoPolicy`, `browser.MemoryVault` | nothing: no policy engine, no keyring |

Every tool is run through `bluaos/system/run.py`, which never raises, gives up after a few seconds, and
asks in the C locale so the answers read the same on every machine. Anything slow is read on a thread of
its own and cached (`bluaos/system/watch.py`). The tests drive the real sources against a scripted machine
(`tests/machine.py`): its tools answer from a script and its `/proc` and `/sys` are folders.

To put a service behind one of the parts that has none (a catalogue, a licence server), implement its
interface and hand it in from `machine()`. The rules, bridges, screens and tests stay as they are.

## The bridge

Web screens talk to the shell through a `QWebChannel` object named `bluaos`
(`bluaos/bridge.py`). Everything crosses as JSON text or scalars:

```js
new QWebChannel(qt.webChannelTransport, (channel) => {
  const bluaos = channel.objects.bluaos;
  bluaos.state((json) => { /* language, timezone, accent, translated strings */ });
  bluaos.setTimezone("Asia/Dhaka", (ok) => {});
  bluaos.stateChanged.connect((json) => {});   // pushed whenever any of it changes
});
```

Each bridge object is exposed only to its own screen (`ScreenHost.expose(name, obj, screens)`):
`bluaos` to Settings, `files` to Files, `tasks` to Processes, `control` to System Info,
`library` to the App Library, `setup` to the wizard. A screen cannot reach another's
bridge, and now that each app has a view of its own, they do not share a channel either. Files and Processes use the same shape, through `connectBridge()` in `screens/_shared/app.js`.

## Clock and calendar

Click the clock to open the calendar. Pick any timezone from the list (type to filter);
the clock, the date line and the calendar all follow it, and the choice is saved to
`~/.config/bluaos/settings.json`. Until you choose, the machine's own timezone is used, and Bangladesh's
(Asia/Dhaka) on a machine with none of its own: an installed Blu AOS machine is on UTC until then, and setup 02's
wizard offered UTC.
Set `BLUAOS_CONFIG_DIR` to keep the settings elsewhere.

**The computer's hardware clock is read, never written** (`bluaos/clock.py`). Windows keeps it in local time, and Blu
AOS starts from its SSD on other people's Windows PCs: on a computer with Windows on an internal disk, the hardware
clock is read in the chosen zone (23:40 in Dhaka is 17:40 UTC; 1.1.8.0 showed 05:40 on the ASUS, six hours ahead),
on any other as UTC. `bluaos-clock.service` sets the system's clock so at every start, and again when another zone is
chosen (the shell writes it to `/var/lib/bluaos/clock/zone`, `bluaos-clock.path`), until the network's time is in.
chrony keeps the network's time without `rtcsync`, so the kernel never copies it into the hardware clock either.

The calendar always shows Gregorian, with the region's own system alongside: its day
numbers under each date, and its month names above the grid. Which systems a region
gets is the `REGION_SYSTEMS` table in `bluaos/calendars.py`:

| region                                   | alongside Gregorian          |
| ---------------------------------------- | ---------------------------- |
| Bangladesh                               | Bengali (revised), Hijri     |
| India                                    | Saka (national calendar)     |
| Nepal                                    | Bikram Sambat (1975-2100 BS) |
| Iran / Afghanistan                       | Solar Hijri                  |
| Saudi Arabia and other Muslim-majority   | Hijri                        |
| Israel                                   | Hebrew                       |
| Ethiopia                                 | Ethiopian                    |
| Thailand / Japan / Taiwan / North Korea  | Buddhist Era / era years / Minguo / Juche |

Hijri is calculated. With `pip install hijridate` it is Umm al-Qura (Saudi Arabia's
official calendar); without, the arithmetic civil calendar. Countries that declare
months by moon sighting can differ by a day.

## How it fits together

- Each open app has a web view of its own (`ScreenHost`) inside its window, with that app's bridge
  and no other; closing the window ends the view. The windows are children of a clear layer over the
  stage (`Stage.windows`), so Blu's presence, painted natively beneath, shows behind them; the layer takes the
  pointer only where a window and its shadow are (a mask), so the dashboard beneath is clicked and pointed at
  through it (1.1.11.0's took every click: the dock's Music buttons did nothing). Where a
  native widget has to sit over a web view (the Browser's pages over its chrome), it is a child of
  the view's container, positioned by hand.
- Colours are defined once in `bluaos/theme.py`. Web screens get them as CSS variables
  (`var(--blu-accent)`, `var(--blu-background)`, ...), injected by `ScreenHost`.
- Anything that wants Blu to react calls `ShellWindow.set_state(BluState.THINKING)`.
- To add an app: copy `screens/blank/` (link `../_shared/app.css` and `app.js` as the others do), add
  an `AppEntry` in `sidebar.py` (with its category), its icon as an SVG in `bluaos/data/icons` and a
  line in `icons.ART` under the same id, its `app.<id>` string in `i18n.py`, and its bridge in
  `ShellWindow._bridges`. `window.launch("name")` opens it.
- The shell's own panels (quick settings, notifications, the sidebar's menus) are native `Flyout`s, not
  web views: they open at once and cost no browser process.
- Blu's accent colour is the one colour the user can change. Native widgets read
  `theme.ACCENT`; the window restyles the top bar and cards and re-sends the palette to every open
  app when `Preferences.accent_changed` fires.
- The window refuses every close request, `QApplication.quit()` included.
  `ShellWindow.leave()` is the one sanctioned way out.

## Not here yet

See [What is real, and what is not yet](#what-is-real-and-what-is-not-yet) for the parts that are built
but have nothing behind them. Besides those: saving setup progress across a restart, snapping or tiling
windows, a window's place being remembered between runs, more than two monitors, a top bar or apps on
the second screen, the Recovery tool that the repair unlock opens, and a developer's terminal that can
change the system (the one there is has the rights of the account Blu AOS runs as).

What the machine shows before the shell starts and after it has gone (the firmware's own logo, a line
from a file-system check) belongs to the machine: the installer makes the start quiet, but it has not
been seen on real hardware yet.

## Browser

The Browser is Blu AOS's own, on the QtWebEngine already in the shell (Chromium underneath; nothing is
forked). Its chrome, meaning tabs, address bar, prompts and the bookmarks/history/privacy panel, is a web
screen like the others. The pages themselves are native web views laid under it inside the Browser's window,
with no bridge: a site cannot reach anything of Blu AOS's.

| | |
| --- | --- |
| Tabs | open, switch, close (up to 20); a link that opens a new window opens a tab |
| Address bar | an address is opened; anything else is a search (`SEARCH_URL` in `bluaos/browser.py`). Back, forward, reload/stop, home |
| Pages that do not load | a site that cannot be reached says so, with a way to try again. A page the server sends with an error status (a missing page, or the "unusual traffic" check Google gives YouTube's visitors on some networks) is shown as the server sent it, and a video or sound file opened by its own address plays in the page |
| Video and sound | H.264, AAC, VP9, Opus and AV1, through PipeWire (YouTube and Facebook play with sound). Nothing that needs DRM (Widevine): Netflix, and the Vimeo videos that ask for it, do not play |
| Bookmarks, history | kept in `browser.json` next to `settings.json`; history is capped at 2000 and searchable; visits Blu made are marked |
| Downloads | saved through the same `DownloadSink` Files uses (`~/Downloads`, or `BLUAOS_DOWNLOADS_DIR`): never overwrite, never follow a symlink, path stripped from the name |
| File uploads | a page's file input opens a small picker that lists only the plain files in the downloads folder (no folders, symlinks or hidden files); nothing else on the disk is reachable |
| Site permissions | camera, microphone and location. A site is asked about every time; "remember" stores the user's own answer, listed under Site permissions and revocable. Anything else a page asks for (notifications, clipboard, screen capture...) is refused |
| Blocked by policy | only http and https pages open. A page the organisation's policy blocks, or an address like `file:` or `javascript:`, shows the reason and a way back, never a broken or empty page |
| Saved logins | write-only. The list shows site and user name; no screen, bridge call or file ever returns a password |
| Private window | its own tabs on an off-the-record profile: no history, no remembered permissions, no cookies or cache on disk. It is discarded when it is closed or when the Browser's window is closed (minimising keeps it). Files you download stay in the downloads folder |
| Clear browsing data | history, cookies and site data (the profile's whole folder is replaced), cache, site permissions, the download list. Bookmarks and saved logins are untouched |

**Blu driving.** While Blu works in the browser a banner says so, with what it is doing and a **Take over**
button; Blu works in a tab of its own (marked), under the same policy as the user. The user takes over by the
button, by using any of the browser's controls, or by clicking or typing in the page. From that moment
every agent action is refused (`not_driving`). While Blu drives, a site's remembered "allow" is not
honoured: it asks again. The agent runtime is a stub: `BrowserSurface.agent_begin / agent_navigate /
agent_login` are its hands, and `Ctrl+Shift+A` under `--dev` hands the Browser to a stand-in Blu.

**Saved logins and Blu.** `BrowserService.fill_login` is the only code that reads a stored password. It
hands it to the page it was saved for (same origin, https or localhost; a different port, scheme or
subdomain is a different site) and returns only whether that happened. `StubVaultSource` holds logins
in memory, so they do not survive a restart until the system keyring is behind `VaultSource`.

Not built, deliberately: extensions, a password-reveal, per-site zoom, tab groups, devtools, printing, sync,
pop-up dialogs from sites (`alert`, `confirm` and `prompt` are suppressed so a page cannot stop the shell).


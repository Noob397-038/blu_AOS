#!/bin/sh
# Run inside the system being built (image/build.sh, stage "config"), as its pretend root.
# Sets the machine up the way a customer gets it: Blu AOS on the screen and nothing else, from the
# first boot. No login prompt, no terminal and no console anywhere, no development flags, no test data.

set -eu
IMAGE=/run/image                 # image/ of the repository, read-only
BLU=/opt/bluaos                  # Blu AOS itself (stage "blu")

# --- files laid in as they are (image/root/), and the system files Blu AOS already has (install/) ---------
cp -a "$IMAGE/root/." /
# They come with the repository's modes (0775 folders, 0664 files: its group may write), and cp -a gives those to
# the folders they land in too (/, /etc, /usr ...). Nothing of the system is writable by anyone but root.
chmod go-w /
(cd "$IMAGE/root" && find . -mindepth 1 \( -type d -o -type f \) -print) | while IFS= read -r path; do
    chmod go-w "/${path#./}"
done
chown -R root:root /etc/systemd/system /etc/systemd/logind.conf.d /etc/systemd/journald.conf.d \
    /etc/systemd/system.conf.d /usr/lib/dracut/modules.d/90bluaos /usr/lib/bluaos
install -D -m 644 "$BLU/install/xorg.conf" /etc/X11/xorg.conf.d/10-bluaos.conf
install -D -m 644 "$BLU/install/polkit.rules" /etc/polkit-1/rules.d/49-bluaos.rules
install -D -m 644 "$BLU/install/udev.rules" /etc/udev/rules.d/90-bluaos.rules
install -D -m 600 "$BLU/install/netplan.yaml" /etc/netplan/90-bluaos.yaml
chmod 600 /etc/netplan/*.yaml
chmod 755 /usr/lib/bluaos/screen /usr/lib/bluaos/drivers-needed /usr/lib/bluaos/computer-drive /usr/lib/dracut/modules.d/90bluaos/*.sh
# NetworkManager reads a connection only when no one else may (Mobile data: image/root/usr/lib/NetworkManager).
chown -R root:root /usr/lib/NetworkManager/system-connections /etc/tlp.d
chmod 600 /usr/lib/NetworkManager/system-connections/*.nmconnection
chmod 644 /etc/nftables.conf /etc/tlp.d/*.conf
mkdir -p /usr/share/plymouth/themes/bluaos
install -m 644 "$IMAGE/plymouth/bluaos.plymouth" "$IMAGE/plymouth/bluaos.script" /usr/share/plymouth/themes/bluaos/

# The signed boot loaders, as Ubuntu's installer image carries them (shim signed for Microsoft's key,
# GRUB and the kernel signed by Canonical): the installer copies them to the disk. They start with
# Secure Boot on.
install -D -m 644 /run/out/efi/bootx64.efi /usr/lib/bluaos/efi/shimx64.efi
install -D -m 644 /run/out/efi/grubx64.efi /usr/lib/bluaos/efi/grubx64.efi
install -D -m 644 /run/out/efi/mmx64.efi /usr/lib/bluaos/efi/mmx64.efi
install -D -m 644 /run/out/grub/unicode.pf2 /usr/lib/bluaos/grub/unicode.pf2

# --- the account Blu AOS runs as: always number 1000, so every file on Data belongs to it everywhere ------
if ! getent group blu >/dev/null; then groupadd --gid 1000 blu; fi
if ! id blu >/dev/null 2>&1; then
    useradd --uid 1000 --gid 1000 --home-dir /home/blu --create-home --shell /usr/sbin/nologin --comment "Blu AOS" blu
fi
passwd --lock blu >/dev/null
for group in audio video render netdev bluetooth plugdev input; do
    if getent group "$group" >/dev/null; then usermod -aG "$group" blu; fi
done
for folder in Documents Downloads Pictures Music; do install -d -m 755 -o blu -g blu "/home/blu/$folder"; done
passwd --lock root >/dev/null
# Where the shell says which zone the person chose, for the time read from the hardware clock (bluaos/clock.py).
install -d -m 755 -o blu -g blu /var/lib/bluaos/clock
# Updates (bluaos/update.py): the shell asks in a folder of its own; the updater keeps its record where only it can.
install -d -m 755 -o blu -g blu /var/lib/bluaos/update
install -d -m 700 -o root -g root /var/lib/bluaos/update-state

# --- Blu, when the image carries it (/opt/blu, blu-theAGENT): its own accounts, the shell's account in two of its
# groups (Blu's sockets; the quarantine, for the recorder and push-to-talk), and its services, which start with the
# machine. The session's and the updater's network traffic is counted for the circuit breakers (watch-only).
if [ -d /opt/blu ]; then
    systemd-sysusers /usr/lib/sysusers.d/blu.conf
    # Every one of Blu's services, whatever the bundle carries (1.2.33.7 left out blu-reach, so Blu's mail never ran):
    # the build stops if one does not end up enabled.
    units=$(cd /usr/lib/systemd/system && ls blu-*.service)
    [ -n "$units" ] || { echo "configure.sh: Blu's bundle has no services" >&2; exit 1; }
    systemctl enable $units
    for unit in $units; do
        systemctl is-enabled --quiet "$unit" || { echo "configure.sh: $unit is not enabled" >&2; exit 1; }
    done
    for unit in bluaos bluaos-update; do
        mkdir -p "/etc/systemd/system/$unit.service.d"
        printf '[Service]\nIPAccounting=yes\n' > "/etc/systemd/system/$unit.service.d/blu-breakers.conf"
    done
    id -nG blu | grep -qw blu-sockets || { echo "configure.sh: the blu account is not in blu-sockets" >&2; exit 1; }
fi

# --- what starts, and what never does ----------------------------------------------------------------------
systemctl set-default multi-user.target
# Blu AOS's own first, and they must take; the system's one by one (one that is not there, such as
# timesyncd where chrony keeps the time, must not stop the others).
systemctl enable bluaos.service bluaos-installer.service bluaos-drivers.service bluaos-clock.service bluaos-clock.path \
    bluaos-update.path bluaos-update-commit.service bluaos-apps.path
for unit in NetworkManager.service bluetooth.service udisks2.service chrony.service systemd-timesyncd.service \
    nftables.service ModemManager.service tlp.service thermald.service; do
    systemctl enable "$unit" >/dev/null 2>&1 || true
done
# Sound chips their firmware describes wrong (bluaos/system/hdafix.py: the ASUS X513EA's headset microphone).
systemctl enable bluaos-audio-fixes.service
# These must be on: the session, the drivers, the network, the firewall (no connection comes in), mobile
# data, and the laptop's battery and heat.
for wants in multi-user.target.wants/bluaos-audio-fixes.service multi-user.target.wants/bluaos.service multi-user.target.wants/bluaos-installer.service \
    multi-user.target.wants/bluaos-drivers.service sysinit.target.wants/bluaos-clock.service \
    paths.target.wants/bluaos-clock.path paths.target.wants/bluaos-update.path paths.target.wants/bluaos-apps.path \
    multi-user.target.wants/bluaos-update-commit.service multi-user.target.wants/NetworkManager.service \
    sysinit.target.wants/nftables.service multi-user.target.wants/ModemManager.service \
    multi-user.target.wants/tlp.service multi-user.target.wants/thermald.service; do
    [ -L "/etc/systemd/system/$wants" ] || { echo "configure.sh: ${wants#*/} is not switched on ($wants)" >&2; exit 1; }
done
systemctl --global enable pipewire.socket pipewire-pulse.socket wireplumber.service 2>/dev/null || true
# No login prompt on any screen, no console to fall into, no shell when something fails.
systemctl mask getty@.service autovt@.service serial-getty@.service console-getty.service \
    container-getty@.service emergency.service rescue.service debug-shell.service >/dev/null
# Ubuntu's own updaters and background chores: Blu AOS is updated as one image, and these only write.
for unit in apt-daily.timer apt-daily-upgrade.timer apt-daily.service apt-daily-upgrade.service \
    motd-news.timer motd-news.service fwupd-refresh.timer fwupd.service man-db.timer e2scrub_all.timer \
    e2scrub_reap.service dpkg-db-backup.timer systemd-networkd.service systemd-networkd.socket \
    systemd-networkd-wait-online.service NetworkManager-wait-online.service \
    netplan-wpa@.service ua-reboot-cmds.service ua-timer.timer ubuntu-advantage.service \
    open-vm-tools.service multipathd.service multipathd.socket networkd-dispatcher.service; do
    systemctl mask "$unit" >/dev/null 2>&1 || true
done
mkdir -p /var/log/journal                    # the journal is kept (on State), for "Collect logs"

# --- the time: the network's, never written back to the computer's hardware clock ---------------------------------
# Windows keeps the hardware clock in local time, and Blu AOS starts on other people's Windows PCs from its SSD: it reads
# the hardware clock as the computer keeps it (bluaos-clock.service) and never changes it. Ubuntu's chrony asks the
# kernel to copy the system's time into the hardware clock every 11 minutes (rtcsync): 1.1.8.0 did so on the ASUS.
sed -i '/^[[:space:]]*rtcsync/d' /etc/chrony/chrony.conf
if grep -Eqs '^[[:space:]]*(rtcsync|rtcfile|hwclockfile)' /etc/chrony/chrony.conf /etc/chrony/conf.d/*.conf; then
    echo "configure.sh: chrony would still write the hardware clock (/etc/chrony)" >&2; exit 1
fi

# --- the machine's name and its own identity ----------------------------------------------------------------
echo bluaos > /etc/hostname
printf '127.0.0.1\tlocalhost\n127.0.1.1\tbluaos\n::1\t\tlocalhost ip6-localhost ip6-loopback\n' > /etc/hosts
rm -f /etc/machine-id
: > /etc/machine-id                          # made at the first start (the initrd), kept on State
chmod 444 /etc/machine-id
rm -f /var/lib/dbus/machine-id
ln -s /etc/machine-id /var/lib/dbus/machine-id
printf 'LANG=C.UTF-8\n' > /etc/default/locale
ln -sf /usr/share/zoneinfo/Etc/UTC /etc/localtime
echo Etc/UTC > /etc/timezone

# --- Blu AOS's name wherever the system names itself ----------------------------------------------------------
. /usr/lib/os-release
version=${VERSION_ID:-26.04}
cat > /usr/lib/os-release <<EOF
PRETTY_NAME="Blu AOS"
NAME="Blu AOS"
VERSION_ID="$version"
VERSION="Blu AOS"
ID=ubuntu
ID_LIKE=debian
HOME_URL="https://bluaos.invalid/"
VENDOR_NAME="OceanBlu Technologies & Ventures Ltd."
VERSION_CODENAME=${VERSION_CODENAME:-resolute}
EOF
ln -sf ../usr/lib/os-release /etc/os-release
printf 'DISTRIB_ID=Ubuntu\nDISTRIB_RELEASE=%s\nDISTRIB_CODENAME=%s\nDISTRIB_DESCRIPTION="Blu AOS"\n' \
    "$version" "${VERSION_CODENAME:-resolute}" > /etc/lsb-release
printf 'Blu AOS\n\n' > /etc/issue
printf 'Blu AOS\n' > /etc/issue.net
rm -f /etc/update-motd.d/* /etc/legal

# --- the boot splash ------------------------------------------------------------------------------------------
mkdir -p /etc/plymouth
printf '[Daemon]\nTheme=bluaos\nShowDelay=0\nDeviceTimeout=8\n' > /etc/plymouth/plymouthd.conf
update-alternatives --quiet --install /usr/share/plymouth/themes/default.plymouth default.plymouth \
    /usr/share/plymouth/themes/bluaos/bluaos.plymouth 200 2>/dev/null || true
update-alternatives --quiet --set default.plymouth /usr/share/plymouth/themes/bluaos/bluaos.plymouth 2>/dev/null || true
# Ubuntu's text theme names the distribution: it never shows here.
rm -rf /usr/share/plymouth/themes/ubuntu-text /usr/share/plymouth/themes/ubuntu-logo /usr/share/plymouth/ubuntu-logo.png

# --- no terminal: not even the developer's one in the repair screen -----------------------------------------
mkdir -p /usr/lib/bluaos
printf 'Blu AOS image: this machine has no terminal (bluaos/system/terminal.py).\n' > /usr/lib/bluaos/no-terminal
chmod 644 /usr/lib/bluaos/no-terminal

# --- where the disk's parts are attached ----------------------------------------------------------------------
mkdir -p /state /var/lib/bluaos/models
chmod 755 /state

# --- nothing of the build left behind ---------------------------------------------------------------------------
rm -f /usr/sbin/policy-rc.d
rm -rf /var/lib/apt/lists/* /var/cache/apt/*.bin /var/cache/debconf/*-old /var/lib/dpkg/*-old
rm -rf /var/log/* /var/tmp/* /tmp/* /root/.cache /root/.bash_history /var/crash/*
mkdir -p /var/log/journal /var/lib/apt/lists/partial
rm -rf /usr/share/doc-base /usr/share/man/* /usr/share/info/*
find /usr/share/doc -mindepth 2 ! -name 'copyright' -delete 2>/dev/null || true
rm -f /etc/ssh/ssh_host_*

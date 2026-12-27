#!/bin/sh
# Turn a fresh Ubuntu Server into a Blu AOS machine: it starts straight into Blu AOS, on its own
# screen, with no login prompt, no terminal and no desktop.
#
#   sudo scripts/install.sh               install Blu AOS (or put a newer copy in), then restart
#   scripts/install.sh --check            change nothing: say whether this machine is ready
#   sudo scripts/install.sh --uninstall   give the machine its ordinary login back
#
#   --yes       do not ask before starting          --reboot    restart the machine when done
#   --stage DIR write the system files under DIR instead of on the machine, and do nothing else
#
# What it does, in order (each step can be run again safely):
#   1. installs what Blu AOS runs on: the display server, Qt, and the system services it talks to
#      (NetworkManager, BlueZ, PipeWire with its Bluetooth sound, UDisks);
#   2. makes the account Blu AOS runs as, "blu": an ordinary account nobody can sign in to;
#   3. reserves Blu AOS's system space, a fixed 64 GiB area with its own file system, puts Blu AOS in
#      it, and attaches it read-only at /opt/bluaos. No drive is repartitioned or reformatted: the
#      area is a file of exactly that size on the system drive;
#   4. installs bluaos.service, which starts Blu AOS on the first screen and starts it again if it
#      stops, and takes the login prompt off that screen;
#   5. makes the machine start quietly: no boot menu, no text.
# The network is handed to NetworkManager at the next start, not before, so a connection this is
# being run over is not dropped half way. SSH is left exactly as it is: it is the way back in.

set -eu

HERE=$(cd "$(dirname "$0")/.." && pwd)
ACCOUNT=blu
AREA=/opt/bluaos
IMAGE_DIR=/var/lib/bluaos
IMAGE=$IMAGE_DIR/system.img
AREA_BYTES=68719476736          # 64 GiB. Fixed: Blu AOS's space is this size on every machine.
SPARE_BYTES=4294967296          # what must be left over on the system drive afterwards (4 GiB)
RELEASE="bluaos screens scripts install README.md"

# The display server and its pieces, named one by one: no desktop comes with them.
PACKAGES_SCREEN="xserver-xorg-core xserver-xorg-input-libinput xinit xauth x11-xserver-utils libgl1-mesa-dri dmz-cursor-theme"
PACKAGES_SHELL="python3 python3-pyqt6 python3-pyqt6.qtwebengine python3-pyqt6.qtqml fonts-noto-core fonts-noto-color-emoji fonts-dejavu-mono python3-cryptography"
# Music: GStreamer plays mp3, m4a/aac (libav), flac, wav and ogg (bluaos/sound.py), and hears what the computer plays.
PACKAGES_MEDIA="gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-pulseaudio gstreamer1.0-libav gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 python3-gst-1.0"
# pipewire-audio is what makes PipeWire the machine's sound system whole: it brings ALSA's own programs to it,
# and the part that lets a Bluetooth headset or speaker be played through and heard through.
PACKAGES_MACHINE="bluez pipewire pipewire-audio pipewire-pulse wireplumber pulseaudio-utils alsa-utils udisks2 upower polkitd wpasupplicant"
PACKAGES_APPS="python3-lxml python3-pil poppler-utils"                        # for apps in their sandbox; PDFs for Blu
# network-manager-config-connectivity-ubuntu has NetworkManager try the way out every few minutes, which is how
# it knows a network that wants signing in to (a hotel's, a café's) from one that is simply connected.
PACKAGES_NETWORK="network-manager network-manager-config-connectivity-ubuntu"     # last, and not started until the machine restarts

# Each file in install/, where it goes, and its permissions.
system_files() {
    cat <<'EOF'
bluaos.service    /etc/systemd/system/bluaos.service       644
opt-bluaos.mount  /etc/systemd/system/opt-bluaos.mount     644
xorg.conf         /etc/X11/xorg.conf.d/10-bluaos.conf      644
polkit.rules      /etc/polkit-1/rules.d/49-bluaos.rules    644
udev.rules        /etc/udev/rules.d/90-bluaos.rules        644
grub.cfg          /etc/default/grub.d/99-bluaos.cfg        644
netplan.yaml      /etc/netplan/90-bluaos.yaml              600
EOF
}

usage() { sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; }
say()   { printf '%s\n' "$*"; }
step()  { printf '\n==> %s\n' "$*"; }
fail()  { printf 'install.sh: %s\n' "$*" >&2; exit 1; }
have()  { command -v "$1" >/dev/null 2>&1; }
gib()   { echo $(( $1 / 1073741824 )); }

MODE=install
ROOT=
YES=no
REBOOT=no
while [ $# -gt 0 ]; do
    case "$1" in
        --check) MODE=check ;;
        --uninstall) MODE=uninstall ;;
        --stage) [ $# -ge 2 ] || fail "--stage needs a folder"; MODE=stage; ROOT=$2; shift ;;
        --yes|-y) YES=yes ;;
        --reboot) REBOOT=yes ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; fail "unknown option: $1" ;;
    esac
    shift
done

# --- what can be found out without changing anything ------------------------------------------

# Free bytes on the file system that holds (or will hold) the folder $1.
free_bytes() {
    folder=$1
    while [ ! -d "$folder" ]; do folder=$(dirname "$folder"); done
    df -B1 --output=avail "$folder" 2>/dev/null | tail -n 1 | tr -d ' '
}

missing_packages() {
    for package in $PACKAGES_SCREEN $PACKAGES_SHELL $PACKAGES_MEDIA $PACKAGES_MACHINE $PACKAGES_APPS $PACKAGES_NETWORK; do
        apt-cache show "$package" >/dev/null 2>&1 || printf '%s ' "$package"
    done
}

# Whether this copy still carries the development repair keys: two fixed secrets, the same on every machine,
# written in the clear in bluaos/repair.py. Such a copy is for development machines and must never reach a customer.
carries_development_keys() {
    grep -q "NEVER_SHIP" "$HERE/bluaos/repair.py" 2>/dev/null
}

# Whether Blu AOS's space is already set aside: yes, no, or "hidden" (it is an administrator's to look at).
space_reserved() {
    if [ -f "$IMAGE" ]; then echo yes
    elif [ -d "$IMAGE_DIR" ] && [ ! -r "$IMAGE_DIR" ]; then echo hidden
    else echo no; fi
}

# Says what stands in the way, one line each; nothing if the machine is ready.
problems() {
    [ -r /etc/os-release ] && grep -q '^ID=ubuntu$' /etc/os-release || say "this is not Ubuntu (it was written for Ubuntu Server 26.04)"
    [ -d /run/systemd/system ] || say "systemd is not running this machine"
    have apt-get || say "there is no apt-get to install packages with"
    for file in $RELEASE; do
        [ -e "$HERE/$file" ] || say "this copy of Blu AOS is incomplete: $file is missing"
    done
    case "$HERE/" in "$AREA"/*) say "this copy is the installed one: run install.sh from the copy you want to install" ;; esac
    if id "$ACCOUNT" >/dev/null 2>&1; then
        [ "$(getent passwd "$ACCOUNT" | cut -d: -f5)" = "Blu AOS" ] ||
            say "an account called \"$ACCOUNT\" already exists and is not Blu AOS's: it is left alone"
    fi
    if [ "$(space_reserved)" = no ]; then
        free=$(free_bytes "$IMAGE_DIR")
        if [ -z "$free" ]; then
            say "cannot tell how much room there is under $IMAGE_DIR"
        elif [ "$free" -lt $((AREA_BYTES + SPARE_BYTES)) ]; then
            say "not enough room: Blu AOS's system space is 64 GiB and $(gib "$free") GiB is free where $IMAGE_DIR is (see \"Not enough room\" in the README)"
        fi
    fi
    if have apt-cache; then
        missing=$(missing_packages)
        [ -z "$missing" ] || say "these packages are not known to this machine (run: sudo apt-get update): $missing"
    fi
    # A release is never made from a copy that still carries the development repair keys.
    if [ "${BLUAOS_RELEASE:-0}" = 1 ] && carries_development_keys; then
        say "this copy carries development repair keys (bluaos/repair.py): it cannot be installed as a release"
    fi
}

check() {
    say "Blu AOS installer: looking at this machine ($(hostname)); nothing is changed."
    . /etc/os-release 2>/dev/null && say "  system:  ${PRETTY_NAME:-unknown}"
    say "  copy:    $HERE"
    case "$(space_reserved)" in
        yes) say "  space:   already reserved ($IMAGE)" ;;
        hidden) say "  space:   $IMAGE_DIR is there already (run with sudo to look inside)" ;;
        *) say "  space:   64 GiB to reserve; $(gib "$(free_bytes "$IMAGE_DIR")") GiB free where $IMAGE_DIR will be" ;;
    esac
    if carries_development_keys; then
        say "  keys:    DEVELOPMENT repair keys, the same on every machine: for our own machines only, never a customer's"
    fi
    found=$(problems)
    if [ -n "$found" ]; then
        say ""; say "Not ready:"; printf '%s\n' "$found" | sed 's/^/  - /'
        return 1
    fi
    say ""; say "Ready. To install:  sudo $0"
}

# --- the steps ------------------------------------------------------------------------------------

install_packages() {
    step "Installing what Blu AOS runs on"
    export DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1
    apt-get update || fail "could not reach the package servers: this step needs the internet"
    # shellcheck disable=SC2086
    apt-get install -y --no-install-recommends $PACKAGES_SCREEN
    # shellcheck disable=SC2086
    apt-get install -y $PACKAGES_SHELL $PACKAGES_MEDIA $PACKAGES_MACHINE $PACKAGES_APPS
    # NetworkManager is installed but not started: it takes the network over at the next start,
    # together with the change in /etc/netplan, and not while this is running.
    held=no
    if ! systemctl is-active --quiet NetworkManager.service; then
        systemctl mask --runtime NetworkManager.service >/dev/null 2>&1 && held=yes
    fi
    # shellcheck disable=SC2086
    apt-get install -y $PACKAGES_NETWORK
    [ "$held" = no ] || systemctl unmask --runtime NetworkManager.service >/dev/null 2>&1 || true
}

make_account() {
    step "Making the account Blu AOS runs as"
    if ! id "$ACCOUNT" >/dev/null 2>&1; then
        useradd --create-home --shell /usr/sbin/nologin --comment "Blu AOS" "$ACCOUNT"
    fi
    for group in audio video render netdev bluetooth plugdev; do
        if getent group "$group" >/dev/null; then usermod -aG "$group" "$ACCOUNT"; fi
    done
    home=$(getent passwd "$ACCOUNT" | cut -d: -f6)
    for folder in Documents Downloads Pictures; do
        install -d -m 755 -o "$ACCOUNT" -g "$ACCOUNT" "$home/$folder"
    done
}

reserve_space() {
    if [ -f "$IMAGE" ]; then
        [ "$(stat -c %s "$IMAGE")" -eq "$AREA_BYTES" ] || fail "$IMAGE is not 64 GiB: it is left alone. Move it away to start afresh."
        return 0
    fi
    step "Reserving Blu AOS's system space (64 GiB)"
    install -d -m 700 -o root -g root "$IMAGE_DIR"
    rm -f "$IMAGE.new"
    fallocate -l "$AREA_BYTES" "$IMAGE.new" || { rm -f "$IMAGE.new"; fail "could not set 64 GiB aside under $IMAGE_DIR"; }
    chmod 600 "$IMAGE.new"
    mkfs.ext4 -q -F -L BLUAOS -m 0 "$IMAGE.new" || { rm -f "$IMAGE.new"; fail "could not make the file system for Blu AOS's space"; }
    mv "$IMAGE.new" "$IMAGE"
}

WORK=
detach_work() {
    [ -n "$WORK" ] || return 0
    umount "$WORK" 2>/dev/null || true
    rmdir "$WORK" 2>/dev/null || true
    WORK=
}

fill_space() {
    step "Putting Blu AOS in its system space"
    # Blu AOS is stopped while its files change; the space is only ever writable here, somewhere
    # nothing else looks, and never at /opt/bluaos.
    systemctl stop bluaos.service 2>/dev/null || true
    if mountpoint -q "$AREA"; then umount "$AREA" || fail "$AREA is in use: stop what is using it and run this again"; fi
    WORK=$(mktemp -d /run/bluaos-install.XXXXXX)
    trap detach_work EXIT
    mount -o loop,rw,nosuid,nodev "$IMAGE" "$WORK"
    for item in $RELEASE; do rm -rf "${WORK:?}/$item"; done
    # shellcheck disable=SC2086
    (cd "$HERE" && tar --exclude=__pycache__ --exclude='*.pyc' -cf - $RELEASE) | tar -C "$WORK" --no-same-owner -xf -
    chown -R root:root "$WORK"
    chmod -R u=rwX,go=rX "$WORK"
    chmod 755 "$WORK/scripts/"*.sh
    # Compiled once here: nothing can write there afterwards, the shell included.
    python3 -m compileall -q -d "$AREA/bluaos" "$WORK/bluaos" >/dev/null 2>&1 || true
    sync
    umount "$WORK"
    rmdir "$WORK"
    WORK=
    trap - EXIT
}

put_system_files() {
    system_files | while read -r name dest mode; do
        case "$dest" in
            /etc/netplan/*) [ -n "$ROOT" ] || [ -d /etc/netplan ] || continue ;;      # only where netplan sets the network up
            /etc/default/grub.d/*) [ -n "$ROOT" ] || [ -f /etc/default/grub ] || continue ;;   # only where GRUB starts the machine
        esac
        mkdir -p "$ROOT$(dirname "$dest")"
        install -m "$mode" "$HERE/install/$name" "$ROOT$dest"
    done
}

switch_on() {
    step "Making Blu AOS what this machine starts"
    put_system_files
    systemctl daemon-reload
    systemctl enable --now opt-bluaos.mount
    mountpoint -q "$AREA" || fail "Blu AOS's system space did not attach at $AREA (see: systemctl status opt-bluaos.mount)"
    case ",$(findmnt -n -o OPTIONS "$AREA")," in
        *,ro,*) ;;
        *) fail "Blu AOS's system space is attached, but not read-only" ;;
    esac
    systemctl enable bluaos.service
    systemctl mask getty@tty1.service >/dev/null          # no login prompt on Blu AOS's screen
    systemctl enable NetworkManager.service bluetooth.service udisks2.service >/dev/null 2>&1 || true
    systemctl --global enable pipewire.socket pipewire-pulse.socket wireplumber.service >/dev/null 2>&1 || true
    udevadm control --reload 2>/dev/null || true
    udevadm trigger --subsystem-match=backlight --action=add 2>/dev/null || true
    if [ -d /etc/cloud ] && [ ! -e /etc/cloud/cloud-init.disabled ]; then
        # cloud-init has done its work (this machine is installed) and writes on the screen at every start.
        echo "disabled by Blu AOS's installer" > /etc/cloud/cloud-init.disabled
    fi
    if [ -f /etc/default/grub ] && have update-grub; then
        update-grub >/dev/null 2>&1 || say "  (the boot menu could not be updated: the machine will still start, but may show text)"
    fi
}

uninstall() {
    step "Giving the machine its ordinary login back"
    systemctl disable --now bluaos.service 2>/dev/null || true
    systemctl unmask getty@tty1.service >/dev/null 2>&1 || true
    systemctl disable --now opt-bluaos.mount 2>/dev/null || true
    system_files | while read -r name dest mode; do rm -f "$dest"; done
    if [ -f /etc/cloud/cloud-init.disabled ] && grep -q "Blu AOS" /etc/cloud/cloud-init.disabled; then
        rm -f /etc/cloud/cloud-init.disabled
    fi
    systemctl daemon-reload
    udevadm control --reload 2>/dev/null || true
    if [ -f /etc/default/grub ] && have update-grub; then update-grub >/dev/null 2>&1 || true; fi
    say ""
    say "Done. At the next start this machine shows its ordinary login, and the network goes back"
    say "to how it was set up before. Left in place, in case Blu AOS is wanted again:"
    say "  the account \"$ACCOUNT\" and its files    (remove with: sudo deluser --remove-home $ACCOUNT)"
    say "  Blu AOS's 64 GiB system space            (remove with: sudo rm -r $IMAGE_DIR)"
    say "  the packages that were installed"
}

# --- which of them to do ----------------------------------------------------------------------------

case "$MODE" in
    check)
        check
        exit $?
        ;;
    stage)
        mkdir -p "$ROOT"
        put_system_files
        say "The system files are under $ROOT; nothing on this machine was changed."
        exit 0
        ;;
esac

[ "$(id -u)" -eq 0 ] || fail "this changes the system: run it with sudo (or see what it would do first: $0 --check)"

if [ "$MODE" = uninstall ]; then
    uninstall
    exit 0
fi

found=$(problems)
if [ -n "$found" ]; then
    say "This machine is not ready for Blu AOS:"
    printf '%s\n' "$found" | sed 's/^/  - /'
    exit 1
fi

if [ "$YES" != yes ]; then
    say "This turns this machine ($(hostname)) into a Blu AOS machine:"
    say "  - it will start straight into Blu AOS, with no login prompt on its screen;"
    say "  - 64 GiB of its system drive is set aside for Blu AOS;"
    say "  - NetworkManager takes over its network at the next start."
    if carries_development_keys; then
        say "  - it carries DEVELOPMENT repair keys, the same on every machine: it must never be given to a customer."
    fi
    say "SSH is left as it is, and \"sudo $0 --uninstall\" gives the ordinary login back."
    printf 'Go on? [y/N] '
    read -r answer || answer=
    case "$answer" in y|Y|yes|YES) ;; *) say "Nothing was changed."; exit 1 ;; esac
fi

install_packages
make_account
reserve_space
fill_space
switch_on

say ""
say "Blu AOS is installed. Restart the machine and it starts straight into it:  sudo reboot"
if carries_development_keys; then
    say "This is a development copy: its repair keys are the same on every machine. It must never be given to a customer."
fi
say "(Before that, nothing on the screen or the network has changed.)"
if [ "$REBOOT" = yes ]; then
    say "Restarting now."
    systemctl reboot
fi

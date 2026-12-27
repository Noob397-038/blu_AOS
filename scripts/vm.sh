#!/bin/sh
# The Blu AOS installer image in a virtual machine, on this computer's own screen (no desktop, no VNC):
# a blank virtual disk, the image as its USB pendrive, UEFI with Secure Boot on. Installed as the command
# "bluvm" (~/.local/bin/bluvm), to be typed at the computer itself, logged in on its own screen.
#
#   bluvm          start it (the first time, it installs what it needs: cage, QEMU and its firmware)
#   bluvm new      start again from a blank disk and a fresh copy of the image
#   bluvm bios     start it the older BIOS way instead of UEFI
#
# It runs full screen. Ctrl+Alt+G lets go of the keyboard and mouse; closing QEMU (or the machine powering
# off) ends it. Everything lives in ~/bluaos-vm. It needs about 2 GB of memory while it runs.

set -eu
DIR=$HOME/bluaos-vm
IMAGE=${BLUAOS_IMAGE:-$HOME/bluaos-build/out/bluaos.iso}
MEMORY=${BLUAOS_VM_MEMORY:-2048}
PACKAGES="cage qemu-system-x86 qemu-system-gui ovmf seabios"

mode=uefi
for arg in "$@"; do
    case "$arg" in
        new) rm -f "$DIR/disk.img" "$DIR/stick.img" "$DIR/vars.fd" ;;
        bios) mode=bios ;;
        *) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
    esac
done

missing=
for package in $PACKAGES; do
    dpkg-query -W -f '${Status}' "$package" 2>/dev/null | grep -q "install ok installed" || missing="$missing $package"
done
if [ -n "$missing" ]; then
    echo "bluvm: installing what the virtual machine needs:$missing"
    # shellcheck disable=SC2086
    sudo apt-get install -y --no-install-recommends $missing
fi
[ -e /dev/kvm ] || { echo "bluvm: no /dev/kvm: switch on virtualization (Intel VT-x) in the computer's setup screen"; exit 1; }
[ -f "$IMAGE" ] || { echo "bluvm: no image at $IMAGE (build it: image/build.sh)"; exit 1; }

mkdir -p "$DIR"
[ -f "$DIR/disk.img" ] || truncate -s 256G "$DIR/disk.img"          # blank, and takes room only as it is written
[ -f "$DIR/stick.img" ] || cp "$IMAGE" "$DIR/stick.img"             # a copy: the installer writes its logs on it

if [ "$mode" = uefi ]; then
    [ -f "$DIR/vars.fd" ] || cp /usr/share/OVMF/OVMF_VARS_4M.ms.fd "$DIR/vars.fd"   # Microsoft's keys: Secure Boot on
    set -- -machine q35,smm=on -global driver=cfi.pflash01,property=secure,value=on \
        -drive if=pflash,format=raw,unit=0,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.secboot.fd \
        -drive if=pflash,format=raw,unit=1,file="$DIR/vars.fd" \
        -drive if=none,id=stick,format=raw,file="$DIR/stick.img" -device usb-storage,drive=stick,bootindex=2
else
    # A BIOS starts only the first disk in its order: the pendrive until something is installed, then the disk.
    stick=0
    [ "$(od -An -tx1 -j510 -N2 "$DIR/disk.img" | tr -d ' \n')" = 55aa ] && stick=2
    set -- -machine q35 -drive if=none,id=stick,format=raw,file="$DIR/stick.img" -device ide-hd,drive=stick,bus=ide.0,bootindex=$stick
fi

# cage: a compositor that shows one program full screen and nothing else. The software renderer needs no
# graphics drivers beyond the kernel's.
export WLR_RENDERER=pixman
exec cage -- qemu-system-x86_64 -enable-kvm -cpu host -smp 2 -m "$MEMORY" "$@" \
    -device qemu-xhci -device usb-tablet -vga std -display gtk,full-screen=on,gl=off,zoom-to-fit=on \
    -drive if=none,id=disk,format=raw,file="$DIR/disk.img" -device virtio-blk-pci,drive=disk,bootindex=1 \
    -nic user,model=virtio-net-pci -name "Blu AOS test machine"

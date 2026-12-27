#!/bin/sh
# Run inside the system being built (image/build.sh, stage "boot"), as its pretend root.
# Makes the start-up system (initrd) every Blu AOS machine starts with: one for all hardware, with
# Blu AOS's own module (it finds and checks the system: image/root/usr/lib/dracut/modules.d/90bluaos)
# and the boot splash. The configuration is image/root/etc/dracut.conf.d/50-bluaos.conf.

set -eu
kver=$(ls /usr/lib/modules | sort -V | tail -n 1)
[ -n "$kver" ] || { echo "initrd.sh: no kernel modules" >&2; exit 1; }
dracut --force --quiet --no-hostonly --kver "$kver" /boot/initrd.bluaos
# Check what came out: the module, the splash, the theme's pictures, and what the module calls.
listing=$(lsinitrd /boot/initrd.bluaos 2>/dev/null)
for wanted in lib/bluaos-lib.sh usr/share/plymouth/themes/bluaos/bluaos.script \
              usr/share/plymouth/themes/bluaos/card.png usr/share/plymouth/themes/bluaos/msg-system-damaged.png \
              veritysetup plymouthd erofs.ko overlay.ko; do
    case "$listing" in
        *"$wanted"*) ;;
        *) echo "initrd.sh: the initrd lacks $wanted" >&2; exit 1 ;;
    esac
done
echo "initrd: $(du -h /boot/initrd.bluaos | cut -f1) for kernel $kver"

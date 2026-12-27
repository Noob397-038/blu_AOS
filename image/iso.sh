#!/bin/sh
# Put the Blu AOS installer image together (image/build.sh, stage "iso"):  iso.sh WORK TREE OUT.iso
#
# One image for every kind of start: written to a pendrive byte for byte (balenaEtcher, Rufus in "DD
# image" mode, dd), it starts on UEFI machines (Secure Boot on or off) and on older BIOS machines, in the
# same way Ubuntu's own installer image does, with the same signed boot loaders. It also starts from a
# DVD, or as a CD in a virtual machine.
#
# The pendrive carries three parts, in an MBR and nothing else (no GPT), as Debian's installer images are laid out:
#   1  the image itself (ISO 9660, named BLUAOS): the boot loader's files and Blu AOS's system. Its entry is
#      active and of type 0x00: BIOS machines that start only from a disk with an active entry find one, and UEFI
#      firmware passes over an entry of type 0
#   2  the EFI system partition the firmware starts from (shim, GRUB), type 0xEF
#   3  BLUAOS_LOGS, a small writable FAT part (0x0E): the installer saves its log there when something goes
#      wrong, and "Collect logs" saves an installed machine's logs there, to be brought back to us
# With no GPT, every firmware reads the same MBR: newer firmware finds no GPT and reads it, older firmware reads only
# it (the Dell Inspiron 7348's, setup 01), and strict firmware has nothing to refuse (the ASUS VivoBook 15's, which
# never offered 1.1.8.0's pendrive with its hybrid MBR, setup 04). pendrive-layout.py checks the result.

set -eu
WORK=$1
TREE=$2
ISO=$3
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$WORK/rootfs
PARTS=$WORK/parts
LOGS_MIB=64

fail() { printf 'iso.sh: %s\n' "$*" >&2; exit 1; }

for file in vmlinuz initrd system.erofs system.verity roothash; do
    [ -s "$TREE/bluaos/$file" ] || fail "$TREE/bluaos/$file is missing (run the earlier stages)"
done

# --- the boot loader's files ---------------------------------------------------------------------------------
mkdir -p "$TREE/.disk" "$TREE/boot/grub/fonts" "$TREE/boot/grub/bluaos" "$TREE/EFI/boot" "$PARTS"
printf 'Blu AOS installer\n' > "$TREE/.disk/info"         # how the signed GRUB finds this image's grub.cfg
rm -rf "$TREE/boot/grub/i386-pc"
cp -r "$WORK/iso-x/boot-grub/i386-pc" "$TREE/boot/grub/i386-pc"
cp "$WORK/iso-x/boot-grub/fonts/unicode.pf2" "$TREE/boot/grub/fonts/"
cp "$WORK/out/art/grub/sky.png" "$TREE/boot/grub/bluaos/sky.png"
cp "$HERE/grub/pendrive.cfg" "$TREE/boot/grub/grub.cfg"
for file in bootx64.efi grubx64.efi mmx64.efi; do cp "$WORK/iso-x/EFI/boot/$file" "$TREE/EFI/boot/$file"; done
cat > "$TREE/README.txt" <<'EOF'
Blu AOS installer

Write this image to a pendrive (8 GB or more) byte for byte: balenaEtcher, or Rufus with
"DD image" mode, or dd. Start the computer from the pendrive.

Logs: when something goes wrong, the installer saves its log on the pendrive's BLUAOS_LOGS part,
in the folder bluaos-logs. "Collect logs" saves an installed machine's logs there too.
EOF
chmod -R u+w "$TREE"

# --- the EFI system partition ----------------------------------------------------------------------------------
# FAT16 with 1 KiB clusters (about 8,100 of them): left to itself mkfs.vfat made FAT12 with 4,081, a few short
# of where FAT12 ends and FAT16 begins (4,085), a border old firmware has been known to read wrongly.
rm -f "$PARTS/efi.img"
mkfs.vfat -F 16 -s 2 -C -n BLUAOS_EFI "$PARTS/efi.img" 8192 >/dev/null
MTOOLS_SKIP_CHECK=1 mmd -i "$PARTS/efi.img" ::/EFI ::/EFI/boot ::/boot ::/boot/grub
for file in bootx64.efi grubx64.efi mmx64.efi; do
    MTOOLS_SKIP_CHECK=1 mcopy -i "$PARTS/efi.img" "$TREE/EFI/boot/$file" "::/EFI/boot/$file"
done
MTOOLS_SKIP_CHECK=1 mcopy -i "$PARTS/efi.img" "$HERE/grub/efi-partition.cfg" ::/boot/grub/grub.cfg

# --- the logs part -----------------------------------------------------------------------------------------------
rm -f "$PARTS/logs.img"
mkfs.vfat -C -n BLUAOS_LOGS "$PARTS/logs.img" $((LOGS_MIB * 1024)) >/dev/null
printf 'Blu AOS logs. Bring this pendrive back to Blu AOS support; the logs are in the folder bluaos-logs.\r\n' > "$PARTS/README.txt"
MTOOLS_SKIP_CHECK=1 mmd -i "$PARTS/logs.img" ::/bluaos-logs
MTOOLS_SKIP_CHECK=1 mcopy -i "$PARTS/logs.img" "$PARTS/README.txt" ::/README.txt

# --- the image ----------------------------------------------------------------------------------------------------
HYBRID=$ROOT/usr/lib/grub/i386-pc/boot_hybrid.img
[ -f "$HYBRID" ] || HYBRID=/usr/lib/grub/i386-pc/boot_hybrid.img
[ -f "$HYBRID" ] || fail "no GRUB boot_hybrid.img (grub-pc-bin)"
rm -f "$ISO.new"
# Whose it is, in the image's own fields: its publisher and application, and its lineage stamp (bluaos/version.py).
# (xorriso takes the Application Use field's content from a file.)
(cd "$(dirname "$0")/.." && python3 -c 'from bluaos.version import lineage; print(lineage(), end="")') > "$PARTS/application-use"
xorriso -as mkisofs -quiet -r -V BLUAOS -o "$ISO.new" \
    -publisher "OceanBlu Technologies & Ventures Ltd." -A "Blu AOS" --application_use "$PARTS/application-use" \
    --grub2-mbr "$HYBRID" -partition_cyl_align off -partition_offset 0 --mbr-force-bootable \
    -iso_mbr_part_type 0x00 \
    -append_partition 2 0xef "$PARTS/efi.img" \
    -append_partition 3 0x0e "$PARTS/logs.img" \
    -c /boot.catalog -b /boot/grub/i386-pc/eltorito.img -no-emul-boot -boot-load-size 4 -boot-info-table \
    --grub2-boot-info \
    -eltorito-alt-boot -e '--interval:appended_partition_2:all::' -no-emul-boot \
    "$TREE"
# An MBR and nothing else, as above, or the build stops here.
python3 "$HERE/pendrive-layout.py" "$ISO.new" || fail "the image is not laid out as every firmware reads it"
# And its EFI system partition holds what the firmware starts (seen from the finished image, at its place).
esp=$(python3 -c 'import struct,sys; d=open(sys.argv[1],"rb").read(512)
print(next(struct.unpack_from("<I", d, 454 + 16 * i)[0] for i in range(4) if d[450 + 16 * i] == 0xef))' "$ISO.new")
MTOOLS_SKIP_CHECK=1 mdir -b -i "$ISO.new@@$((esp * 512))" ::/EFI/boot/bootx64.efi >/dev/null \
    || fail "the image's EFI system partition has no EFI/boot/bootx64.efi"
mv "$ISO.new" "$ISO"
sha256sum "$ISO" | sed "s|$(dirname "$ISO")/||" > "$ISO.sha256"

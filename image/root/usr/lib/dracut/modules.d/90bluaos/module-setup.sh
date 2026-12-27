#!/bin/bash
# Blu AOS's part of the start-up system (initrd): it finds Blu AOS's system and puts it in place.
#   bluaos.root=live   the installer pendrive: the system image file on it, with a layer in memory on top
#   bluaos.root=disk   an installed machine: system copy A or B (bluaos.slot=), checked block by block
#                      against its hash tree (bluaos.roothash=), with /etc and /var kept on the State partition,
#                      all on the installation's own disk (bluaos.disk=, 61-bluaos-own-disk.rules)

check() {
    return 255          # only when asked for (image/initrd.sh does)
}

depends() {
    echo "dm plymouth"
}

installkernel() {
    hostonly='' instmods erofs overlay loop dm-verity dm-mod iso9660 isofs vfat fat nls_cp437 nls_iso8859-1 \
        nls_utf8 exfat ext4 squashfs \
        usb_storage uas sd_mod sr_mod cdrom ahci ata_piix nvme nvme_core mmc_block sdhci sdhci_pci sdhci_acpi \
        rtsx_pci_sdmmc rtsx_usb_sdmmc xhci_pci xhci_hcd ehci_pci ehci_hcd ohci_pci uhci_hcd hid_generic usbhid \
        virtio_blk virtio_scsi virtio_pci
}

install() {
    inst_multiple veritysetup blkid losetup mount umount mountpoint e2fsck udevadm sleep cat mkdir rm sed \
        head tr od date ln
    # /dev/disk/bluaos/<part>: Blu AOS's parts on this installation's own disk only (bluaos.disk=)
    inst_rules 61-bluaos-own-disk.rules
    inst_simple /usr/lib/bluaos/own-disk
    inst_simple "$moddir/bluaos-lib.sh" /lib/bluaos-lib.sh
    inst_hook cmdline 20 "$moddir/bluaos-cmdline.sh"
    inst_hook mount 10 "$moddir/bluaos-mount.sh"
}

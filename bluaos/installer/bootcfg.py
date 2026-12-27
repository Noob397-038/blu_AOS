"""What the installer writes on the boot partition for the boot loader (GRUB) to read.

The same partition starts the machine both ways:
  - UEFI: the firmware starts shim (signed for Microsoft's key, so Secure Boot accepts it), which
    starts GRUB (signed by Canonical), which reads EFI/ubuntu/grub.cfg (the directory name is built
    into the signed GRUB and never shown anywhere) and is sent on to boot/grub/grub.cfg;
  - BIOS: the disk's first sector starts GRUB's core (installed by grub-install into the bluaos-bios
    part), which reads boot/grub/grub.cfg directly.
boot/grub/grub.cfg starts the system copy named in boot/grub/grubenv (bluaos_slot: a, or b after an
update), with that copy's kernel, initrd and the root hash its blocks are checked against, and this
installation's disk identity (bluaos/disk.cfg): the start-up looks for Blu AOS's parts only on that disk.

An update (bluaos/update.py) puts the new copy in the other slot and asks GRUB to try it once (bluaos_try). GRUB
clears the try in grubenv before it starts that copy, so whatever happens to it (it does not start, the kernel
panics: panic=10 starts the computer again, its shell never comes up), the start after is the copy that worked.
The new copy makes itself bluaos_slot only once it is up (bluaos-update-commit.service).
"""

import re

QUIET = ("quiet splash loglevel=0 rd.systemd.show_status=false systemd.show_status=false rd.udev.log_level=0 "
         "udev.log_level=0 vt.global_cursor_default=0 plymouth.ignore-serial-consoles rd.shell=0 "
         "rd.emergency=reboot systemd.gpt_auto=0 rd.lvm=0 rd.md=0 rd.luks=0")
ENV_SIZE = 1024


def main_cfg() -> str:
    return f"""# Blu AOS: starts the system copy named in grubenv (A, unless an update said B), with no menu and
# no text. To see the menu for one start, hold Shift or tap Esc as the machine starts.
set default=0
set timeout=0
set timeout_style=hidden

load_env --file /boot/grub/grubenv bluaos_slot bluaos_try
if [ "$bluaos_slot" != "b" ]; then
    set bluaos_slot=a
fi
# An update waiting to be tried is started once: the try is cleared here, before it starts.
set bluaos_next=
if [ "$bluaos_try" = "a" ]; then set bluaos_next=a; fi
if [ "$bluaos_try" = "b" ]; then set bluaos_next=b; fi
if [ -n "$bluaos_next" ]; then
    set bluaos_try=
    save_env --file /boot/grub/grubenv bluaos_try
    if [ -f /bluaos/$bluaos_next/boot.cfg ]; then set bluaos_slot=$bluaos_next; fi
fi
source /bluaos/$bluaos_slot/boot.cfg
# This installation's own disk and volume group (none on an installation made before them: then the start-up
# takes Blu AOS's parts wherever they are, as it used to).
set bluaos_disk=
set bluaos_vg=
if [ -f /bluaos/disk.cfg ]; then source /bluaos/disk.cfg; fi

# With Secure Boot on, the signed GRUB has these built in and may load nothing more (no all_video, no font
# from disk): asking for more would put an error on the screen. Its built-in font has no line-drawing
# characters and no arrows, so its menu (Shift or Esc) came out framed in empty boxes (setup 02): with Secure
# Boot on, the menu is drawn by the computer's own text screen, which has them, and the sky waits for the splash.
if [ "$grub_platform" = "pc" ]; then insmod all_video; else insmod efi_gop; fi
if [ "$lockdown" = "y" ]; then
    terminal_output console
else
    insmod gfxterm
    insmod png
    loadfont /boot/grub/fonts/unicode.pf2
    set gfxmode=auto
    terminal_output gfxterm
    background_image /boot/grub/bluaos/sky.png
    clear               # GRUB paints the picture only when something is written: this writes nothing
fi
set color_normal=white/black
set menu_color_normal=white/black
set menu_color_highlight=black/light-cyan

set bluaos_quiet="{QUIET} panic=10"

menuentry "Blu AOS" --id bluaos {{
    set gfxpayload=keep
    linux /bluaos/$bluaos_slot/vmlinuz root=off bluaos.root=disk bluaos.slot=$bluaos_slot bluaos.roothash=$bluaos_roothash bluaos.disk=$bluaos_disk bluaos.vg=$bluaos_vg $bluaos_quiet
    initrd /bluaos/$bluaos_slot/initrd
}}

menuentry "Blu AOS, basic graphics" --id basic {{
    set gfxpayload=keep
    linux /bluaos/$bluaos_slot/vmlinuz root=off bluaos.root=disk bluaos.slot=$bluaos_slot bluaos.roothash=$bluaos_roothash bluaos.disk=$bluaos_disk bluaos.vg=$bluaos_vg nomodeset $bluaos_quiet
    initrd /bluaos/$bluaos_slot/initrd
}}

if [ "$grub_platform" = "efi" ]; then
    menuentry "Computer setup (UEFI)" --id setup {{
        fwsetup
    }}
fi

# The owner's own entries for other systems on this disk (an installer image on a partition of its own, say) are
# kept in a file of their own beside this one, which no update rewrites. They come after Blu AOS's, which stays the
# one that starts.
if [ -f /boot/grub/custom.cfg ]; then source /boot/grub/custom.cfg; fi
"""


def redirect_cfg(esp_uuid: str) -> str:
    """Where the signed GRUB looks first (EFI/ubuntu/grub.cfg, and beside itself): on to the main config."""
    return f"""# Blu AOS: the boot partition's own configuration is boot/grub/grub.cfg.
search --no-floppy --fs-uuid --set=root {esp_uuid}
set prefix=($root)/boot/grub
configfile ($root)/boot/grub/grub.cfg
"""


def slot_cfg(roothash: str) -> str:
    """bluaos/<slot>/boot.cfg: what that copy's blocks are checked against."""
    if not roothash or any(c not in "0123456789abcdef" for c in roothash):
        raise ValueError("a root hash is hexadecimal")
    return f"set bluaos_roothash={roothash}\n"


def disk_cfg(disk_id: str, vg: str) -> str:
    """bluaos/disk.cfg: this installation's disk identity, the same for both system copies: the GPT id of its
    disk and the name of its own volume group."""
    if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", disk_id):
        raise ValueError("a disk id is a GPT id")
    if not re.fullmatch(r"bluaos_[0-9a-f]{8}", vg):
        raise ValueError("a volume group is bluaos_ and 8 hexadecimal digits")
    return f"set bluaos_disk={disk_id}\nset bluaos_vg={vg}\n"


def grubenv(slot: str, try_slot: str = "") -> bytes:
    """GRUB's environment block: exactly 1024 bytes, '#' after the last setting. `try_slot`: a copy to start once
    (an update), "" for none."""
    if slot not in ("a", "b") or try_slot not in ("", "a", "b"):
        raise ValueError(f"{slot!r} {try_slot!r}")
    text = f"# GRUB Environment Block\nbluaos_slot={slot}\nbluaos_try={try_slot}\n".encode()
    return text + b"#" * (ENV_SIZE - len(text))


def read_grubenv(block: bytes) -> dict[str, str]:
    """The settings in GRUB's environment block (as GRUB itself or grubenv() wrote it)."""
    found = {}
    for line in block.decode("utf-8", "replace").splitlines():
        if line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        found[name.strip()] = value.strip()
    return found


def boot_csv() -> bytes:
    """EFI/bluaos/BOOTX64.CSV: if the firmware ever loses its boot entry, shim's fallback makes it again
    with Blu AOS's name (UCS-2, as shim reads it)."""
    return "﻿shimx64.efi,Blu AOS,,This is the boot entry for Blu AOS\n".encode("utf-16-le")

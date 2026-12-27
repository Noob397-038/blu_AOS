"""Check that the pendrive image is laid out the one way every firmware reads alike (image/iso.sh):
    pendrive-layout.py IMAGE

Since 1.1.9.0 the image has an MBR and nothing else, as Debian's installer images have, and Ubuntu's had until 20.04:
  1  active, type 0x00, over the ISO 9660 image: BIOS machines that start only from a disk with an active entry find
     one, and UEFI firmware passes over an entry of type 0
  2  0xEF, the EFI system partition (FAT16, BLUAOS_EFI): shim and GRUB
  3  0x0E, BLUAOS_LOGS (FAT16): where logs are saved
  4  empty
There is no GPT, so firmware that reads the GPT first finds none and reads the MBR, as firmware that reads only the MBR
does (the Dell Inspiron 7348's InsydeH2O, setup 01); and there is nothing for strict firmware to refuse. The ASUS
VivoBook 15 (BIOS 307, setup 04) never offered 1.1.8.0's pendrive, whose MBR was a hybrid: a partial 0xEE entry beside
the 0xEF and FAT ones, over a GPT.

What is checked, and the build stops if any of it fails:
  - the boot signature, and GRUB's boot code in the first 440 bytes (BIOS);
  - no 0xEE entry, and no GPT header ("EFI PART") at LBA 1 or at the image's last LBA;
  - exactly one active entry: the first, of type 0x00, starting at LBA 0 and covering the ISO 9660 image;
  - an 0xEF entry holding FAT16 named BLUAOS_EFI, and a FAT entry holding BLUAOS_LOGS, both inside the image;
  - no two entries of a type other than 0x00 overlap (the rule UEFI firmware applies to an MBR, as EDK2 does).
"""

import struct
import sys

SECTOR = 512
EFI, PROTECTIVE = 0xEF, 0xEE
FAT_TYPES = (0x01, 0x04, 0x06, 0x0B, 0x0C, 0x0E)


class LayoutError(Exception):
    pass


def entries(mbr: bytes) -> list[tuple[int, int, int, int]]:
    """The four entries: (active flag, type, first LBA, sector count)."""
    out = []
    for i in range(4):
        e = mbr[446 + 16 * i:462 + 16 * i]
        first, count = struct.unpack_from("<II", e, 8)
        out.append((e[0], e[4], first, count))
    return out


def fat_label(boot: bytes) -> tuple[str, str] | None:
    """(the FAT kind its boot sector names, its volume label), or None if it is no FAT boot sector."""
    if boot[510:512] != b"\x55\xaa":
        return None
    if boot[82:87] == b"FAT32":
        return "FAT32", boot[71:82].decode("ascii", "replace").strip()
    if boot[54:59] in (b"FAT12", b"FAT16"):
        return boot[54:59].decode(), boot[43:54].decode("ascii", "replace").strip()
    return None


def check(path: str) -> list[str]:
    """What is wrong with the image's layout: nothing, when it is right."""
    problems = []
    with open(path, "rb") as image:
        image.seek(0, 2)
        sectors = image.tell() // SECTOR
        image.seek(0)
        mbr = image.read(SECTOR)
        header = image.read(SECTOR)
        image.seek((sectors - 1) * SECTOR)
        backup = image.read(SECTOR)
        image.seek(16 * 2048)
        volume = image.read(2048)
        table = entries(mbr)

        def read(lba: int) -> bytes:
            image.seek(lba * SECTOR)
            return image.read(SECTOR)

        if mbr[510:512] != b"\x55\xaa":
            problems.append("no MBR boot signature")
        if not any(mbr[:440]):
            problems.append("no boot code in the MBR (BIOS machines would start nothing)")
        if any(kind == PROTECTIVE for _, kind, _, _ in table):
            problems.append("an 0xEE entry: firmware would look for a GPT")
        if header[:8] == b"EFI PART" or backup[:8] == b"EFI PART":
            problems.append("a GPT header is there (LBA 1 or the last LBA)")
        active = [i for i, (flag, _, _, _) in enumerate(table) if flag == 0x80]
        if [i for i, (flag, _, _, _) in enumerate(table) if flag not in (0x00, 0x80)]:
            problems.append("an entry's active flag is neither 0x00 nor 0x80")
        iso_sectors = struct.unpack_from("<I", volume, 80)[0] * 4 if volume[1:6] == b"CD001" else 0
        if active != [0]:
            problems.append(f"not exactly one active entry, the first (active: {[i + 1 for i in active]})")
        else:
            _, kind, first, count = table[0]
            if kind != 0x00 or first != 0:
                problems.append(f"entry 1 is type {kind:#04x} from LBA {first}, not type 0x00 from LBA 0")
            if not iso_sectors:
                problems.append("no ISO 9660 image at the start")
            elif count < iso_sectors:
                problems.append(f"entry 1 covers {count} sectors, the ISO 9660 image is {iso_sectors}")
        used = [(first, first + count - 1, kind) for _, kind, first, count in table if kind and count]
        for start, end, kind in used:
            if end >= sectors:
                problems.append(f"the {kind:#04x} entry runs past the image's end")
        for a, (s1, e1, k1) in enumerate(used):
            for s2, e2, k2 in used[a + 1:]:
                if s1 <= e2 and s2 <= e1:
                    problems.append(f"entries {k1:#04x} and {k2:#04x} overlap")
        esp = [(first, count) for _, kind, first, count in table if kind == EFI]
        if len(esp) != 1:
            problems.append(f"not one EFI system partition entry ({len(esp)})")
        else:
            fat = fat_label(read(esp[0][0]))
            if fat is None or fat != ("FAT16", "BLUAOS_EFI"):
                problems.append(f"the EFI system partition is not FAT16 BLUAOS_EFI ({fat})")
        logs = [fat_label(read(first)) for _, kind, first, count in table if kind in FAT_TYPES]
        if not any(found and found[1] == "BLUAOS_LOGS" for found in logs):
            problems.append("no FAT entry holding BLUAOS_LOGS")
    return problems


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__.splitlines()[0], file=sys.stderr)
        return 2
    try:
        problems = check(argv[1])
    except OSError as error:
        problems = [str(error)]
    for problem in problems:
        print(f"pendrive-layout.py: {argv[1]}: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

"""Sound chips whose firmware describes them wrong, put right at every start (bluaos-audio-fixes.service, root).

The ASUS VivoBook 15 X513EA (Siam's, 6 Nov 2026): Realtek ALC897, codec subsystem 1043:1432. Its BIOS declares only the
headphone socket (pin 0x1b) and an internal microphone (0x1a); pin 0x19, where ALC897 laptops wire the combo socket's
headset microphone, is declared "not connected", and Linux has no fix for this model (sound/hda/codecs/realtek/alc662.c
read 7 Nov: no 1043:1432 entry). So earphones with a microphone were never heard. Here, for that chip on that board
only:
  - pin 0x19 is declared an external microphone that is always there (0x03a1113c, as Linux's own
    ALC662_FIXUP_DELL_MIC_NO_PRESENCE declares it), so Settings › Sound lists it to choose;
  - the headphone socket may also be used as a microphone ("add_hp_mic"), the other way such sockets are wired.
Which of the two carries the voice shows on Settings › Sound's level meter. Proved only on the real ASUS.

A fix is applied only to a codec whose vendor and subsystem ids both match, through the kernel's own sysfs knobs
(user_pin_configs, hints, reconfig), before anything has the sound card open. Every other machine is left alone.

    python3 -m bluaos.system.hdafix          apply what matches this machine; say what was done
"""

import sys
from pathlib import Path

FIXES = [
    {"name": "ASUS VivoBook 15 X513EA (ALC897): the combo socket's headset microphone",
     "vendor": 0x10EC0897, "subsystem": 0x10431432,
     "pins": {0x19: 0x03A1113C}, "hints": {"add_hp_mic": "yes"}},
]


def _number(text: str) -> int | None:
    try:
        return int(text.strip(), 0)
    except ValueError:
        return None


def apply(sys_root: Path = Path("/sys"), fixes: list[dict] = FIXES) -> list[str]:
    """Apply every fix whose codec is on this machine; returns what was done (and what failed), one line each."""
    done = []
    for codec in sorted((sys_root / "class" / "sound").glob("hwC*D*")):
        try:
            vendor = _number((codec / "vendor_id").read_text())
            subsystem = _number((codec / "subsystem_id").read_text())
        except OSError:
            continue
        for fix in fixes:
            if vendor != fix["vendor"] or subsystem != fix["subsystem"]:
                continue
            try:
                for pin, value in fix["pins"].items():
                    (codec / "user_pin_configs").write_text(f"0x{pin:02x} 0x{value:08x}\n")
                for hint, value in fix.get("hints", {}).items():
                    (codec / "hints").write_text(f"{hint} = {value}\n")
                (codec / "reconfig").write_text("1\n")
                done.append(f"{codec.name}: {fix['name']}: applied")
            except OSError as error:
                done.append(f"{codec.name}: {fix['name']}: not applied ({error})")
    return done


def main() -> int:
    for line in apply() or ["no sound chip here needs a fix"]:
        print("bluaos-audio-fixes: " + line, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

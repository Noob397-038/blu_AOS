"""Sound chip fixes (bluaos/system/hdafix.py): the ASUS X513EA's ALC897 gets its headset microphone declared; any other
chip, even another ALC897, is left alone. The kernel's sysfs knobs are files in a scratch folder here."""

import tempfile
import unittest
from pathlib import Path

from bluaos.system import hdafix


def codec(root: Path, name: str, vendor: str, subsystem: str) -> Path:
    folder = root / "class" / "sound" / name
    folder.mkdir(parents=True)
    (folder / "vendor_id").write_text(vendor + "\n")
    (folder / "subsystem_id").write_text(subsystem + "\n")
    for knob in ("user_pin_configs", "hints", "reconfig"):
        (folder / knob).write_text("")
    return folder


class HdaFixTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="bluaos-hda-"))

    def test_the_asus_x513ea_gets_its_headset_microphone(self):
        asus = codec(self.root, "hwC0D0", "0x10ec0897", "0x10431432")
        hdmi = codec(self.root, "hwC0D2", "0x80862812", "0x80860101")
        done = hdafix.apply(self.root)
        self.assertEqual(done, ["hwC0D0: ASUS VivoBook 15 X513EA (ALC897): the combo socket's headset microphone: applied"])
        self.assertEqual((asus / "user_pin_configs").read_text(), "0x19 0x03a1113c\n")
        self.assertEqual((asus / "hints").read_text(), "add_hp_mic = yes\n")
        self.assertEqual((asus / "reconfig").read_text(), "1\n")
        self.assertEqual((hdmi / "reconfig").read_text(), "")

    def test_another_alc897_or_no_sound_card_is_left_alone(self):
        other = codec(self.root, "hwC0D0", "0x10ec0897", "0x17aa3842")
        self.assertEqual(hdafix.apply(self.root), [])
        self.assertEqual((other / "user_pin_configs").read_text(), "")
        self.assertEqual(hdafix.apply(Path(tempfile.mkdtemp())), [])

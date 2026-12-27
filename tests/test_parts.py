"""Every part and its driver (bluaos/parts.py), on an invented /sys: blu2's own parts (RTX 4060 beside the AMD
processor's graphics, Realtek 2.5 GbE, NVMe, USB 3, a keyboard), plus a laptop's Wi-Fi without its firmware, a part
with no driver, a USB camera and Bluetooth, and what bluaos/drivers.py chose."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from bluaos import parts

IDS = """\
10de  NVIDIA Corporation
\t2882  AD107 [GeForce RTX 4060]
1002  Advanced Micro Devices, Inc. [AMD/ATI]
\t164e  Raphael
10ec  Realtek Semiconductor Co., Ltd.
\t8125  RTL8125 2.5GbE Controller
8086  Intel Corporation
\t2725  Wi-Fi 6E(802.11ax) AX210/AX1675* 2x2 [Typhoon Peak]
\t0033  Bluetooth 5.x
"""


class PartsTests(unittest.TestCase):
    def setUp(self):
        self.sys = Path(tempfile.mkdtemp(prefix="bluaos-parts-"))
        self.addCleanup(shutil.rmtree, self.sys, True)
        self.ids = self.sys / "pci.ids"
        self.ids.write_text(IDS)
        self.drivers_dir = self.sys / "bus/pci/drivers"

    def pci(self, slot, vendor, device, cls, driver=None, boot_vga=None, *functions):
        path = self.sys / "bus/pci/devices" / slot
        path.mkdir(parents=True)
        for name, value in (("vendor", f"0x{vendor}"), ("device", f"0x{device}"), ("class", f"0x{cls}")):
            (path / name).write_text(value + "\n")
        if boot_vga is not None:
            (path / "boot_vga").write_text(boot_vga)
        if driver:
            (self.drivers_dir / driver).mkdir(parents=True, exist_ok=True)
            os.symlink(self.drivers_dir / driver, path / "driver")
        for function in functions:
            (path / function).mkdir(parents=True)
        return path

    def usb(self, name, vendor, product, product_name, interfaces):
        path = self.sys / "bus/usb/devices" / name
        path.mkdir(parents=True)
        (path / "idVendor").write_text(vendor)
        (path / "idProduct").write_text(product)
        (path / "product").write_text(product_name)
        (path / "bDeviceClass").write_text("00")
        for n, (cls, driver, function) in enumerate(interfaces):
            interface = self.sys / "bus/usb/devices" / f"{name}:1.{n}"
            interface.mkdir(parents=True)
            (interface / "bInterfaceClass").write_text(cls)
            if driver:
                (self.sys / "bus/usb/drivers" / driver).mkdir(parents=True, exist_ok=True)
                os.symlink(self.sys / "bus/usb/drivers" / driver, interface / "driver")
            if function:
                (interface / function).mkdir(parents=True)

    def blu2(self):
        self.pci("0000:00:00.0", "1022", "14d8", "060000")                                 # host bridge: left out
        self.pci("0000:01:00.0", "10de", "2882", "030000", "nvidia", "1")
        self.pci("0000:13:00.0", "1002", "164e", "030000", "amdgpu", "0", "drm/card2")
        self.pci("0000:06:00.0", "10ec", "8125", "020000", "r8169", None, "net/enp6s0")
        self.pci("0000:13:00.6", "1022", "15e3", "040300", "snd_hda_intel", None, "sound/card2")
        self.pci("0000:02:00.0", "2646", "5013", "010802", "nvme", None, "nvme/nvme0")
        self.pci("0000:11:00.0", "1022", "43f7", "0c0330", "xhci_hcd")
        self.usb("5-1", "09da", "2268", "USB Keyboard", [("03", "usbhid", None)])
        hub = self.sys / "bus/usb/devices/usb5"
        hub.mkdir(parents=True)

    def snapshot(self, status=None):
        return parts.snapshot(self.sys, status or {"choices": [], "secure_boot": True, "set": "pc"})

    def names(self, snap):
        return {p["slot"]: p for p in snap["parts"]}

    def test_blu2s_own_parts_are_listed_with_their_drivers_and_all_work(self):
        self.blu2()
        old = parts.PCI_IDS
        parts.PCI_IDS = (str(self.ids),)
        try:
            snap = parts.snapshot(self.sys, {"choices": [], "secure_boot": True, "set": "pc"})
            found = {p["slot"]: p for p in parts.with_choices(parts.pci_parts(self.sys, (str(self.ids),)), {})}
        finally:
            parts.PCI_IDS = old
        self.assertNotIn("0000:00:00.0", self.names(snap))                     # a bridge is no part to look for
        self.assertNotIn("usb5", self.names(snap))                             # nor a root hub
        self.assertEqual(found["0000:01:00.0"]["name"], "AD107 [GeForce RTX 4060]")
        self.assertTrue(found["0000:01:00.0"]["main_screen"])
        self.assertEqual(found["0000:13:00.0"]["driver"], "amdgpu")
        self.assertEqual(snap["counts"]["working"], 7)
        self.assertEqual([p["kind"] for p in snap["parts"]][:2], ["graphics", "graphics"])     # graphics first
        self.assertEqual(self.names(snap)["5-1"]["kind"], "input")

    def test_wifi_without_its_firmware_and_a_part_with_no_driver_are_said(self):
        self.pci("0000:02:00.0", "8086", "2725", "028000", "iwlwifi")          # bound, but no wlan0 came up
        self.pci("0000:03:00.0", "1d17", "1234", "028000")                      # nothing has it
        snap = self.names(self.snapshot())
        self.assertEqual(snap["0000:02:00.0"]["state"], "no-function")
        self.assertEqual(snap["0000:02:00.0"]["kind"], "wifi")
        self.assertEqual(snap["0000:03:00.0"]["state"], "no-driver")
        self.assertEqual(snap["0000:03:00.0"]["name"], "1d17:1234")             # no name list: its ids

    def test_usb_camera_bluetooth_and_sound_count_as_working_only_when_up(self):
        self.usb("1-6", "8087", "0033", "", [("e0", "btusb", "bluetooth/hci0"), ("e0", "btusb", None)])
        self.usb("1-5", "0c45", "6366", "Integrated Camera", [("0e", "uvcvideo", "video4linux/video0"),
                                                               ("0e", "uvcvideo", None)])
        self.usb("1-4", "0d8c", "0014", "USB Audio Device", [("01", "snd-usb-audio", None)])
        snap = self.names(self.snapshot())
        self.assertEqual((snap["1-6"]["kind"], snap["1-6"]["state"]), ("bluetooth", "working"))
        self.assertEqual((snap["1-5"]["kind"], snap["1-5"]["state"]), ("camera", "working"))
        self.assertEqual(snap["1-5"]["driver"], "uvcvideo")                     # one name, not once per interface
        self.assertEqual((snap["1-4"]["kind"], snap["1-4"]["state"]), ("sound", "no-function"))

    def test_what_the_driver_chooser_said_is_shown(self):
        self.pci("0000:01:00.0", "10de", "2882", "030000", None, "1")
        self.pci("0000:04:00.0", "14e4", "43b1", "028000", None)
        status = {"secure_boot": True, "set": "pc", "choices": [
            {"device": "0000:01:00.0", "driver": "nvidia", "variant": "open", "state": "next-start", "detail": "nouveau"},
            {"device": "0000:04:00.0", "driver": "wl", "variant": "wl", "state": "needs-key", "detail": ""}]}
        snap = self.names(self.snapshot(status))
        self.assertEqual((snap["0000:01:00.0"]["state"], snap["0000:01:00.0"]["chosen"]), ("next-start", "nvidia (open)"))
        self.assertEqual(snap["0000:04:00.0"]["state"], "needs-key")

    def test_this_machine(self):
        """The real /sys of whatever runs the tests: every part has a kind and a state, and nothing fails."""
        snap = parts.snapshot()
        for part in snap["parts"]:
            self.assertIn(part["kind"], parts.KINDS)
            self.assertIn(part["state"], snap["counts"])


if __name__ == "__main__":
    unittest.main()

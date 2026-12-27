"""The build's check of the PC parts Blu AOS promises (image/drivers/parts.json, image/drivers/check-parts.py): on an
invented system, a missing module, firmware file or driver-set device is named; the last system built on this
machine, where there is one, has everything."""

import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("check_parts", ROOT / "image/drivers/check-parts.py")
check_parts = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_parts)
BUILT = Path.home() / "bluaos-build/rootfs"

PARTS = {"parts": [
    {"part": "Realtek RTL8125", "modules": ["r8169"], "firmware": ["rtl_nic/rtl8125b-2.fw*"]},
    {"part": "USB 3", "modules": ["xhci_pci"]},
    {"part": "NVIDIA RTX 4060", "set": {"driver": "nvidia", "variant": "open", "device": "2882"}}]}


class CheckPartsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="bluaos-check-parts-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        kernel = self.root / "usr/lib/modules/7.0.0-30-generic"
        kernel.mkdir(parents=True)
        (kernel / "modules.dep").write_text("kernel/drivers/net/ethernet/realtek/r8169.ko.zst: kernel/lib/x.ko.zst\n")
        (kernel / "modules.builtin").write_text("kernel/drivers/usb/host/xhci-pci.ko\n")
        (self.root / "usr/lib/firmware/rtl_nic").mkdir(parents=True)
        (self.root / "usr/lib/firmware/rtl_nic/rtl8125b-2.fw.zst").write_bytes(b"fw")
        (self.root / "usr/lib/bluaos/drivers").mkdir(parents=True)
        self.set({"2882": "NVIDIA GeForce RTX 4060"})
        self.parts = self.root / "parts.json"
        self.parts.write_text(json.dumps(PARTS))

    def set(self, devices):
        (self.root / "usr/lib/bluaos/drivers/set.json").write_text(json.dumps(
            {"drivers": [{"id": "nvidia", "variants": [{"id": "open", "devices": devices}]}]}))

    def test_a_system_with_everything_passes(self):
        self.assertEqual(check_parts.check(self.root, self.parts), [])          # xhci_pci built in, '-' or '_'

    def test_what_is_missing_is_named(self):
        (self.root / "usr/lib/firmware/rtl_nic/rtl8125b-2.fw.zst").unlink()
        (self.root / "usr/lib/modules/7.0.0-30-generic/modules.builtin").write_text("")
        self.set({"2584": "NVIDIA GeForce RTX 3050"})
        self.assertEqual(check_parts.check(self.root, self.parts), [
            "Realtek RTL8125: no firmware rtl_nic/rtl8125b-2.fw*", "USB 3: no kernel module xhci_pci",
            "NVIDIA RTX 4060: the driver set's nvidia (open) does not serve 2882"])

    def test_the_promised_parts_list_is_well_formed(self):
        parts = json.loads((ROOT / "image/drivers/parts.json").read_text())["parts"]
        kinds = {"graphics", "wifi", "bluetooth", "network", "sound", "camera", "storage", "usb"}
        self.assertEqual({p["kind"] for p in parts}, kinds)                    # every kind of part, at least one
        self.assertTrue(any("blu2" in p["part"] for p in parts))
        for part in parts:
            self.assertTrue(part.get("modules") or part.get("set"), part["part"])

    def test_the_build_runs_the_check_after_the_driver_set(self):
        build = (ROOT / "image/build.sh").read_text()
        drivers = build[build.index("stage_drivers() {"):build.index("# --- which build this is")]
        self.assertLess(drivers.index('/run/image/drivers/$DRIVERS.sh'), drivers.index("drivers/check-parts.py"))

    @unittest.skipUnless((BUILT / "usr/lib/bluaos/drivers/set.json").exists(), "no system built on this machine")
    def test_the_last_system_built_here_has_every_promised_part(self):
        self.assertEqual(check_parts.check(BUILT), [])


if __name__ == "__main__":
    unittest.main()

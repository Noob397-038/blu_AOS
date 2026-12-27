"""System Info's facts about the machine, read from invented /sys and /proc files: what is not there is left out."""

import tempfile
import unittest
from pathlib import Path

from bluaos import hardware


class HardwareCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name)

    def tearDown(self):
        self._dir.cleanup()

    def put(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path


class DeviceTests(HardwareCase):
    def test_who_made_it_what_it_is_and_whether_it_is_carried_about(self):
        self.put("class/dmi/id/sys_vendor", "LENOVO\n")
        self.put("class/dmi/id/product_name", "81F4\n")
        self.put("class/dmi/id/product_family", "ideapad 330S-14IKB\n")
        self.put("class/dmi/id/chassis_type", "10\n")
        self.assertEqual(hardware.device(self.root), {"vendor": "Lenovo", "model": "ideapad 330S-14IKB", "kind": "laptop"})

    def test_a_desktop_and_a_placeholder_family(self):
        self.put("class/dmi/id/sys_vendor", "Dell Inc.\n")
        self.put("class/dmi/id/product_name", "OptiPlex 3050\n")
        self.put("class/dmi/id/product_family", "To Be Filled By O.E.M.\n")
        self.put("class/dmi/id/chassis_type", "3\n")
        self.assertEqual(hardware.device(self.root), {"vendor": "Dell Inc.", "model": "OptiPlex 3050", "kind": "desktop"})

    def test_a_machine_that_says_nothing(self):
        self.assertEqual(hardware.device(self.root), {"vendor": None, "model": None, "kind": None})


class ProcessorTests(HardwareCase):
    def test_the_model_without_its_trademarks_and_the_cores(self):
        info = self.put("cpuinfo", "processor\t: 0\nmodel name\t: Intel(R) Core(TM) i3-7020U CPU @ 2.30GHz\ncpu cores\t: 2\n")
        facts = hardware.processor(info, self.root)
        self.assertEqual((facts["model"], facts["cores"]), ("Intel Core i3-7020U @ 2.30GHz", 2))


class GraphicsTests(HardwareCase):
    def test_the_processors_own_graphics_named_from_the_pci_list(self):
        self.put("class/drm/card1/device/vendor", "0x8086\n")
        self.put("class/drm/card1/device/device", "0x5916\n")
        ids = self.put("pci.ids", "8086  Intel Corporation\n\t5916  HD Graphics 620\n\t\t17aa 39f1  ignored\n10de  NVIDIA\n")
        chips = hardware.graphics(self.root, (str(ids),))
        self.assertEqual(len(chips), 1)
        self.assertEqual((chips[0]["vendor"], chips[0]["name"], chips[0]["separate"]), ("Intel", "HD Graphics 620", False))

    def test_a_separate_card_has_memory_of_its_own_and_says_how_busy_it_is(self):
        self.put("class/drm/card0/device/vendor", "0x1002\n")
        self.put("class/drm/card0/device/device", "0x73bf\n")
        self.put("class/drm/card0/device/mem_info_vram_total", str(8 * 2**30))
        self.put("class/drm/card0/device/gpu_busy_percent", "12\n")
        chip = hardware.graphics(self.root, ())[0]
        self.assertEqual((chip["vendor"], chip["name"], chip["separate"], chip["memory"]), ("AMD", None, True, 8 * 2**30))
        self.assertAlmostEqual(chip["busy"], 0.12)

    def test_no_graphics_no_list(self):
        self.assertEqual(hardware.graphics(self.root, ()), [])


class MemoryNetworkAndHeatTests(HardwareCase):
    def test_memory_total_used_and_available(self):
        info = self.put("meminfo", "MemTotal:       3386584 kB\nMemAvailable:   1519436 kB\nSwapTotal:      3910652 kB\n")
        facts = hardware.memory(info)
        self.assertEqual(facts["total"], 3386584 * 1024)
        self.assertEqual(facts["used"], (3386584 - 1519436) * 1024)

    def test_the_adapter_of_the_default_route_and_its_kind(self):
        self.put("proc/net/route", "Iface\tDestination\tGateway\n wlp1s0\t0000A8C0\t00000000\nwlp1s0\t00000000\t0100A8C0\n")
        (self.root / "sys/class/net/wlp1s0/wireless").mkdir(parents=True)
        facts = hardware.network(self.root / "proc", self.root / "sys")
        self.assertEqual((facts["connected"], facts["adapter"], facts["kind"]), (True, "wlp1s0", "wifi"))

    def test_no_default_route_is_not_connected(self):
        self.put("proc/net/route", "Iface\tDestination\tGateway\n")
        self.assertEqual(hardware.network(self.root / "proc", self.root / "sys")["connected"], False)

    def test_heat_is_named_by_what_it_is_and_nonsense_is_left_out(self):
        self.put("class/hwmon/hwmon0/name", "acpitz_2\n")
        self.put("class/hwmon/hwmon0/temp1_input", "10000\n")           # an unused zone: not believed
        self.put("class/hwmon/hwmon1/name", "coretemp\n")
        self.put("class/hwmon/hwmon1/temp1_input", "55000\n")
        self.put("class/hwmon/hwmon1/temp2_input", "52000\n")
        self.put("class/hwmon/hwmon2/name", "nvme\n")
        self.put("class/hwmon/hwmon2/temp1_input", "38000\n")
        self.put("class/hwmon/hwmon3/name", "BAT0\n")                     # a battery has no temperature input here
        self.assertEqual(hardware.heat(self.root), [{"kind": "cpu", "celsius": 55}, {"kind": "drive", "celsius": 38}])


if __name__ == "__main__":
    unittest.main()

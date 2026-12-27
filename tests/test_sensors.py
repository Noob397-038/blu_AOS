"""The readings beside the four meters, read from invented /sys and /proc files: each one is None where the machine
has no such thing, never a made-up value."""

import tempfile
import unittest
from pathlib import Path

from bluaos import sensors


class SensorCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name)

    def tearDown(self):
        self._dir.cleanup()

    def put(self, relative: str, text: str) -> None:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


class ClockTests(SensorCase):
    def test_the_average_of_the_cores_now(self):
        self.put("devices/system/cpu/cpu0/cpufreq/scaling_cur_freq", "1400000\n")
        self.put("devices/system/cpu/cpu1/cpufreq/scaling_cur_freq", "2400000\n")
        self.assertEqual(sensors.cpu_ghz(self.root / "cpuinfo", self.root), 1.9)

    def test_without_cpufreq_it_reads_cpuinfo(self):
        self.put("cpuinfo", "processor\t: 0\ncpu MHz\t\t: 2900.000\nprocessor\t: 1\ncpu MHz\t\t: 3100.000\n")
        self.assertEqual(sensors.cpu_ghz(self.root / "cpuinfo", self.root), 3.0)

    def test_nothing_to_read_is_none(self):
        self.assertIsNone(sensors.cpu_ghz(self.root / "cpuinfo", self.root))


class TemperatureTests(SensorCase):
    def test_the_processors_own_sensor_first(self):
        self.put("class/hwmon/hwmon0/name", "acpitz\n")
        self.put("class/hwmon/hwmon0/temp1_input", "27800\n")
        self.put("class/hwmon/hwmon1/name", "coretemp\n")
        self.put("class/hwmon/hwmon1/temp1_input", "50000\n")
        self.put("class/hwmon/hwmon1/temp2_input", "47000\n")
        self.assertEqual(sensors.cpu_temperature(self.root), 50)

    def test_a_package_thermal_zone_when_there_is_no_hwmon(self):
        self.put("class/thermal/thermal_zone0/type", "x86_pkg_temp\n")
        self.put("class/thermal/thermal_zone0/temp", "61000\n")
        self.assertEqual(sensors.cpu_temperature(self.root), 61)

    def test_readings_out_of_any_sense_are_not_believed(self):
        self.put("class/hwmon/hwmon0/name", "coretemp\n")
        self.put("class/hwmon/hwmon0/temp1_input", "-273000\n")
        self.assertIsNone(sensors.cpu_temperature(self.root))

    def test_a_drive_or_a_wifi_card_is_not_the_processor(self):
        self.put("class/hwmon/hwmon0/name", "iwlwifi_1\n")
        self.put("class/hwmon/hwmon0/temp1_input", "44000\n")
        self.assertIsNone(sensors.cpu_temperature(self.root))


class FanPowerAndGraphicsTests(SensorCase):
    def test_no_fan_sensor_is_none(self):
        self.assertIsNone(sensors.fan_rpm(self.root))
        self.put("class/hwmon/hwmon0/fan1_input", "0\n")          # a fan that says nothing
        self.assertIsNone(sensors.fan_rpm(self.root))

    def test_the_fastest_fan(self):
        self.put("class/hwmon/hwmon0/fan1_input", "982\n")
        self.put("class/hwmon/hwmon0/fan2_input", "1450\n")
        self.assertEqual(sensors.fan_rpm(self.root), 1450)

    def test_power_only_from_a_battery_that_is_running_the_machine(self):
        self.put("class/power_supply/BAT0/type", "Battery\n")
        self.put("class/power_supply/BAT0/status", "Charging\n")
        self.put("class/power_supply/BAT0/power_now", "12000000\n")
        self.assertIsNone(sensors.power_watts(self.root))          # on mains: what it draws is not known
        self.put("class/power_supply/BAT0/status", "Discharging\n")
        self.assertEqual(sensors.power_watts(self.root), 12.0)

    def test_power_from_current_and_voltage(self):
        self.put("class/power_supply/BAT1/type", "Battery\n")
        self.put("class/power_supply/BAT1/status", "Discharging\n")
        self.put("class/power_supply/BAT1/current_now", "800000\n")
        self.put("class/power_supply/BAT1/voltage_now", "11400000\n")
        self.assertEqual(sensors.power_watts(self.root), 9.1)

    def test_no_battery_no_power(self):
        self.put("class/power_supply/AC/type", "Mains\n")
        self.assertIsNone(sensors.power_watts(self.root))

    def test_a_separate_graphics_card_that_says_its_load(self):
        self.assertIsNone(sensors.gpu_busy(self.root))             # Intel's own graphics says nothing
        self.put("class/drm/card1/device/gpu_busy_percent", "37\n")
        self.assertAlmostEqual(sensors.gpu_busy(self.root), 0.37)


if __name__ == "__main__":
    unittest.main()

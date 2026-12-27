import tempfile
import unittest
from pathlib import Path

import qt_support  # noqa: F401
from bluaos import sysinfo, version


def write(text: str) -> Path:
    handle = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8")
    handle.write(text)
    handle.close()
    return Path(handle.name)


class SysinfoTests(unittest.TestCase):
    def test_cpu_model(self):
        path = write("processor\t: 0\nmodel name\t: Intel(R) Core(TM) i3\ncpu MHz\t: 2300\n")
        self.assertEqual(sysinfo.cpu_model(path), "Intel(R) Core(TM) i3")
        self.assertIsNone(sysinfo.cpu_model("/nonexistent/cpuinfo"))

    def test_memory_is_converted_from_kb(self):
        path = write("MemTotal:        4194304 kB\nMemFree:  1 kB\n")
        self.assertEqual(sysinfo.memory_bytes(path), 4 * 1024 ** 3)
        self.assertEqual(sysinfo.format_bytes(4 * 1024 ** 3), "4.0 GiB")

    def test_unreadable_memory_is_none(self):
        self.assertIsNone(sysinfo.memory_bytes("/nonexistent/meminfo"))
        self.assertIsNone(sysinfo.memory_bytes(write("MemTotal: lots kB\n")))
        self.assertIsNone(sysinfo.format_bytes(None))

    def test_about_has_every_field_the_screen_shows(self):
        info = sysinfo.about()
        self.assertEqual(
            set(info), {"version", "build", "key", "kernel", "host", "arch", "cpu", "cores", "memory"}
        )
        self.assertEqual(info["version"], version.current().name)

    def test_the_system_underneath_is_never_named(self):
        shown = " ".join(str(value) for value in sysinfo.about().values()).lower()
        for name in ("ubuntu", "debian", "linux", "windows", "python", "qt"):
            self.assertNotIn(name, shown)


if __name__ == "__main__":
    unittest.main()

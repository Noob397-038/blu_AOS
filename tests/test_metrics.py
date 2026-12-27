"""The machine's figures, sampled from /proc (here, from invented files)."""

import tempfile
import unittest
from pathlib import Path

import qt_support  # noqa: F401
from bluaos import metrics


class FakeProc:
    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="bluaos-proc-"))
        (self.dir / "net").mkdir()

    def stat(self, busy: int, idle: int) -> None:
        (self.dir / "stat").write_text(f"cpu  {busy} 0 0 {idle} 0 0 0 0 0 0\ncpu0 1 2 3 4\n")

    def mem(self, total_kb: int, available_kb: int) -> None:
        (self.dir / "meminfo").write_text(f"MemTotal: {total_kb} kB\nMemFree: 1 kB\nMemAvailable: {available_kb} kB\n")

    def net(self, down: int, up: int) -> None:
        (self.dir / "net" / "dev").write_text(
            "Inter-|   Receive |  Transmit\n face |bytes packets|bytes packets\n"
            f"    lo: 999999 1 0 0 0 0 0 0 999999 1 0 0 0 0 0 0\n"
            f"  eth0: {down} 1 0 0 0 0 0 0 {up} 1 0 0 0 0 0 0\n")


class MetricsTests(unittest.TestCase):
    def setUp(self):
        self.proc = FakeProc()
        self.now = 100.0
        self.m = metrics.Metrics(str(self.proc.dir), disk_path="/", clock=lambda: self.now)

    def test_cpu_is_the_busy_share_between_two_samples(self):
        self.proc.stat(100, 900); self.proc.mem(1000, 500); self.proc.net(0, 0)
        self.assertEqual(self.m.sample().cpu, 0.0)               # nothing to compare with yet
        self.proc.stat(400, 1500)                                 # +300 busy, +600 idle
        self.now += 2
        self.assertAlmostEqual(self.m.sample().cpu, 300 / 900)

    def test_memory_is_total_minus_available(self):
        self.proc.stat(1, 1); self.proc.mem(2000, 500); self.proc.net(0, 0)
        reading = self.m.sample()
        self.assertEqual(reading.memory_total, 2000 * 1024)
        self.assertEqual(reading.memory_used, 1500 * 1024)
        self.assertAlmostEqual(reading.memory, 0.75)

    def test_network_is_a_rate_and_ignores_loopback(self):
        self.proc.stat(1, 1); self.proc.mem(1, 1); self.proc.net(1000, 500)
        self.m.sample()
        self.proc.net(5000, 2500)
        self.now += 2
        reading = self.m.sample()
        self.assertAlmostEqual(reading.net_down, 2000)
        self.assertAlmostEqual(reading.net_up, 1000)

    def test_a_counter_that_goes_backwards_is_not_a_negative_rate(self):
        self.proc.stat(1, 1); self.proc.mem(1, 1); self.proc.net(5000, 5000)
        self.m.sample()
        self.proc.net(10, 10)
        self.now += 1
        self.assertEqual(self.m.sample().net_down, 0)

    def test_storage_is_read_from_the_file_system(self):
        self.proc.stat(1, 1); self.proc.mem(1, 1); self.proc.net(0, 0)
        reading = self.m.sample()
        self.assertGreater(reading.disk_total, 0)
        self.assertTrue(0.0 <= reading.disk <= 1.0)

    def test_history_is_kept_and_capped(self):
        self.proc.stat(1, 1); self.proc.mem(1, 1); self.proc.net(0, 0)
        for _ in range(metrics.HISTORY + 10):
            self.m.sample()
        self.assertEqual(len(self.m.history["cpu"]), metrics.HISTORY)

    def test_missing_files_give_zeros_not_errors(self):
        empty = metrics.Metrics("/nonexistent", clock=lambda: 1.0)
        reading = empty.sample()
        self.assertEqual((reading.cpu, reading.memory, reading.net_down), (0.0, 0.0, 0.0))

    def test_formatting(self):
        self.assertEqual(metrics.format_bytes(512), "512 B")
        self.assertEqual(metrics.format_bytes(1536), "1.5 KiB")
        self.assertEqual(metrics.format_bytes(5 * 1024 ** 3), "5.0 GiB")
        self.assertEqual(metrics.format_rate(2048), "2.0 KiB/s")

    def test_the_real_proc_can_be_sampled(self):
        real = metrics.Metrics()
        real.sample()
        reading = real.sample()
        self.assertGreater(reading.memory_total, 0)



class RealReadingsTests(unittest.TestCase):
    """The four cards show this machine: nothing in them is invented."""

    def test_memory_is_what_the_kernel_reports(self):
        import re
        reading = metrics.Metrics().sample()
        total = int(re.search(r"MemTotal:\s+(\d+) kB", open("/proc/meminfo").read()).group(1)) * 1024
        self.assertEqual(reading.memory_total, total)
        self.assertTrue(0 < reading.memory_used < total)

    def test_storage_is_the_disk_the_system_is_on(self):
        import os
        reading = metrics.Metrics().sample()
        stats = os.statvfs("/")
        self.assertEqual(reading.disk_total, stats.f_blocks * stats.f_frsize)
        self.assertTrue(0 < reading.disk_used <= reading.disk_total)

    def test_load_and_network_are_measured_between_two_readings(self):
        import time
        sampler = metrics.Metrics()
        first = sampler.sample()
        self.assertEqual((first.cpu, first.net_down, first.net_up), (0.0, 0.0, 0.0))     # nothing to compare with yet
        sum(i * i for i in range(300000))
        time.sleep(0.05)
        second = sampler.sample()
        self.assertTrue(0.0 < second.cpu <= 1.0)
        self.assertGreaterEqual(second.net_down, 0.0)

    def test_the_shell_feeds_the_cards_from_it(self):
        import inspect
        from bluaos.shell import window
        source = inspect.getsource(window.ShellWindow._sample_metrics)
        self.assertIn("self.metrics.sample()", source)


if __name__ == "__main__":
    unittest.main()

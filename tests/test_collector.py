"""Python's garbage is collected on the shell's thread, between events, and never by itself (bluaos/collector.py)."""

import gc
import unittest
from pathlib import Path

import qt_support  # noqa: F401  (the QApplication, and the collector the whole run uses)
from PyQt6.QtCore import QObject

from bluaos import collector

ROOT = Path(__file__).resolve().parents[1]


class Cycle:
    def __init__(self):
        self.me = self


class CollectorTests(unittest.TestCase):
    def test_python_no_longer_collects_by_itself(self):
        self.assertFalse(gc.isenabled())

    def test_the_whole_run_shares_one_collector_on_the_application(self):
        first = collector.take_over(qt_support.app)
        self.assertIs(collector.take_over(qt_support.app), first)
        self.assertIs(first.parent(), qt_support.app)
        self.assertTrue(first._timer.isActive())

    def test_garbage_is_still_collected_by_the_timer(self):
        found = []
        made = Cycle()
        gc.callbacks.append(lambda phase, info: found.append(info.get("collected", 0)) if phase == "stop" else None)
        self.addCleanup(gc.callbacks.pop)
        del made
        qt_support.settle(collector.INTERVAL_MS * (collector.FULL_EVERY + 2))   # a full collection comes round
        self.assertTrue(any(found))

    def test_a_look_with_little_new_does_nothing_and_a_full_one_comes_round(self):
        own = collector.Collector(interval_ms=60_000)
        self.addCleanup(own.deleteLater)
        gc.collect()
        self.assertEqual(own.collect(), 0)               # nothing new: not even a young collection
        Cycle()
        own._ticks = collector.FULL_EVERY - 1
        self.assertGreaterEqual(own.collect(), 1)        # the full one finds the cycle

    def test_going_away_gives_python_its_own_collector_back(self):
        own = collector.Collector(interval_ms=60_000)
        own.deleteLater()
        qt_support.settle(50)
        self.assertTrue(gc.isenabled())
        gc.disable()                                     # the run's own collector goes on

    def test_the_shell_takes_over_as_soon_as_it_has_an_application(self):
        source = (ROOT / "bluaos" / "__main__.py").read_text()
        made = source.index("app = QApplication(")
        taken = source.index("collector.take_over(app)")
        shell = source.index("window = ShellWindow(")
        self.assertLess(made, taken)
        self.assertLess(taken, shell)

    def test_it_is_a_qobject_that_lives_on_the_main_thread(self):
        own = collector.take_over(qt_support.app)
        self.assertIsInstance(own, QObject)
        self.assertIs(own.thread(), qt_support.app.thread())


if __name__ == "__main__":
    unittest.main()

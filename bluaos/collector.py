"""Python's garbage collector, run where Qt can bear it: on the shell's own thread, between events.

Left to itself, Python collects whenever enough objects have been made, wherever that happens to
be. The shell watches every event in the application from Python (the event filters on the
QApplication), and draws and watches the machine from threads of its own. So a collection could
start half way through Qt handing an event to an object, or on another thread altogether, and free
Qt objects there: Qt then finishes handing the event to an object that is gone, or keeps a timer
for one, and the process dies with a segmentation fault. That is what the test run did now and
then (always as a timer fired, inside an event filter, on an object freed under it).

So the automatic collector is switched off, and a timer of the main thread collects instead, at a
moment when the only event being handed out is its own. Nothing is kept longer than a fraction of
a second more than before.
"""

import gc

from PyQt6.QtCore import QObject, QTimer

INTERVAL_MS = 250        # how often the young objects are looked at
FULL_EVERY = 40          # and every this many looks (10 s), everything


class Collector(QObject):
    """Takes over Python's garbage collection for as long as it exists; one per process is enough."""

    def __init__(self, parent: QObject | None = None, interval_ms: int = INTERVAL_MS):
        super().__init__(parent)
        self._ticks = 0
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.collect)
        gc.disable()
        self._timer.start()
        self.destroyed.connect(lambda *_: gc.enable())     # without it, Python goes back to collecting by itself

    def collect(self) -> int:
        """One look: the young objects when there are enough of them, everything now and then.
        Returns how many unreachable objects were found."""
        self._ticks += 1
        if self._ticks % FULL_EVERY == 0:
            return gc.collect()
        young, threshold = gc.get_count()[0], gc.get_threshold()[0]
        if young >= threshold:
            return gc.collect(1)
        return 0


_collector: Collector | None = None


def take_over(app: QObject) -> Collector:
    """Collect on `app`'s thread from now on (the QApplication). Asked again, the same one is kept."""
    global _collector
    if _collector is None:
        _collector = Collector(app)
    return _collector

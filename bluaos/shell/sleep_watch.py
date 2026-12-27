"""Knowing when the machine sleeps and when it wakes, so that it wakes locked.

Two ways, and both are used. systemd-logind says so on the system bus just before it puts the
machine to sleep (`PrepareForSleep`), whoever asked: the shell's own power menu, a closed lid, an
idle timer. That is the moment to lock, so that the locked screen is what is there on waking; the
shell holds logind's leave to delay sleep for the instant that takes. Where there is no such bus,
the clocks say it afterwards: one of the kernel's two keeps counting through a sleep and the other
does not, so a jump between them is a sleep that has just ended.

Either way a handler may be told twice. Locking a locked screen is nothing, so that is harmless.
"""

import os
import time

from PyQt6.QtCore import QObject, QTimer, pyqtSignal, pyqtSlot

LOGIND = ("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager")
GAP = 3.0             # seconds the two clocks must part by to count as a sleep
CHECK_MS = 1000


def _through_sleep() -> float:
    """A clock that keeps counting while the machine is asleep (the other one is time.monotonic)."""
    try:
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    except (AttributeError, OSError):
        return time.monotonic()


class SleepWatch(QObject):
    sleeping = pyqtSignal()       # the machine is about to sleep: what must be on the screen when it wakes goes up now
    woke = pyqtSignal()

    def __init__(self, parent: QObject | None = None, bus: bool = True, awake=time.monotonic, always=_through_sleep,
                 interval_ms: int = CHECK_MS):
        super().__init__(parent)
        self._awake, self._always = awake, always
        self._lag = always() - awake()
        self._held: int | None = None       # logind's leave to delay sleep: a file that is open while it is held
        self._bus = None
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.check)
        if interval_ms > 0:
            self._timer.start()
        if bus:
            self._listen()

    def check(self) -> None:
        """Whether the machine has slept since this last looked."""
        lag = self._always() - self._awake()
        slept, self._lag = lag - self._lag > GAP, lag
        if slept:
            self.woke.emit()

    # --- systemd-logind, where there is one -----------------------------------------------------------

    def listening(self) -> bool:
        return self._bus is not None

    def _listen(self) -> None:
        try:
            from PyQt6.QtDBus import QDBusConnection
            bus = QDBusConnection.systemBus()
            if bus.isConnected() and bus.connect(*LOGIND, "PrepareForSleep", self._prepare):
                self._bus = bus
                self._hold()
        except Exception:                   # no bus, no QtDBus: the clocks still say when it has slept
            self._bus = None

    def _hold(self) -> None:
        """Ask logind to wait for the shell before sleeping (a "delay" inhibitor: it waits a few seconds at most)."""
        if self._bus is None or self._held is not None:
            return
        try:
            from PyQt6.QtDBus import QDBusInterface, QDBusMessage
            reply = QDBusInterface(*LOGIND, self._bus).call("Inhibit", "sleep", "Blu", "Locking the screen first", "delay")
            if reply.type() == QDBusMessage.MessageType.ReplyMessage and reply.arguments():
                self._held = os.dup(reply.arguments()[0].fileDescriptor())
        except Exception:
            self._held = None

    def _release(self) -> None:
        if self._held is not None:
            try:
                os.close(self._held)
            except OSError:
                pass
            self._held = None

    @pyqtSlot(bool)
    def _prepare(self, going: bool) -> None:
        if going:
            self.sleeping.emit()            # whoever listens locks, and paints, before this returns
            self._release()                 # now it may sleep
        else:
            self._lag = self._always() - self._awake()      # this is that sleep: the clocks need not say it again
            self.woke.emit()
            self._hold()

    def close(self) -> None:
        self._timer.stop()
        self._release()

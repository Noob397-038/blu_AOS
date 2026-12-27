"""A stand-in for a monitor: it has a size of its own, a list of sizes it can show, and it changes
when asked. For tests, and for anywhere the real screen cannot be asked (bluaos.display.DisplaySource)."""

from dataclasses import replace

from bluaos.display import DisplayError, Monitor, Size

OWN = "eDP-1"       # what the stand-in's own monitor is called


class StubDisplaySource:
    def __init__(self, native: Size | None = (1920, 1080), modes: list[Size] | None = None, any_size: bool = False,
                 current: Size | None = None, fail: str = "", mm: Size = (0, 0), others: list[Monitor] | None = None):
        self._native = native
        self._modes = list(modes) if modes is not None else [(1280, 720), (1366, 768), (1600, 900), (1920, 1080)]
        self._any = any_size
        self._current = current if current is not None else native
        self.fail = fail
        self.mm = mm
        self.others = list(others or [])       # more monitors, plugged in beside its own
        self.main = OWN
        self.calls: list[Size] = []
        self.arranged: list[tuple] = []        # every arrangement asked for, for tests

    def _other(self) -> Monitor | None:
        """The main monitor, when it is not the stand-in's own."""
        return next((m for m in self.others if m.id == self.main), None)

    def current(self) -> Size | None:
        other = self._other()
        return other.current if other else self._current

    def native(self) -> Size | None:
        other = self._other()
        return other.native if other else self._native

    def modes(self) -> list[Size]:
        other = self._other()
        return list(other.modes) if other else list(self._modes)

    def any_size(self) -> bool:
        return self._any

    def set_mode(self, size: Size) -> None:
        self.calls.append(size)
        if self.fail:
            raise DisplayError(self.fail)
        if not self._any and size not in self.modes():
            raise DisplayError("no such mode")
        if self._other() is not None:
            self.others = [replace(m, current=size) if m.id == self.main else m for m in self.others]
        else:
            self._current = size

    def monitors(self) -> list[Monitor]:
        own = Monitor(OWN, self._current, self._native, tuple(self._modes), self.mm)
        return [own, *self.others] if self._native or self._current else list(self.others)

    def use(self, monitor_id: str) -> None:
        self.main = monitor_id

    def plug(self, monitor: Monitor) -> None:
        """Plug another monitor in (a test's hand)."""
        self.others.append(monitor)

    def unplug(self, monitor_id: str) -> None:
        self.others = [m for m in self.others if m.id != monitor_id]

    def arrange(self, main: str, size: Size, second: str | None, off: list[str], extend: bool = False,
                side: str = "right") -> None:
        self.arranged.append((main, size, second, tuple(off)) + (("extend",) if extend else ())
                             + ((side,) if extend and side != "right" else ()))
        if self.fail:
            raise DisplayError(self.fail)
        self.main = main
        if main == OWN:
            self._current = size
        elif OWN in off:
            self._current = None
        elif second == OWN:
            self._current = self._native if extend or size not in self._modes else size
        self.others = [replace(m, current=None if m.id in off else size if m.id == main
                               else (m.native if extend or size not in m.modes else size) if m.id == second else m.current)
                       for m in self.others]

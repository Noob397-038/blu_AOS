"""What time it is for the user: the selected timezone, remembered across restarts."""

from datetime import datetime
from zoneinfo import ZoneInfo

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from bluaos import clock, regions, settings

SETTING = "timezone"


class TimeKeeper(QObject):
    changed = pyqtSignal()  # the timezone was changed
    ticked = pyqtSignal()   # the displayed second moved on

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        saved = settings.get(SETTING)
        # Until the user chooses one, the machine's own, or Bangladesh's on a machine with none; nothing is stored for that.
        self._tz_id = saved if regions.is_valid(saved) else regions.default_timezone()
        self._tz = ZoneInfo(self._tz_id)
        self._second = -1
        # The system reads the hardware clock in the person's zone on a computer that keeps it in local time
        # (bluaos/clock.py): it is told the zone, now and whenever it changes.
        clock.remember_zone(self._tz_id)

        self._timer = QTimer(self)
        self._timer.setInterval(250)  # polled finely so the second flips on time
        self._timer.timeout.connect(self._poll)
        self._timer.start()

    @property
    def tz_id(self) -> str:
        return self._tz_id

    def now(self) -> datetime:
        return datetime.now(self._tz)

    def set_timezone(self, tz_id: str) -> None:
        if tz_id == self._tz_id or not regions.is_valid(tz_id):
            return
        self._tz_id = tz_id
        self._tz = ZoneInfo(tz_id)
        settings.put(SETTING, tz_id)
        clock.remember_zone(tz_id)
        self._second = -1
        self.changed.emit()
        self.ticked.emit()

    def _poll(self) -> None:
        second = self.now().second
        if second != self._second:
            self._second = second
            self.ticked.emit()

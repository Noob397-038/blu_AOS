"""Notifications that are true of this machine. Nothing here is invented.

Until Blu's agents and approvals exist, what there really is to tell someone is the state of the
machine itself. An alert is raised when its condition is first seen and stands until someone acts
on it; one that was dealt with comes back only if the condition went away and then returned.

    storage    the user's storage is nearly full                          opens Files
    battery    the battery is low and the machine is not on mains
    service    a system service has failed                                opens Task Manager
    reserved   Blu AOS's system space is there but not protected            a security event
    sign_in    the Wi-Fi network wants signing in to                      opens its page in the Browser
    dev_keys   this copy carries the development repair keys              a security event, back at every start
"""

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from bluaos import i18n, metrics, repair, reserved
from bluaos.controls import SIGN_IN_ADDRESS
from bluaos.notifications import Notification
from bluaos.system.run import have, run
from bluaos.system.watch import Watch

STORAGE_FULL = 0.90        # of the user's storage used
BATTERY_LOW = 15           # per cent
MAX_SERVICES = 5


class SystemNotificationSource:
    """Implements `bluaos.notifications.NotificationSource`."""

    def __init__(self, battery=None, home: str | Path | None = None, runner=run, tools=have, background: bool = True,
                 interval: float = 30.0, area: Callable[[], dict] = reserved.state,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 sign_in: Callable[[], str] | None = None,
                 blockers: Callable[[], list] = repair.release_blockers):
        self._battery = battery
        self._blockers = blockers          # why this copy must not be given to a customer (bluaos.repair)
        self._sign_in = sign_in            # the name of the network that wants signing in to, or "" (the controls know)
        self._home = Path(home) if home is not None else Path.home()
        self._run = runner
        self._have = tools
        self._area = area
        self._clock = clock
        self.language: Callable[[], str] = lambda: i18n.DEFAULT_LANGUAGE     # the shell says which, once it knows
        self._first: dict[str, datetime] = {}      # when each standing alert was first seen
        self._cleared: set[str] = set()            # the standing ones someone has dealt with
        self._failed = Watch(self._read_failed, interval=interval, background=background, name="blu-alerts", eager=False)

    # --- what is true right now -------------------------------------------------------------------

    def _read_failed(self) -> list[str]:
        if not self._have("systemctl"):
            return []
        done = self._run("systemctl", "list-units", "--type=service", "--state=failed", "--no-legend", "--plain", "--no-pager")
        if not done.ok:
            return []
        names = [line.split()[0] for line in done.out.splitlines() if line.split()]
        return sorted(name for name in names if name.endswith(".service"))[:MAX_SERVICES]

    def _storage(self) -> tuple[int, int] | None:
        """(free, size) of the user's storage in bytes, if it is nearly full."""
        try:
            stats = os.statvfs(self._home)
        except OSError:
            return None
        size, free = stats.f_blocks * stats.f_frsize, stats.f_bavail * stats.f_frsize
        return (free, size) if size > 0 and (size - free) / size >= STORAGE_FULL else None

    def _standing(self) -> dict[str, tuple]:
        """Every alert whose condition holds now: id -> (source, string key, what goes in it, the app it opens)."""
        found: dict[str, tuple] = {}
        full = self._storage()
        if full is not None:
            found["storage"] = ("system", "alert.storage", {"free": metrics.format_bytes(full[0]),
                                                           "size": metrics.format_bytes(full[1])}, "files")
        try:
            battery = self._battery.battery() if self._battery is not None else None
        except Exception:
            battery = None
        if battery is not None and battery.present and not battery.on_mains and battery.level * 100 <= BATTERY_LOW:
            found["battery"] = ("system", "alert.battery", {"level": str(round(battery.level * 100))}, None)
        for unit in self._failed.get() or []:
            found[f"service:{unit}"] = ("tasks", "alert.service", {"name": unit.removesuffix(".service")}, "task_manager")
        try:
            area = self._area()
        except Exception:
            area = {}
        if area.get("installed") and not area.get("protected"):
            found["reserved"] = ("security", "alert.reserved", {}, None)
        try:
            held = self._sign_in() if self._sign_in is not None else ""
        except Exception:
            held = ""
        if held:
            found["sign_in"] = ("system", "alert.sign_in", {"name": held}, "browser")
        # Development repair keys, the same on every machine: said as a security matter for as long as they are
        # in the code. Dealing with the notice quiets it until the machine next starts, and no longer.
        if self._blockers():
            found["dev_keys"] = ("security", "alert.dev_keys", {}, None)
        return found

    # --- NotificationSource -------------------------------------------------------------------------

    def items(self) -> list[Notification]:
        standing = self._standing()
        for gone in set(self._first) - set(standing):      # it stopped being true: if it returns, it is news again
            del self._first[gone]
            self._cleared.discard(gone)
        language = self.language()
        items = []
        for ident, (source, key, values, target) in standing.items():
            when = self._first.setdefault(ident, self._clock())
            title, body = i18n.tr(f"{key}.title", language), i18n.tr(f"{key}.body", language)
            for name, value in values.items():
                value = i18n.digits(value, language)
                title, body = title.replace("{" + name + "}", value), body.replace("{" + name + "}", value)
            items.append(Notification(ident, source, title, body, when, cleared=ident in self._cleared, target=target,
                                      address=SIGN_IN_ADDRESS if ident == "sign_in" else None))
        return items

    def clear(self, notification_id: str) -> None:
        self._cleared.add(notification_id)

    def approve(self, notification_id: str) -> None:       # nothing here asks for approval
        pass

    def decline(self, notification_id: str) -> None:
        pass

    def close(self) -> None:
        self._failed.close()

"""A stand-in for the real event stream: a handful of invented notifications.

This is the thing to replace: anything implementing `bluaos.notifications.NotificationSource`.
"""

from dataclasses import replace
from datetime import datetime, timedelta, timezone

from bluaos.notifications import Notification


class StubNotificationSource:
    def __init__(self, now: datetime | None = None):
        now = now or datetime.now(timezone.utc)
        ago = lambda **kw: now - timedelta(**kw)  # noqa: E731
        self._items: dict[str, Notification] = {n.id: n for n in [
            Notification("n1", "approvals", "Access request", "Amina Rahman asks to view Budget 2026.csv",
                         ago(minutes=20), approval="pending"),
            Notification("n2", "approvals", "Leave request", "Rahim Uddin asks for 3 days of leave from Monday",
                         ago(hours=5), approval="pending"),
            Notification("n3", "tasks", "Nightly backup failed", "Destination full: 0 bytes free",
                         ago(hours=9), target="task_manager"),
            Notification("n5", "system", "Disk is 82% full", "Free some space or add storage soon.",
                         ago(hours=2), target="settings"),
            Notification("n7", "security", "New sign-in from an unknown device",
                         "A browser on another computer, 203.0.113.9, tonight at 03:12", ago(hours=7)),
        ]}

    def items(self) -> list[Notification]:
        return list(self._items.values())

    def _set(self, notification_id: str, **changes) -> None:
        self._items[notification_id] = replace(self._items[notification_id], **changes)

    def clear(self, notification_id: str) -> None:
        self._set(notification_id, cleared=True)

    def approve(self, notification_id: str) -> None:
        self._set(notification_id, approval="approved")

    def decline(self, notification_id: str) -> None:
        self._set(notification_id, approval="declined")

    # --- simulation hook (not part of NotificationSource) --------------------

    def push(self, notification: Notification) -> None:
        self._items[notification.id] = notification

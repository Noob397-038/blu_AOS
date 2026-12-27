"""Notifications: approvals, task results, system alerts and security events, in one list.

`NotificationService` holds the rules, over a `NotificationSource` the real event stream will
implement. The one that matters: a notification stays until someone acts on it. Seeing it is not
enough, and there is nothing that sweeps the list clean. Each one has an explicit thing to do,
which both does it and clears the notification:

    an approval                approve it, or decline it
    one that leads somewhere   open the app it is about (pressing the notification does the same)
    anything else              acknowledge it

So nothing is cleared unseen, a security event least of all.
"""

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Protocol

SOURCES = ("approvals", "tasks", "system", "security")
ACTIONS = ("approve", "decline", "open", "acknowledge")


@dataclass(frozen=True)
class Notification:
    id: str
    source: str                  # one of SOURCES
    title: str
    body: str
    when: datetime
    cleared: bool = False        # acted on: it is done with
    target: str | None = None    # the app's screen "open" goes to
    address: str | None = None   # for one that opens the Browser: the page to open in it
    approval: str | None = None  # for approvals: "pending", "approved", "declined"


class NotificationSource(Protocol):
    """What the real event stream implements."""

    def items(self) -> list[Notification]: ...
    def clear(self, notification_id: str) -> None: ...
    def approve(self, notification_id: str) -> None: ...
    def decline(self, notification_id: str) -> None: ...


def _fail(code: str) -> dict:
    return {"ok": False, "error": code}


def actions(n: Notification) -> list[str]:
    """What can be done with it, the first being the main thing."""
    if n.source == "approvals" and n.approval == "pending":
        return ["approve", "decline"]
    return ["open"] if n.target is not None else ["acknowledge"]


def press_action(n: Notification) -> str | None:
    """What pressing the notification itself does: only ever something that cannot be regretted."""
    return "open" if actions(n) == ["open"] else None


class NotificationService:
    def __init__(self, source: NotificationSource):
        self._source = source

    def _waiting(self) -> list[Notification]:
        return [n for n in self._source.items() if not n.cleared and n.source in SOURCES]

    def _find(self, notification_id: str) -> Notification | None:
        return next((n for n in self._waiting() if n.id == notification_id), None)

    def summary(self) -> dict:
        """How many are waiting to be acted on, and how many of those are security events."""
        waiting = self._waiting()
        return {"count": len(waiting), "security": sum(n.source == "security" for n in waiting)}

    def snapshot(self) -> dict:
        """Everything waiting, newest first."""
        items = []
        for n in sorted(self._waiting(), key=lambda n: n.when, reverse=True):
            row = asdict(n)
            row["when"] = n.when.isoformat()
            row["actions"] = actions(n)
            row["press"] = press_action(n)
            items.append(row)
        return {"items": items, **self.summary()}

    def act(self, notification_id: str, action: str) -> dict:
        """Do `action` and clear the notification. An "open" also says which screen to open; the
        shell does the opening."""
        n = self._find(notification_id)
        if n is None:
            return _fail("not_found")
        if action not in ACTIONS:
            return _fail("unknown_action")
        if action not in actions(n):
            return _fail("not_offered")
        if action == "approve":
            self._source.approve(n.id)
        elif action == "decline":
            self._source.decline(n.id)
        self._source.clear(n.id)
        result = {"ok": True, "action": action}
        if action == "open":
            result["screen"] = n.target
            if n.address:
                result["address"] = n.address
        return result

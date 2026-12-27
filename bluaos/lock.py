"""Locking the screen: a machine that has been asleep shows nothing and does nothing until the
device password is given.

The device password is the owner's passphrase, the one made in first-boot setup. `LockService`
holds the rule over whatever keeps that passphrase (`OwnerSource`; the setup sources do). The
passphrase itself is never kept here: it is handed to the source, which says yes or no.

A machine that has no owner yet (setup has not been finished) has nothing to lock with, so it is
not locked: a lock nobody could open would be worse than none. Guessing is slowed down: after a
few wrong tries the next one has to wait, and longer each time.
"""

import math
import time
from typing import Callable, Protocol

FREE_TRIES = 5            # wrong passwords before the next try has to wait
FIRST_WAIT = 30.0         # seconds; doubled by every wrong try after that, up to
LONGEST_WAIT = 300.0


class OwnerSource(Protocol):
    def has_owner(self) -> bool: ...
    def check_owner(self, passphrase: str) -> bool: ...


def _fail(code: str, **more) -> dict:
    return {"ok": False, "error": code, **more}


class LockService:
    def __init__(self, source: OwnerSource, clock: Callable[[], float] = time.monotonic):
        self._source = source
        self._clock = clock
        self._locked = False
        self._wrong = 0                   # wrong tries since it was last opened
        self._until = 0.0                 # no try is taken before this
        self._listeners: list[Callable[[], None]] = []

    def subscribe(self, listener: Callable[[], None]) -> None:
        """Be told when it locks or unlocks."""
        self._listeners.append(listener)

    def _changed(self) -> None:
        for listener in list(self._listeners):
            listener()

    @property
    def locked(self) -> bool:
        return self._locked

    def available(self) -> bool:
        """Whether there is a device password to lock with."""
        try:
            return bool(self._source.has_owner())
        except Exception:                 # a source that cannot say has none to check against either
            return False

    def lock(self) -> bool:
        """Lock, if there is anything to lock with. Says whether it is locked now."""
        if self._locked:
            return True
        if not self.available():
            return False
        self._locked = True
        self._changed()
        return True

    def wait(self) -> int:
        """Seconds until another try is taken; 0 when one is taken now."""
        return max(math.ceil(self._until - self._clock()), 0)

    def unlock(self, passphrase: str) -> dict:
        if not self._locked:
            return {"ok": True}
        if self.wait():
            return _fail("wait", seconds=self.wait())
        if not passphrase:
            return _fail("empty")
        try:
            right = bool(self._source.check_owner(passphrase))
        except Exception:
            right = False
        if right:
            self._locked, self._wrong, self._until = False, 0, 0.0
            self._changed()
            return {"ok": True}
        self._wrong += 1
        if self._wrong >= FREE_TRIES:
            self._until = self._clock() + min(FIRST_WAIT * 2 ** (self._wrong - FREE_TRIES), LONGEST_WAIT)
            return _fail("wait", seconds=self.wait())
        return _fail("wrong_password", left=FREE_TRIES - self._wrong)

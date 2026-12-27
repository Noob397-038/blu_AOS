"""Asking the machine slow questions without making the shell wait for the answers.

Finding out which Wi-Fi networks are in range, or what every process is doing, takes a tool a
noticeable fraction of a second. A `Watch` asks on a thread of its own, every few seconds and
whenever it is poked, and keeps the last answer; whoever wants it gets that at once. Things to do
to the machine (switch a radio, join a network) are done on the same thread, in order, and the
question is asked again straight after.
"""

import threading
import time
import traceback
from collections import deque
from typing import Callable


class Watch:
    def __init__(self, read: Callable[[], object], interval: float = 5.0,
                 changed: Callable[[], None] | None = None, background: bool = True, name: str = "blu-watch",
                 eager: bool = True, rest_after: float | None = None, clock=time.monotonic):
        self._read = read
        self._interval = interval
        self._eager = eager               # the first answer is waited for; otherwise None is given until there is one
        self._rest_after = rest_after     # nobody has asked for this long: stop asking the machine until someone does
        self._clock = clock
        self._asked = clock()
        self.changed = changed            # called (on the watch's thread) when the answer is a different one
        self._background = background
        self._name = name
        self._value: object = None
        self._have = False
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._jobs: deque = deque()
        self._thread: threading.Thread | None = None
        self._closed = False

    def get(self):
        """The last answer. The very first time there is none yet: an eager watch asks here and now,
        any other gives None and has the answer the next time."""
        resting = self._rest_after is not None and self._clock() - self._asked > self._rest_after
        self._asked = self._clock()
        if not self._background or (not self._have and self._eager):
            self._refresh(announce=False)
        self._start()
        if self._background and (not self._have or resting):
            self._wake.set()              # someone is looking again: go and look
        return self._value

    def ready(self) -> bool:
        """Whether the machine has answered at least once."""
        return self._have

    def set(self, value) -> None:
        """Say what the answer is about to be (a switch just flipped), until the machine is asked again."""
        with self._lock:
            self._value, self._have = value, True

    def poke(self) -> None:
        """Ask again soon."""
        if self._background:
            self._start()
            self._wake.set()

    def do(self, action: Callable[[], None]) -> None:
        """Do something to the machine, then ask again. In the background if there is one; otherwise now."""
        if not self._background:
            self._guarded(action)
            self._refresh(announce=True)
            return
        self._jobs.append(action)
        self._start()
        self._wake.set()

    def close(self) -> None:
        self._closed = True
        self._wake.set()

    # --- the thread -----------------------------------------------------------------------------

    def _start(self) -> None:
        if self._background and not self._closed and (self._thread is None or not self._thread.is_alive()):
            self._thread = threading.Thread(target=self._loop, name=self._name, daemon=True)
            self._thread.start()

    def _loop(self) -> None:
        while not self._closed:
            unwatched = self._rest_after is not None and self._clock() - self._asked > self._rest_after
            self._wake.wait(None if unwatched and self._have else self._interval)
            self._wake.clear()
            while self._jobs and not self._closed:
                self._guarded(self._jobs.popleft())
            if not self._closed:
                self._refresh(announce=True)

    @staticmethod
    def _guarded(action: Callable[[], None]) -> None:
        try:
            action()
        except Exception:               # whatever the machine did, the watch goes on
            traceback.print_exc()

    def _refresh(self, announce: bool) -> None:
        try:
            value = self._read()
        except Exception:
            traceback.print_exc()
            return
        with self._lock:
            different = not self._have or value != self._value
            self._value, self._have = value, True
        if different and announce and self.changed is not None:
            self._guarded(self.changed)

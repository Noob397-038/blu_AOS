"""The repair unlock: the way into a machine's repair tools, and it takes two people.

    the device security key     held by the customer, for their own machine
    the repair code             held by our developer: a code that is good once

Both have to be given, together. Either one alone does nothing at all: no tool opens, no part of it
opens, and nothing says which of the two was wrong. So a customer cannot open a repair session
without us, and we cannot open one on a customer's machine without them.

What it opens is the Recovery tool and a developer's session. The developer's session is a terminal
on the machine itself, in recovery mode: a shell, for as long as the repair session lasts and not a
moment longer. It is not the screen lock (that is the owner's device password: bluaos.lock). And
a factory reset is not behind it: a customer can always wipe their own machine without us.

The rules are `RepairService`. What the secrets are is a `RepairSecrets`; what the tools are is a
`RepairTools` (the machine's: bluaos/system/repair.py). The Recovery tool is not built yet, and the
secrets are the development placeholders below.
"""

import hmac
import math
import time
from typing import Callable, Protocol

# ##########################################################################################################
# ##########################################################################################################
# ##                                                                                                      ##
# ##   DEVELOPMENT PLACEHOLDERS.  THESE TWO VALUES MUST NEVER SHIP.                                       ##
# ##                                                                                                      ##
# ##   They are fixed, they are written here in the clear, and they are THE SAME ON EVERY MACHINE.        ##
# ##   A machine that leaves us with them can be opened by anyone who has seen this file, and one leak    ##
# ##   opens every machine there is.                                                                      ##
# ##                                                                                                      ##
# ##   Before any machine goes to a customer:                                                             ##
# ##     - the device security key becomes one made for that machine alone, and is never kept in code;    ##
# ##     - the repair code becomes a real one-time code, made by us for one machine and one occasion;     ##
# ##     - both constants below, and DevelopmentSecrets, are DELETED.  Not changed: deleted.              ##
# ##                                                                                                      ##
# ##   While they exist, `release_blockers()` says so, `python3 -m bluaos --release-check` fails, the     ##
# ##   installer refuses to install a release, the machine carries a security notice at every start,      ##
# ##   and the repair screen says it in red.  Do not quiet any of those.  Remove the cause.               ##
# ##                                                                                                      ##
# ##########################################################################################################
# ##########################################################################################################
DEV_PLACEHOLDER_DEVICE_SECURITY_KEY__NEVER_SHIP = "908172635490817263"
DEV_PLACEHOLDER_REPAIR_CODE__NEVER_SHIP = "246813"
# ##########################################################################################################
# ##   END OF THE DEVELOPMENT PLACEHOLDERS.  Nothing else in the code may hold these values.              ##
# ##########################################################################################################

TOOLS = ("recovery", "developer")     # what the unlock opens: the Recovery tool, and a developer's session (a terminal)
TERMINAL = "developer"                # the tool that is a terminal
SESSION_SECONDS = 30 * 60.0           # an opened session closes by itself after this long
FREE_TRIES = 3                        # wrong tries before the next one has to wait
FIRST_WAIT = 60.0                     # seconds; doubled by every wrong try after that, up to
LONGEST_WAIT = 3600.0
LONGEST_SECRET = 128                  # nothing longer than this is even looked at


class RepairError(Exception):
    """A repair tool would not open."""


class RepairSecrets(Protocol):
    """What knows whether the two secrets are right. Each is asked separately and neither answer is ever shown."""

    placeholder: bool                                         # True: fixed values that are the same on every machine
    def device_key_matches(self, given: str) -> bool: ...
    def repair_code_matches(self, given: str) -> bool: ...     # a one-time code: the real one is right once, for a short while
    def spend_repair_code(self, given: str) -> None: ...       # it opened a session: it is not to open another


class RepairTools(Protocol):
    """The Recovery tool and the developer's session, where the machine has them."""

    def available(self) -> dict[str, bool]: ...                # "recovery", "developer": whether this machine has it
    def open(self, tool: str) -> object: ...                   # raises RepairError; the developer's session comes back as its
                                                               # terminal (a bluaos.terminal.Terminal)
    def shut(self) -> None: ...                                # the session is over: whatever it opened is ended, now


class DevelopmentSecrets:
    """DEVELOPMENT ONLY. NEVER SHIP. The two fixed placeholders above, the same on every machine.

    It stands where the real thing will: a device security key made for one machine, and a repair
    code that is a real one-time code. A fixed code cannot be spent, so `spend_repair_code` does
    nothing here; the real one must make the code useless the moment it has been used."""

    placeholder = True

    def device_key_matches(self, given: str) -> bool:
        return hmac.compare_digest(given.encode(), DEV_PLACEHOLDER_DEVICE_SECURITY_KEY__NEVER_SHIP.encode())

    def repair_code_matches(self, given: str) -> bool:
        return hmac.compare_digest(given.encode(), DEV_PLACEHOLDER_REPAIR_CODE__NEVER_SHIP.encode())

    def spend_repair_code(self, given: str) -> None:
        pass


class NoTools:
    """No repair tool at all: what a shell built in a test or a script is given, so that it cannot start
    a shell on the machine. The machine's own are bluaos.system.repair.MachineTools."""

    def available(self) -> dict[str, bool]:
        return {tool: False for tool in TOOLS}

    def open(self, tool: str) -> object:
        raise RepairError("not built")

    def shut(self) -> None:
        pass


def release_blockers(secrets: RepairSecrets | None = None) -> list[str]:
    """Why this copy of Blu AOS must not be given to a customer, as far as the repair unlock goes.
    Empty only when the development placeholders are gone from this file and nothing stands in for them."""
    found = []
    if any("NEVER_SHIP" in name for name in globals()):
        found.append("repair.placeholders")        # the constants are still in the code, used or not
    if getattr(secrets if secrets is not None else default_secrets(), "placeholder", True):
        found.append("repair.fixed_secrets")       # what checks the secrets is the same on every machine
    return found


def default_secrets() -> RepairSecrets:
    """What checks the two secrets on this machine. There is only the development stand-in."""
    return DevelopmentSecrets()


def _fail(code: str, **more) -> dict:
    return {"ok": False, "error": code, **more}


def _typed(secret: object) -> str:
    """A secret as it was meant: the spaces and dashes people put in a long number to read it are not part of it."""
    if not isinstance(secret, str) or len(secret) > LONGEST_SECRET:
        return ""
    return "".join(character for character in secret if not character.isspace() and character != "-")


class RepairService:
    def __init__(self, secrets: RepairSecrets | None = None, tools: RepairTools | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self._secrets = secrets if secrets is not None else default_secrets()
        self._tools = tools if tools is not None else NoTools()
        self._clock = clock
        self._until = 0.0                 # an open session closes at this time
        self._wrong = 0                   # wrong tries since a session was last opened
        self._wait_until = 0.0            # no try is taken before this
        self._terminal = None             # the developer's session, while this repair session has one running
        self._listeners: list[Callable[[], None]] = []

    def subscribe(self, listener: Callable[[], None]) -> None:
        """Be told when what the session opened is about to be ended, before it is: whoever is showing the
        terminal lets go of it first."""
        self._listeners.append(listener)

    # --- the two secrets ----------------------------------------------------------------------------

    def placeholder(self) -> bool:
        """Whether this machine's secrets are the development ones (it must say so wherever repair is shown)."""
        return bool(getattr(self._secrets, "placeholder", True))

    def wait(self) -> int:
        """Whole seconds before another try is taken; 0 when one may be made now."""
        return max(0, math.ceil(self._wait_until - self._clock()))

    def unlock(self, device_key: str, repair_code: str) -> dict:
        """Open a repair session. Both secrets, or nothing: a wrong try says only that it did not open."""
        waiting = self.wait()
        if waiting:
            return _fail("wait", seconds=waiting)
        key, code = _typed(device_key), _typed(repair_code)
        # Both are always checked, whatever the first one said: how long this takes tells nothing either.
        key_right = self._secrets.device_key_matches(key)
        code_right = self._secrets.repair_code_matches(code)
        if not (bool(key) and bool(code) and key_right and code_right):
            self._wrong += 1
            if self._wrong >= FREE_TRIES:
                self._wait_until = self._clock() + min(FIRST_WAIT * 2 ** (self._wrong - FREE_TRIES), LONGEST_WAIT)
            return _fail("no_match", seconds=self.wait())
        self._secrets.spend_repair_code(code)
        self._wrong, self._wait_until = 0, 0.0
        self._until = self._clock() + SESSION_SECONDS
        return {"ok": True, **self.session()}

    # --- the session it opens -----------------------------------------------------------------------

    def is_open(self) -> bool:
        return self._clock() < self._until

    def session(self) -> dict:
        """What the repair screen shows: whether a session is open, how long it has, and the tools it reaches."""
        there = self._tools.available()
        return {
            "open": self.is_open(),
            "seconds": max(0, math.ceil(self._until - self._clock())) if self.is_open() else 0,
            "tools": [{"id": tool, "available": bool(there.get(tool))} for tool in TOOLS],
            "placeholder": self.placeholder(),
        }

    def close(self) -> None:
        """End the session now, and whatever it opened with it. The next one needs both secrets again."""
        self._until = 0.0
        self.shut_tools()

    def settle(self) -> None:
        """A session that has run out takes what it opened with it. Whoever shows the session calls this as
        time passes; nothing that hands out a tool trusts that it was called."""
        if not self.is_open():
            self.shut_tools()

    def open_tool(self, tool: str) -> dict:
        """Open the Recovery tool or the developer's session. Only inside an open session."""
        if tool not in TOOLS:
            return _fail("unknown_tool")
        self.settle()
        if not self.is_open():
            return _fail("locked")
        if not self._tools.available().get(tool):
            return _fail("not_built")
        try:
            opened = self._tools.open(tool)
        except RepairError as error:
            return _fail("failed", detail=str(error))
        if tool == TERMINAL:
            self._terminal = opened
        return {"ok": True}

    def terminal(self):
        """The developer's session's terminal (a bluaos.terminal.Terminal) while the repair session is open and
        its shell is running; None otherwise. There is no other way to one."""
        self.settle()
        if self._terminal is not None and not self._terminal.alive():
            self.shut_tools()                 # the shell was left (`exit`): what is left of it is cleared away
        return self._terminal

    def shut_tools(self) -> None:
        """End whatever the session opened (the terminal's shell, and all it started). The session itself stays."""
        if self._terminal is None:
            return
        for listener in list(self._listeners):
            listener()
        self._terminal = None
        self._tools.shut()

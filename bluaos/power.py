"""Power: put the machine to sleep, switch it off, or restart it.

`PowerSource` is what actually touches the machine; `SystemPowerSource` does it through systemd.
`PowerService` is the rule in front of it: nothing happens without an explicit confirmation, and a
command that fails is reported, never swallowed, so the shell can say so instead of sitting there.
"""

import subprocess
from typing import Protocol

ACTIONS = ("sleep", "power_off", "reboot")
COMMAND_TIMEOUT = 20   # seconds


class PowerError(Exception):
    """The machine refused, or the command could not be run."""


class PowerSource(Protocol):
    def sleep(self) -> None: ...
    def power_off(self) -> None: ...
    def reboot(self) -> None: ...


class SystemPowerSource:
    """systemd-logind, by way of systemctl. A user at the machine's own seat is allowed all three."""

    COMMANDS = {"sleep": "suspend", "power_off": "poweroff", "reboot": "reboot"}

    def _run(self, action: str) -> None:
        try:
            done = subprocess.run(["systemctl", self.COMMANDS[action]], capture_output=True, text=True,
                                  timeout=COMMAND_TIMEOUT)
        except (OSError, subprocess.SubprocessError) as error:
            raise PowerError(str(error)) from error
        if done.returncode != 0:
            raise PowerError((done.stderr or done.stdout).strip() or f"systemctl exited with {done.returncode}")

    def sleep(self) -> None:
        self._run("sleep")

    def power_off(self) -> None:
        self._run("power_off")

    def reboot(self) -> None:
        self._run("reboot")


def _fail(error: str, **extra) -> dict:
    return {"ok": False, "error": error, **extra}


class PowerService:
    def __init__(self, source: PowerSource):
        self._source = source

    def actions(self) -> list[str]:
        return list(ACTIONS)

    def perform(self, action: str, confirm: bool = False) -> dict:
        """Do it. Needs `confirm=True`: every one of these interrupts whatever is running, so the
        rule is here and not only in the dialog that asks."""
        if action not in ACTIONS:
            return _fail("unknown_action")
        if confirm is not True:
            return _fail("confirmation_required")
        try:
            getattr(self._source, action)()
        except PowerError as error:
            return _fail("failed", detail=str(error))
        return {"ok": True, "action": action}

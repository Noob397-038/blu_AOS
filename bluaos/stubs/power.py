"""A stand-in for the machine's power control: it remembers what it was asked and does nothing.

Used by the tests, and under --dev so that trying the power menu on a workstation does not switch
the workstation off. The real one is `bluaos.power.SystemPowerSource`.
"""

from bluaos.power import PowerError


class StubPowerSource:
    def __init__(self, fail: str = ""):
        self.calls: list[str] = []
        self.fail = fail            # a message: every request is refused with it

    def _do(self, action: str) -> None:
        if self.fail:
            raise PowerError(self.fail)
        self.calls.append(action)

    def sleep(self) -> None:
        self._do("sleep")

    def power_off(self) -> None:
        self._do("power_off")

    def reboot(self) -> None:
        self._do("reboot")

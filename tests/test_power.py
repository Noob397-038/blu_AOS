"""Power: nothing happens without a confirmation, and a machine that refuses is reported."""

import subprocess
import unittest
from unittest import mock

import qt_support  # noqa: F401
from bluaos import power
from bluaos.power import PowerError, PowerService, SystemPowerSource
from bluaos.stubs.power import StubPowerSource


class PowerServiceTests(unittest.TestCase):
    def setUp(self):
        self.source = StubPowerSource()
        self.service = PowerService(self.source)

    def test_offers_sleep_power_off_and_reboot(self):
        self.assertEqual(self.service.actions(), ["sleep", "power_off", "reboot"])

    def test_nothing_happens_without_a_confirmation(self):
        for action in self.service.actions():
            self.assertEqual(self.service.perform(action), {"ok": False, "error": "confirmation_required"})
            for not_yes in (False, None, 1, "yes"):
                self.assertFalse(self.service.perform(action, confirm=not_yes)["ok"], not_yes)
        self.assertEqual(self.source.calls, [])

    def test_a_confirmed_action_reaches_the_machine_once(self):
        for action in self.service.actions():
            self.assertEqual(self.service.perform(action, confirm=True), {"ok": True, "action": action})
        self.assertEqual(self.source.calls, ["sleep", "power_off", "reboot"])

    def test_an_unknown_action_is_refused_even_when_confirmed(self):
        for bad in ("halt", "", "kexec", "leave", "_do"):
            self.assertEqual(self.service.perform(bad, confirm=True), {"ok": False, "error": "unknown_action"})
        self.assertEqual(self.source.calls, [])

    def test_a_machine_that_refuses_is_reported_with_its_reason(self):
        service = PowerService(StubPowerSource(fail="Interactive authentication required."))
        result = service.perform("reboot", confirm=True)
        self.assertEqual(result, {"ok": False, "error": "failed", "detail": "Interactive authentication required."})


class SystemPowerSourceTests(unittest.TestCase):
    """The real one, with the command it would run caught before it runs."""

    def run_with(self, completed=None, raises=None):
        patch = mock.patch.object(power.subprocess, "run", side_effect=raises, return_value=completed)
        return patch

    def test_each_action_is_the_matching_systemctl_verb(self):
        done = subprocess.CompletedProcess([], 0, "", "")
        for method, verb in (("sleep", "suspend"), ("power_off", "poweroff"), ("reboot", "reboot")):
            with self.run_with(done) as run:
                getattr(SystemPowerSource(), method)()
            self.assertEqual(run.call_args.args[0], ["systemctl", verb])
            self.assertEqual(run.call_count, 1)

    def test_a_refusal_carries_what_systemd_said(self):
        refused = subprocess.CompletedProcess([], 1, "", "Access denied\n")
        with self.run_with(refused):
            with self.assertRaises(PowerError) as raised:
                SystemPowerSource().power_off()
        self.assertEqual(str(raised.exception), "Access denied")

    def test_no_systemctl_at_all_is_a_power_error_not_a_crash(self):
        with self.run_with(raises=FileNotFoundError("systemctl")):
            with self.assertRaises(PowerError):
                SystemPowerSource().reboot()
        with self.run_with(raises=subprocess.TimeoutExpired("systemctl", 20)):
            with self.assertRaises(PowerError):
                SystemPowerSource().sleep()

    def test_the_service_turns_that_into_a_result(self):
        with self.run_with(raises=FileNotFoundError("systemctl")):
            result = PowerService(SystemPowerSource()).perform("sleep", confirm=True)
        self.assertEqual((result["ok"], result["error"]), (False, "failed"))


if __name__ == "__main__":
    unittest.main()

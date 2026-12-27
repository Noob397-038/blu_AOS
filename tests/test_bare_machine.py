"""The whole shell on a machine that has nothing: no radios, no sound, no backlight, no battery,
no drives it can list, and none of the tools the shell asks (nmcli, busctl, pactl, lsblk,
systemctl, udisksctl) installed. Every real source is the real one; only the machine under them
is empty (tests/machine.py).

Nothing may fail, and nothing may be left blank: each part either shows what there is, or says
that there is nothing.
"""

import tempfile
import unittest
from pathlib import Path

import qt_support
from machine import Tools
from bluaos import i18n, settings
from bluaos.battery import SystemBatterySource
from bluaos.browser import MemoryVault, NoPolicy
from bluaos.library import NoCatalogue
from bluaos.setup import COMPLETE_SETTING
from bluaos.shell.window import ShellWindow
from bluaos.stubs.power import StubPowerSource
from bluaos.system.alerts import SystemNotificationSource
from bluaos.system.controls import SystemControlsSource
from bluaos.system.machine import SystemMachineSource
from bluaos.system.processes import SystemTaskSource
from bluaos.system.setup import SystemSetupSource
from bluaos.system.storage import SystemStorage


def empty_machine() -> dict:
    """Every real source, over a machine with nothing in it and no tool to ask."""
    root = Path(tempfile.mkdtemp(prefix="bluaos-bare-"))
    tools = Tools(installed=set())
    nowhere = root / "missing"
    controls = SystemControlsSource(runner=tools, sys_root=nowhere / "sys", rfkill=nowhere / "rfkill", background=False,
                                    tools=tools.have)
    battery = SystemBatterySource(supplies=nowhere / "power_supply")
    return {
        "controls_source": controls, "battery_source": battery,
        "task_source": SystemTaskSource(proc=nowhere / "proc", cgroups=nowhere / "cgroup", runner=tools, tools=tools.have,
                                        background=False),
        "storage_source": SystemStorage(runner=tools, tools=tools.have, home=nowhere / "home", background=False,
                                        mount_external=False),
        "machine_source": SystemMachineSource(disk=nowhere, proc=nowhere / "proc", thermal=nowhere / "thermal"),
        "notification_source": SystemNotificationSource(battery, home=nowhere / "home", runner=tools, tools=tools.have,
                                                        background=False, area=lambda: {"installed": False},
                                                        blockers=lambda: []),     # the development-keys notice has tests of its own
        "library_source": NoCatalogue(),
        "setup_source": SystemSetupSource(controls, folder=root / "config", routes=nowhere / "route"),
        "policy_source": NoPolicy(), "vault_source": MemoryVault(),
    }


class BareMachineTests(qt_support.ConfigTestCase):
    def open(self, first_boot: bool = False) -> ShellWindow:
        if not first_boot:
            settings.put(COMPLETE_SETTING, True)
        window = ShellWindow(first_boot=first_boot, power_source=StubPowerSource(), **empty_machine())
        window.resize(1366, 768)
        window.show()
        self.addCleanup(window.leave)
        qt_support.settle(250)
        return window

    def page(self, window: ShellWindow, screen: str) -> str:
        """What the screen shows once it is ready (which it must become)."""
        host = window.host(screen)
        self.assertIsNotNone(host, screen)
        self.assertTrue(qt_support.wait_until(lambda: qt_support.eval_js(host.page(), "document.body?.dataset.ready === '1'")),
                        f"{screen} never became ready")
        qt_support.settle(150)
        return qt_support.eval_js(host.page(), "document.body.innerText")

    def test_the_shell_comes_up_and_keeps_running(self):
        window = self.open()
        for _ in range(3):                           # the things it does by itself, over and over
            window._watch()
            window._sample_metrics()
            window._controls_changed()
        self.assertTrue(window.isVisible())

    def test_the_top_bar_shows_no_battery_no_cellular_and_nothing_it_does_not_have(self):
        window = self.open()
        self.assertIsNone(window.topbar.status.battery)
        self.assertEqual(window.topbar.status.shown, ["microphone-none"])      # the one absence it does speak of
        self.assertFalse(window.topbar.microphone.isVisible())                  # and no microphone button to press

    def test_quick_settings_has_only_the_missing_microphone_to_speak_of(self):
        window = self.open()
        window.toggle_quick_settings()
        qt_support.settle(250)
        self.assertEqual([control for control, tile in window.quick.tiles.items() if tile.isVisible()], ["microphone"])
        self.assertEqual(window.quick.tiles["microphone"].state, "None found")      # there is nothing to hear through, and it says so
        self.assertEqual([control for control, slider in window.quick.sliders.items() if slider.isVisible()], [])

    def test_there_are_no_notifications_and_the_panel_says_so(self):
        window = self.open()
        self.assertEqual(window.notifications.summary(), {"count": 0, "security": 0})
        window.toggle_notifications()
        qt_support.settle(250)
        self.assertEqual(window.notification_panel.labels(), [])

    def test_settings_says_what_is_missing_instead_of_leaving_cards_blank(self):
        window = self.open()
        window.launch("settings")
        shown = self.page(window, "settings")
        self.assertGreater(len(shown), 40)
        host = window.host("settings").page()
        for section, note in (("network", "network-none"), ("bluetooth", "bluetooth-missing"), ("sound", "sound-missing")):
            qt_support.eval_js(host, f"document.querySelector('nav button[data-section=\"{section}\"]').click()")
            qt_support.settle(120)
            visible = qt_support.eval_js(host, f"(() => {{ const e = document.getElementById('{note}'); "
                                               "return !!e && !e.hidden && e.textContent.trim().length > 0; })()")
            self.assertTrue(visible, section)

    def test_files_says_no_drives_and_an_empty_home(self):
        window = self.open()
        window.launch("files")
        shown = self.page(window, "files")
        self.assertIn("local storage", shown.lower())                    # a heading, written in capitals
        self.assertIn("Blu AOS system space", shown)                    # where it would be, and why it is not
        host = window.host("files").page()
        self.assertTrue(qt_support.eval_js(host, "document.querySelector('#list .empty') !== null"))

    def test_task_manager_says_it_cannot_read_anything_rather_than_inventing_it(self):
        window = self.open()
        window.launch("task_manager")
        shown = self.page(window, "task_manager")
        self.assertGreater(len(shown), 20)
        host = window.host("task_manager").page()
        self.assertEqual(qt_support.eval_js(host, "document.querySelectorAll('#processes tbody tr[data-id]').length"), 0)
        self.assertTrue(qt_support.eval_js(host, "document.querySelector('#processes .empty') !== null"))

    def test_control_panel_shows_the_device_with_what_it_could_read(self):
        window = self.open()
        window.launch("control_panel")
        shown = self.page(window, "control_panel")
        for key in ("control.sys.storage", "control.sys.memory", "control.device.uptime", "control.device.version"):
            self.assertIn(i18n.tr(key, "en"), shown)

    def test_the_browser_opens(self):
        window = self.open()
        window.launch("browser")
        self.assertGreater(len(self.page(window, "browser")), 0)

    def test_first_boot_can_be_finished_with_no_network_at_all(self):
        window = self.open(first_boot=True)
        shown = self.page(window, "setup")
        self.assertGreater(len(shown), 40)
        service = window.setup
        self.assertEqual([s["id"] for s in service.snapshot()["steps"]],
                         ["language", "network", "company", "owner", "accounts", "tour"])
        service.confirm("language"), service.next()
        self.assertEqual(service.snapshot()["data"]["network"]["networks"], [])
        self.assertTrue(service.continue_offline()["ok"])              # never a dead end
        service.next()
        self.assertTrue(service.set_company("Acme Trading")["ok"])
        service.next()
        self.assertTrue(service.create_owner("Farida", "correct horse battery", "correct horse battery")["ok"])
        service.next()
        self.assertTrue(service.finish()["ok"])


if __name__ == "__main__":
    unittest.main()

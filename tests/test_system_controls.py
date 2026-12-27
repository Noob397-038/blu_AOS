"""The real quick controls (bluaos/system/controls.py), against a scripted machine: what each tool says
is understood, what is asked of the machine is the right command, and whatever is missing is simply
not there."""

import json
import tempfile
import unittest
from pathlib import Path

import qt_support
from machine import Tools, bus, tree
from bluaos import settings
from bluaos.battery import Battery, NoBattery, SystemBatterySource
from bluaos.controls import CONTROLS, ControlsService
from bluaos.system import run as run_module
from bluaos.system.controls import SystemControlsSource
from bluaos.system.run import Result, terse, unwrap
from bluaos.system.watch import Watch

DEVICES = "wlp2s0:wifi:connected:Blu Office\nenp1s0:ethernet:unavailable:\nlo:loopback:connected (externally):lo\np2p-dev-wlp2s0:wifi-p2p:disconnected:\n"
WIFI_LIST = "*:Blu Office:86:WPA2\n :Blu Office:40:WPA2\n :Blu Guest:74:\n :Corner\\: Cafe:52:WPA1 WPA2\n ::30:WPA2\n :Upstairs:31:WPA3\n"
SAVED = "Blu Office:802-11-wireless\nCorner\\: Cafe:802-11-wireless\nWired connection 1:802-3-ethernet\n"
NETWORK = {"nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status": DEVICES, "nmcli -t -f WIFI radio": "enabled\n",
           "nmcli -t -f NAME,TYPE connection show": SAVED, "nmcli -t -f IN-USE,SSID,SIGNAL,SECURITY device wifi list": WIFI_LIST}
BLUEZ = bus({
    "/org/bluez": {"org.bluez.AgentManager1": {}},
    "/org/bluez/hci0": {"org.bluez.Adapter1": {"Address": "AA:AA:AA:AA:AA:AA", "Powered": True}},
    "/org/bluez/hci0/dev_11": {"org.bluez.Device1": {"Address": "11:11", "Alias": "Desk Keyboard", "Icon": "input-keyboard", "Paired": True, "Connected": True}},
    "/org/bluez/hci0/dev_22": {"org.bluez.Device1": {"Address": "22:22", "Name": "Studio Buds", "Icon": "audio-headset", "Paired": True, "Connected": False}},
    "/org/bluez/hci0/dev_33": {"org.bluez.Device1": {"Address": "33:33", "Name": "A stranger's phone", "Icon": "phone", "Paired": False, "Connected": False}},
})
BLUETOOTH = {"busctl --system --json=short --timeout=4 call org.bluez / org.freedesktop.DBus.ObjectManager GetManagedObjects": BLUEZ}
SINKS = json.dumps([
    {"name": "alsa_output.speakers", "description": "Built-in Audio Analog Stereo", "mute": False,
     "volume": {"front-left": {"value_percent": "62%"}, "front-right": {"value_percent": "62%"}}},
    {"name": "bluez_output.buds", "description": "Studio Buds", "mute": True, "volume": {"mono": {"value_percent": "30%"}}},
])
SOUND = {"pactl --format=json list sinks": SINKS, "pactl get-default-sink": "alsa_output.speakers\n"}
AMIXER = "Simple mixer control 'Master',0\n  Playback channels: Mono\n  Mono: Playback 46 [53%] [-28.00dB] [on]\n"
# A Wi-Fi adapter as the kernel shows it, up and on a network, and the kernel's table of how good each link is.
ADAPTER = {"class/net/wlp2s0/phy80211/name": "phy0", "class/net/wlp2s0/operstate": "up", "class/net/wlp2s0/flags": "0x1003",
           "class/net/lo/operstate": "unknown", "class/net/lo/flags": "0x9",
           "proc/net/wireless": "Inter-| sta-|   Quality        |   Discarded packets               | Missed | WE\n"
                                " face | tus | link level noise |  nwid  crypt   frag  retry   misc | beacon | 22\n"
                                "wlp2s0: 0000   42.  -68.  -256        0      0      0      0   1374        0\n"}


class MachineCase(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.sys = Path(tempfile.mkdtemp(prefix="bluaos-sys-"))
        self.on_air: dict[str, str] = {}          # the network each adapter is on, as the kernel would say

    def source(self, answers: dict | None = None, files: dict | None = None, installed=None,
               said: str = "") -> SystemControlsSource:
        tree(self.sys, files or {})
        self.tools = Tools(answers, installed)
        self.sessions: list[list] = []                # bluetoothctl sessions: the commands each was given

        def session(argv, steps, timeout=120.0):
            self.sessions.append([command for command, _wait, _longest in steps])
            return Result(True, said)
        return SystemControlsSource(self.tools, self.sys, self.sys / "rfkill-device", background=False, tools=self.tools.have,
                                    proc_root=self.sys / "proc", essid=lambda adapter: self.on_air.get(adapter, ""),
                                    session=session)


class NothingThereTests(MachineCase):
    """A machine with none of it: no services, no tools, no hardware. Nothing may break."""

    def test_every_control_is_simply_not_available(self):
        source = self.source()
        controls = source.controls()
        self.assertEqual(list(controls), list(CONTROLS))
        self.assertFalse(any(c.available for c in controls.values()))
        self.assertEqual((source.networks(), source.devices(), source.outputs(), source.roaming()), ([], [], [], False))

    def test_the_service_and_the_status_area_show_nothing_and_refuse_politely(self):
        service = ControlsService(self.source())
        self.assertEqual(service.status(), ["microphone-none"])      # the one absence that is said: Blu cannot hear
        for control in CONTROLS:
            why = "no_microphone" if control == "microphone" else "unavailable"
            self.assertEqual(service.toggle(control), {"ok": False, "error": why}, control)
        self.assertEqual(service.set_level("sound", 0.5), {"ok": False, "error": "unavailable"})
        self.assertEqual(service.join("anything"), {"ok": False, "error": "unavailable"})
        self.assertEqual(service.details()["networks"], [])

    def test_tools_that_fail_or_hang_or_talk_nonsense_are_the_same_as_tools_that_are_missing(self):
        broken = Result(False, err="Error: NetworkManager is not running.", code=8)
        hung = Result(False, err="timed out", code=-2)
        source = self.source({"nmcli": broken, "busctl": hung, "pactl": Result(True, "{not json"), "amixer scontrols": hung})
        self.assertFalse(any(c.available for c in source.controls().values()))

    def test_a_machine_with_a_wwan_switch_but_no_modem_has_no_cellular(self):
        """This is a real laptop: its kernel has a "wwan" radio switch and there is no modem in it."""
        source = self.source(NETWORK, {"class/rfkill/rfkill2/type": "wwan", "class/rfkill/rfkill2/soft": "1"})
        self.assertFalse(source.controls()["cellular"].available)
        self.assertNotIn("cellular", ControlsService(source).status())

    def test_this_very_machine_can_be_read_without_error(self):
        source = SystemControlsSource(background=False)
        self.assertEqual(list(source.controls()), list(CONTROLS))
        ControlsService(source).details()


class WifiTests(MachineCase):
    def test_the_adapter_the_radio_and_the_network_it_is_on(self):
        wifi = self.source(NETWORK).controls()["wifi"]
        self.assertEqual((wifi.available, wifi.on, wifi.detail), (True, True, "Blu Office"))
        self.assertAlmostEqual(wifi.strength, 0.86)

    def test_networks_in_range_one_line_a_name(self):
        networks = {n.name: n for n in self.source(NETWORK).networks()}
        self.assertEqual(sorted(networks), ["Blu Guest", "Blu Office", "Corner: Cafe", "Upstairs"])     # the nameless one is left out
        self.assertTrue(networks["Blu Office"].connected)
        self.assertAlmostEqual(networks["Blu Office"].strength, 0.86)                                  # the transmitter in use, not the weaker twin
        self.assertFalse(networks["Blu Guest"].secured)
        self.assertTrue(networks["Corner: Cafe"].secured and networks["Corner: Cafe"].known)           # a colon in a name is read rightly
        self.assertFalse(networks["Upstairs"].known)

    def test_no_wifi_adapter_means_no_wifi(self):
        source = self.source({**NETWORK, "nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status": "enp1s0:ethernet:connected:Wired connection 1\n"})
        self.assertFalse(source.controls()["wifi"].available)
        self.assertFalse(source.controls()["airplane"].available)       # nor airplane mode, with no radio to switch

    def test_the_radio_off_lists_nothing(self):
        source = self.source({**NETWORK, "nmcli -t -f WIFI radio": "disabled\n"})
        self.assertEqual((source.controls()["wifi"].on, source.networks()), (False, []))

    def test_switching_it_asks_network_manager(self):
        source = self.source(NETWORK)
        source.set_on("wifi", False)
        self.assertEqual(self.tools.asked("nmcli radio"), [("nmcli", "radio", "wifi", "off")])

    def test_joining_a_network_with_its_password(self):
        source = self.source(NETWORK)
        ControlsService(source).join("Upstairs", "a long password")
        self.assertEqual(self.tools.asked("nmcli --wait")[0][-6:], ("device", "wifi", "connect", "Upstairs", "password", "a long password"))
        self.assertEqual(source.joining(), {"network": "", "error": ""})

    def test_a_wrong_password_is_reported_and_the_network_is_not_left_looking_known(self):
        refused = Result(False, err="Error: Connection activation failed: (7) Secrets were required, but not provided.", code=4)
        source = self.source({**NETWORK, "nmcli --wait": refused})
        self.assertTrue(ControlsService(source).join("Upstairs", "wrong one")["ok"])     # asked; the answer comes after
        self.assertEqual(source.joining(), {"network": "", "error": "wrong_password"})
        self.assertEqual(self.tools.asked("nmcli connection delete"), [("nmcli", "connection", "delete", "id", "Upstairs")])
        self.assertEqual(ControlsService(source).details()["joining"]["error"], "wrong_password")

    def test_a_known_network_that_fails_is_not_forgotten(self):
        source = self.source({**NETWORK, "nmcli --wait": Result(False, err="Error: Timeout 30 sec expired.", code=3)})
        source.join("Corner: Cafe", "")
        self.assertEqual(source.joining()["error"], "failed")
        self.assertEqual(self.tools.asked("nmcli connection delete"), [])

    def test_disconnecting(self):
        source = self.source(NETWORK)
        self.assertTrue(ControlsService(source).disconnect("Blu Office")["ok"])
        self.assertEqual(self.tools.asked("nmcli device disconnect"), [("nmcli", "device", "disconnect", "wlp2s0")])
        self.assertEqual(ControlsService(source).disconnect("Blu Guest"), {"ok": False, "error": "not_connected"})


class WifiRunElsewhereTests(MachineCase):
    """Wi-Fi that NetworkManager does not run (a fresh Ubuntu Server: netplan, systemd-networkd, wpa_supplicant).
    The adapter is there and says what it is on; the shell has nothing to change it by, and says that too."""

    def setUp(self):
        super().setUp()
        self.on_air["wlp2s0"] = "Blu Office"

    def test_with_no_network_manager_the_adapter_is_still_there_and_shows_what_it_is_on(self):
        source = self.source(files=ADAPTER)
        wifi = source.controls()["wifi"]
        self.assertEqual((wifi.available, wifi.on, wifi.detail, wifi.can_change), (True, True, "Blu Office", False))
        self.assertAlmostEqual(wifi.strength, 0.6)
        self.assertEqual(source.networks(), [])                                 # nothing here can look for others
        self.assertEqual(ControlsService(source).status()[0], "wifi")           # and the status area shows it connected
        self.assertEqual(self.tools.asked("nmcli"), [])                         # NetworkManager is not there to ask

    def test_network_manager_running_but_not_running_the_adapter_is_the_same(self):
        answers = {**NETWORK, "nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status": "wlp2s0:wifi:unmanaged:\nlo:loopback:unmanaged:\n"}
        wifi = self.source(answers, ADAPTER).controls()["wifi"]
        self.assertEqual((wifi.available, wifi.on, wifi.detail, wifi.can_change), (True, True, "Blu Office", False))

    def test_where_network_manager_runs_it_network_manager_is_believed(self):
        wifi = self.source(NETWORK, ADAPTER).controls()["wifi"]
        self.assertTrue(wifi.can_change)
        self.assertAlmostEqual(wifi.strength, 0.86)

    def test_it_is_refused_politely_and_nothing_is_asked_of_the_machine(self):
        source = self.source(files=ADAPTER)
        service = ControlsService(source)
        refused = {"ok": False, "error": "managed_elsewhere"}
        self.assertEqual((service.toggle("wifi"), service.set_on("wifi", False)), (refused, refused))
        self.assertEqual((service.join("Blu Guest"), service.disconnect("Blu Office")), (refused, refused))
        self.assertEqual(self.tools.asked("nmcli"), [])
        self.assertTrue(source.controls()["wifi"].on)

    def test_up_and_on_no_network_and_switched_off(self):
        idle = {**ADAPTER, "class/net/wlp2s0/operstate": "dormant"}
        wifi = self.source(files=idle).controls()["wifi"]
        self.assertEqual((wifi.available, wifi.on, wifi.detail, wifi.strength), (True, True, "", None))
        self.assertNotIn("wifi", ControlsService(self.source(files=idle)).status())
        down = {**ADAPTER, "class/net/wlp2s0/operstate": "down", "class/net/wlp2s0/flags": "0x1002"}
        wifi = self.source(files=down).controls()["wifi"]
        self.assertEqual((wifi.available, wifi.on, wifi.detail), (True, False, ""))

    def test_of_two_adapters_the_one_that_is_connected_is_the_one_shown(self):
        spare = {"class/net/wlan9/phy80211/name": "phy3", "class/net/wlan9/operstate": "down", "class/net/wlan9/flags": "0x1003"}
        self.on_air["wlan9"] = "Somewhere Else"
        self.assertEqual(self.source(files={**spare, **ADAPTER}).controls()["wifi"].detail, "Blu Office")

    def test_a_kernel_that_will_not_say_leaves_the_name_and_the_signal_out(self):
        self.on_air.clear()
        files = {name: text for name, text in ADAPTER.items() if not name.startswith("proc/")}
        wifi = self.source(files=files).controls()["wifi"]
        self.assertEqual((wifi.available, wifi.on, wifi.detail, wifi.strength), (True, True, "", None))
        garbled = self.source(files={**ADAPTER, "proc/net/wireless": "wlp2s0: what\n"})
        self.assertIsNone(garbled.controls()["wifi"].strength)

    def test_a_cable_is_not_wifi(self):
        wired = {"class/net/enp1s0/operstate": "up", "class/net/enp1s0/flags": "0x1003", "class/net/lo/operstate": "unknown"}
        self.assertFalse(self.source(files=wired).controls()["wifi"].available)

    def test_there_is_no_airplane_mode_over_a_radio_that_cannot_be_switched_off(self):
        source = self.source(BLUETOOTH, ADAPTER)
        controls = source.controls()
        self.assertTrue(controls["bluetooth"].available and controls["wifi"].available)
        self.assertFalse(controls["airplane"].available)
        self.assertEqual(ControlsService(source).set_on("airplane", True), {"ok": False, "error": "unavailable"})

    def test_the_kernel_is_asked_for_a_name_without_ever_failing(self):
        from bluaos.system.controls import essid
        for adapter in ("lo", "no-such-adapter", "", "a-name-far-too-long-to-be-an-adapter"):
            self.assertEqual(essid(adapter), "", adapter)


class BluetoothTests(MachineCase):
    def test_the_adapter_and_the_paired_devices(self):
        source = self.source(BLUETOOTH)
        bluetooth = source.controls()["bluetooth"]
        self.assertEqual((bluetooth.available, bluetooth.on, bluetooth.detail), (True, True, "Desk Keyboard"))
        devices = {d.name: d for d in source.devices()}
        self.assertEqual(sorted(devices), ["Desk Keyboard", "Studio Buds"])          # a device never paired is nobody's
        self.assertEqual((devices["Desk Keyboard"].kind, devices["Desk Keyboard"].connected), ("keyboard", True))
        self.assertEqual((devices["Studio Buds"].kind, devices["Studio Buds"].connected), ("audio", False))

    def test_no_adapter_means_no_bluetooth(self):
        source = self.source({list(BLUETOOTH)[0]: bus({"/org/bluez": {"org.bluez.AgentManager1": {}}})})
        self.assertFalse(source.controls()["bluetooth"].available)

    def test_an_adapter_switched_off_connects_nothing(self):
        off = json.loads(BLUEZ)
        off["data"][0]["/org/bluez/hci0"]["org.bluez.Adapter1"]["Powered"]["data"] = False
        source = self.source({list(BLUETOOTH)[0]: json.dumps(off)})
        self.assertFalse(source.controls()["bluetooth"].on)
        self.assertFalse(any(d.connected for d in source.devices()))

    def test_switching_it_sets_the_adapters_power(self):
        source = self.source(BLUETOOTH)
        source.set_on("bluetooth", False)
        self.assertEqual(self.tools.asked("busctl --system set-property")[0][3:],
                         ("org.bluez", "/org/bluez/hci0", "org.bluez.Adapter1", "Powered", "b", "false"))

    def test_switching_it_on_lifts_the_kernels_block_first(self):
        source = self.source(BLUETOOTH, {"class/rfkill/rfkill1/type": "bluetooth", "class/rfkill/rfkill1/soft": "1",
                                         "class/rfkill/rfkill0/type": "wlan", "class/rfkill/rfkill0/soft": "1"})
        source.set_on("bluetooth", True)
        written = (self.sys / "rfkill-device").read_bytes()
        self.assertEqual((written[4], written[5], written[6]), (2, 3, 0))            # bluetooth, every switch of it, unblocked
        self.assertEqual(self.tools.asked("busctl --system set-property")[0][-1], "true")

    def test_connecting_and_disconnecting_a_device(self):
        source = self.source(BLUETOOTH)
        service = ControlsService(source)
        self.assertTrue(service.set_device("22:22", True)["ok"])
        self.assertEqual(self.tools.calls[-2][-3:], ("/org/bluez/hci0/dev_22", "org.bluez.Device1", "Connect"))
        service.set_device("11:11", False)
        self.assertEqual(self.tools.calls[-2][-1], "Disconnect")


class SoundTests(MachineCase):
    def test_volume_mute_and_outputs_from_the_sound_server(self):
        source = self.source(SOUND)
        sound = source.controls()["sound"]
        self.assertEqual((sound.available, sound.on), (True, True))
        self.assertAlmostEqual(sound.level, 0.62)
        self.assertEqual([(o.name, o.active) for o in source.outputs()], [("Built-in Audio Analog Stereo", True), ("Studio Buds", False)])

    def test_setting_the_volume_muting_and_choosing_an_output(self):
        source = self.source(SOUND)
        source.set_level("sound", 0.35)
        source.set_on("sound", False)
        source.choose_output("bluez_output.buds")
        self.assertIn(("pactl", "set-sink-volume", "@DEFAULT_SINK@", "35%"), self.tools.calls)
        self.assertIn(("pactl", "set-sink-mute", "@DEFAULT_SINK@", "1"), self.tools.calls)
        self.assertIn(("pactl", "set-default-sink", "bluez_output.buds"), self.tools.calls)

    def test_with_no_sound_server_the_mixer_itself_is_used(self):
        source = self.source({"amixer scontrols": "Simple mixer control 'Master',0\nSimple mixer control 'Capture',0\n", "amixer -M sget Master": AMIXER})
        sound = source.controls()["sound"]
        self.assertEqual((sound.available, sound.on), (True, True))
        self.assertAlmostEqual(sound.level, 0.53)
        source.set_level("sound", 0.8)
        source.set_on("sound", False)
        self.assertIn(("amixer", "-q", "-M", "sset", "Master", "80%"), self.tools.calls)
        self.assertIn(("amixer", "-q", "sset", "Master", "mute"), self.tools.calls)

    def test_a_sound_server_that_is_installed_but_not_running_falls_back_too(self):
        refused = Result(False, err="Connection failure: Connection refused", code=1)
        source = self.source({"pactl": refused, "amixer scontrols": "Simple mixer control 'Master',0\n", "amixer -M sget Master": AMIXER})
        self.assertTrue(source.controls()["sound"].available)

    def test_a_muted_mixer(self):
        source = self.source({"amixer scontrols": "Simple mixer control 'Master',0\n",
                              "amixer -M sget Master": "  Front Left: Playback 0 [40%] [off]\n  Front Right: Playback 0 [40%] [off]\n"})
        self.assertFalse(source.controls()["sound"].on)



# A wired port as the kernel shows it: a real device, Ethernet, with a cable in and the link up at a gigabit.
PORT = {"class/net/enp1s0/device/vendor": "0x8086", "class/net/enp1s0/type": "1", "class/net/enp1s0/operstate": "up",
        "class/net/enp1s0/speed": "1000"}
CABLED = "wlp2s0:wifi:connected:Blu Office\nenp1s0:ethernet:connected:Wired connection 1\nlo:loopback:connected (externally):lo\n"


class WiredTests(MachineCase):
    """A network cable: the kernel says whether one is in, NetworkManager whether the network came up."""

    def test_a_cable_that_is_in_and_connected(self):
        source = self.source({**NETWORK, "nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status": CABLED}, PORT)
        wired = source.controls()["wired"]
        self.assertEqual((wired.available, wired.on, wired.detail, wired.can_change), (True, True, "1 Gb/s", False))
        self.assertEqual(ControlsService(source).status()[:2], ["wifi", "wired"])

    def test_a_port_with_nothing_in_it_is_there_and_says_nothing(self):
        unplugged = {**PORT, "class/net/enp1s0/operstate": "down", "class/net/enp1s0/speed": "-1"}
        source = self.source(NETWORK, unplugged)             # NetworkManager calls it "unavailable"
        wired = source.controls()["wired"]
        self.assertEqual((wired.available, wired.on, wired.detail), (True, False, ""))
        self.assertNotIn("wired", ControlsService(source).status())

    def test_a_cable_still_getting_its_address_is_not_connected_yet(self):
        getting = CABLED.replace("enp1s0:ethernet:connected:", "enp1s0:ethernet:connecting (getting IP configuration):")
        source = self.source({**NETWORK, "nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status": getting}, PORT)
        self.assertFalse(source.controls()["wired"].on)

    def test_where_network_manager_does_not_run_the_port_the_kernel_is_believed(self):
        self.assertTrue(self.source(files=PORT).controls()["wired"].on)                    # no NetworkManager at all
        unmanaged = CABLED.replace("enp1s0:ethernet:connected:Wired connection 1", "enp1s0:ethernet:unmanaged:")
        source = self.source({**NETWORK, "nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status": unmanaged}, PORT)
        self.assertTrue(source.controls()["wired"].on)

    def test_a_slower_link_and_one_that_will_not_say(self):
        slow = self.source(files={**PORT, "class/net/enp1s0/speed": "100"}).controls()["wired"]
        self.assertEqual(slow.detail, "100 Mb/s")
        fast = self.source(files={**PORT, "class/net/enp1s0/speed": "2500"}).controls()["wired"]
        self.assertEqual(fast.detail, "2.5 Gb/s")
        silent = {**PORT, "class/net/enp1s0/speed": "unknown"}
        self.assertEqual(self.source(files=silent).controls()["wired"].detail, "")

    def test_a_machine_with_no_port_has_no_wired_network(self):
        self.assertFalse(self.source(NETWORK, ADAPTER).controls()["wired"].available)      # Wi-Fi is not a port
        made_up = {"class/net/veth0/type": "1", "class/net/veth0/operstate": "up",          # nor is one with no hardware
                   "class/net/wwan0/device/x": "", "class/net/wwan0/type": "1", "class/net/wwan0/operstate": "up"}
        self.assertFalse(self.source(files=made_up).controls()["wired"].available)

    def test_nothing_switches_it(self):
        source = self.source({**NETWORK, "nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status": CABLED}, PORT)
        service = ControlsService(source)
        self.assertEqual(service.toggle("wired"), {"ok": False, "error": "wired"})
        self.assertEqual(self.tools.asked("nmcli device"), [])
        self.assertTrue(service.control("airplane").available)       # and a cable does not stop airplane mode being offered


class WifiListTests(MachineCase):
    def test_every_network_in_range_is_listed_the_strongest_first(self):
        crowded = ("*:Blu Office:61:WPA2\n :Corner Cafe:88:WPA2\n :Blu Guest:74:\n :Upstairs:31:WPA3\n :Printer-5G:12:WPA2\n"
                   " :Blu Office:95:WPA2\n :Neighbour:47:WPA2\n")
        source = self.source({**NETWORK, "nmcli -t -f IN-USE,SSID,SIGNAL,SECURITY device wifi list": crowded})
        found = ControlsService(source).details()["networks"]
        self.assertEqual([n["name"] for n in found], ["Corner Cafe", "Blu Guest", "Blu Office", "Neighbour", "Upstairs", "Printer-5G"])
        self.assertEqual([n["strength"] for n in found], [0.88, 0.74, 0.61, 0.47, 0.31, 0.12])
        self.assertEqual([n["connected"] for n in found], [False, False, True, False, False, False])

    def test_the_list_is_asked_for_afresh(self):
        self.source(NETWORK).networks()
        asked = self.tools.asked("nmcli -t -f IN-USE,SSID,SIGNAL,SECURITY device wifi list")
        self.assertEqual(asked[0][-2:], ("--rescan", "auto"))


def sources(*found) -> str:
    return json.dumps(list(found))


def heard(name, description, ports=(), active="", mute=False, percent="70%", **properties) -> dict:
    return {"name": name, "description": description, "mute": mute, "monitor_source": "",
            "volume": {"front-left": {"value_percent": percent}}, "properties": properties,
            "ports": [{"name": n, "description": d, "availability": a} for n, d, a in ports], "active_port": active}


MONITOR = {"name": "alsa_output.speakers.monitor", "description": "Monitor of Built-in Audio", "monitor_source": "alsa_output.speakers",
           "properties": {"device.class": "monitor"}}
INTERNAL = heard("alsa_input.pci-0000_00_1f.3.analog-stereo", "Built-in Audio Analog Stereo",
                 (("analog-input-internal-mic", "Internal Microphone", "availability unknown"),
                  ("analog-input-headset-mic", "Headset Microphone", "not available")), "analog-input-internal-mic")
HEADSET_IN_JACK = heard("alsa_input.pci-0000_00_1f.3.analog-stereo", "Built-in Audio Analog Stereo",
                        (("analog-input-rear-mic", "Rear Microphone", "not available"),
                         ("analog-input-headset-mic", "Headset Microphone", "available")), "analog-input-headset-mic")
EMPTY_JACKS = heard("alsa_input.pci-0000_00_1f.3.analog-stereo", "Built-in Audio Analog Stereo",
                    (("analog-input-rear-mic", "Rear Microphone", "not available"),
                     ("analog-input-front-mic", "Front Microphone", "not available")), "analog-input-rear-mic")
BUDS_MIC = heard("bluez_input.22_22.0", "Studio Buds", **{"device.api": "bluez5"})
USB_MIC = heard("alsa_input.usb-Blue_Yeti-00.analog-stereo", "Yeti Stereo Microphone", **{"device.bus": "usb"})
WEBCAM = heard("alsa_input.usb-046d_HD_Webcam-02.mono-fallback", "HD Webcam Mono", **{"device.bus": "usb"})
BUDS_PLAYING = json.dumps([{"name": "bluez_card.22_22", "active_profile": "a2dp-sink", "properties": {"device.description": "Studio Buds"},
                            "profiles": {"off": {"sources": 0, "sinks": 0, "priority": 0, "available": True},
                                         "a2dp-sink": {"sources": 0, "sinks": 1, "priority": 40, "available": True},
                                         "headset-head-unit": {"sources": 1, "sinks": 1, "priority": 30, "available": True},
                                         "headset-head-unit-cvsd": {"sources": 1, "sinks": 1, "priority": 20, "available": True}}}])


class MicrophoneTests(MachineCase):
    """Which input Blu hears through: the machine's own, else a Bluetooth headset, else anything else; and
    only with nothing at all is there "no microphone"."""

    def mic(self, *found, default="", cards="[]", **more):
        answers = {**SOUND, "pactl --format=json list sources": sources(*found), "pactl --format=json list cards": cards,
                   "pactl get-default-source": default + "\n", **more}
        return self.source(answers)

    def test_the_machines_own_microphone_is_the_one_used_whatever_else_is_plugged_in(self):
        source = self.mic(MONITOR, USB_MIC, BUDS_MIC, INTERNAL, default=USB_MIC["name"])
        microphone = source.controls()["microphone"]
        self.assertEqual((microphone.available, microphone.missing, microphone.on, microphone.detail),
                         (True, False, True, "Internal Microphone"))
        self.assertAlmostEqual(microphone.level, 0.7)
        self.assertEqual([(i.name, i.kind, i.active) for i in source.inputs()],
                         [("Yeti Stereo Microphone", "other", False), ("Studio Buds", "bluetooth", False),
                          ("Internal Microphone", "built-in", True)])
        self.assertIn(("pactl", "set-default-source", INTERNAL["name"]), self.tools.calls)

    def test_with_none_of_its_own_a_bluetooth_headset_is_used_before_anything_else(self):
        source = self.mic(MONITOR, USB_MIC, BUDS_MIC, default=USB_MIC["name"])
        self.assertEqual(source.controls()["microphone"].detail, "Studio Buds")
        self.assertIn(("pactl", "set-default-source", "bluez_input.22_22.0"), self.tools.calls)

    def test_a_headset_that_is_only_playing_music_is_switched_to_the_profile_with_its_microphone(self):
        source = self.mic(MONITOR, cards=BUDS_PLAYING)
        microphone = source.controls()["microphone"]
        self.assertEqual((microphone.missing, microphone.detail), (False, "Studio Buds"))
        self.assertEqual([(i.kind, i.active) for i in source.inputs()], [("bluetooth", True)])
        self.assertIn(("pactl", "set-card-profile", "bluez_card.22_22", "headset-head-unit"), self.tools.calls)

    def test_a_headset_is_left_playing_music_while_the_machine_has_a_microphone_of_its_own(self):
        source = self.mic(INTERNAL, cards=BUDS_PLAYING, default=INTERNAL["name"])
        self.assertEqual(source.controls()["microphone"].detail, "Internal Microphone")
        self.assertEqual([i.kind for i in source.inputs()], ["built-in", "bluetooth"])       # offered, and not taken
        self.assertEqual(self.tools.asked("pactl set-card-profile"), [])

    def test_failing_those_anything_that_can_hear_is_used(self):
        for found, name in ((USB_MIC, "Yeti Stereo Microphone"), (WEBCAM, "HD Webcam Mono"), (HEADSET_IN_JACK, "Headset Microphone")):
            source = self.mic(MONITOR, found)
            microphone = source.controls()["microphone"]
            self.assertEqual((microphone.missing, microphone.detail), (False, name), name)
            self.assertEqual(source.inputs()[0].kind, "other", name)

    def test_only_with_nothing_at_all_is_there_no_microphone(self):
        for found in ((), (MONITOR,), (MONITOR, EMPTY_JACKS)):          # nothing; only what is playing; sockets with nothing in them
            source = self.mic(*found)
            microphone = source.controls()["microphone"]
            self.assertEqual((microphone.available, microphone.missing), (False, True), found)
            self.assertEqual(source.inputs(), [])
            self.assertEqual(ControlsService(source).status(), ["sound", "microphone-none"])
            self.assertEqual(self.tools.asked("pactl set-"), [])

    def test_a_headset_plugged_into_the_socket_is_heard_and_each_microphone_can_be_chosen(self):
        # 6 Nov, the ASUS: earphones with a microphone in the combo socket, and Blu heard only the internal microphone
        # (noise). A headset the socket says is plugged in is heard through; the internal one stays a choice.
        both = heard(INTERNAL["name"], "Built-in Audio Analog Stereo",
                     (("analog-input-internal-mic", "Internal Microphone", "availability unknown"),
                      ("analog-input-headset-mic", "Headset Microphone", "available")), "analog-input-internal-mic")
        source = self.mic(both, default=both["name"])
        self.assertEqual(source.controls()["microphone"].detail, "Headset Microphone")
        self.assertIn(("pactl", "set-source-port", both["name"], "analog-input-headset-mic"), self.tools.calls)
        self.assertEqual(self.tools.asked("pactl set-default-source"), [])                    # it was the default already
        inputs = {i.name: i for i in source.inputs()}
        self.assertEqual(sorted(inputs), ["Headset Microphone", "Internal Microphone"])
        self.assertTrue(inputs["Headset Microphone"].active)
        service = ControlsService(source)
        self.assertEqual(service.choose_input(inputs["Internal Microphone"].id), {"ok": True})
        self.assertEqual(source.controls()["microphone"].detail, "Internal Microphone")
        self.assertTrue({i.name: i for i in source.inputs()}["Internal Microphone"].active)

    def test_one_chosen_by_hand_is_used_for_as_long_as_it_is_there(self):
        source = self.mic(USB_MIC, INTERNAL, default=INTERNAL["name"])
        service = ControlsService(source)
        self.assertEqual(service.choose_input(USB_MIC["name"]), {"ok": True})
        self.assertEqual(source.controls()["microphone"].detail, "Yeti Stereo Microphone")
        self.assertIn(("pactl", "set-default-source", USB_MIC["name"]), self.tools.calls)
        self.tools.answers["pactl --format=json list sources"] = sources(INTERNAL)            # it is pulled out
        self.assertEqual(source.controls()["microphone"].detail, "Internal Microphone")
        service.choose_input("")
        self.assertIsNone(settings.get("microphone.input"))

    def test_a_headset_chosen_by_hand_stays_chosen_when_it_is_switched_to_its_headset_profile(self):
        source = self.mic(INTERNAL, cards=BUDS_PLAYING, default=INTERNAL["name"])
        service = ControlsService(source)
        headset = next(i.id for i in source.inputs() if i.kind == "bluetooth")
        self.assertEqual(service.choose_input(headset), {"ok": True})
        self.assertIn(("pactl", "set-card-profile", "bluez_card.22_22", "headset-head-unit"), self.tools.calls)
        self.tools.answers["pactl --format=json list sources"] = sources(INTERNAL, BUDS_MIC)      # now it has its microphone
        self.tools.answers["pactl --format=json list cards"] = BUDS_PLAYING.replace('"active_profile": "a2dp-sink"', '"active_profile": "headset-head-unit"')
        self.assertEqual(source.controls()["microphone"].detail, "Studio Buds")
        self.assertEqual([(i.kind, i.active) for i in source.inputs()], [("built-in", False), ("bluetooth", True)])
        self.assertIn(("pactl", "set-default-source", "bluez_input.22_22.0"), self.tools.calls)

    def test_the_sound_system_is_asked_once_not_every_few_seconds(self):
        source = self.mic(USB_MIC, INTERNAL, default=USB_MIC["name"])       # it never does switch
        for _ in range(4):
            source.controls()
        self.assertEqual(len(self.tools.asked("pactl set-default-source")), 1)

    def test_muting_it_and_setting_its_level(self):
        source = self.mic(INTERNAL, default=INTERNAL["name"])
        service = ControlsService(source)
        service.set_level("microphone", 0.45)
        service.toggle("microphone")
        self.assertIn(("pactl", "set-source-volume", "@DEFAULT_SOURCE@", "45%"), self.tools.calls)
        self.assertIn(("pactl", "set-source-mute", "@DEFAULT_SOURCE@", "1"), self.tools.calls)

    def test_a_muted_microphone_is_off_and_the_status_area_says_nothing_of_it(self):
        quiet = {**INTERNAL, "mute": True}
        source = self.mic(quiet, default=INTERNAL["name"])
        self.assertFalse(source.controls()["microphone"].on)
        self.assertFalse([m for m in ControlsService(source).status() if m.startswith("microphone")])

    def test_an_input_that_came_up_unmuted_is_muted_while_the_switch_is_off(self):
        from bluaos import microphone
        source = self.mic(INTERNAL, default=INTERNAL["name"])
        microphone.choose(False)
        self.assertTrue(ControlsService(source).keep_microphone())
        self.assertIn(("pactl", "set-source-mute", "@DEFAULT_SOURCE@", "1"), self.tools.calls)

    def test_with_no_sound_server_the_mixer_says_whether_it_can_record(self):
        capture = "Simple mixer control 'Capture',0\n  Capture channels: Front Left - Front Right\n  Front Left: Capture 40 [63%] [12.00dB] [on]\n"
        source = self.source({"amixer scontrols": "Simple mixer control 'Master',0\nSimple mixer control 'Capture',0\n",
                              "amixer -M sget Master": AMIXER, "amixer -M sget Capture": capture})
        microphone = source.controls()["microphone"]
        self.assertEqual((microphone.missing, microphone.on, microphone.detail), (False, True, "Capture"))
        self.assertAlmostEqual(microphone.level, 0.63)
        ControlsService(source).toggle("microphone")
        self.assertIn(("amixer", "-q", "sset", "Capture", "nocap"), self.tools.calls)
        nothing = self.source({"amixer scontrols": "Simple mixer control 'Master',0\n", "amixer -M sget Master": AMIXER})
        self.assertTrue(nothing.controls()["microphone"].missing)

    def test_first_boot_setup_is_told_the_truth_about_it(self):
        from bluaos.system.setup import SystemSetupSource
        self.assertTrue(SystemSetupSource(self.mic(INTERNAL, default=INTERNAL["name"])).microphone())
        self.assertFalse(SystemSetupSource(self.mic(MONITOR)).microphone())
        self.assertFalse(SystemSetupSource(None).microphone())


NEARBY = bus({
    "/org/bluez/hci0": {"org.bluez.Adapter1": {"Address": "AA:AA:AA:AA:AA:AA", "Powered": True}},
    "/org/bluez/hci0/dev_22": {"org.bluez.Device1": {"Address": "22:22", "Name": "Studio Buds", "Icon": "audio-headset", "Paired": True, "Connected": False}},
    "/org/bluez/hci0/dev_44": {"org.bluez.Device1": {"Address": "44:44", "Alias": "Kitchen Speaker", "Icon": "audio-card", "Paired": False, "RSSI": -45}},
    "/org/bluez/hci0/dev_55": {"org.bluez.Device1": {"Address": "55:55", "Alias": "Trackpad Two", "Icon": "input-mouse", "Paired": False, "RSSI": -80}},
    "/org/bluez/hci0/dev_66": {"org.bluez.Device1": {"Address": "66:66:66:66:66:66", "Alias": "66-66-66-66-66-66", "Paired": False, "RSSI": -60}},
})
LOOKING = {"busctl --system --json=short --timeout=4 call org.bluez / org.freedesktop.DBus.ObjectManager GetManagedObjects": NEARBY}


class BluetoothPairingTests(MachineCase):
    def test_devices_found_nearby_that_are_not_paired_are_listed_with_how_near_they_are(self):
        source = self.source(LOOKING)
        self.assertEqual([d.name for d in source.devices()], ["Studio Buds"])
        nearby = {d.name: d for d in source.nearby()}
        # One with no name yet is shown only when it is near (66:66 is at -60 dBm): earbuds often say their name late.
        self.assertEqual(sorted(nearby), ["", "Kitchen Speaker", "Trackpad Two"])
        self.assertEqual((nearby["Kitchen Speaker"].kind, nearby["Kitchen Speaker"].paired), ("audio", False))
        self.assertAlmostEqual(nearby["Kitchen Speaker"].strength, 0.9)
        self.assertAlmostEqual(nearby["Trackpad Two"].strength, 0.2)
        self.assertEqual(nearby[""].id, "66:66:66:66:66:66")
        self.assertEqual([d["name"] for d in ControlsService(source).details()["nearby"]], ["Kitchen Speaker", "", "Trackpad Two"])

    def test_looking_is_a_bluetoothctl_session_which_stays_on_the_bus_while_it_looks(self):
        # 6 Nov, the ASUS: the one-shot `bluetoothctl --timeout 20 scan on` found nothing. A session powers the radio,
        # starts looking once the controller is ready, keeps looking, then stops.
        source = self.source(LOOKING)
        self.assertEqual(ControlsService(source).scan(True), {"ok": True})
        self.assertEqual(self.sessions, [["power on", "scan on", "", "scan off"]])
        self.assertFalse(source.scanning())                                           # here it was over at once

    def test_pairing_pairs_trusts_and_connects_with_an_agent(self):
        source = self.source(LOOKING, said="Pairing successful\nChanging 66:66:66:66:66:66 trust succeeded\n"
                                           "Connection successful\n")
        self.assertEqual(ControlsService(source).pair("66:66:66:66:66:66"), {"ok": True})
        self.assertEqual(self.sessions, [["agent NoInputNoOutput", "default-agent", "pair 66:66:66:66:66:66",
                                          "trust 66:66:66:66:66:66", "connect 66:66:66:66:66:66"]])
        self.assertEqual(source.pairing(), {"device": "", "error": ""})

    def test_a_device_that_wants_a_code_one_that_has_gone_and_one_that_did_not_connect(self):
        said = {"wants a code": ("Failed to pair: org.bluez.Error.AuthenticationFailed", "pair_refused"),
                "gone": ("Failed to pair: org.bluez.Error.ConnectionAttemptFailed", "pair_unreachable"),
                "odd": ("Failed to pair: org.bluez.Error.Something", "failed"),
                "not connected": ("Pairing successful\nFailed to connect: org.bluez.Error.Failed", "pair_not_connected")}
        for case, (output, code) in said.items():
            source = self.source(LOOKING, said=output)
            ControlsService(source).pair("66:66:66:66:66:66")
            self.assertEqual(source.pairing(), {"device": "", "error": code}, case)
        source = self.source(LOOKING)
        self.assertEqual(ControlsService(source).pair("77:77:77:77:77:77"), {"ok": False, "error": "not_found"})
        self.assertEqual(self.sessions, [])                                           # not found: nothing is run

    def test_an_adapter_that_comes_late_is_seen_at_once(self):
        # 6 Nov, the ASUS: "This device has no Bluetooth" at 22:27, "On" at 22:30. With no adapter in the kernel BlueZ
        # is not asked (nothing to wait for); once the kernel has one, BlueZ is asked at once, and again soon after if
        # it is still starting.
        source = self.source(LOOKING, files={"class/bluetooth/.keep": ""})
        self.assertIsNone(source.controls().get("bluetooth").on if source.controls()["bluetooth"].available else None)
        self.assertEqual(self.tools.asked("busctl --system --json=short --timeout=4 call org.bluez"), [])
        (self.sys / "class/bluetooth/hci0").mkdir(parents=True)
        source._watch.poke()
        self.assertTrue(source.controls()["bluetooth"].available)

    def test_forgetting_a_device_asks_the_adapter_to_remove_it(self):
        source = self.source(LOOKING)
        self.assertEqual(ControlsService(source).forget("22:22"), {"ok": True})
        removed = [call for call in self.tools.calls if "RemoveDevice" in call]
        self.assertEqual(removed[0][-5:], ("/org/bluez/hci0", "org.bluez.Adapter1", "RemoveDevice", "o", "/org/bluez/hci0/dev_22"))

    def test_a_radio_that_is_off_finds_nothing(self):
        off = NEARBY.replace('"Powered": {"type": "b", "data": true}', '"Powered": {"type": "b", "data": false}')
        source = self.source({next(iter(LOOKING)): off})
        self.assertEqual(source.nearby(), [])
        self.assertEqual(ControlsService(source).scan(True), {"ok": False, "error": "bluetooth_off"})


class BrightnessTests(MachineCase):
    PANEL = {"class/backlight/intel_backlight/brightness": "3000", "class/backlight/intel_backlight/max_brightness": "7500",
             "class/backlight/intel_backlight/type": "raw"}

    def test_the_backlights_level(self):
        brightness = self.source(files=self.PANEL).controls()["brightness"]
        self.assertEqual((brightness.available, brightness.on), (True, True))
        self.assertAlmostEqual(brightness.level, 0.4)

    def test_no_backlight_no_brightness(self):
        self.assertFalse(self.source().controls()["brightness"].available)
        self.assertEqual(ControlsService(self.source()).set_level("brightness", 0.5), {"ok": False, "error": "unavailable"})

    def test_setting_it_writes_the_backlight(self):
        source = self.source(files=self.PANEL)
        ControlsService(source).set_level("brightness", 0.8)
        self.assertEqual((self.sys / "class/backlight/intel_backlight/brightness").read_text(), "6000")
        self.assertAlmostEqual(source.controls()["brightness"].level, 0.8)

    def test_where_it_may_not_be_written_logind_is_asked(self):
        source = self.source(files=self.PANEL)
        (self.sys / "class/backlight/intel_backlight/brightness").chmod(0o444)
        self.addCleanup(lambda: (self.sys / "class/backlight/intel_backlight/brightness").chmod(0o644))
        source.set_level("brightness", 0.5)
        asked = self.tools.asked("busctl --system call org.freedesktop.login1")
        self.assertEqual(asked[0][-5:], ("SetBrightness", "ssu", "backlight", "intel_backlight", "3750"))

    def test_the_firmwares_own_backlight_is_preferred(self):
        source = self.source(files={**self.PANEL, "class/backlight/acpi_video0/brightness": "9", "class/backlight/acpi_video0/max_brightness": "10",
                                    "class/backlight/acpi_video0/type": "firmware"})
        self.assertAlmostEqual(source.controls()["brightness"].level, 0.9)

    def test_dimming_through_the_service_lowers_and_restores_the_real_level(self):
        source = self.source(files=self.PANEL)
        service = ControlsService(source)
        service.set_level("brightness", 0.8)
        service.set_on("brightness", False)
        self.assertEqual((self.sys / "class/backlight/intel_backlight/brightness").read_text(), "2250")
        self.assertFalse(source.controls()["brightness"].on)
        service.set_on("brightness", True)
        self.assertEqual((self.sys / "class/backlight/intel_backlight/brightness").read_text(), "6000")


class AirplaneAndCellularTests(MachineCase):
    def test_airplane_mode_takes_wifi_and_bluetooth_down_together_and_brings_them_back(self):
        source = self.source({**NETWORK, **BLUETOOTH})
        service = ControlsService(source)
        self.assertTrue(service.set_on("airplane", True)["ok"])
        self.assertIn(("nmcli", "radio", "wifi", "off"), self.tools.calls)
        self.assertEqual(self.tools.asked("busctl --system set-property")[-1][-1], "false")
        self.assertTrue(settings.get("airplane"))
        self.assertEqual(settings.get("airplane.restore"), ["wifi", "bluetooth"])
        self.tools.calls.clear()
        service.set_on("airplane", False)
        self.assertIn(("nmcli", "radio", "wifi", "on"), self.tools.calls)
        self.assertEqual(self.tools.asked("busctl --system set-property")[-1][-1], "true")
        self.assertFalse(settings.get("airplane"))

    def test_it_is_remembered_across_a_restart(self):
        ControlsService(self.source({**NETWORK, **BLUETOOTH})).set_on("airplane", True)
        again = self.source({**NETWORK, "nmcli -t -f WIFI radio": "disabled\n", **BLUETOOTH})     # the shell starts again; the radios are still down
        self.assertTrue(again.controls()["airplane"].on)
        ControlsService(again).set_on("airplane", False)
        self.assertIn(("nmcli", "radio", "wifi", "on"), self.tools.calls)                        # and still knows what to bring back

    def test_a_modem_makes_cellular_and_its_switch_is_network_managers(self):
        answers = {**NETWORK, "nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status": DEVICES + "cdc-wdm0:gsm:connected:Meghna Mobile\n",
                   "nmcli -t -f WWAN radio": "enabled\n"}
        source = self.source(answers)
        cellular = source.controls()["cellular"]
        self.assertEqual((cellular.available, cellular.on, cellular.detail), (True, True, "Meghna Mobile"))
        source.set_on("cellular", False)
        self.assertIn(("nmcli", "radio", "wwan", "off"), self.tools.calls)


class ToolsTests(unittest.TestCase):
    def test_run_never_raises_and_never_waits_for_ever(self):
        self.assertEqual(run_module.run("a-tool-nobody-has-installed").code, -1)
        self.assertEqual(run_module.run("sleep", "5", timeout=0.2).code, -2)
        self.assertFalse(run_module.run("false").ok)
        self.assertEqual(run_module.run("echo", "hello").out.strip(), "hello")

    def test_terse_fields(self):
        self.assertEqual(terse("a:b:c"), ["a", "b", "c"])
        self.assertEqual(terse(r"*:My\:Net:78:"), ["*", "My:Net", "78", ""])
        self.assertEqual(terse(r"back\\slash:x"), ["back\\slash", "x"])

    def test_unwrapping_the_bus(self):
        self.assertEqual(unwrap({"type": "s", "data": "x"}), "x")
        self.assertEqual(unwrap({"type": "ay", "data": [47, 100, 101, 118, 0]}), "/dev")
        self.assertEqual(unwrap({"type": "aay", "data": [[47, 97, 0], [47, 98, 0]]}), ["/a", "/b"])
        self.assertEqual(unwrap({"a": {"type": "b", "data": True}, "b": [{"type": "u", "data": 3}]}), {"a": True, "b": [3]})


class WatchTests(unittest.TestCase):
    def test_without_a_thread_it_reads_when_asked(self):
        answers = iter([1, 2, 3])
        watch = Watch(lambda: next(answers), background=False)
        self.assertEqual([watch.get(), watch.get()], [1, 2])

    def test_in_the_background_it_keeps_the_last_answer_and_says_when_it_changes(self):
        state = {"value": 1}
        heard = []
        watch = Watch(lambda: state["value"], interval=0.05, changed=lambda: heard.append(state["value"]))
        self.addCleanup(watch.close)
        self.assertEqual(watch.get(), 1)
        state["value"] = 2
        self.assertTrue(qt_support.wait_until(lambda: watch.get() == 2, 2000))
        self.assertEqual(heard, [2])
        qt_support.settle(200)
        self.assertEqual(heard, [2])                    # the same answer again is not news

    def test_what_is_done_is_done_in_order_and_followed_by_a_fresh_reading(self):
        done = []
        watch = Watch(lambda: len(done), interval=30, changed=lambda: None)
        self.addCleanup(watch.close)
        watch.get()
        watch.do(lambda: done.append("a"))
        watch.do(lambda: done.append("b"))
        self.assertTrue(qt_support.wait_until(lambda: watch.get() == 2, 2000))
        self.assertEqual(done, ["a", "b"])

    def test_a_reading_or_an_action_that_blows_up_does_not_stop_it(self):
        import contextlib
        import io
        state = {"fail": True}

        def read():
            if state["fail"]:
                raise OSError("the machine said no")
            return "fine"
        watch = Watch(read, background=False)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(watch.get())
            watch.do(lambda: 1 / 0)
        state["fail"] = False
        self.assertEqual(watch.get(), "fine")

    def test_a_value_set_by_hand_stands_until_the_machine_is_asked_again(self):
        watch = Watch(lambda: "machine", interval=30)
        self.addCleanup(watch.close)
        watch.get()
        watch.set("just switched")
        self.assertEqual(watch.get(), "just switched")


class BatteryTests(unittest.TestCase):
    def supplies(self, files: dict) -> SystemBatterySource:
        return SystemBatterySource(tree(Path(tempfile.mkdtemp(prefix="bluaos-power-")), files))

    def pack(self, status: str, now: int, full: int = 50_000_000, rate: int = 10_000_000, name: str = "BAT0") -> dict:
        return {f"{name}/type": "Battery", f"{name}/status": status, f"{name}/present": "1", f"{name}/energy_now": now,
                f"{name}/energy_full": full, f"{name}/power_now": rate, f"{name}/capacity": round(100 * now / full)}

    def test_a_desktop_has_no_battery(self):
        self.assertEqual(self.supplies({}).battery(), Battery())
        self.assertFalse(self.supplies({"AC/type": "Mains", "AC/online": "1"}).battery().present)
        self.assertFalse(SystemBatterySource(Path("/nowhere/at/all")).battery().present)
        self.assertFalse(NoBattery().battery().present)

    def test_on_battery_with_the_time_it_has_left(self):
        battery = self.supplies({**self.pack("Discharging", 25_000_000), "AC/type": "Mains", "AC/online": "0"}).battery()
        self.assertEqual((battery.present, battery.on_mains, battery.charging), (True, False, False))
        self.assertAlmostEqual(battery.level, 0.5)
        self.assertEqual(battery.seconds, 9000)                 # 25 Wh at 10 W: two and a half hours

    def test_charging_with_the_time_until_full(self):
        battery = self.supplies({**self.pack("Charging", 40_000_000), "AC/type": "Mains", "AC/online": "1"}).battery()
        self.assertEqual((battery.on_mains, battery.charging, battery.seconds), (True, True, 3600))

    def test_full_on_the_charger_is_on_mains_and_not_charging(self):
        battery = self.supplies(self.pack("Not charging", 48_000_000, rate=0)).battery()      # no "AC" entry at all, as on this laptop
        self.assertEqual((battery.on_mains, battery.charging, battery.seconds), (True, False, None))

    def test_a_machine_that_reports_charge_instead_of_energy(self):
        battery = self.supplies({"BAT1/type": "Battery", "BAT1/status": "Discharging", "BAT1/charge_now": "2000000",
                                 "BAT1/charge_full": "4000000", "BAT1/current_now": "-1000000"}).battery()
        self.assertAlmostEqual(battery.level, 0.5)
        self.assertEqual(battery.seconds, 7200)

    def test_a_wireless_mouses_battery_is_not_the_machines(self):
        self.assertFalse(self.supplies({"hidpp/type": "Battery", "hidpp/scope": "Device", "hidpp/capacity": "40"}).battery().present)

    def test_low_only_when_running_down(self):
        self.assertTrue(self.supplies(self.pack("Discharging", 5_000_000)).battery().low)
        self.assertFalse(self.supplies(self.pack("Charging", 5_000_000)).battery().low)
        self.assertFalse(self.supplies(self.pack("Discharging", 30_000_000)).battery().low)

    def test_nonsense_in_the_files_is_not_fatal(self):
        battery = self.supplies({"BAT0/type": "Battery", "BAT0/status": "Unknown", "BAT0/energy_now": "lots", "BAT0/capacity": "many"}).battery()
        self.assertTrue(battery.present)
        self.assertEqual(battery.level, 0.0)

    def test_this_very_machine_can_be_read(self):
        battery = SystemBatterySource().battery()
        self.assertTrue(0.0 <= battery.level <= 1.0)
        battery.as_dict()


class WifiBeyondAPasswordTests(MachineCase):
    """What NetworkManager is asked for a network with a username, one that hides its name, and one that wants signing in to."""

    CAMPUS = "*:Blu Office:86:WPA2\n :Campus Secure:64:WPA2 802.1X\n :Blu Guest:74:\n"
    LIST = "nmcli -t -f IN-USE,SSID,SIGNAL,SECURITY device wifi list"

    def campus(self, **more):
        return self.source({**NETWORK, self.LIST: self.CAMPUS, **more})

    def test_a_network_that_asks_for_a_username_is_told_from_its_security(self):
        networks = {n.name: n for n in self.campus().networks()}
        self.assertTrue(networks["Campus Secure"].enterprise and networks["Campus Secure"].secured)
        self.assertFalse(networks["Blu Office"].enterprise)
        self.assertFalse(networks["Blu Guest"].enterprise)

    def test_it_is_written_down_with_the_username_and_then_brought_up(self):
        source = self.campus()
        self.assertTrue(ControlsService(source).join("Campus Secure", "a password", "staff")["ok"])
        made = self.tools.asked("nmcli connection add")
        self.assertEqual(made, [("nmcli", "connection", "add", "type", "wifi", "ifname", "*", "con-name", "Campus Secure",
                                 "ssid", "Campus Secure", "wifi-sec.key-mgmt", "wpa-eap", "802-1x.eap", "peap",
                                 "802-1x.phase2-auth", "mschapv2", "802-1x.identity", "staff", "802-1x.password", "a password")])
        self.assertEqual(self.tools.asked("nmcli --wait"), [("nmcli", "--wait", "30", "connection", "up", "id", "Campus Secure")])
        calls = [" ".join(call[:3]) for call in self.tools.calls]
        self.assertLess(calls.index("nmcli connection delete"), calls.index("nmcli connection add"))      # an earlier try's leavings go first
        self.assertEqual(source.joining(), {"network": "", "error": ""})

    def test_a_wrong_username_or_password_is_said_as_that_and_nothing_is_left_behind(self):
        refused = Result(False, err="Error: Connection activation failed: (8) 802.1X supplicant failed.", code=4)
        source = self.campus(**{"nmcli --wait": refused})
        ControlsService(source).join("Campus Secure", "wrong", "staff")
        self.assertEqual(source.joining()["error"], "wrong_credentials")
        self.assertEqual(self.tools.asked("nmcli connection delete")[-1], ("nmcli", "connection", "delete", "id", "Campus Secure"))

    def test_a_connection_that_cannot_be_written_down_is_not_brought_up(self):
        source = self.campus(**{"nmcli connection add": Result(False, err="Error: invalid property", code=2)})
        ControlsService(source).join("Campus Secure", "a password", "staff")
        self.assertEqual(self.tools.asked("nmcli --wait"), [])
        self.assertEqual(source.joining()["error"], "failed")

    def test_a_network_that_hides_its_name_is_asked_for_as_hidden(self):
        source = self.source(NETWORK)
        self.assertTrue(ControlsService(source).join_hidden("Back Office", "a long password")["ok"])
        self.assertEqual(self.tools.asked("nmcli --wait")[0][3:],
                         ("device", "wifi", "connect", "Back Office", "password", "a long password", "hidden", "yes"))

    def test_an_open_hidden_network_is_asked_for_with_no_password(self):
        source = self.source(NETWORK)
        ControlsService(source).join_hidden("Open And Unlisted")
        self.assertEqual(self.tools.asked("nmcli --wait")[0][3:], ("device", "wifi", "connect", "Open And Unlisted", "hidden", "yes"))

    def test_a_hidden_network_with_a_username_is_written_down_as_hidden(self):
        source = self.source(NETWORK)
        ControlsService(source).join_hidden("Staff Only", "a password", "staff")
        made = self.tools.asked("nmcli connection add")[0]
        self.assertEqual(made[made.index("ssid"):made.index("wifi-sec.key-mgmt")], ("ssid", "Staff Only", "802-11-wireless.hidden", "yes"))
        self.assertIn("802-1x.identity", made)

    def test_a_hidden_network_that_is_not_there_is_said_so_and_forgotten(self):
        source = self.source({**NETWORK, "nmcli --wait": Result(False, err="Error: No network with SSID 'Nowhere' found.", code=10)})
        ControlsService(source).join_hidden("Nowhere", "a long password")
        self.assertEqual(source.joining()["error"], "not_found")
        self.assertEqual(self.tools.asked("nmcli connection delete"), [("nmcli", "connection", "delete", "id", "Nowhere")])

    def test_a_network_that_wants_signing_in_to_is_known_from_network_manager(self):
        through = self.source({**NETWORK, "nmcli -t -f CONNECTIVITY general status": "full\n"})
        self.assertFalse(through.controls()["wifi"].sign_in)
        self.assertEqual(through.sign_in(), "")
        held = self.source({**NETWORK, "nmcli -t -f CONNECTIVITY general status": "portal\n"})
        self.assertTrue(held.controls()["wifi"].sign_in)
        self.assertEqual(held.sign_in(), "Blu Office")

    def test_a_machine_that_is_not_on_wifi_has_nothing_to_sign_in_to(self):
        nowhere = "nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status"
        source = self.source({**NETWORK, nowhere: "wlp2s0:wifi:disconnected:\n", self.LIST: " :Blu Guest:74:\n",
                              "nmcli -t -f CONNECTIVITY general status": "portal\n"})
        self.assertFalse(source.controls()["wifi"].sign_in)
        self.assertEqual(self.tools.asked("nmcli -t -f CONNECTIVITY"), [])       # and NetworkManager is not asked


if __name__ == "__main__":
    unittest.main()

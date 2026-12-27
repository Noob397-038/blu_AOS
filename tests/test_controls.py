"""The quick controls: Wi-Fi, Bluetooth, sound, airplane mode, brightness and cellular."""

import unittest

from dataclasses import replace

import qt_support
from bluaos import controls, i18n, microphone, settings
from bluaos.controls import CONTROLS, SIGN_IN_ADDRESS, ControlsService, Network
from bluaos.stubs.controls import StubControlsSource


def build(**kwargs):
    source = StubControlsSource(**kwargs)
    return source, ControlsService(source)


def row(service, control_id):
    return next(c for c in service.snapshot()["controls"] if c["id"] == control_id)


class SnapshotTests(unittest.TestCase):
    def test_every_control_in_order(self):
        _, service = build()
        self.assertEqual([c["id"] for c in service.snapshot()["controls"]],
                         ["wifi", "wired", "bluetooth", "sound", "microphone", "airplane", "brightness", "cellular"])

    def test_each_names_the_part_of_settings_that_has_the_rest(self):
        _, service = build()
        sections = {c["id"]: c["section"] for c in service.snapshot()["controls"]}
        self.assertEqual(sections, {"wifi": "network", "wired": "network", "airplane": "network", "cellular": "network",
                                    "bluetooth": "bluetooth", "sound": "sound", "microphone": "sound", "brightness": "display"})

    def test_a_control_the_machine_lacks_is_listed_as_unavailable(self):
        _, service = build(cellular=False)
        self.assertFalse(row(service, "cellular")["available"])
        self.assertFalse(row(service, "cellular")["shown"])

    def test_sound_and_brightness_have_levels_and_the_others_do_not(self):
        _, service = build()
        for control_id in CONTROLS:
            level = row(service, control_id)["level"]
            self.assertEqual(level is not None, control_id in controls.LEVELS, control_id)

    def test_every_control_has_a_name_in_both_languages(self):
        for control_id in CONTROLS:
            for language in i18n.LANGUAGES:
                self.assertIn(language, i18n.STRINGS[f"quick.{control_id}"], control_id)


class StatusAreaTests(unittest.TestCase):
    """An icon is there while its control is on and has something to say, the way a phone's is."""

    def test_what_is_on_is_shown(self):
        _, service = build()
        self.assertEqual(service.status(), ["wifi", "bluetooth", "sound", "brightness", "cellular"])

    def test_airplane_mode_appears_only_while_it_is_on(self):
        _, service = build()
        self.assertNotIn("airplane", service.status())
        service.set_on("airplane", True)
        self.assertEqual(service.status(), ["sound", "airplane", "brightness"])

    def test_wifi_is_shown_once_connected_not_merely_switched_on(self):
        source, service = build()
        source._network = ""                       # the radio is on, but it has found nothing
        self.assertTrue(row(service, "wifi")["on"])
        self.assertNotIn("wifi", service.status())

    def test_switching_something_off_takes_its_icon_away(self):
        _, service = build()
        service.set_on("bluetooth", False)
        service.set_on("sound", False)
        self.assertEqual(service.status(), ["wifi", "brightness", "cellular"])

    def test_no_modem_no_cellular_icon_ever(self):
        _, service = build(cellular=False)
        self.assertNotIn("cellular", service.status())
        self.assertEqual(service.set_on("cellular", True), {"ok": False, "error": "unavailable"})
        self.assertNotIn("cellular", service.status())

    def test_everything_off_shows_nothing(self):
        _, service = build()
        for control_id in ("wifi", "bluetooth", "sound", "brightness", "cellular"):
            service.set_on(control_id, False)
        self.assertEqual(service.status(), [])


class SwitchTests(unittest.TestCase):
    def test_toggle_flips_a_control(self):
        _, service = build()
        self.assertTrue(service.toggle("wifi")["ok"])
        self.assertFalse(row(service, "wifi")["on"])
        service.toggle("wifi")
        self.assertTrue(row(service, "wifi")["on"])

    def test_wifi_off_drops_its_network_and_finds_it_again(self):
        _, service = build()
        self.assertEqual(row(service, "wifi")["detail"], "Blu Office")
        service.set_on("wifi", False)
        self.assertEqual(row(service, "wifi")["detail"], "")
        service.set_on("wifi", True)
        self.assertEqual(row(service, "wifi")["detail"], "Blu Office")

    def test_unknown_controls_are_refused(self):
        _, service = build()
        self.assertEqual(service.toggle("nfc"), {"ok": False, "error": "unknown_control"})
        self.assertEqual(service.set_level("nfc", 0.5), {"ok": False, "error": "no_level"})

    def test_a_control_something_else_runs_is_shown_and_cannot_be_switched(self):
        class RunElsewhere(StubControlsSource):
            def controls(self):
                found = super().controls()
                return {**found, "wifi": replace(found["wifi"], can_change=False)}
        source = RunElsewhere()
        service = ControlsService(source)
        self.assertEqual(service.status()[0], "wifi")
        self.assertFalse(row(service, "wifi")["can_change"])
        self.assertTrue(row(service, "bluetooth")["can_change"])
        for refused in (service.toggle("wifi"), service.set_on("wifi", False), service.join("guest"), service.disconnect("office")):
            self.assertEqual(refused, {"ok": False, "error": "managed_elsewhere"})
        self.assertEqual(source.calls, [])
        self.assertTrue(service.toggle("bluetooth")["ok"])                      # what is ours to switch still is

    def test_setting_what_is_already_so_asks_nothing_of_the_machine(self):
        source, service = build()
        service.set_on("wifi", True)
        self.assertEqual(source.calls, [])

    def test_listeners_hear_every_change_and_nothing_else(self):
        _, service = build()
        heard = []
        service.subscribe(lambda: heard.append(1))
        service.toggle("bluetooth")
        service.set_level("sound", 0.4)
        service.toggle("nfc")                      # refused: nothing changed
        service.set_on("bluetooth", False)         # already off: nothing changed
        self.assertEqual(len(heard), 2)

    def test_a_listener_can_be_taken_off(self):
        _, service = build()
        heard = []
        listener = lambda: heard.append(1)   # noqa: E731
        service.subscribe(listener)
        service.unsubscribe(listener)
        service.toggle("wifi")
        self.assertEqual(heard, [])


class AirplaneModeTests(unittest.TestCase):
    def test_it_takes_every_radio_down(self):
        _, service = build()
        service.set_on("airplane", True)
        for radio in controls.RADIOS:
            self.assertFalse(row(service, radio)["on"], radio)
        self.assertTrue(row(service, "airplane")["on"])

    def test_leaving_it_brings_back_exactly_what_was_on(self):
        _, service = build()
        service.set_on("bluetooth", False)
        service.set_on("airplane", True)
        service.set_on("airplane", False)
        self.assertTrue(row(service, "wifi")["on"])
        self.assertTrue(row(service, "cellular")["on"])
        self.assertFalse(row(service, "bluetooth")["on"])          # it was off before; it stays off

    def test_wifi_and_bluetooth_can_be_put_back_on_in_the_air(self):
        _, service = build()
        service.set_on("airplane", True)
        self.assertTrue(service.set_on("wifi", True)["ok"])
        self.assertTrue(row(service, "wifi")["on"])
        self.assertTrue(row(service, "airplane")["on"])            # and it is still airplane mode

    def test_the_modem_cannot(self):
        _, service = build()
        service.set_on("airplane", True)
        self.assertEqual(service.set_on("cellular", True), {"ok": False, "error": "airplane_mode"})
        self.assertFalse(row(service, "cellular")["on"])
        self.assertIn("quick.error.airplane_mode", i18n.STRINGS)

    def test_sound_and_brightness_are_left_alone(self):
        _, service = build()
        service.set_on("airplane", True)
        self.assertTrue(row(service, "sound")["on"])
        self.assertTrue(row(service, "brightness")["on"])


class LevelTests(unittest.TestCase):
    def test_volume_is_set_and_clamped(self):
        _, service = build()
        service.set_level("sound", 0.25)
        self.assertEqual(row(service, "sound")["level"], 0.25)
        service.set_level("sound", 7)
        self.assertEqual(row(service, "sound")["level"], 1.0)

    def test_volume_all_the_way_down_is_muted_and_any_sound_is_not(self):
        _, service = build()
        service.set_level("sound", 0)
        self.assertFalse(row(service, "sound")["on"])
        service.set_level("sound", 0.1)
        self.assertTrue(row(service, "sound")["on"])

    def test_muting_keeps_the_volume_for_when_it_comes_back(self):
        _, service = build()
        service.set_on("sound", False)
        self.assertEqual(row(service, "sound")["level"], 0.62)
        service.set_on("sound", True)
        self.assertEqual(row(service, "sound")["level"], 0.62)

    def test_unmuting_from_nothing_comes_back_audible(self):
        _, service = build()
        service.set_level("sound", 0)
        service.set_on("sound", True)
        self.assertEqual(row(service, "sound")["level"], controls.AUDIBLE)

    def test_the_screen_is_never_turned_all_the_way_down(self):
        _, service = build()
        service.set_level("brightness", 0)
        self.assertEqual(row(service, "brightness")["level"], controls.LOWEST["brightness"])

    def test_dimming_lowers_the_brightness_and_undimming_restores_it(self):
        _, service = build()
        service.set_on("brightness", False)
        self.assertLessEqual(row(service, "brightness")["level"], controls.DIM)
        service.set_on("brightness", True)
        self.assertEqual(row(service, "brightness")["level"], 0.8)

    def test_dimming_never_makes_a_dark_screen_brighter(self):
        _, service = build()
        service.set_level("brightness", 0.1)
        service.set_on("brightness", False)
        self.assertEqual(row(service, "brightness")["level"], 0.1)

    def test_a_brightness_chosen_by_hand_is_not_dimmed(self):
        _, service = build()
        service.set_on("brightness", False)
        service.set_level("brightness", 0.2)
        self.assertTrue(row(service, "brightness")["on"])
        self.assertEqual(row(service, "brightness")["level"], 0.2)

    def test_only_sound_and_brightness_have_a_level(self):
        _, service = build()
        self.assertEqual(service.set_level("wifi", 0.5), {"ok": False, "error": "no_level"})
        self.assertEqual(service.set_level("sound", "loud"), {"ok": False, "error": "bad_level"})


class DetailTests(unittest.TestCase):
    """What the Settings app has beyond the switches."""

    def test_networks_are_listed_with_the_connected_one_first(self):
        _, service = build()
        networks = service.details()["networks"]
        self.assertEqual(networks[0]["name"], "Blu Office")
        self.assertTrue(networks[0]["connected"])
        self.assertEqual([n["connected"] for n in networks].count(True), 1)

    def test_no_networks_are_listed_while_wifi_is_off(self):
        _, service = build()
        service.set_on("wifi", False)
        self.assertEqual(service.details()["networks"], [])
        self.assertEqual(service.join("guest"), {"ok": False, "error": "wifi_off"})

    def test_an_open_or_known_network_is_joined_without_a_password(self):
        _, service = build()
        self.assertTrue(service.join("guest")["ok"])
        self.assertEqual(row(service, "wifi")["detail"], "Blu Guest")
        self.assertTrue(service.join("workshop")["ok"])
        self.assertEqual(row(service, "wifi")["detail"], "Workshop 5G")

    def test_a_new_secured_network_needs_its_password(self):
        _, service = build()
        self.assertEqual(service.join("upstairs"), {"ok": False, "error": "password_required"})
        self.assertEqual(service.join("upstairs", "short"), {"ok": False, "error": "wrong_password"})
        self.assertEqual(row(service, "wifi")["detail"], "Blu Office")     # still where it was
        self.assertTrue(service.join("upstairs", "long enough")["ok"])
        self.assertEqual(row(service, "wifi")["detail"], "Upstairs 2.4")

    def test_a_network_once_joined_is_known(self):
        _, service = build()
        service.join("upstairs", "long enough")
        service.join("office")
        self.assertTrue(service.join("upstairs")["ok"])

    def test_devices_connect_and_disconnect(self):
        _, service = build()
        self.assertTrue(service.set_device("buds", True)["ok"])
        devices = {d["id"]: d["connected"] for d in service.details()["devices"]}
        self.assertEqual(devices, {"keys": True, "buds": True, "phone": False})
        service.set_device("keys", False)
        self.assertEqual(row(service, "bluetooth")["detail"], "Studio Buds")

    def test_devices_cannot_be_connected_while_bluetooth_is_off(self):
        _, service = build()
        service.set_on("bluetooth", False)
        self.assertEqual(service.set_device("buds", True), {"ok": False, "error": "bluetooth_off"})
        self.assertFalse(any(d["connected"] for d in service.details()["devices"]))

    def test_the_sound_output_is_chosen(self):
        _, service = build()
        self.assertTrue(service.choose_output("jack")["ok"])
        self.assertEqual([o["id"] for o in service.details()["outputs"] if o["active"]], ["jack"])
        self.assertEqual(service.choose_output("moon"), {"ok": False, "error": "not_found"})

    def test_roaming(self):
        _, service = build()
        self.assertFalse(service.details()["roaming"])
        self.assertTrue(service.set_roaming(True)["ok"])
        self.assertTrue(service.details()["roaming"])
        _, without = build(cellular=False)
        self.assertEqual(without.set_roaming(True), {"ok": False, "error": "unavailable"})

    def test_unknown_things_are_not_found(self):
        _, service = build()
        self.assertEqual(service.join("nowhere"), {"ok": False, "error": "not_found"})
        self.assertEqual(service.set_device("nothing", True), {"ok": False, "error": "not_found"})

    def test_every_error_has_words_in_settings(self):
        for code in ("failed", "wrong_password", "password_required", "airplane_mode", "unavailable", "wifi_off",
                     "bluetooth_off", "not_found", "not_offered", "fixed", "managed_elsewhere"):
            self.assertIn(f"settings.error.{code}", i18n.STRINGS, code)
        self.assertIn("quick.error.managed_elsewhere", i18n.STRINGS)            # quick settings says why a tile would not switch



class WiredTests(unittest.TestCase):
    """The wired network: a cable is in or it is not. Nothing switches it."""

    def test_with_no_cable_it_is_there_and_says_nothing(self):
        _, service = build()
        self.assertEqual((row(service, "wired")["available"], row(service, "wired")["on"]), (True, False))
        self.assertNotIn("wired", service.status())

    def test_a_cable_plugged_in_shows_in_the_status_area_beside_wifi(self):
        source, service = build()
        source.plug(True)
        self.assertEqual(service.status()[:2], ["wifi", "wired"])
        self.assertEqual(row(service, "wired")["detail"], "1 Gb/s")

    def test_it_cannot_be_switched_and_says_why(self):
        source, service = build()
        refused = {"ok": False, "error": "wired"}
        self.assertEqual((service.toggle("wired"), service.set_on("wired", True)), (refused, refused))
        self.assertEqual(source.calls, [])

    def test_airplane_mode_leaves_a_cable_alone(self):
        source, service = build()
        source.plug(True)
        service.set_on("airplane", True)
        self.assertIn("wired", service.status())


class MicrophoneTests(qt_support.ConfigTestCase):
    """Blu AOS does not listen unless the person says so (1.1.18.0): the microphone is a switch, off until it is turned
    on and kept as it is left. The top bar's own button says which; the status area speaks of the microphone only when
    the machine has none, so that nobody talks to a machine that cannot hear."""

    def test_it_is_off_until_turned_on_and_says_nothing_in_the_status_area(self):
        _, service = build()
        self.assertEqual((row(service, "microphone")["on"], row(service, "microphone")["mark"]), (False, ""))
        self.assertFalse(microphone.chosen())
        self.assertEqual(service.status(), ["wifi", "bluetooth", "sound", "brightness", "cellular"])

    def test_turning_it_on_or_off_is_kept_and_marks_nothing(self):
        _, service = build()
        self.assertEqual(service.toggle("microphone"), {"ok": True})
        self.assertEqual((service.control("microphone").on, microphone.chosen()), (True, True))
        self.assertIs(settings.get(microphone.SETTING), True)                 # kept: a restart and an update leave it on
        self.assertFalse([mark for mark in service.status() if mark.startswith("microphone")])
        service.toggle("microphone")
        self.assertEqual((service.control("microphone").on, microphone.chosen()), (False, False))

    def test_the_machine_is_made_to_follow_the_switch(self):
        source, service = build()
        source.set_on("microphone", True)                                    # the sound system came up with it on
        self.assertTrue(service.keep_microphone())
        self.assertFalse(service.control("microphone").on)
        self.assertFalse(service.keep_microphone())                          # as it should be: nothing to do
        microphone.choose(True)                                              # (Blu asking, through the service)
        self.assertTrue(service.keep_microphone())
        self.assertTrue(service.control("microphone").on)
        self.assertFalse(ControlsService(StubControlsSource(microphone=False)).keep_microphone())    # none: nothing

    def test_a_machine_with_none_says_so_with_a_mark_of_its_own(self):
        _, service = build(microphone=False)
        found = row(service, "microphone")
        self.assertEqual((found["available"], found["missing"], found["mark"]), (False, True, "microphone-none"))
        self.assertIn("microphone-none", service.status())

    def test_one_that_is_not_there_cannot_be_switched_and_says_why(self):
        source, service = build(microphone=False)
        refused = {"ok": False, "error": "no_microphone"}
        self.assertEqual((service.toggle("microphone"), service.set_level("microphone", 0.5)), (refused, refused))
        self.assertEqual(source.calls, [])

    def test_its_level_is_only_its_level_and_only_its_switch_turns_it_on(self):
        _, service = build()
        service.set_level("microphone", 0.4)
        self.assertEqual((service.control("microphone").level, service.control("microphone").on), (0.4, False))
        service.set_on("microphone", True)
        service.set_level("microphone", 0.0)
        self.assertTrue(service.control("microphone").on)             # all the way down is quiet, not off
        service.set_on("microphone", False)
        service.set_on("microphone", True)                            # turned on at nothing, it comes back audible
        self.assertEqual(service.control("microphone").level, controls.AUDIBLE)

    def test_what_is_heard_through_is_listed_and_can_be_chosen(self):
        source, service = build()
        self.assertEqual([(i["name"], i["kind"], i["active"]) for i in service.details()["inputs"]],
                         [("Built-in microphone", "built-in", True), ("Desk Camera", "other", False)])
        self.assertEqual(service.choose_input("webcam"), {"ok": True})
        self.assertEqual([i["active"] for i in service.details()["inputs"]], [False, True])
        self.assertEqual(service.choose_input("nothing"), {"ok": False, "error": "not_found"})
        self.assertEqual(service.choose_input(""), {"ok": True})        # back to the machine's own choice
        self.assertEqual([i["active"] for i in service.details()["inputs"]], [True, False])


class LevelKeyTests(unittest.TestCase):
    """A volume or brightness key on the keyboard moves its level one step."""

    def test_a_step_up_and_a_step_down(self):
        _, service = build()
        service.nudge("sound", 1)
        self.assertAlmostEqual(service.control("sound").level, 0.67)
        service.nudge("sound", -2)
        self.assertAlmostEqual(service.control("sound").level, 0.57)
        service.nudge("brightness", -1)
        self.assertAlmostEqual(service.control("brightness").level, 0.75)

    def test_it_stops_at_either_end_and_the_screen_is_never_turned_all_the_way_down(self):
        _, service = build()
        service.nudge("sound", 50)
        self.assertEqual(service.control("sound").level, 1.0)
        service.nudge("sound", -50)
        self.assertEqual((service.control("sound").level, service.control("sound").on), (0.0, False))
        service.nudge("brightness", -50)
        self.assertEqual(service.control("brightness").level, controls.LOWEST["brightness"])

    def test_a_step_up_from_muted_is_heard_again(self):
        _, service = build()
        service.toggle("sound")
        service.nudge("sound", 1)
        self.assertTrue(service.control("sound").on)

    def test_only_what_has_a_level_and_only_what_the_machine_has(self):
        _, service = build(cellular=False)
        self.assertEqual(service.nudge("wifi", 1), {"ok": False, "error": "no_level"})
        self.assertEqual(service.nudge("cellular", 1), {"ok": False, "error": "no_level"})


class WifiListTests(unittest.TestCase):
    def test_every_network_in_range_is_listed_the_strongest_first(self):
        _, service = build()
        found = service.details()["networks"]
        self.assertEqual([n["name"] for n in found], ["Blu Office", "Blu Guest", "Workshop 5G", "Upstairs 2.4"])
        self.assertEqual([n["strength"] for n in found], sorted((n["strength"] for n in found), reverse=True))

    def test_the_one_it_is_on_keeps_its_place_by_strength(self):
        source, service = build()
        service.join("workshop")
        found = service.details()["networks"]
        self.assertEqual([n["name"] for n in found], ["Blu Office", "Blu Guest", "Workshop 5G", "Upstairs 2.4"])
        self.assertEqual([n["connected"] for n in found], [False, False, True, False])


class BluetoothPairingTests(unittest.TestCase):
    """Finding a device nearby and pairing with it, not only using the ones already paired."""

    def test_nothing_is_found_until_it_is_looked_for(self):
        _, service = build()
        self.assertEqual((service.details()["nearby"], service.details()["scanning"]), ([], False))

    def test_looking_lists_what_is_near_the_nearest_first(self):
        source, service = build()
        self.assertEqual(service.scan(True), {"ok": True})
        self.assertTrue(service.details()["scanning"])
        self.assertEqual([d["name"] for d in service.details()["nearby"]], ["Kitchen Speaker", "Trackpad Two", "Door Keypad"])
        self.assertFalse(any(d["paired"] for d in service.details()["nearby"]))
        service.scan(False)
        self.assertEqual(source.calls, [("scan", True), ("scan", False)])

    def test_bluetooth_has_to_be_on_to_look_or_to_pair(self):
        _, service = build()
        service.set_on("bluetooth", False)
        refused = {"ok": False, "error": "bluetooth_off"}
        self.assertEqual((service.scan(True), service.pair("speaker")), (refused, refused))

    def test_pairing_makes_it_one_of_this_machines_devices_and_connects_it(self):
        _, service = build()
        service.scan(True)
        self.assertEqual(service.pair("speaker"), {"ok": True})
        self.assertNotIn("Kitchen Speaker", [d["name"] for d in service.details()["nearby"]])
        paired = next(d for d in service.details()["devices"] if d["id"] == "speaker")
        self.assertEqual((paired["paired"], paired["connected"]), (True, True))
        self.assertEqual(service.details()["pairing"], {"device": "", "error": ""})

    def test_a_device_that_wants_a_code_is_refused_and_that_is_said(self):
        _, service = build()
        service.scan(True)
        service.pair("lock")
        self.assertEqual(service.details()["pairing"]["error"], "pair_refused")
        self.assertNotIn("lock", [d["id"] for d in service.details()["devices"]])

    def test_only_what_was_found_can_be_paired(self):
        _, service = build()
        service.scan(True)
        self.assertEqual(service.pair("nobody"), {"ok": False, "error": "not_found"})
        self.assertEqual(service.pair("keys"), {"ok": False, "error": "not_found"})      # paired already

    def test_forgetting_a_device_undoes_the_pairing(self):
        source, service = build()
        self.assertEqual(service.forget("buds"), {"ok": True})
        self.assertNotIn("buds", [d["id"] for d in service.details()["devices"]])
        self.assertEqual(service.forget("buds"), {"ok": False, "error": "not_found"})

    def test_every_error_these_can_give_has_words_in_both_places(self):
        for code in ("no_microphone", "wired"):
            self.assertIn(f"quick.error.{code}", i18n.STRINGS, code)
        for code in ("no_microphone", "wired", "busy", "pair_refused", "pair_unreachable", "bluetooth_off", "not_found"):
            self.assertIn(f"settings.error.{code}", i18n.STRINGS, code)
        for mark in controls.STATUS:
            self.assertIn(f"quick.{mark}", i18n.STRINGS, mark)


class WifiBeyondAPasswordTests(unittest.TestCase):
    """Networks that ask for a username, networks that do not announce their names, and networks that want signing in to."""

    CAMPUS = Network("campus", "Campus Secure", 0.6, secured=True, enterprise=True)

    def campus(self):
        source, service = build()
        source.add_network(self.CAMPUS)
        return source, service

    def test_a_network_that_asks_for_a_username_says_so(self):
        _, service = self.campus()
        listed = {n["id"]: n for n in service.details()["networks"]}
        self.assertTrue(listed["campus"]["enterprise"] and listed["campus"]["secured"])
        self.assertFalse(listed["office"]["enterprise"])

    def test_it_needs_both_a_username_and_a_password(self):
        source, service = self.campus()
        for given in (("", ""), ("a password", ""), ("", "staff"), ("a password", "   ")):
            self.assertEqual(service.join("campus", *given), {"ok": False, "error": "username_required"}, given)
        self.assertNotIn(("join", "campus"), [call[:2] for call in source.calls])

    def test_the_right_username_and_password_join_it_and_wrong_ones_do_not(self):
        source, service = self.campus()
        self.assertEqual(service.join("campus", "not it", "staff"), {"ok": False, "error": "wrong_credentials"})
        self.assertEqual(row(service, "wifi")["detail"], "Blu Office")     # still where it was
        self.assertTrue(service.join("campus", "staff-password", " staff ")["ok"])
        self.assertEqual(row(service, "wifi")["detail"], "Campus Secure")
        self.assertEqual(source.calls[-1], ("join", "campus", "staff"))

    def test_once_joined_it_is_known_and_asks_for_nothing(self):
        source, service = self.campus()
        service.join("campus", "staff-password", "staff")
        service.join("office")
        self.assertTrue(service.join("campus")["ok"])
        self.assertEqual(source.calls[-1], ("join", "campus"))

    def test_an_ordinary_network_is_never_handed_a_username(self):
        source, service = build()
        service.join("upstairs", "long enough", "someone")
        self.assertEqual(source.calls[-1], ("join", "upstairs"))

    def test_a_network_that_hides_its_name_is_joined_by_typing_it(self):
        source, service = build()
        self.assertTrue(service.join_hidden("  Back Office ", "back-office-1")["ok"])
        self.assertEqual(source.calls[-1], ("join", "Back Office", "hidden"))
        self.assertEqual(row(service, "wifi")["detail"], "Back Office")
        self.assertTrue(next(n for n in service.details()["networks"] if n["id"] == "Back Office")["known"])

    def test_a_hidden_network_that_is_not_there_or_has_another_password_is_said_so(self):
        _, service = build()
        self.assertEqual(service.join_hidden("No Such Place", "whatever"), {"ok": False, "error": "not_found"})
        self.assertEqual(service.join_hidden("Back Office", "wrong"), {"ok": False, "error": "wrong_password"})
        self.assertEqual(row(service, "wifi")["detail"], "Blu Office")

    def test_a_hidden_network_needs_a_name_that_could_be_one(self):
        source, service = build()
        self.assertEqual(service.join_hidden("   "), {"ok": False, "error": "name_required"})
        self.assertEqual(service.join_hidden("x" * 33), {"ok": False, "error": "name_too_long"})
        self.assertEqual(service.join_hidden("বাংলা নেটওয়ার্ক নাম"), {"ok": False, "error": "name_too_long"})     # 32 bytes, not 32 letters
        self.assertEqual(service.join_hidden("Somewhere", "", "staff"), {"ok": False, "error": "username_required"})
        self.assertFalse([call for call in source.calls if call[0] == "join"])

    def test_a_hidden_network_is_not_joined_with_wifi_off(self):
        _, service = build()
        service.set_on("wifi", False)
        self.assertEqual(service.join_hidden("Back Office", "back-office-1"), {"ok": False, "error": "wifi_off"})

    def test_a_network_that_wants_signing_in_to_is_marked(self):
        source, service = build()
        self.assertFalse(row(service, "wifi")["sign_in"])
        source.portal = True
        self.assertTrue(row(service, "wifi")["sign_in"])
        service.set_on("wifi", False)
        self.assertFalse(row(service, "wifi")["sign_in"])                  # not connected: nothing to sign in to

    def test_the_sign_in_page_is_asked_for_over_plain_http(self):
        self.assertTrue(SIGN_IN_ADDRESS.startswith("http://"))             # https would hide the network's own page behind an error


if __name__ == "__main__":
    unittest.main()

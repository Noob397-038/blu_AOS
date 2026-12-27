"""The Settings web screen, driven through a real ScreenHost, the real bridge and the real
shell objects behind it. Nothing is mocked: JavaScript clicks buttons and the Python side
is asserted on, and the other way round."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import qt_support
import bluaos
from bluaos import i18n, regions, sysinfo, theme, version
from bluaos.bridge import SettingsBridge
from bluaos.controls import SIGN_IN_ADDRESS, ControlsService, Network
from bluaos import display as screens
from bluaos.display import DisplayService, Monitor
from bluaos.keyboard import KeyboardService
from bluaos.preferences import ACCENT_PRESETS, Preferences
from bluaos.stubs.controls import StubControlsSource
from bluaos.stubs.display import StubDisplaySource
from bluaos.stubs.keyboard import StubKeyboardSource
from bluaos.shell.screen_host import ScreenHost
from bluaos.timekeeper import TimeKeeper

js = qt_support.eval_js


class SettingsScreenTests(qt_support.ConfigTestCase):
    CELLULAR = True

    def setUp(self):
        super().setUp()
        self.keeper = TimeKeeper()
        self.keeper.set_timezone("UTC")
        self.prefs = Preferences()
        self.radios = self._make_controls()
        self.controls = ControlsService(self.radios)
        self.screen = self._make_screen()
        self.keys = self._make_keyboard()
        self.keyboard = KeyboardService(self.keys)
        self.keyboard.start()
        self.bridge = SettingsBridge(self.keeper, self.prefs, None, self.controls, DisplayService(self.screen),
                                     self.keyboard)
        self.host = ScreenHost()
        self.host.resize(1000, 700)
        self.host.expose("bluaos", self.bridge, {"settings"})
        self.host.show()
        self.host.load_screen("settings")
        self.page = self.host.page()
        self.assertTrue(qt_support.wait_until(lambda: js(self.page, "document.body?.dataset.ready === '1'")),
                        "settings screen never became ready")

    def tearDown(self):
        self.host.close()
        super().tearDown()

    def _make_controls(self):
        return StubControlsSource(cellular=self.CELLULAR)

    def _make_keyboard(self):
        return StubKeyboardSource()

    def _make_screen(self):
        return StubDisplaySource()

    def q(self, expression: str):
        return js(self.page, expression)

    def click(self, selector: str) -> None:
        self.assertTrue(self.q(f"(() => {{ const e = document.querySelector({json.dumps(selector)}); "
                               "if (!e) return false; e.click(); return true; })()"), selector)

    def text(self, element_id: str) -> str:
        return self.q(f"document.getElementById({json.dumps(element_id)}).textContent")

    def until(self, expression: str) -> bool:
        return qt_support.wait_until(lambda: self.q(expression))

    # --- structure ---------------------------------------------------------

    def test_has_the_sections_in_order_the_machines_connections_first(self):
        order = self.q("[...document.querySelectorAll('nav button')].map(b => b.dataset.section)")
        self.assertEqual(order, ["network", "bluetooth", "sound", "display", "timezone", "language", "appearance", "accounts",
                                 "brain", "apps", "updates", "about"])
        self.assertEqual(self.q("[...document.querySelectorAll('nav button')].map(b => b.textContent)"),
                         ["Network", "Bluetooth", "Sound", "Screens", "Timezone", "Language", "Appearance", "Accounts",
                          "Blu's brain", "Apps", "Updates", "About"])

    def test_the_first_section_is_shown_first(self):
        self.assertEqual(self.q("document.querySelector('section.on').id"), "network")
        self.assertEqual(self.q("document.querySelector('nav [aria-current]').dataset.section"), "network")

    def test_exactly_one_section_shows_at_a_time(self):
        for section in ("sound", "display", "timezone"):
            self.click(f'nav button[data-section="{section}"]')
            self.assertEqual(self.q("document.querySelectorAll('section.on').length"), 1)

    def test_navigation_switches_sections(self):
        for section in ("language", "appearance", "about", "timezone", "bluetooth", "network"):
            self.click(f'nav button[data-section="{section}"]')
            self.assertEqual(self.q("document.querySelector('section.on').id"), section)
            self.assertEqual(self.q("document.querySelector('nav [aria-current]').dataset.section"), section)

    def test_uses_the_shell_palette_not_its_own_colours(self):
        r, g, b = (int(theme.BACKGROUND[i:i + 2], 16) for i in (1, 3, 5))
        self.assertEqual(self.q("getComputedStyle(document.body).backgroundColor"), f"rgb({r}, {g}, {b})")
        self.assertEqual(self.q("getComputedStyle(document.documentElement).getPropertyValue('--blu-accent')"),
                         theme.DEFAULT_ACCENT)

    # --- timezone ----------------------------------------------------------

    def test_lists_every_timezone(self):
        self.assertEqual(self.q("document.querySelectorAll('#tz-list button').length"), len(regions.zones()))

    def test_current_timezone_is_marked(self):
        self.assertEqual(self.q("document.querySelector('#tz-list [aria-pressed=true]').dataset.id"), "UTC")

    def test_choosing_a_timezone_sets_it_in_the_shell(self):
        self.click('#tz-list button[data-id="Asia/Dhaka"]')
        self.assertEqual(self.keeper.tz_id, "Asia/Dhaka")
        self.assertTrue(self.until("document.querySelector('#tz-list [aria-pressed=true]')?.dataset.id === 'Asia/Dhaka'"))
        self.assertIn("Dhaka", self.text("tz-current"))

    def test_search_filters_the_list(self):
        self.q("(() => { const i = document.getElementById('tz-search'); i.value = 'dhaka';"
               " i.dispatchEvent(new Event('input')); })()")
        count = self.q("document.querySelectorAll('#tz-list button').length")
        self.assertTrue(1 <= count < 10, count)
        self.assertTrue(self.q("document.querySelector('#tz-list button')?.dataset.id === 'Asia/Dhaka'"))

    def test_search_matches_countries(self):
        self.q("(() => { const i = document.getElementById('tz-search'); i.value = 'bangladesh';"
               " i.dispatchEvent(new Event('input')); })()")
        self.assertEqual(self.q("document.querySelectorAll('#tz-list button').length"), 1)

    def test_search_with_no_match_says_so(self):
        self.q("(() => { const i = document.getElementById('tz-search'); i.value = 'zzzzzz';"
               " i.dispatchEvent(new Event('input')); })()")
        self.assertEqual(self.q("document.querySelectorAll('#tz-list button').length"), 0)
        self.assertFalse(self.q("document.getElementById('tz-none').hidden"))
        self.assertEqual(self.text("tz-none"), i18n.tr("settings.timezone.none", "en"))

    def test_a_change_from_the_calendar_flyout_shows_up_here(self):
        self.keeper.set_timezone("Asia/Tokyo")  # what the flyout's picker does
        self.assertTrue(self.until("document.querySelector('#tz-list [aria-pressed=true]')?.dataset.id === 'Asia/Tokyo'"))

    # --- language ----------------------------------------------------------

    def test_offers_english_and_bangla_in_their_own_script(self):
        self.click('nav button[data-section="language"]')
        names = self.q("[...document.querySelectorAll('#languages button')].map(b => b.textContent)")
        self.assertEqual(names, ["English", "বাংলা"])
        self.assertEqual(self.q("document.querySelector('#languages [aria-pressed=true]').dataset.id"), "en")

    def test_choosing_bangla_switches_the_whole_screen(self):
        self.click('nav button[data-section="language"]')
        self.click('#languages button[data-id="bn"]')
        self.assertEqual(self.prefs.language, "bn")
        bn = i18n.catalog("settings.", "bn")
        self.assertTrue(self.until("document.documentElement.lang === 'bn'"))
        self.assertEqual(self.text("title"), bn["title"])
        self.assertEqual(self.text("nav-timezone"), bn["timezone"])
        self.assertEqual(self.text("nav-language"), bn["language"])
        self.assertEqual(self.text("nav-appearance"), bn["appearance"])
        self.assertEqual(self.text("nav-about"), bn["about"])
        self.assertEqual(self.q("document.getElementById('tz-search').placeholder"), bn["timezone.search"])

    def test_choosing_english_again_restores_english(self):
        self.prefs.set_language("bn")
        self.assertTrue(self.until("document.documentElement.lang === 'bn'"))
        self.click('nav button[data-section="language"]')
        self.click('#languages button[data-id="en"]')
        self.assertTrue(self.until("document.documentElement.lang === 'en'"))
        self.assertEqual(self.text("title"), "Settings")

    # --- appearance --------------------------------------------------------

    def test_offers_the_preset_swatches_with_the_current_one_marked(self):
        self.click('nav button[data-section="appearance"]')
        swatches = self.q("[...document.querySelectorAll('.swatch')].map(b => b.dataset.hex)")
        self.assertEqual(swatches, list(ACCENT_PRESETS))
        self.assertEqual(self.q("document.querySelector('.swatch[aria-pressed=true]').dataset.hex"), theme.DEFAULT_ACCENT)

    def test_choosing_a_swatch_changes_blus_colour_everywhere(self):
        self.click('nav button[data-section="appearance"]')
        self.click('.swatch[data-hex="#37D5AA"]')
        self.assertEqual(self.prefs.accent, "#37D5AA")
        self.assertEqual(theme.ACCENT, "#37D5AA")
        # (Re-applying the palette to the page is the window's job: see test_shell_window.)
        self.assertTrue(self.until("document.querySelector('.swatch[aria-pressed=true]')?.dataset.hex === '#37D5AA'"))

    def test_a_custom_colour_can_be_applied(self):
        self.click('nav button[data-section="appearance"]')
        self.q("document.getElementById('accent-hex').value = '#ff00aa'")
        self.click("#accent-apply")
        self.assertTrue(qt_support.wait_until(lambda: self.prefs.accent == "#FF00AA"))
        self.assertEqual(self.text("accent-error"), "")

    def test_an_unusable_colour_is_refused_with_a_message(self):
        self.click('nav button[data-section="appearance"]')
        for bad in ("#000000", "banana", "#12345"):
            self.q(f"document.getElementById('accent-hex').value = {json.dumps(bad)}")
            self.click("#accent-apply")
            self.assertTrue(self.until("document.getElementById('accent-error').textContent !== ''"), bad)
            self.assertEqual(self.text("accent-error"), i18n.tr("settings.accent.invalid", "en"))
            self.assertEqual(self.prefs.accent, theme.DEFAULT_ACCENT)

    # --- about -------------------------------------------------------------

    def test_about_shows_version_and_system_info(self):
        self.click('nav button[data-section="about"]')
        shown = len([v for v in sysinfo.about().values() if v])                 # what the machine says, nothing else
        self.assertTrue(self.until(f"document.querySelectorAll('#about-list dt').length === {shown}"))
        rows = dict(zip(
            self.q("[...document.querySelectorAll('#about-list dt')].map(e => e.textContent)"),
            self.q("[...document.querySelectorAll('#about-list dd')].map(e => e.textContent)"),
        ))
        self.assertEqual(rows[i18n.tr("settings.about.version", "en")], version.current().name)
        self.assertEqual(i18n.tr("settings.about.build", "en") in rows, bool(version.current().build_id))
        self.assertIn(i18n.tr("settings.about.kernel", "en"), rows)
        self.assertNotIn("Unknown", rows.values())
        self.assertNotIn("ubuntu", self.q("document.body.innerText").lower())             # no other system's name
        self.assertIn(i18n.tr("settings.about.memory", "en"), rows)

    def test_about_labels_follow_the_language(self):
        self.prefs.set_language("bn")
        self.click('nav button[data-section="about"]')
        self.assertTrue(self.until("document.querySelectorAll('#about-list dt').length > 3"))
        first = self.q("document.querySelector('#about-list dt').textContent")
        self.assertEqual(first, i18n.tr("settings.about.version", "bn"))

    def test_about_shows_the_reserved_system_space_with_nothing_to_change_it_by(self):
        self.click('nav button[data-section="about"]')
        self.assertEqual(self.text("reserved-label"), "Blu AOS system space")
        self.assertEqual(self.text("reserved-size"), "64 GiB reserved")
        self.assertIn("development copy", self.text("reserved-state"))        # no reserved area on a test machine: said
        self.assertEqual(self.q("document.querySelectorAll('#card-reserved button, #card-reserved input, "
                                "#card-reserved select, #card-reserved a').length"), 0)

    def test_installed_and_protected_the_reserved_space_says_so(self):
        size = 64 * 1024 ** 3
        area = {"installed": True, "protected": True, "path": "/opt/bluaos", "size": size, "used": size // 32, "intended": size}
        self.click('nav button[data-section="about"]')
        with mock.patch("bluaos.bridge.reserved.state", return_value=area):
            self.prefs.set_language("bn")                                      # anything that sends the state again
            self.assertTrue(self.until(
                f"document.getElementById('reserved-state').textContent === {i18n.tr('settings.reserved.protected', 'bn')!r}"))
            self.prefs.set_language("en")
            self.assertTrue(self.until("document.getElementById('reserved-state').textContent.startsWith('Protected')"))
        area["protected"] = False
        with mock.patch("bluaos.bridge.reserved.state", return_value=area):
            self.prefs.set_language("bn")
            self.assertTrue(self.until(
                f"document.getElementById('reserved-state').textContent === {i18n.tr('settings.reserved.unprotected', 'bn')!r}"))

    def test_settings_has_nothing_that_partitions_or_formats(self):
        for section in self.q("[...document.querySelectorAll('nav button[data-section]')].map(b => b.dataset.section)"):
            self.click(f'nav button[data-section="{section}"]')
            shown = self.q("document.querySelector('main').innerText").lower()
            for word in ("partition", "format disk", "resize", "erase", "wipe"):
                self.assertNotIn(word, shown, f"{section}: {word}")


class ConnectivityScreenTests(SettingsScreenTests):
    """Network, Bluetooth, Sound and Display: everything quick settings has, in full."""

    def switch(self, control: str) -> bool:
        return self.q(f"document.getElementById('sw-{control}').getAttribute('aria-checked')") == "true"

    def rows(self, list_id: str) -> list[str]:
        return self.q(f"[...document.querySelectorAll('#{list_id} .thing b')].map(b => b.textContent)")

    def on(self, control: str) -> bool:
        return self.controls.control(control).on

    # --- network ------------------------------------------------------------------------------

    def test_the_switches_show_how_the_machine_is(self):
        self.assertEqual([self.switch(c) for c in ("airplane", "wifi", "cellular", "roaming")], [False, True, True, False])
        self.assertEqual(self.text("wifi-state"), "Connected to Blu Office")
        self.assertEqual(self.text("cellular-state"), "Meghna Mobile")

    def test_each_card_is_headed_by_the_drawn_icon_quiet_when_off(self):
        for control in ("airplane", "wifi", "cellular"):
            self.assertEqual(self.q(f"document.querySelectorAll('#art-{control} .art svg').length"), 1, control)
        self.assertTrue(self.q("document.querySelector('#art-airplane .art').classList.contains('off')"))
        self.assertFalse(self.q("document.querySelector('#art-wifi .art').classList.contains('off')"))

    def test_a_switch_is_lit_in_its_controls_own_colour_not_blus(self):
        tone = self.q("getComputedStyle(document.getElementById('sw-wifi')).getPropertyValue('--tone').trim()")
        self.assertEqual(tone.upper(), "#5CC8FF")
        self.assertNotEqual(tone.upper(), theme.ACCENT)

    def test_networks_are_listed_with_the_connected_one_marked(self):
        self.assertEqual(self.rows("networks"), ["Blu Office", "Blu Guest", "Workshop 5G", "Upstairs 2.4"])
        self.assertEqual(self.q("document.querySelector('#networks .thing.here b').textContent"), "Blu Office")
        self.assertEqual(self.q("document.querySelectorAll('#networks .thing.here button.join').length"), 0)
        self.assertEqual(self.q("document.querySelectorAll('#networks button.join').length"), 3)

    def test_turning_wifi_off_reaches_the_machine_and_the_list_gives_way_to_a_reason(self):
        self.click("#sw-wifi")
        self.assertTrue(qt_support.wait_until(lambda: not self.on("wifi")))
        self.assertTrue(self.until("document.getElementById('networks').hidden"))
        self.assertFalse(self.q("document.getElementById('wifi-empty').hidden"))
        self.assertEqual(self.text("wifi-empty"), "Turn on Wi-Fi to see the networks nearby.")
        self.assertEqual(self.text("wifi-state"), "Off")
        self.click("#sw-wifi")
        self.assertTrue(self.until("!document.getElementById('networks').hidden"))

    def test_joining_an_open_network(self):
        self.click('#networks .thing[data-id="guest"] button.join')
        self.assertTrue(qt_support.wait_until(lambda: self.controls.control("wifi").detail == "Blu Guest"))
        self.assertTrue(self.until("document.querySelector('#networks .thing.here b').textContent === 'Blu Guest'"))
        self.assertEqual(self.text("wifi-state"), "Connected to Blu Guest")

    def test_a_new_secured_network_asks_for_its_password_first(self):
        self.click('#networks .thing[data-id="upstairs"] button.join')
        self.assertTrue(self.until("!!document.querySelector('#networks .thing.asking input[type=password]')"))
        self.assertEqual(self.controls.control("wifi").detail, "Blu Office")              # nothing joined yet
        self.q("document.querySelector('#networks .thing.asking input').value = 'short'")
        self.click("#networks .thing.asking button[type=submit]")
        self.assertTrue(self.until("document.getElementById('wifi-error').textContent !== ''"))
        self.assertEqual(self.text("wifi-error"), "That password didn't work.")
        self.q("document.querySelector('#networks .thing.asking input').value = 'long enough'")
        self.click("#networks .thing.asking button[type=submit]")
        self.assertTrue(qt_support.wait_until(lambda: self.controls.control("wifi").detail == "Upstairs 2.4"))
        self.assertTrue(self.until("!document.querySelector('#networks .thing.asking')"))
        self.assertEqual(self.text("wifi-error"), "")

    def test_the_password_can_be_backed_out_of(self):
        self.click('#networks .thing[data-id="upstairs"] button.join')
        self.assertTrue(self.until("!!document.querySelector('#networks .thing.asking')"))
        self.click("#networks .thing.asking button[type=button]")
        self.assertTrue(self.until("!document.querySelector('#networks .thing.asking')"))

    def test_airplane_mode_takes_the_radios_down_here_too(self):
        self.click("#sw-airplane")
        self.assertTrue(qt_support.wait_until(lambda: self.on("airplane")))
        self.assertTrue(self.until("document.getElementById('sw-wifi').getAttribute('aria-checked') === 'false'"))
        self.assertFalse(self.switch("cellular"))
        self.click("#sw-cellular")                                                         # the modem may not come back in the air
        self.assertTrue(self.until("document.getElementById('cellular-error').textContent !== ''"))
        self.assertEqual(self.text("cellular-error"), "Turn off airplane mode to use mobile data.")
        self.assertFalse(self.on("cellular"))

    def test_roaming(self):
        self.click("#sw-roaming")
        self.assertTrue(qt_support.wait_until(lambda: self.radios.roaming()))
        self.assertTrue(self.until("document.getElementById('sw-roaming').getAttribute('aria-checked') === 'true'"))

    # --- bluetooth ----------------------------------------------------------------------------

    def test_devices_are_listed_and_connect_and_disconnect(self):
        self.click('nav button[data-section="bluetooth"]')
        self.assertEqual(self.rows("devices"), ["Desk Keyboard", "Pocket Phone", "Studio Buds"])
        self.assertEqual(self.text("bluetooth-state"), "Connected to Desk Keyboard")
        self.click('#devices .thing[data-id="buds"] button')
        self.assertTrue(qt_support.wait_until(lambda: any(d.id == "buds" and d.connected for d in self.radios.devices())))
        self.assertTrue(self.until("document.querySelector('#devices .thing[data-id=\"buds\"] button').textContent === 'Disconnect'"))
        self.click('#devices .thing[data-id="keys"] button')
        self.assertTrue(qt_support.wait_until(lambda: not any(d.id == "keys" and d.connected for d in self.radios.devices())))

    def test_bluetooth_off_hides_the_devices_behind_a_reason(self):
        self.click('nav button[data-section="bluetooth"]')
        self.click("#sw-bluetooth")
        self.assertTrue(self.until("document.getElementById('devices').hidden"))
        self.assertEqual(self.text("bluetooth-empty"), "Turn on Bluetooth to connect your devices.")

    # --- what was missing: the wired port, how strong each network is, new Bluetooth devices, the microphone ---

    def test_the_wired_network_says_whether_a_cable_is_in_and_has_no_switch(self):
        self.assertEqual(self.text("wired-state"), "No cable is plugged in. One connects by itself when it is.")
        self.assertFalse(self.q("!!document.querySelector('#card-wired .switch')"))
        self.radios.plug(True)
        self.controls.announce()
        self.assertTrue(self.until("document.getElementById('wired-state').textContent === 'Connected, 1 Gb/s'"))

    def test_every_network_is_listed_the_strongest_first_with_its_signal(self):
        self.assertEqual(self.rows("networks"), ["Blu Office", "Blu Guest", "Workshop 5G", "Upstairs 2.4"])
        said = self.q("[...document.querySelectorAll('#networks .thing .name span')].map(s => s.textContent)")
        self.assertEqual(said, ["Connected · signal 86%", "Open · signal 74%", "Secured · signal 52%", "Secured · signal 31%"])
        self.assertEqual(self.q("document.querySelectorAll('#networks .bars').length"), 4)

    def test_new_bluetooth_devices_are_looked_for_and_paired(self):
        self.click('nav button[data-section="bluetooth"]')
        self.assertEqual((self.rows("nearby"), self.text("scan")), ([], "Search"))
        self.click("#scan")
        self.assertTrue(self.until("document.querySelectorAll('#nearby .thing').length === 3"))
        self.assertEqual(self.rows("nearby"), ["Kitchen Speaker", "Trackpad Two", "Door Keypad"])
        self.assertEqual((self.text("scan"), self.text("nearby-hint")), ("Stop", "Searching…"))
        self.click('#nearby .thing[data-id="speaker"] button.pair')
        self.assertTrue(self.until("[...document.querySelectorAll('#devices .thing b')].some(b => b.textContent === 'Kitchen Speaker')"))
        self.assertEqual(self.rows("nearby"), ["Trackpad Two", "Door Keypad"])

    def test_a_device_that_wants_a_code_says_why_it_was_not_paired(self):
        self.click('nav button[data-section="bluetooth"]')
        self.click("#scan")
        self.assertTrue(self.until("document.querySelectorAll('#nearby .thing').length === 3"))
        self.click('#nearby .thing[data-id="lock"] button.pair')
        self.assertTrue(self.until("document.getElementById('pair-error').textContent.includes('code')"))
        self.assertEqual(self.rows("devices"), ["Desk Keyboard", "Pocket Phone", "Studio Buds"])

    def test_a_paired_device_can_be_forgotten(self):
        self.click('nav button[data-section="bluetooth"]')
        self.click('#devices .thing[data-id="phone"] button.forget')
        self.assertTrue(self.until("document.querySelectorAll('#devices .thing').length === 2"))
        self.assertEqual(self.rows("devices"), ["Desk Keyboard", "Studio Buds"])

    def test_the_microphone_is_off_until_turned_on_here_and_says_what_it_hears_through(self):
        """Siam (1.1.18.0): a switch "Microphone", off by default; off, nothing in Blu AOS listens to it."""
        self.click('nav button[data-section="sound"]')
        self.assertEqual(self.text("microphone-state"), "Off: nothing in Blu AOS listens to it")
        self.assertFalse(self.switch("microphone"))
        self.assertEqual(self.q("document.getElementById('level-microphone').value"), "70")
        self.q("(() => { const i = document.getElementById('level-microphone'); i.value = 40; "
               "i.dispatchEvent(new Event('input')); i.dispatchEvent(new Event('change')); })()")
        self.assertTrue(qt_support.wait_until(lambda: abs(self.controls.control("microphone").level - 0.4) < 0.01))
        self.assertFalse(self.on("microphone"))                           # its level does not turn it on: its switch does
        self.click("#sw-microphone")
        self.assertTrue(qt_support.wait_until(lambda: self.on("microphone")))
        self.assertTrue(self.until("document.getElementById('microphone-state').textContent === 'On: using Built-in microphone'"))
        self.click("#sw-microphone")
        self.assertTrue(qt_support.wait_until(lambda: not self.on("microphone")))
        self.assertTrue(self.until("document.getElementById('microphone-state').textContent.startsWith('Off')"))

    def test_what_is_heard_through_can_be_chosen(self):
        self.click('nav button[data-section="sound"]')
        self.assertEqual(self.rows("inputs"), ["Built-in microphone", "Desk Camera"])
        self.click('#inputs .thing[data-id="webcam"] button')
        self.assertTrue(qt_support.wait_until(lambda: [i.id for i in self.radios.inputs() if i.active] == ["webcam"]))
        self.click("#sw-microphone")
        self.assertTrue(self.until("document.getElementById('microphone-state').textContent === 'On: using Desk Camera'"))

    # --- sound ----------------------------------------------------------------------------------

    def test_the_volume_slider_shows_and_sets_the_level(self):
        self.click('nav button[data-section="sound"]')
        self.assertEqual(self.q("document.getElementById('level-sound').value"), "62")
        self.assertEqual(self.text("out-sound"), "62%")
        self.q("(() => { const i = document.getElementById('level-sound'); i.value = 35; "
               "i.dispatchEvent(new Event('input')); i.dispatchEvent(new Event('change')); })()")
        self.assertTrue(qt_support.wait_until(lambda: abs(self.controls.control("sound").level - 0.35) < 0.01))
        self.assertTrue(self.until("document.getElementById('sound-state').textContent === '35%'"))

    def test_muting_and_the_output(self):
        self.click('nav button[data-section="sound"]')
        self.click("#sw-sound")
        self.assertTrue(qt_support.wait_until(lambda: not self.on("sound")))
        self.assertTrue(self.until("document.getElementById('sound-state').textContent === 'Muted'"))
        self.assertEqual(self.rows("outputs"), ["Built-in speakers", "Headphones"])
        self.click('#outputs .thing[data-id="jack"] button')
        self.assertTrue(qt_support.wait_until(lambda: [o.id for o in self.radios.outputs() if o.active] == ["jack"]))
        self.assertTrue(self.until("document.querySelector('#outputs .thing.here').dataset.id === 'jack'"))

    # --- display --------------------------------------------------------------------------------

    def test_the_resolutions_are_listed_with_the_current_one_ticked(self):
        self.click('nav button[data-section="display"]')
        ids = self.q("[...document.querySelectorAll('#resolutions button')].map(b => b.dataset.id)")
        self.assertEqual(ids, ["1280x720", "1366x768", "1600x900", "1920x1080"])
        self.assertEqual(self.q("document.querySelector('#resolutions [aria-pressed=true]').dataset.id"), "1920x1080")
        self.assertEqual(self.text("resolution-current"), "1920 × 1080")
        self.assertIn("This screen's own", self.q("document.querySelector('#resolutions [data-id=\"1920x1080\"]').textContent"))

    def test_choosing_a_resolution_sets_the_screen(self):
        self.click('nav button[data-section="display"]')
        self.click('#resolutions [data-id="1366x768"]')
        self.assertTrue(qt_support.wait_until(lambda: self.screen.current() == (1366, 768)))
        self.assertTrue(self.until("document.querySelector('#resolutions [aria-pressed=true]').dataset.id === '1366x768'"))
        self.assertEqual(self.text("resolution-error"), "")

    def test_a_screen_that_refuses_is_said_so(self):
        self.screen.fail = "no"
        self.click('nav button[data-section="display"]')
        self.click('#resolutions [data-id="1366x768"]')
        self.assertTrue(self.until("document.getElementById('resolution-error').textContent !== ''"))
        self.assertEqual(self.text("resolution-error"), "That didn't work.")
        self.assertEqual(self.screen.current(), (1920, 1080))

    def test_brightness_and_dimming(self):
        self.click('nav button[data-section="display"]')
        self.assertEqual(self.text("out-brightness"), "80%")
        self.click("#sw-dim")
        self.assertTrue(qt_support.wait_until(lambda: not self.on("brightness")))
        self.assertTrue(self.until("document.getElementById('brightness-state').textContent === 'Dimmed'"))
        self.assertLessEqual(self.controls.control("brightness").level, 0.3)
        self.click("#sw-dim")
        self.assertTrue(qt_support.wait_until(lambda: self.controls.control("brightness").level == 0.8))

    # --- the two views of it, and the way in ----------------------------------------------------

    def test_a_change_made_in_quick_settings_shows_here_at_once(self):
        self.controls.toggle("wifi")
        self.assertTrue(self.until("document.getElementById('sw-wifi').getAttribute('aria-checked') === 'false'"))

    def test_it_opens_at_the_section_it_is_asked_for(self):
        self.bridge.request_section("sound")
        self.assertTrue(self.until("document.querySelector('section.on').id === 'sound'"))
        self.bridge.request_section("nonsense")
        qt_support.settle(100)
        self.assertEqual(self.q("document.querySelector('section.on').id"), "sound")       # ignored, not broken

    def test_the_new_sections_follow_the_language(self):
        self.prefs.set_language("bn")
        self.assertTrue(self.until(f"document.getElementById('h-network').textContent === {json.dumps(i18n.tr('settings.network', 'bn'))}"))
        self.assertEqual(self.text("wifi-title"), i18n.tr("settings.wifi", "bn"))


class WifiComingAndGoingTests(SettingsScreenTests):
    def test_the_network_it_is_on_can_be_left(self):
        self.assertEqual(self.q("document.querySelector('#networks .thing.here button.leave').textContent"), "Disconnect")
        self.click("#networks .thing.here button.leave")
        self.assertTrue(qt_support.wait_until(lambda: self.controls.control("wifi").detail == ""))
        self.assertIn(("leave", "office"), self.radios.calls)
        self.assertTrue(self.until("!document.querySelector('#networks .thing.here')"))
        self.assertEqual(self.text("wifi-state"), "On, not connected")

    def test_a_join_that_takes_the_machine_a_while_says_so_and_then_says_how_it_went(self):
        state = {"network": "", "error": ""}
        self.radios.joining = lambda: dict(state)
        state["network"] = "guest"                              # the machine is at it
        self.controls.announce()
        self.assertTrue(self.until("document.getElementById('wifi-state').textContent === 'Connecting…'"))
        self.assertEqual(self.q("document.querySelector('#networks .thing[data-id=\"guest\"] .badge').textContent"), "Connecting…")
        self.assertTrue(self.q("document.querySelector('#networks .thing[data-id=\"upstairs\"] button.join').disabled"))   # one at a time
        state.update(network="", error="wrong_password")       # and it did not work
        self.controls.announce()
        self.assertTrue(self.until("document.getElementById('wifi-error').textContent === \"That password didn't work.\""))
        self.assertFalse(self.q("document.querySelector('#networks .thing[data-id=\"upstairs\"] button.join').disabled"))


class MissingHardwareScreenTests(SettingsScreenTests):
    """A machine with no radios, no sound and no backlight: each part says so, and nothing is blank or dead."""

    def setUp(self):
        import tempfile
        from pathlib import Path as P
        from machine import Tools
        from bluaos.system.controls import SystemControlsSource
        tools = Tools()
        self.bare = SystemControlsSource(tools, P(tempfile.mkdtemp()), P(tempfile.mkdtemp()) / "rfkill", background=False, tools=tools.have)
        super().setUp()

    def _make_controls(self):
        return self.bare

    def test_network_says_there_is_nothing_to_set_up(self):
        for card in ("card-airplane", "card-wifi", "card-cellular"):
            self.assertTrue(self.q(f"document.getElementById('{card}').hidden"), card)
        self.assertFalse(self.q("document.getElementById('network-none').hidden"))
        self.assertIn("no Wi-Fi", self.text("network-none"))

    def test_bluetooth_and_sound_say_they_are_not_there(self):
        self.click('nav button[data-section="bluetooth"]')
        self.assertTrue(self.q("document.getElementById('card-bluetooth').hidden"))
        self.assertEqual(self.text("bluetooth-missing"), "This device has no Bluetooth.")
        self.click('nav button[data-section="sound"]')
        self.assertTrue(self.q("document.getElementById('card-sound').hidden && document.getElementById('card-outputs').hidden"))
        self.assertEqual(self.text("sound-missing"), "No sound device was found on this device.")

    def test_brightness_is_hidden_and_the_resolution_is_still_there(self):
        self.click('nav button[data-section="display"]')
        self.assertTrue(self.q("document.getElementById('card-brightness').hidden"))
        self.assertEqual(self.text("resolution-current"), "1920 × 1080")

    def test_every_section_shows_something(self):
        for section in self.q("[...document.querySelectorAll('nav button')].map(b => b.dataset.section)"):
            self.click(f'nav button[data-section="{section}"]')
            shown = self.q("[...document.querySelectorAll('section.on > *')].filter(e => !e.hidden && e.offsetHeight > 0).length")
            self.assertGreaterEqual(shown, 2, section)                      # a heading, and something under it


class WifiRunElsewhereScreenTests(SettingsScreenTests):
    """A machine on Wi-Fi that NetworkManager does not run: it is not "no Wi-Fi hardware", and it is not a
    switch that does nothing either."""

    def _make_controls(self):
        import tempfile
        from pathlib import Path as P
        from machine import Tools, tree
        from bluaos.system.controls import SystemControlsSource
        tools = Tools()
        root = tree(P(tempfile.mkdtemp()), {
            "class/net/wlp2s0/phy80211/name": "phy0", "class/net/wlp2s0/operstate": "up", "class/net/wlp2s0/flags": "0x1003",
            "proc/net/wireless": "one\ntwo\nwlp2s0: 0000   42.  -68.  -256        0      0      0      0      0        0\n"})
        return SystemControlsSource(tools, root, root / "rfkill", background=False, tools=tools.have, proc_root=root / "proc",
                                    essid=lambda adapter: "Blu Office")

    def test_wifi_is_shown_connected_with_nothing_to_change_it_by_and_says_why(self):
        self.assertTrue(self.q("document.getElementById('network-none').hidden"))
        self.assertFalse(self.q("document.getElementById('card-wifi').hidden"))
        self.assertEqual(self.text("wifi-state"), "Connected to Blu Office")
        self.assertEqual(self.q("document.getElementById('sw-wifi').getAttribute('aria-checked')"), "true")
        self.assertTrue(self.q("document.getElementById('sw-wifi').disabled"))
        self.assertTrue(self.q("document.getElementById('networks').hidden"))
        self.assertFalse(self.q("document.getElementById('wifi-empty').hidden"))
        self.assertIn("can't be changed from here", self.text("wifi-empty"))
        self.assertTrue(self.q("document.getElementById('card-airplane').hidden"))      # nothing here could take it down

    def test_pressing_its_switch_changes_nothing(self):
        self.q("document.getElementById('sw-wifi').click()")
        qt_support.settle()
        self.assertTrue(self.controls.control("wifi").on)
        self.assertEqual(json.loads(self.bridge.setControl("wifi", False)), {"ok": False, "error": "managed_elsewhere"})


class NoModemScreenTests(SettingsScreenTests):
    CELLULAR = False

    def test_a_machine_with_no_modem_says_so_and_offers_no_switch(self):
        self.assertEqual(self.text("cellular-state"), "This device has no mobile modem.")
        self.assertTrue(self.q("document.getElementById('sw-cellular').disabled"))
        self.assertTrue(self.q("document.getElementById('roaming-row').hidden"))



class NoMicrophoneScreenTests(SettingsScreenTests):
    """A machine with nothing to hear through: Settings says so instead of hiding the microphone."""

    def _make_controls(self):
        return StubControlsSource(cellular=self.CELLULAR, microphone=False)

    def test_it_says_there_is_none_and_what_would_give_it_one(self):
        self.click('nav button[data-section="sound"]')
        self.assertFalse(self.q("document.getElementById('card-microphone').hidden"))
        self.assertEqual(self.text("microphone-state"), "No microphone found")
        self.assertIn("Bluetooth headset", self.text("microphone-missing"))
        self.assertTrue(self.q("document.getElementById('sw-microphone').disabled"))
        self.assertTrue(self.q("document.getElementById('microphone-level').hidden"))
        self.assertTrue(self.q("document.getElementById('card-inputs').hidden"))
        self.assertEqual(self.q("document.querySelector('#art-microphone .art').dataset.art"), "microphone-none")


class WifiBeyondAPasswordScreenTests(SettingsScreenTests):
    """A network that asks for a username, one that does not announce its name, and one that wants signing in to."""

    def setUp(self):
        super().setUp()
        self.radios.add_network(Network("campus", "Campus Secure", 0.6, secured=True, enterprise=True))
        self.controls.announce()
        self.assertTrue(self.until("!!document.querySelector('#networks .thing[data-id=\"campus\"]')"))

    def fill(self, selector: str, value: str) -> None:
        self.assertTrue(self.q(f"(() => {{ const e = document.querySelector({json.dumps(selector)}); if (!e) return false; "
                               f"e.value = {json.dumps(value)}; return true; }})()"), selector)

    def test_a_network_that_asks_for_a_username_says_so_and_asks_for_both(self):
        self.assertIn("Secured, with a username", self.q("document.querySelector('#networks .thing[data-id=\"campus\"] .name span').textContent"))
        self.click('#networks .thing[data-id="campus"] button.join')
        self.assertTrue(self.until("!!document.querySelector('#networks .thing.asking input.username')"))
        self.assertEqual(self.q("[...document.querySelectorAll('#networks .thing.asking input')].map(i => i.placeholder)"), ["Username", "Password"])
        self.click("#networks .thing.asking button[type=submit]")                      # nothing typed
        self.assertTrue(self.until("document.getElementById('wifi-error').textContent === 'This network needs a username and a password.'"))
        self.fill("#networks .thing.asking input.username", "staff")
        self.fill("#networks .thing.asking input[type=password]", "not it")
        self.click("#networks .thing.asking button[type=submit]")
        self.assertTrue(self.until("document.getElementById('wifi-error').textContent === \"That username or password didn't work.\""))
        self.assertEqual(self.controls.control("wifi").detail, "Blu Office")
        self.fill("#networks .thing.asking input.username", "staff")
        self.fill("#networks .thing.asking input[type=password]", "staff-password")
        self.click("#networks .thing.asking button[type=submit]")
        self.assertTrue(qt_support.wait_until(lambda: self.controls.control("wifi").detail == "Campus Secure"))
        self.assertTrue(self.until("!document.querySelector('#networks .thing.asking')"))
        self.assertEqual(self.text("wifi-error"), "")

    def test_an_ordinary_network_still_asks_for_a_password_alone(self):
        self.click('#networks .thing[data-id="upstairs"] button.join')
        self.assertTrue(self.until("!!document.querySelector('#networks .thing.asking input[type=password]')"))
        self.assertEqual(self.q("document.querySelectorAll('#networks .thing.asking input').length"), 1)

    def test_a_network_that_is_not_listed_is_joined_by_typing_its_name(self):
        self.assertTrue(self.q("document.getElementById('hidden-form').hidden"))
        self.assertEqual(self.text("hidden-open"), "Join a network that isn't listed")
        self.click("#hidden-open")
        self.assertFalse(self.q("document.getElementById('hidden-form').hidden"))
        self.assertEqual(self.q("[...document.querySelectorAll('#hidden-form input')].map(i => i.placeholder)"),
                         ["Network name", "Username, if it asks for one", "Password, if it has one"])
        self.click("#hidden-join")                                                      # nothing typed
        self.assertTrue(self.until("document.getElementById('wifi-error').textContent === \"Type the network's name.\""))
        self.fill("#hidden-name", "No Such Place")
        self.fill("#hidden-password", "whatever-it-is")
        self.click("#hidden-join")
        self.assertTrue(self.until("document.getElementById('wifi-error').textContent === 'That is no longer there.'"))
        self.assertFalse(self.q("document.getElementById('hidden-form').hidden"))        # still open, to try again
        self.fill("#hidden-name", "Back Office")
        self.fill("#hidden-password", "back-office-1")
        self.click("#hidden-join")
        self.assertTrue(qt_support.wait_until(lambda: self.controls.control("wifi").detail == "Back Office"))
        self.assertTrue(self.until("document.getElementById('hidden-form').hidden"))
        self.assertEqual(self.q("document.getElementById('hidden-password').value"), "")   # what was typed is not left in the page
        self.assertTrue(self.until("document.querySelector('#networks .thing.here b').textContent === 'Back Office'"))

    def test_the_unlisted_form_can_be_backed_out_of_and_is_gone_with_wifi_off(self):
        self.click("#hidden-open")
        self.fill("#hidden-name", "Somewhere")
        self.click("#hidden-cancel")
        self.assertTrue(self.q("document.getElementById('hidden-form').hidden"))
        self.assertEqual(self.q("document.getElementById('hidden-name').value"), "")
        self.click("#sw-wifi")
        self.assertTrue(self.until("document.getElementById('wifi-hidden').hidden"))

    def test_a_network_that_wants_signing_in_to_says_so_with_the_way_to_its_page(self):
        asked = []
        self.bridge.signInRequested.connect(asked.append)
        self.assertTrue(self.q("document.getElementById('wifi-sign-in').hidden"))
        self.assertEqual(json.loads(self.bridge.openSignIn()), {"ok": False, "error": "not_needed"})
        self.radios.portal = True
        self.controls.announce()
        self.assertTrue(self.until("!document.getElementById('wifi-sign-in').hidden"))
        self.assertEqual(self.text("wifi-state"), "Connected to Blu Office, not signed in")
        self.assertEqual(self.text("sign-in-title"), "This network wants you to sign in")
        self.click("#sign-in-open")
        self.assertTrue(qt_support.wait_until(lambda: asked == [SIGN_IN_ADDRESS]))
        self.radios.portal = False                                                      # signed in
        self.controls.announce()
        self.assertTrue(self.until("document.getElementById('wifi-sign-in').hidden"))
        self.assertEqual(self.text("wifi-state"), "Connected to Blu Office")


class ScaleScreenTests(SettingsScreenTests):
    """How large everything is drawn: chosen here, taken the next time the shell starts."""

    def choices(self) -> list:
        return self.q("[...document.querySelectorAll('#scales button')].map(b => [b.dataset.id, b.textContent, b.getAttribute('aria-pressed')])")

    def test_the_scales_this_screen_has_room_for_are_offered_with_automatic_first(self):
        self.click('nav button[data-section="display"]')
        self.assertFalse(self.q("document.getElementById('card-scale').hidden"))
        self.assertEqual(self.text("scale-current"), "100%")
        self.assertEqual(self.choices(), [["auto", "Automatic (100%)", "true"], ["1", "100%", "false"],
                                          ["1.25", "125%", "false"], ["1.5", "150%", "false"]])
        self.assertTrue(self.q("document.getElementById('scale-pending').hidden"))
        self.assertTrue(self.q("document.getElementById('card-screens').hidden"))        # one screen: nothing to arrange
        # what a second screen is for is still there to see and to choose, greyed out until there is one
        self.assertFalse(self.q("document.getElementById('card-second').hidden"))
        self.assertEqual(self.text("current-name"), "No second screen is connected.")
        self.assertTrue(self.q("[...document.querySelectorAll('#second-modes button')].every(b => b.disabled)"))
        self.assertTrue(self.q("[...document.querySelectorAll('#connect-modes button')].every(b => !b.disabled)"))

    def test_a_chosen_scale_is_saved_and_said_to_wait_for_the_next_start(self):
        self.click('#scales [data-id="1.25"]')
        self.assertTrue(self.until("document.querySelector('#scales [aria-pressed=true]').dataset.id === '1.25'"))
        self.assertEqual(bluaos.settings.get(screens.SCALE_SETTING), "1.25")
        self.assertFalse(self.q("document.getElementById('scale-pending').hidden"))
        self.assertEqual(self.text("scale-pending-title"), "Used the next time Blu AOS starts")
        self.assertEqual(self.text("scale-current"), "100%")                             # what is on the screen has not changed
        self.assertTrue(self.q("document.getElementById('scale-restart').hidden"))       # nothing here would start it again

    def test_where_the_shell_is_started_again_by_itself_it_can_be_from_here(self):
        asked = []
        self.bridge.restartRequested.connect(lambda: asked.append(True))
        with mock.patch.dict(os.environ, {screens.SESSION_ENV: "1"}):
            self.click('#scales [data-id="1.5"]')
            self.assertTrue(self.until("!document.getElementById('scale-restart').hidden"))
            self.assertEqual(self.text("scale-restart"), "Start again now")
            self.assertIn("closes the apps", self.text("scale-pending-hint"))
            self.click("#scale-restart")
            self.assertTrue(qt_support.wait_until(lambda: asked == [True]))

    def test_the_shell_is_never_stopped_where_nothing_would_start_it_again(self):
        asked = []
        self.bridge.restartRequested.connect(lambda: asked.append(True))
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(screens.SESSION_ENV, None)
            self.assertEqual(json.loads(self.bridge.restartShell()), {"ok": False, "error": "unavailable"})
        self.assertEqual(asked, [])

    def test_a_small_screen_has_nothing_to_choose(self):
        self.screen._native, self.screen._modes, self.screen._current = (1366, 768), [(1366, 768)], (1366, 768)
        self.bridge.announce()
        self.assertTrue(self.until("document.getElementById('card-scale').hidden"))


class TwoScreensScreenTests(SettingsScreenTests):
    """Two monitors: which is the main one, and whether the second shows the same picture or is off."""

    SECOND = Monitor("HDMI-1", (1920, 1080), (1920, 1080), ((1920, 1080), (1280, 720)), (527, 296))
    THIRD = Monitor("DP-2", None, (2560, 1440), ((2560, 1440),), (597, 336))

    def _make_screen(self):
        return StubDisplaySource(others=[self.SECOND])

    def rows(self) -> list:
        return self.q("[...document.querySelectorAll('#screens .thing')].map(r => [r.dataset.id, r.dataset.role, "
                      "r.querySelector('b').textContent, r.querySelector('.name span').textContent, "
                      "[...r.querySelectorAll('button')].map(b => b.textContent)])")

    def test_both_are_listed_with_what_each_is_doing(self):
        self.click('nav button[data-section="display"]')
        self.assertFalse(self.q("document.getElementById('card-screens').hidden"))
        self.assertEqual(self.rows(), [["eDP-1", "main", "Built-in screen", "1920 × 1080  ·  Main screen", []],
                                       ["HDMI-1", "duplicate", "HDMI-1", "1920 × 1080  ·  Shows the same picture", ["Make main"]]])
        self.assertEqual(self.modes(), [["main", "Main screen only", "false"], ["duplicate", "Duplicate", "true"],
                                        ["extend", "Extend", "false"], ["second", "Second screen only", "false"]])
        self.assertIn("Super + P", self.text("second-hint"))
        self.assertTrue(self.q("document.getElementById('screens-extra').hidden"))

    def modes(self) -> list:
        return self.q("[...document.querySelectorAll('#second-modes button')].map(b => [b.dataset.id, b.textContent, b.getAttribute('aria-pressed')])")

    def choose(self, mode: str) -> None:
        self.click(f'#second-modes [data-id="{mode}"]')
        self.assertTrue(self.until(f"document.querySelector('#second-modes [aria-pressed=true]').dataset.id === '{mode}'"))

    def test_each_of_the_four_is_chosen_from_here(self):
        self.choose("main")
        self.assertEqual(self.screen.arranged[-1], ("eDP-1", (1920, 1080), None, ("HDMI-1",)))
        self.assertEqual(self.rows()[1][1:4:2], ["off", "Switched off"])
        self.choose("extend")
        self.assertEqual(self.screen.arranged[-1], ("eDP-1", (1920, 1080), "HDMI-1", (), "extend"))
        self.assertEqual(self.rows()[1][1:4:2], ["extend", "1920 × 1080  ·  Room of its own, to the right"])
        self.choose("second")
        self.assertEqual(self.screen.arranged[-1], ("HDMI-1", (1920, 1080), None, ("eDP-1",)))
        self.assertEqual([row[1:5:3] for row in self.rows()], [["off", []], ["only", []]])       # nothing to make main while one is dark
        self.assertEqual(self.rows()[1][3], "1920 × 1080  ·  The only screen in use")
        self.choose("duplicate")
        self.assertEqual(self.screen.arranged[-1], ("eDP-1", (1920, 1080), "HDMI-1", ()))

    def test_what_a_newly_connected_one_is_for_is_chosen_here(self):
        self.click('nav button[data-section="display"]')
        labels = self.q("[...document.querySelectorAll('#connect-modes button')].map(b => [b.dataset.id, b.textContent, b.getAttribute('aria-pressed')])")
        self.assertEqual(labels, [["last", "As it was last used", "true"], ["duplicate", "Duplicate", "false"],
                                  ["extend", "Extend", "false"], ["second", "Second screen only", "false"],
                                  ["main", "Main screen only", "false"]])
        self.click('#connect-modes [data-id="extend"]')
        self.assertTrue(self.until("document.querySelector('#connect-modes [aria-pressed=true]').dataset.id === 'extend'"))
        self.assertEqual(screens.settings.get(screens.CONNECT_SETTING), "extend")
        self.assertIn("first second screen", self.text("connect-hint"))

    def test_extended_it_can_be_put_on_the_left(self):
        self.click('nav button[data-section="display"]')
        self.assertTrue(self.q("document.getElementById('side-row').hidden"))         # only for extend
        self.choose("extend")
        self.assertTrue(self.until("!document.getElementById('side-row').hidden"))
        self.click('#sides [data-id="left"]')
        self.assertTrue(self.until("document.querySelector('#sides [aria-pressed=true]').dataset.id === 'left'"))
        self.assertEqual(self.screen.arranged[-1][-2:], ("extend", "left"))
        self.assertEqual(self.rows()[1][3], "1920 × 1080  ·  Room of its own, to the left")
        screens.settings.put(screens.SIDE_SETTING, None)

    def test_the_current_one_is_named_by_what_it_says_it_is(self):
        self.screen.others = [Monitor("HDMI-1", (1920, 1080), (1920, 1080), ((1920, 1080),), (477, 268), "AOC 22V2WG5")]
        self.bridge.announce()
        self.click('nav button[data-section="display"]')
        self.assertTrue(self.until("document.getElementById('current-name').textContent === 'AOC 22V2WG5'"))
        self.assertEqual(self.rows()[1][2], "AOC 22V2WG5")

    def test_the_other_screen_is_made_the_main_one_from_here(self):
        self.click('#screens .thing[data-id="HDMI-1"] button')
        self.assertTrue(self.until("document.querySelector('#screens .thing').dataset.id === 'HDMI-1'"))
        self.assertEqual([row[:2] for row in self.rows()], [["HDMI-1", "main"], ["eDP-1", "duplicate"]])
        self.assertEqual(self.screen.arranged[-1][:3], ("HDMI-1", (1920, 1080), "eDP-1"))
        self.assertEqual(self.q("[...document.querySelectorAll('#resolutions button')].map(b => b.dataset.id)"), ["1280x720", "1920x1080"])

    def test_a_third_screen_is_said_to_be_left_off(self):
        self.screen.plug(self.THIRD)
        self.bridge.announce()
        self.assertTrue(self.until("!document.getElementById('screens-extra').hidden"))
        self.assertIn("uses two screens", self.text("screens-extra"))
        self.assertEqual(self.rows()[2], ["DP-2", "unused", "DP-2", "Not used", []])

    def test_a_screen_plugged_in_while_settings_is_open_appears(self):
        self.screen.unplug("HDMI-1")
        self.bridge.announce()
        self.assertTrue(self.until("document.getElementById('card-screens').hidden"))
        self.screen.plug(self.SECOND)
        self.bridge.announce()
        self.assertTrue(self.until("!document.getElementById('card-screens').hidden"))


class KeyboardScreenTests(SettingsScreenTests):
    """The keyboard's layouts, under Language: the ones that are on, the one in use, and the ones that can be added."""

    def setUp(self):
        super().setUp()
        with tempfile.TemporaryDirectory() as arriving:            # a layout that was added: English and Bangla are the machine's own
            Path(arriving, "layout.json").write_text(json.dumps(
                {"id": "third", "name": "Nepali (Test)", "native": "नेपाली", "short": "ने", "file": "np"}), encoding="utf-8")
            Path(arriving, "np").write_text('xkb_symbols "basic" {\n    key <AD01> { [ a, A ] };\n};\n')
            self.assertTrue(self.keyboard.install(Path(arriving))["ok"])
        self.assertTrue(self.until("!!document.querySelector('#layouts .thing[data-id=\"third\"]')"))

    def rows(self) -> list:
        return self.q("[...document.querySelectorAll('#layouts .thing')].map(r => [r.dataset.id, r.dataset.on, "
                      "r.classList.contains('here'), [...r.querySelectorAll('button')].map(b => b.textContent)])")

    def test_it_lists_the_layouts_that_are_on_first_and_says_which_is_in_use(self):
        self.click('nav button[data-section="language"]')
        self.assertTrue(self.q("document.getElementById('language').classList.contains('on')"))
        self.assertFalse(self.q("document.getElementById('card-keyboard').hidden"))
        self.assertEqual(self.text("keyboard-current"), "English (US)")
        self.assertEqual(self.text("keyboard-hint"), "Super + Space switches between English and Bangla (Avro Phonetic), "
                                                     "wherever you are typing. Password boxes always type English.")
        self.assertIn("ami for আমি", self.text("keyboard-avro"))
        self.assertEqual(self.rows(), [["us", "true", True, []],
                                       ["bd-avro", "true", False, ["Type in this", "Remove"]],
                                       ["bd-probhat", "true", False, ["Type in this", "Remove"]],
                                       ["third", "false", False, ["Add"]]])
        self.assertEqual(self.q("[...document.querySelectorAll('#layouts .thing b')].map(b => b.textContent)"),
                         ["English (US)", "বাংলা (অভ্র)", "বাংলা (প্রভাত)", "नेपाली"])
        self.assertEqual(self.q("[...document.querySelectorAll('#layouts .short')].map(b => b.textContent)"), ["EN", "বাং", "প্র", "ने"])
        self.assertIn("Added layout", self.q("document.querySelector('#layouts .thing[data-id=third] .name span').textContent"))
        self.assertIn("Always on", self.q("document.querySelector('#layouts .thing[data-id=us] .name span').textContent"))

    def test_a_layout_is_typed_in_from_here(self):
        self.click('#layouts .thing[data-id="bd-probhat"] button')
        self.assertTrue(self.until("document.querySelector('#layouts .thing[data-id=\"bd-probhat\"]').classList.contains('here')"))
        self.assertEqual(self.keyboard.active().id, "bd-probhat")
        self.assertEqual(self.keys.at, 1)
        self.assertEqual(self.text("keyboard-current"), "বাংলা (প্রভাত)  ·  Bangla (Probhat)")

    def test_a_layout_is_added_and_removed(self):
        self.click('#layouts .thing[data-id="third"] button')
        self.assertTrue(self.until("document.querySelector('#layouts .thing[data-id=\"third\"]').dataset.on === 'true'"))
        self.assertEqual([l.id for l in self.keyboard.on()], ["us", "bd-avro", "bd-probhat", "third"])
        self.click('#layouts .thing[data-id="bd-probhat"] button.quiet')
        self.assertTrue(self.until("document.querySelector('#layouts .thing[data-id=\"bd-probhat\"]').dataset.on === 'false'"))
        self.assertEqual([l.id for l in self.keyboard.on()], ["us", "bd-avro", "third"])
        self.assertEqual([row[0] for row in self.rows()], ["us", "bd-avro", "third", "bd-probhat"])

    def test_with_one_layout_on_it_says_how_to_have_two(self):
        self.click('#layouts .thing[data-id="bd-probhat"] button.quiet')
        self.assertTrue(self.until("document.querySelector('#layouts .thing[data-id=\"bd-probhat\"]').dataset.on === 'false'"))
        self.click('#layouts .thing[data-id="bd-avro"] button.quiet')
        self.assertTrue(self.until("document.getElementById('keyboard-hint').textContent.includes('Add another layout')"))
        self.assertTrue(self.q("document.getElementById('keyboard-avro').hidden"))      # no Avro: nothing said of it

    def test_the_hint_names_the_bangla_super_space_goes_to(self):
        self.keyboard.choose("bd-probhat")
        self.assertTrue(self.until("document.getElementById('keyboard-hint').textContent.includes('English and Bangla (Probhat)')"))
        self.prefs.set_language("bn")
        self.assertTrue(self.until("document.getElementById('keyboard-hint').textContent.includes('ইংরেজি আর বাংলা (প্রভাত)')"))

    def test_a_layout_changed_from_the_keyboard_shows_here_at_once(self):
        self.keyboard.switch()                                  # Super+Space, somewhere else
        self.assertTrue(self.until("document.querySelector('#layouts .thing[data-id=\"bd-avro\"]').classList.contains('here')"))

    def test_a_layout_the_keyboard_will_not_take_says_so_and_stays_off(self):
        self.keys.refuse.add("third")
        self.click('#layouts .thing[data-id="third"] button')
        self.assertTrue(self.until("document.getElementById('keyboard-error').textContent === \"That didn't work.\""))
        self.assertEqual(self.rows()[3][:2], ["third", "false"])

    def test_it_is_in_bengali_when_the_shell_is(self):
        self.prefs.set_language("bn")
        self.assertTrue(self.until("document.getElementById('keyboard-label').textContent === 'এখন যে লেআউটে লেখা হচ্ছে'"))
        self.assertEqual(self.rows()[1][3], ["এতে লিখুন", "সরান"])


class KeyboardThatCannotBeSetScreenTests(SettingsScreenTests):
    """Where the keyboard cannot be reached (no X display): Settings says so and offers nothing that would not work."""

    def _make_keyboard(self):
        return StubKeyboardSource(usable=False)

    def test_it_says_so(self):
        self.click('nav button[data-section="language"]')
        self.assertFalse(self.q("document.getElementById('keyboard-unavailable').hidden"))
        self.assertIn("can't be changed from here", self.text("keyboard-unavailable"))
        self.assertTrue(self.q("document.getElementById('layouts').hidden"))
        self.assertEqual(json.loads(self.bridge.setLayoutOn("third", True)), {"ok": False, "error": "unavailable"})


if __name__ == "__main__":
    unittest.main()


class CreditsScreenTests(SettingsScreenTests):
    def test_about_says_whose_blu_aos_is_and_who_made_it(self):
        self.click('nav button[data-section="about"]')
        self.assertTrue(self.until("document.querySelectorAll('#credits-list dd').length === 5"))
        self.assertEqual(self.q("[...document.querySelectorAll('#credits-list dd')].map(d => d.textContent)"),
                         ["Hasibul Alam Siam", "Sikhon", "Rafid Sharker", "Shahriar", "All Mokite Khandaker Nayeem"])
        self.assertEqual(self.q("[...document.querySelectorAll('#credits-list dt')].map(d => d.textContent)")[:2],
                         ["Lead", "Visionary lead"])
        self.assertIn("OceanBlu Technologies & Ventures Ltd.", self.text("credits-owner"))
        self.assertTrue(self.text("credits-copyright").startswith("© 2026 OceanBlu"))


class AccountsScreenTests(SettingsScreenTests):
    """Settings › Accounts with a stand-in vault (tests/test_accounts.py): a secret typed goes into the vault and the
    field is emptied; the page then says it is kept, never what it is."""

    def setUp(self):
        from test_accounts import Store, Vault
        from bluaos.accounts import AccountsService
        self.vault, self.store, self.told = Vault(), Store(), []
        self._accounts = AccountsService(vault=self.vault, store=self.store)
        super().setUp()

    def _make_screen(self):
        screen = super()._make_screen()
        return screen

    def show_accounts(self):
        self.bridge.use_accounts(self._accounts, told=lambda: self.told.append(True))
        self.click('nav button[data-section="accounts"]')
        self.assertTrue(self.until("document.querySelectorAll('#acc-list form').length === 6"))

    def test_an_account_is_saved_its_secret_goes_to_the_vault_and_is_not_shown_back(self):
        self.show_accounts()
        self.q("""(() => { const f = document.querySelector('form[data-account=gmail]');
            f.querySelector('[name=address]').value = 'company@example.com';
            f.querySelector('[name=app_password]').value = 'abcd efgh ijkl mnop';
            f.querySelector('[name=admin]').value = 'siam@oceanblu.example';
            f.requestSubmit(); })()""")
        self.assertTrue(self.until("document.querySelector('form[data-account=gmail] .badge, form[data-account=gmail] mark,"
                                   " form[data-account=gmail] [class*=good]') !== null"))
        self.assertEqual(self.vault.secrets["account:gmail:app_password"], ("abcd efgh ijkl mnop", "blu-reach"))
        self.assertEqual(self.q("document.querySelector('form[data-account=gmail] [name=app_password]').value"), "")
        self.assertEqual(self.q("document.querySelector('form[data-account=gmail] [name=app_password]').placeholder"),
                         "Kept in Blu's vault (type to replace)")
        self.assertNotIn("abcd", self.q("document.body.innerHTML"))
        self.assertEqual(self.told, [True])                                   # Blu is told which accounts there are

    def test_a_bad_number_is_said_and_with_the_vault_locked_nothing_can_be_typed(self):
        self.show_accounts()
        self.q("""(() => { const f = document.querySelector('form[data-account=whatsapp]');
            f.querySelector('[name=number]').value = '01712345678'; f.requestSubmit(); })()""")
        self.assertTrue(self.until("document.querySelector('form[data-account=whatsapp] .error').textContent.includes('+8801')"))
        self.vault.unlocked = False
        self.click('nav button[data-section="network"]')
        self.click('nav button[data-section="accounts"]')
        self.assertTrue(self.until("!document.getElementById('acc-vault').hidden"))
        self.assertIn("locked", self.text("acc-vault"))
        self.assertTrue(self.q("document.querySelector('form[data-account=gmail] [name=address]').disabled"))


    def test_whatsapp_says_whether_blus_number_is_linked_and_its_button_shows_the_qr_code(self):
        state, shown = ["needs_link"], []
        self._accounts.use_whatsapp(lambda: state[0], lambda: (shown.append(True), {"ok": True})[1], lambda: None)
        self.show_accounts()
        self.assertEqual(self.q("document.querySelectorAll('form[data-account=whatsapp] [data-link]').length"), 0)  # not set
        self.q("""(() => { const f = document.querySelector('form[data-account=whatsapp]');
            f.querySelector('[name=number]').value = '+8801711000002'; f.querySelector('[name=admin]').value = '+8801711000001';
            f.requestSubmit(); })()""")
        self.assertTrue(self.until("!!document.querySelector('form[data-account=whatsapp] [data-link]')"))
        self.assertIn("Not linked yet", self.q("document.querySelector('form[data-account=whatsapp] .option').textContent"))
        self.assertEqual(self.q("document.querySelector('form[data-account=whatsapp] [data-link]').textContent"),
                         "Link Blu's number")
        self.click("form[data-account=whatsapp] [data-link]")
        self.assertTrue(qt_support.wait_until(lambda: shown == [True]))
        state[0] = "reading"                                    # scanned on Blu's phone: the page sees it by itself
        self.assertTrue(qt_support.wait_until(lambda: self.q(
            "document.querySelector('form[data-account=whatsapp] .option').textContent.includes(\"reading the admin's chat\")"),
            8000))
        self.assertEqual(self.q("document.querySelector('form[data-account=whatsapp] [data-link]').textContent"),
                         "Show WhatsApp")

class AppsScreenTests(SettingsScreenTests):
    def test_the_app_server_is_kept_only_when_it_is_on_this_network(self):
        from bluaos import settings
        self.click('nav button[data-section="apps"]')
        self.assertTrue(self.until("document.getElementById('apps-list').textContent.length > 0"))
        self.q("document.getElementById('apps-server').value = '8.8.8.8'; document.getElementById('apps-server-save').click()")
        self.assertTrue(self.until("document.getElementById('apps-server-error').textContent.includes('local network')"))
        self.assertEqual(settings.get("apps.server", ""), "")
        self.q("document.getElementById('apps-server').value = '192.168.0.10'; document.getElementById('apps-server-save').click()")
        self.assertTrue(qt_support.wait_until(lambda: settings.get("apps.server", "") == "192.168.0.10"))

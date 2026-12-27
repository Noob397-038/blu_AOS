"""The first-boot setup wizard, end to end through its web screen."""

import base64
import json
import unittest

import qt_support
from app_screen import ScreenTestCase
from bluaos import i18n, settings
from bluaos.bridge import SetupBridge
from bluaos.setup import COMPLETE_SETTING, STEPS, SetupService, is_complete
from bluaos.stubs.setup import GiB, KEY_EXPIRED, KEY_OK, KEY_USED, StubSetupSource, WIFI_PASSWORD

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
PHRASE = "correct horse battery"


def tr(key, language="en"):
    return i18n.tr("setup." + key, language)


class SetupScreenCase(ScreenTestCase):
    SCREEN = "setup"
    MEMORY = 16 * GiB
    MICROPHONE = True

    def make_bridge(self):
        self.source = StubSetupSource(memory_total=self.MEMORY, microphone=self.MICROPHONE)
        self.service = SetupService(self.source)
        bridge = SetupBridge(self.service, self.keeper, self.prefs)
        self.completed = []
        bridge.completed.connect(lambda: self.completed.append(True))
        return "setup", bridge

    # --- helpers -----------------------------------------------------------

    def wait(self, predicate):
        self.assertTrue(qt_support.wait_until(predicate), "condition never became true")

    def current(self):
        return self.q("document.getElementById('step').dataset.step")

    def goto(self, step):
        self.service._index = STEPS.index(step)
        self.q("refresh().then(() => 0)")
        self.assertTrue(self.until(f"document.getElementById('step').dataset.step === '{step}'"))

    def status(self):
        return self.q("document.getElementById('status').textContent")

    def until_status(self, text):
        self.assertTrue(self.until(f"document.getElementById('status').textContent === {json.dumps(text)}"),
                        f"status was {self.status()!r}")

    def fill(self, selector, value):
        self.q(f"(() => {{ const e = document.querySelector({json.dumps(selector)}); e.value = {json.dumps(value)};"
               " e.dispatchEvent(new Event('input')); })()")

    def next_enabled(self):
        return not self.q("document.getElementById('next').disabled")

    def advance(self):
        self.click("#next")

    def setup_everything_but(self, *skip):
        """Do the service-side work for steps, so a test can look at a later screen."""
        s = self.service
        if "language" not in skip:
            s.confirm("language")
        if "network" not in skip:
            s.join_network("cafe")
        if "activation" not in skip:
            s.activate(KEY_OK)


class SetupScreenTests(SetupScreenCase):
    # --- structure ---------------------------------------------------------

    def test_lists_every_step_in_order_and_starts_on_the_first(self):
        self.assertEqual(self.q("[...document.querySelectorAll('#rail li')].map(l => l.dataset.step)"), list(STEPS))
        self.assertEqual(self.current(), "language")
        self.assertTrue(self.q("document.getElementById('back').disabled"))
        self.assertEqual(self.q("document.getElementById('progress').textContent"), f"{tr('progress')} 1 / 11")

    def test_a_required_step_cannot_be_left_until_it_is_done(self):
        self.goto("network")
        self.assertFalse(self.next_enabled())
        self.click('[data-network="cafe"] [data-action=join]')
        self.assertTrue(self.until("!document.getElementById('next').disabled"))

    # --- language and region -----------------------------------------------

    def test_choosing_a_language_changes_the_wizard_and_the_system_at_once(self):
        self.select("#language", "bn")
        self.assertTrue(self.until(f"document.getElementById('title').textContent === {tr('title', 'bn')!r}"))
        self.assertEqual(self.prefs.language, "bn")
        self.assertEqual(self.q("document.documentElement.lang"), "bn")

    def test_continuing_applies_the_region_and_moves_on(self):
        self.select("#timezone", "Asia/Dhaka")
        self.advance()
        self.assertTrue(self.until("document.getElementById('step').dataset.step === 'network'"))
        self.assertEqual(self.keeper.tz_id, "Asia/Dhaka")

    # --- network and activation --------------------------------------------

    def test_a_wrong_wifi_password_is_said_and_the_right_one_connects(self):
        self.goto("network")
        self.fill("#pw-home", "nope")
        self.click('[data-network="home"] [data-action=join]')
        self.until_status(tr("error.wrong_password"))
        self.fill("#pw-home", WIFI_PASSWORD)
        self.click('[data-network="home"] [data-action=join]')
        self.assertTrue(self.until("!!document.getElementById('network-online')"))
        self.assertTrue(self.next_enabled())

    def test_activation_failures_each_say_what_to_do_next(self):
        self.setup_everything_but("activation")
        self.goto("activation")
        for key, code in (("AAAAA-AAAAA-AAAAA-AAAAA", "key_invalid"), (KEY_USED, "key_used"),
                          (KEY_EXPIRED, "key_expired"), ("junk", "key_malformed")):
            self.fill("#key", key)
            self.click("[data-action=activate]")
            self.until_status(tr("error." + code))
            self.assertTrue(self.until("!!document.getElementById('activation-help')"))
            self.assertIn(tr("activation.help." + code), self.q("document.getElementById('activation-help').textContent"))
            self.assertFalse(self.next_enabled())

    def test_a_failed_activation_can_be_carried_past_and_is_said_to_be_pending(self):
        self.setup_everything_but("activation")
        self.goto("activation")
        self.fill("#key", KEY_USED)
        self.click("[data-action=activate]")
        self.until_status(tr("error.key_used"))
        self.click("[data-action=activate-later]")
        self.assertTrue(self.until("!!document.getElementById('activation-later-note')"))
        self.assertTrue(self.next_enabled())
        self.advance()
        self.assertTrue(self.until("document.getElementById('step').dataset.step === 'company'"))

    def test_a_good_key_activates_and_shows_the_plan(self):
        self.setup_everything_but("activation")
        self.goto("activation")
        self.fill("#key", KEY_OK)
        self.click("[data-action=activate]")
        self.assertTrue(self.until("!!document.getElementById('activated')"))
        self.assertIn("Blu AOS Solo", self.q("document.getElementById('activated').textContent"))
        self.assertNotIn(KEY_OK, self.q("document.body.innerText"))

    def test_without_a_network_activation_points_back_to_it(self):
        self.goto("network")
        self.click("[data-action=continue-offline]")
        self.assertTrue(self.until("!!document.getElementById('network-offline-note')"))
        self.service.confirm("language")
        self.advance()
        self.assertTrue(self.until("document.getElementById('step').dataset.step === 'activation'"))
        self.fill("#key", KEY_OK)
        self.click("[data-action=activate]")
        self.until_status(tr("error.offline"))
        self.assertIn(tr("activation.help.offline"), self.q("document.getElementById('activation-help').textContent"))
        self.click("[data-action=go-network]")
        self.assertTrue(self.until("document.getElementById('step').dataset.step === 'network'"))

    # --- company and owner -------------------------------------------------

    def test_company_name_is_required(self):
        self.goto("company")
        self.advance()
        self.until_status(tr("error.name_required"))
        self.assertEqual(self.current(), "company")

    def test_company_name_and_logo_are_saved(self):
        self.goto("company")
        self.fill("#company-name", "Acme Ltd")
        b64 = base64.b64encode(PNG).decode()
        self.q("(() => { const dt = new DataTransfer();"
               f" dt.items.add(new File([Uint8Array.from(atob('{b64}'), c => c.charCodeAt(0))], 'logo.png', {{type: 'image/png'}}));"
               " const input = document.getElementById('logo-file'); input.files = dt.files;"
               " input.dispatchEvent(new Event('change')); })()")
        self.assertTrue(self.until("!!document.getElementById('logo-preview')"))
        self.advance()
        self.assertTrue(self.until("document.getElementById('step').dataset.step === 'owner'"))
        self.assertEqual(self.source.company, ("Acme Ltd", PNG, "image/png"))

    def test_a_file_that_is_not_an_image_is_refused_in_words(self):
        self.goto("company")
        self.fill("#company-name", "Acme")
        self.q("(() => { const dt = new DataTransfer();"
               " dt.items.add(new File(['<svg><script>alert(1)</script></svg>'], 'logo.png', {type: 'image/png'}));"
               " const input = document.getElementById('logo-file'); input.files = dt.files;"
               " input.dispatchEvent(new Event('change')); })()")
        self.assertTrue(self.until("!!document.getElementById('logo-preview')"))
        self.advance()
        self.until_status(tr("error.logo_unreadable"))
        self.assertIsNone(self.source.company)

    def test_owner_account_mismatch_then_created(self):
        self.goto("owner")
        self.fill("#owner-name", "Sam")
        self.fill("#owner-pass", PHRASE)
        self.fill("#owner-confirm", PHRASE + "x")
        self.click("[data-action=create-owner]")
        self.until_status(tr("error.passphrase_mismatch"))
        self.assertFalse(self.next_enabled())
        self.fill("#owner-confirm", PHRASE)
        self.click("[data-action=create-owner]")
        self.assertTrue(self.until("!!document.getElementById('owner-created')"))
        self.assertEqual(self.source.owner, ("Sam", PHRASE))
        self.assertTrue(self.next_enabled())
        # The secret is gone from the page once it has been used.
        self.assertEqual(self.q("document.querySelectorAll('input[type=password]').length"), 0)
        self.assertNotIn(PHRASE, self.q("document.documentElement.outerHTML"))

    # --- voice -------------------------------------------------------------

    def test_voice_enrolment_records_each_phrase(self):
        self.goto("voice")
        self.assertEqual(self.q("document.querySelectorAll('[data-phrase]').length"), 3)
        self.source.record_failures[0] = "too_quiet"
        self.click('[data-phrase="0"] [data-action=record]')
        self.until_status(tr("error.too_quiet"))
        del self.source.record_failures[0]
        for i in range(3):
            self.click(f'[data-phrase="{i}"] [data-action=record]')
            self.assertTrue(self.until("!!document.getElementById('voice-enrolled') || "
                                       f"document.querySelector('[data-phrase=\"{i}\"]').dataset.accepted === 'true'"))
        self.assertTrue(self.until("!!document.getElementById('voice-enrolled')"))
        self.assertTrue(self.source.enrolled)
        self.assertTrue(self.next_enabled())

    # --- model -------------------------------------------------------------

    def test_default_model_is_one_click(self):
        self.goto("model")
        self.assertEqual(self.q("!!document.getElementById('presets')"), False)
        self.click("[data-action=use-default]")
        self.wait(lambda: self.source.preset == "quality")  # the largest that fits 16 GiB
        self.assertTrue(self.until("!document.getElementById('next').disabled"))

    def test_advanced_lists_presets_and_chooses(self):
        self.goto("model")
        self.click("#mode-advanced")
        self.assertTrue(self.until("!!document.getElementById('presets')"))
        self.assertEqual(self.q("[...document.querySelectorAll('[data-preset]')].map(p => p.dataset.preset)"),
                         ["compact", "balanced", "quality"])
        self.click('[data-preset="quality"] [data-action=choose-model]')
        self.wait(lambda: self.source.preset == "quality")

    def test_a_model_too_big_for_the_machine_cannot_be_chosen(self):
        self.source._memory = 6 * GiB
        self.goto("model")
        self.click("#mode-advanced")
        self.assertTrue(self.until("!!document.getElementById('presets')"))
        self.assertEqual(self.q("document.querySelector('[data-preset=quality]').dataset.tooBig"), "true")
        self.assertTrue(self.q("document.querySelector('[data-preset=quality] button').disabled"))
        self.assertEqual(self.q("document.querySelector('[data-preset=compact]').dataset.tooBig"), "false")

    # --- connections -------------------------------------------------------

    def test_connections_are_all_skippable(self):
        self.setup_everything_but()
        self.goto("connections")
        self.assertTrue(self.next_enabled())
        self.advance()
        self.assertTrue(self.until("document.getElementById('step').dataset.step === 'accounts'"))
        self.assertTrue(self.next_enabled())                                  # Blu's accounts may be skipped too
        self.advance()
        self.assertTrue(self.until("document.getElementById('step').dataset.step === 'backup'"))
        self.assertFalse(self.source._connected)

    def test_a_connection_can_be_made_when_online(self):
        self.setup_everything_but()
        self.goto("connections")
        self.click('[data-connection="slack"] [data-action=connect]')
        self.assertTrue(self.until("document.querySelector('[data-connection=slack]').dataset.connected === 'true'"))

    def test_connections_say_they_need_a_network_when_offline(self):
        self.goto("connections")
        self.assertTrue(self.until("!!document.getElementById('connections-offline')"))
        self.assertTrue(self.q("document.querySelector('[data-connection=slack] button').disabled"))

    # --- backup ------------------------------------------------------------

    def test_backup_destination_rules_show_in_the_page(self):
        self.goto("backup")
        self.assertTrue(self.q("document.querySelector('[data-destination=usb-ro] button').disabled"))
        self.click('[data-destination="internal"] [data-action=choose-backup]')
        self.assertTrue(self.until("!!document.getElementById('backup-warning')"))
        self.assertTrue(self.next_enabled())
        self.click('[data-destination="usb"] [data-action=choose-backup]')
        self.assertTrue(self.until("!document.getElementById('backup-warning')"))
        self.assertEqual(self.source.destination, "usb")

    # --- the tour and the end ----------------------------------------------

    def test_the_tour_has_four_cards(self):
        self.goto("tour")
        seen = []
        for _ in range(3):
            seen.append(self.q("document.getElementById('tour-card').dataset.card"))
            self.click("[data-action=tour-next]")
            self.assertTrue(self.until(f"document.getElementById('tour-card').dataset.card !== '{seen[-1]}'"))
        self.assertEqual(seen + [self.q("document.getElementById('tour-card').dataset.card")], ["1", "2", "3", "4"])
        self.assertTrue(self.q("document.querySelector('[data-action=tour-next]').disabled"))
        self.assertEqual(self.q("document.getElementById('next').textContent"), tr("action.finish"))

    def test_finish_is_unavailable_until_everything_required_is_done(self):
        self.goto("tour")
        self.assertTrue(self.q("document.getElementById('next').disabled"))

    def test_walking_the_whole_wizard_ends_with_the_flag_set(self):
        self.assertFalse(is_complete())
        self.advance()                                                   # language
        self.assertTrue(self.until("document.getElementById('step').dataset.step === 'network'"))
        self.click('[data-network="cafe"] [data-action=join]')
        self.assertTrue(self.until("!document.getElementById('next').disabled"))
        self.advance()
        self.assertTrue(self.until("document.getElementById('step').dataset.step === 'activation'"))
        self.fill("#key", KEY_OK)
        self.click("[data-action=activate]")
        self.assertTrue(self.until("!!document.getElementById('activated')"))
        self.advance()
        self.assertTrue(self.until("document.getElementById('step').dataset.step === 'company'"))
        self.fill("#company-name", "Acme")
        self.advance()
        self.assertTrue(self.until("document.getElementById('step').dataset.step === 'owner'"))
        self.fill("#owner-name", "Sam")
        self.fill("#owner-pass", PHRASE)
        self.fill("#owner-confirm", PHRASE)
        self.click("[data-action=create-owner]")
        self.assertTrue(self.until("!!document.getElementById('owner-created')"))
        self.advance()
        self.assertTrue(self.until("document.getElementById('step').dataset.step === 'voice'"))
        for i in range(3):
            self.click(f'[data-phrase="{i}"] [data-action=record]')
            self.wait(lambda i=i: i in self.service._samples)
        self.assertTrue(self.until("!document.getElementById('next').disabled"))
        self.advance()
        self.assertTrue(self.until("document.getElementById('step').dataset.step === 'model'"))
        self.click("[data-action=use-default]")
        self.assertTrue(self.until("!document.getElementById('next').disabled"))
        self.advance()
        self.assertTrue(self.until("document.getElementById('step').dataset.step === 'connections'"))
        self.advance()
        self.assertTrue(self.until("document.getElementById('step').dataset.step === 'accounts'"))
        self.assertTrue(self.until("document.getElementById('acc-later') !== null"))     # no Blu here: later
        self.advance()
        self.assertTrue(self.until("document.getElementById('step').dataset.step === 'backup'"))
        self.click('[data-destination="usb"] [data-action=choose-backup]')
        self.assertTrue(self.until("!document.getElementById('next').disabled"))
        self.advance()
        self.assertTrue(self.until("document.getElementById('step').dataset.step === 'tour'"))
        self.assertFalse(is_complete())
        self.advance()                                                   # Finish
        self.wait(is_complete)
        self.assertEqual(self.completed, [True])
        self.assertIs(settings.get(COMPLETE_SETTING), True)


class SetupWithoutMicrophoneTests(SetupScreenCase):
    MICROPHONE = False

    def test_no_microphone_is_said_and_voice_can_be_passed_over(self):
        self.goto("voice")
        self.assertTrue(self.until("!!document.getElementById('no-microphone')"))
        self.assertFalse(self.next_enabled())
        self.click("[data-action=skip-voice]")
        self.assertTrue(self.until("!!document.getElementById('voice-skipped')"))
        self.assertTrue(self.next_enabled())


if __name__ == "__main__":
    unittest.main()


class SetupAccountsStepTests(SetupScreenCase):
    """The Accounts step with a stand-in vault not set up yet (tests/test_accounts.py): the vault's own passphrase is
    chosen there, then Blu's accounts can be saved; the step can always be passed."""

    def make_bridge(self):
        from test_accounts import Store, Vault
        from bluaos.accounts import AccountsService
        name, bridge = super().make_bridge()
        self.vault = Vault(set_up=False, unlocked=False)
        real_setup = self.vault.__call__

        def vault(request):
            if request["op"] == "setup":
                self.vault.set_up = True
                return {"ok": True}
            if request["op"] == "unlock":
                self.vault.unlocked = True
                return {"ok": True}
            return real_setup(request)
        bridge.use_accounts(AccountsService(vault=vault, store=Store()))
        return name, bridge

    def test_the_vault_is_set_up_here_and_then_an_account_saved(self):
        self.setup_everything_but()
        self.goto("accounts")
        self.assertTrue(self.until("document.getElementById('acc-pass') !== null"))
        self.q("document.getElementById('acc-pass').value = 'short'; document.getElementById('acc-pass2').value = 'short'")
        self.click("[data-action=set-up-vault]")
        self.assertTrue(self.until("document.getElementById('acc-error').textContent.includes('10 characters')"))
        self.q("document.getElementById('acc-pass').value = 'a long vault passphrase';"
               "document.getElementById('acc-pass2').value = 'a long vault passphrase'")
        self.click("[data-action=set-up-vault]")
        self.assertTrue(self.until("document.querySelectorAll('#acc-list form').length === 6"))
        self.q("""(() => { const f = document.querySelector('form[data-account=telegram]');
            f.querySelector('[name=bot]').value = 'OceanBluBot'; f.querySelector('[name=token]').value = '123456:abc';
            f.querySelector('[name=admin]').value = 'siam_obt'; f.requestSubmit(); })()""")
        self.assertTrue(qt_support.wait_until(lambda: "account:telegram:token" in self.vault.secrets))
        self.assertTrue(self.next_enabled())

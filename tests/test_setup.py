"""First-boot setup rules: step order, activation paths, secrets, presets, destinations, the flag."""

import base64
import unittest

import qt_support
from bluaos import settings
from bluaos.setup import COMPLETE_SETTING, REQUIRED, STEPS, SetupService, is_complete, parse_logo
from bluaos.stubs.setup import GiB, KEY_EXPIRED, KEY_OK, KEY_USED, StubSetupSource, WIFI_PASSWORD

# 1x1 PNG and a JPEG header: enough to be what they claim to be.
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 16


def data_url(raw: bytes, mime: str = "image/png") -> str:
    return f"data:{mime};base64," + base64.b64encode(raw).decode()


class SetupTestCase(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.source = StubSetupSource(memory_total=16 * GiB)
        self.service = SetupService(self.source)

    def step(self, step_id):
        return next(s for s in self.service.snapshot()["steps"] if s["id"] == step_id)

    def finish_everything(self):
        s = self.service
        s.confirm("language")
        s.join_network("cafe")
        s.activate(KEY_OK)
        s.set_company("Acme Ltd")
        s.create_owner("Sam", "correct horse battery", "correct horse battery")
        for i in range(3):
            s.record_phrase(i)
        s.choose_model("default")
        s.choose_backup("usb")


class StructureTests(SetupTestCase):
    def test_the_steps_are_in_the_order_the_user_asked_for(self):
        self.assertEqual(STEPS, ("language", "network", "activation", "company", "owner", "voice", "model",
                                 "connections", "accounts", "backup", "tour"))

    def test_starts_on_the_first_step_and_nothing_is_done(self):
        snap = self.service.snapshot()
        self.assertEqual((snap["current"], snap["index"]), ("language", 0))
        self.assertFalse(any(s["done"] for s in snap["steps"]))
        self.assertFalse(snap["can_finish"])

    def test_connections_and_the_tour_are_the_only_optional_steps(self):
        self.assertEqual([s["id"] for s in self.service.snapshot()["steps"] if not s["required"]],
                         ["connections", "accounts", "tour"])

    def test_cannot_leave_a_required_step_until_it_is_done(self):
        self.assertEqual(self.service.next(), {"ok": False, "error": "step_incomplete", "step": "language"})
        self.service.confirm("language")
        self.assertEqual(self.service.next(), {"ok": True, "current": "network"})

    def test_back_goes_back_and_stops_at_the_start(self):
        self.assertEqual(self.service.back(), {"ok": False, "error": "first_step"})
        self.service.confirm("language")
        self.service.next()
        self.assertEqual(self.service.back(), {"ok": True, "current": "language"})

    def test_only_steps_with_nothing_to_do_can_be_confirmed(self):
        self.assertEqual(self.service.confirm("owner"), {"ok": False, "error": "not_confirmable"})
        self.assertEqual(self.service.confirm("nope"), {"ok": False, "error": "not_confirmable"})
        self.assertFalse(self.step("owner")["done"])


class NetworkAndActivationTests(SetupTestCase):
    def test_a_secured_network_needs_its_password(self):
        self.assertEqual(self.service.join_network("home"), {"ok": False, "error": "password_required"})
        self.assertEqual(self.service.join_network("home", "wrong"), {"ok": False, "error": "wrong_password"})
        self.assertFalse(self.step("network")["done"])
        self.assertEqual(self.service.join_network("home", WIFI_PASSWORD), {"ok": True})
        self.assertTrue(self.step("network")["done"])
        self.assertTrue(self.service.snapshot()["data"]["network"]["online"])

    def test_an_open_network_needs_none(self):
        self.assertEqual(self.service.join_network("cafe"), {"ok": True})

    def test_unknown_network(self):
        self.assertEqual(self.service.join_network("nope"), {"ok": False, "error": "not_found"})

    def test_carrying_on_without_a_network_is_possible_and_recorded(self):
        self.assertEqual(self.service.continue_offline(), {"ok": True})
        self.assertTrue(self.step("network")["done"])
        self.assertEqual(self.service.snapshot()["data"]["network"]["outcome"], "offline")

    def test_activation_works_online(self):
        self.service.join_network("cafe")
        result = self.service.activate(KEY_OK)
        self.assertEqual(result, {"ok": True, "plan": "Blu AOS Solo"})
        self.assertEqual(self.service.snapshot()["data"]["activation"]["outcome"], "activated")
        self.assertTrue(self.step("activation")["done"])

    def test_the_key_is_normalised(self):
        self.service.join_network("cafe")
        self.assertTrue(self.service.activate("  " + KEY_OK.lower() + " ")["ok"])

    def test_a_malformed_key_is_refused_before_anything_is_sent(self):
        self.service.join_network("cafe")
        for bad in ("", "nope", KEY_OK[:-1], KEY_OK + "X", "BLAOS SOLO0 TEST0 00001", None):
            self.assertEqual(self.service.activate(bad), {"ok": False, "error": "key_malformed"}, repr(bad))
        self.assertIsNone(self.source.activated_key)

    def test_each_way_activation_fails_has_its_own_code(self):
        self.service.join_network("cafe")
        self.assertEqual(self.service.activate("AAAAA-AAAAA-AAAAA-AAAAA"), {"ok": False, "error": "key_invalid"})
        self.assertEqual(self.service.activate(KEY_USED), {"ok": False, "error": "key_used"})
        self.assertEqual(self.service.activate(KEY_EXPIRED), {"ok": False, "error": "key_expired"})
        self.assertFalse(self.step("activation")["done"])

    def test_activation_needs_a_connection_and_says_so(self):
        self.assertEqual(self.service.activate(KEY_OK), {"ok": False, "error": "offline"})

    def test_a_failure_is_never_a_dead_end(self):
        self.service.join_network("cafe")
        self.service.activate(KEY_USED)
        self.assertEqual(self.service.skip_activation(), {"ok": True})
        self.assertEqual(self.service.snapshot()["data"]["activation"]["outcome"], "skipped")
        self.assertTrue(self.step("activation")["done"])

    def test_it_can_still_be_activated_after_skipping(self):
        self.service.skip_activation()
        self.service.join_network("cafe")
        self.assertTrue(self.service.activate(KEY_OK)["ok"])
        self.assertEqual(self.service.snapshot()["data"]["activation"]["outcome"], "activated")

    def test_an_activated_machine_cannot_be_marked_skipped(self):
        self.service.join_network("cafe")
        self.service.activate(KEY_OK)
        self.assertEqual(self.service.skip_activation(), {"ok": False, "error": "invalid_state"})

    def test_the_key_is_never_in_what_the_service_returns(self):
        self.service.join_network("cafe")
        self.service.activate(KEY_OK)
        self.assertNotIn(KEY_OK, str(self.service.snapshot()))


class CompanyAndOwnerTests(SetupTestCase):
    def test_company_name_is_required_and_tidied(self):
        self.assertEqual(self.service.set_company("   "), {"ok": False, "error": "name_required"})
        self.assertEqual(self.service.set_company("x" * 81), {"ok": False, "error": "name_too_long"})
        self.assertEqual(self.service.set_company("  Acme   Ltd "), {"ok": True})
        self.assertEqual(self.source.company, ("Acme Ltd", None, None))
        self.assertTrue(self.step("company")["done"])

    def test_a_png_or_jpeg_logo_is_accepted(self):
        self.assertTrue(self.service.set_company("Acme", data_url(PNG))["ok"])
        self.assertEqual(self.source.company, ("Acme", PNG, "image/png"))
        self.assertTrue(self.service.snapshot()["data"]["company"]["has_logo"])
        self.assertTrue(self.service.set_company("Acme", data_url(JPEG, "image/jpeg"))["ok"])

    def test_other_logo_types_are_refused_svg_included(self):
        svg = data_url(b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>", "image/svg+xml")
        self.assertEqual(self.service.set_company("Acme", svg), {"ok": False, "error": "logo_type"})
        self.assertEqual(self.service.set_company("Acme", data_url(b"GIF89a", "image/gif"))["error"], "logo_type")
        self.assertIsNone(self.source.company)

    def test_the_bytes_must_be_the_image_they_claim(self):
        self.assertEqual(self.service.set_company("Acme", data_url(b"<html>not a png</html>"))["error"], "logo_unreadable")
        self.assertEqual(self.service.set_company("Acme", data_url(JPEG, "image/png"))["error"], "logo_unreadable")
        self.assertEqual(self.service.set_company("Acme", "data:image/png;base64,@@@")["error"], "logo_unreadable")
        self.assertEqual(self.service.set_company("Acme", "http://example.com/x.png")["error"], "logo_unreadable")

    def test_a_large_logo_is_refused(self):
        big = data_url(PNG + b"\x00" * (512 * 1024))
        self.assertEqual(self.service.set_company("Acme", big), {"ok": False, "error": "logo_too_large"})

    def test_parse_logo(self):
        self.assertEqual(parse_logo(data_url(PNG)), (PNG, "image/png"))
        self.assertEqual(parse_logo(""), "logo_unreadable")

    def test_owner_account_rules(self):
        s = self.service
        self.assertEqual(s.create_owner("", "correct horse battery", "correct horse battery")["error"], "name_required")
        self.assertEqual(s.create_owner("Sam", "short", "short")["error"], "passphrase_short")
        self.assertEqual(s.create_owner("Sam", "correct horse battery", "correct horse batterX")["error"], "passphrase_mismatch")
        self.assertIsNone(self.source.owner)
        self.assertEqual(s.create_owner(" Sam ", "correct horse battery", "correct horse battery"), {"ok": True})
        self.assertEqual(self.source.owner, ("Sam", "correct horse battery"))

    def test_the_owner_is_created_once(self):
        args = ("Sam", "correct horse battery", "correct horse battery")
        self.service.create_owner(*args)
        self.assertEqual(self.service.create_owner(*args), {"ok": False, "error": "already_created"})

    def test_the_passphrase_never_comes_back_out(self):
        self.service.create_owner("Sam", "correct horse battery", "correct horse battery")
        self.assertNotIn("correct horse", str(self.service.snapshot()))
        self.assertEqual(self.service.snapshot()["data"]["owner"], {"created": True, "name": "Sam"})


class VoiceTests(SetupTestCase):
    def test_enrolment_completes_when_every_phrase_is_recorded(self):
        for i in range(2):
            result = self.service.record_phrase(i)
            self.assertEqual((result["ok"], result["accepted"], result["needed"]), (True, i + 1, 3))
        self.assertFalse(self.step("voice")["done"])
        self.assertFalse(self.source.enrolled)
        self.service.record_phrase(2)
        self.assertTrue(self.step("voice")["done"])
        self.assertTrue(self.source.enrolled)

    def test_a_poor_recording_is_refused_and_can_be_retried(self):
        self.source.record_failures[1] = "too_quiet"
        self.assertEqual(self.service.record_phrase(1), {"ok": False, "error": "too_quiet"})
        self.assertEqual(self.service.snapshot()["data"]["voice"]["accepted"], [])
        del self.source.record_failures[1]
        self.assertTrue(self.service.record_phrase(1)["ok"])

    def test_bad_indexes(self):
        for bad in (-1, 3, "0", None, True):
            self.assertEqual(self.service.record_phrase(bad), {"ok": False, "error": "not_found"}, repr(bad))

    def test_without_a_microphone_it_says_so_and_may_be_passed_over(self):
        source = StubSetupSource(microphone=False, memory_total=GiB)
        service = SetupService(source)
        self.assertEqual(service.record_phrase(0), {"ok": False, "error": "no_microphone"})
        self.assertEqual(service.skip_voice(), {"ok": True})
        self.assertEqual(service.snapshot()["data"]["voice"]["outcome"], "no_microphone")

    def test_with_a_microphone_it_cannot_be_skipped(self):
        self.assertEqual(self.service.skip_voice(), {"ok": False, "error": "microphone_present"})
        self.assertFalse(self.step("voice")["done"])

    def test_starting_again_forgets_the_recordings(self):
        self.service.record_phrase(0)
        self.service.restart_voice()
        self.assertEqual(self.service.snapshot()["data"]["voice"]["accepted"], [])


class ModelConnectionsBackupTests(SetupTestCase):
    def test_default_takes_the_recommended_preset(self):
        self.assertEqual(self.service.choose_model("default"), {"ok": True, "preset": "quality"})  # 16 GiB here
        self.assertEqual(self.source.preset, "quality")
        self.assertTrue(self.step("model")["done"])

    def test_advanced_chooses_one_by_id(self):
        self.assertEqual(self.service.choose_model("quality"), {"ok": True, "preset": "quality"})
        self.assertEqual(self.source.preset, "quality")

    def test_a_preset_that_does_not_fit_the_machine_is_refused(self):
        small = SetupService(StubSetupSource(memory_total=4 * GiB))
        self.assertEqual(small.choose_model("quality"), {"ok": False, "error": "insufficient_memory"})
        self.assertEqual(small.choose_model("balanced"), {"ok": False, "error": "insufficient_memory"})
        self.assertTrue(small.choose_model("compact")["ok"])

    def test_the_default_is_the_largest_preset_the_machine_can_hold(self):
        self.assertEqual(StubSetupSource(memory_total=4 * GiB).default_preset(), "compact")
        self.assertEqual(StubSetupSource(memory_total=8 * GiB).default_preset(), "balanced")
        self.assertEqual(StubSetupSource(memory_total=64 * GiB).default_preset(), "quality")

    def test_a_machine_too_small_for_any_model_is_told_so(self):
        tiny = SetupService(StubSetupSource(memory_total=1 * GiB))
        self.assertEqual(tiny.choose_model("default"), {"ok": False, "error": "insufficient_memory"})
        self.assertFalse(tiny.snapshot()["steps"][6]["done"])

    def test_unknown_preset(self):
        self.assertEqual(self.service.choose_model("huge"), {"ok": False, "error": "not_found"})

    def test_connections_need_a_network_and_are_never_required(self):
        self.assertEqual(self.service.connect("slack"), {"ok": False, "error": "offline"})
        self.service.join_network("cafe")
        self.assertEqual(self.service.connect("slack"), {"ok": True})
        self.assertEqual(self.service.connect("slack"), {"ok": False, "error": "invalid_state"})
        self.assertEqual(self.service.connect("nope"), {"ok": False, "error": "not_found"})
        self.assertNotIn("connections", REQUIRED)

    def test_a_connection_that_fails_leaves_the_others_alone(self):
        self.service.join_network("cafe")
        self.source.fail_connection["meta"] = "unreachable"
        self.assertEqual(self.service.connect("meta"), {"ok": False, "error": "unreachable"})
        self.assertTrue(self.service.connect("mail")["ok"])
        connected = {c["id"] for c in self.service.snapshot()["data"]["connections"]["options"] if c["connected"]}
        self.assertEqual(connected, {"mail"})

    def test_skipping_every_connection_is_fine(self):
        self.finish_everything()
        self.assertTrue(self.service.snapshot()["can_finish"])

    def test_backup_destination(self):
        self.assertEqual(self.service.choose_backup("usb"), {"ok": True, "warning": None})
        self.assertEqual(self.source.destination, "usb")
        self.assertTrue(self.step("backup")["done"])

    def test_a_destination_on_this_disk_is_allowed_with_a_warning(self):
        self.assertEqual(self.service.choose_backup("internal"), {"ok": True, "warning": "same_device"})
        self.assertEqual(self.service.snapshot()["data"]["backup"]["warning"], "same_device")

    def test_a_read_only_drive_cannot_be_the_destination(self):
        self.assertEqual(self.service.choose_backup("usb-ro"), {"ok": False, "error": "not_writable"})
        self.assertIsNone(self.source.destination)
        self.assertFalse(self.step("backup")["done"])

    def test_unknown_destination(self):
        self.assertEqual(self.service.choose_backup("cloud"), {"ok": False, "error": "not_found"})


class FinishTests(SetupTestCase):
    def test_runs_once_a_flag_marks_it_complete(self):
        self.assertFalse(is_complete())
        self.finish_everything()
        self.assertEqual(self.service.finish(), {"ok": True})
        self.assertTrue(is_complete())
        self.assertIs(settings.get(COMPLETE_SETTING), True)

    def test_cannot_finish_with_a_required_step_missing(self):
        self.finish_everything()
        for missing in REQUIRED:
            service = SetupService(StubSetupSource(memory_total=16 * GiB))
            service._done = set(REQUIRED) - {missing}
            self.assertEqual(service.finish(), {"ok": False, "error": "step_incomplete", "step": missing})
        self.assertFalse(is_complete())

    def test_the_flag_is_written_only_by_finishing(self):
        self.finish_everything()
        self.assertFalse(is_complete())

    def test_a_flag_that_cannot_be_saved_is_reported(self):
        import os
        import tempfile
        self.finish_everything()
        blocker = tempfile.NamedTemporaryFile()           # a file where the config directory should be
        previous = os.environ["BLUAOS_CONFIG_DIR"]
        os.environ["BLUAOS_CONFIG_DIR"] = os.path.join(blocker.name, "inside")
        try:
            self.assertEqual(self.service.finish(), {"ok": False, "error": "not_saved"})
        finally:
            os.environ["BLUAOS_CONFIG_DIR"] = previous
            blocker.close()

    def test_only_a_true_flag_counts(self):
        for value in (False, 1, "yes", None):
            settings.put(COMPLETE_SETTING, value)
            self.assertFalse(is_complete(), repr(value))


if __name__ == "__main__":
    unittest.main()

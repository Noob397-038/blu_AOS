import re
import re
import unittest

import qt_support  # noqa: F401
from bluaos import i18n

BENGALI = re.compile("[ঀ-৿]")
SAME_IN_BOTH = {"installer.check.uefi", "installer.disk.has_bluaos",
                "tasks.owner.bluaos",  # names, not translated: the product is "Blu AOS" in either language
                "settings.sound.heard.db",  # a unit, as the top bar's °C: "-২১ dB" (the digits are Bangla's)
                "app.meet", "meet.title"}  # Blu Meet: a name


class I18nTests(unittest.TestCase):
    def test_both_languages_are_offered_in_their_own_script(self):
        self.assertEqual(i18n.LANGUAGES, {"en": "English", "bn": "বাংলা"})

    def test_every_string_has_every_language(self):
        for key, entry in i18n.STRINGS.items():
            for language in i18n.LANGUAGES:
                self.assertTrue(entry.get(language, "").strip(), f"{key} missing {language}")

    def test_no_unknown_languages_in_the_table(self):
        for key, entry in i18n.STRINGS.items():
            self.assertLessEqual(set(entry), set(i18n.LANGUAGES), key)

    def test_bangla_strings_are_in_bengali_script(self):
        for key, entry in i18n.STRINGS.items():
            if key not in SAME_IN_BOTH:
                self.assertTrue(BENGALI.search(entry["bn"]), f"{key}: {entry['bn']!r}")

    def test_no_other_systems_name_is_ever_shown(self):
        # Setup 02: the installer's check said "Linux's own drivers". A customer sees Blu AOS and nothing else.
        names = re.compile(r"linux|ubuntu|windows|debian|fedora|macos|লিনাক্স|উবুন্টু|উইন্ডোজ", re.I)
        for key, texts in i18n.STRINGS.items():
            for language, text in texts.items():
                self.assertIsNone(names.search(text), f"{key} ({language}): {text}")

    def test_tr(self):
        self.assertEqual(i18n.tr("app.files", "en"), "File Manager")
        self.assertEqual(i18n.tr("app.files", "bn"), "ফাইল ম্যানেজার")

    def test_tr_falls_back_to_english_then_to_the_key(self):
        self.assertEqual(i18n.tr("app.files", "fr"), "File Manager")
        self.assertEqual(i18n.tr("no.such.key", "bn"), "no.such.key")

    def test_catalog_strips_the_prefix(self):
        catalog = i18n.catalog("settings.", "bn")
        self.assertEqual(catalog["title"], i18n.tr("settings.title", "bn"))
        self.assertTrue(all(not k.startswith("settings.") for k in catalog))
        self.assertNotIn("search", catalog)  # that's a launcher string

    def test_is_language(self):
        self.assertTrue(i18n.is_language("bn"))
        for bad in ("fr", "", None, 3, "EN"):
            self.assertFalse(i18n.is_language(bad))

    def test_app_screens_use_only_strings_that_exist(self):
        root = qt_support.Path(__file__).resolve().parents[1] / "screens"
        for screen, prefix in (("files", "files."), ("task_manager", "tasks."),
                               ("control_panel", "control."),
                               ("library", "library."), ("setup", "setup."), ("browser", "browser.")):
            html = (root / screen / "index.html").read_text()
            available = i18n.catalog(prefix, "en")
            if screen == "setup":                # its Accounts step speaks Settings › Accounts' words (SetupBridge)
                available |= {f"accounts.{k}": v for k, v in i18n.catalog("settings.accounts.", "en").items()}
            used = set(re.findall(r'\bt\("([A-Za-z_.]+)"\)', html))
            used |= {m + "" for m in re.findall(r't\("([a-z_.]+\.)" \+', html)}
            self.assertTrue(used, screen)
            for key in used:
                if key.endswith("."):  # a family: t("state." + s), t("kind." + x)
                    self.assertTrue([k for k in available if k.startswith(key)], f"{screen}: {key}")
                else:
                    self.assertIn(key, available, f"{screen}: {key}")

    def test_every_error_code_the_services_return_has_text(self):
        files_codes = {"not_found", "not_previewable", "too_large", "unreadable", "download_failed", "not_external", "read_only",
                       "not_allowed", "invalid_name", "exists", "no_origin", "confirmation_required", "failed"}
        for code in files_codes:
            self.assertIn(f"files.error.{code}", i18n.STRINGS, code)
        for code in ("not_found", "invalid_state", "protected", "not_permitted", "not_a_service", "failed"):
            self.assertIn(f"tasks.error.{code}", i18n.STRINGS, code)
        for code in ("not_found", "invalid_state", "busy", "confirmation_required", "expired",
                     "already_restored", "irreversible"):
            self.assertIn(f"control.error.{code}", i18n.STRINGS, code)
        for code in ("not_found", "not_offered", "unknown_action"):
            self.assertIn(f"notifications.error.{code}", i18n.STRINGS, code)
        from bluaos.notifications import ACTIONS, SOURCES
        for action in ACTIONS:
            self.assertIn(f"notifications.action.{action}", i18n.STRINGS, action)
        for source in SOURCES:
            self.assertIn(f"notifications.source.{source}", i18n.STRINGS, source)
        from bluaos.tasks import OWNERS, STATES
        for state in STATES:
            self.assertIn(f"tasks.state.{state}", i18n.STRINGS, state)
        for owner in OWNERS:
            self.assertIn(f"tasks.owner.{owner}", i18n.STRINGS, owner)

    def test_library_error_codes_categories_access_and_results_have_text(self):
        from bluaos.stubs.library import CATALOGUE
        for code in ("offline", "signature_invalid", "unsigned", "confirmation_required", "already_installed",
                     "not_installed", "not_found", "up_to_date", "nothing_to_roll_back", "failed",
                     "download_failed", "disk_full"):
            self.assertIn(f"library.error.{code}", i18n.STRINGS, code)
        for package in CATALOGUE:
            self.assertIn(f"library.category.{package.category}", i18n.STRINGS, package.category)
            for access in package.access:
                self.assertIn(f"library.access.{access}", i18n.STRINGS, access)
            self.assertIn(f"library.kind.{package.kind}", i18n.STRINGS)
            self.assertIn(f"library.signature.{package.signature}", i18n.STRINGS)
            if package.period:
                self.assertIn(f"library.period.{package.period}", i18n.STRINGS)
        for key in ("signature.unknown", "blocked.signature_invalid", "blocked.unsigned", "blocked.withdrawn",
                    "done.installed", "done.updated", "done.removed", "done.rolled_back", "result.updated",
                    "result.skipped", "result.failed", "result.rolled_back", "offline.title", "offline.body"):
            self.assertIn(f"library.{key}", i18n.STRINGS, key)

    def test_setup_steps_errors_help_and_tour_have_text(self):
        from bluaos.setup import STEPS
        for step in STEPS:
            self.assertIn(f"setup.step.{step}", i18n.STRINGS, step)
        for code in ("step_incomplete", "invalid_language", "invalid_timezone", "not_found", "password_required",
                     "wrong_password", "unreachable", "offline", "key_malformed", "key_invalid", "key_used",
                     "key_expired", "name_required", "name_too_long", "logo_type", "logo_too_large",
                     "logo_unreadable", "passphrase_short", "passphrase_mismatch", "already_created",
                     "no_microphone", "too_quiet", "too_noisy", "microphone_present", "insufficient_memory",
                     "not_writable", "invalid_state", "not_saved", "failed"):
            self.assertIn(f"setup.error.{code}", i18n.STRINGS, code)
        for code in ("key_malformed", "key_invalid", "key_used", "key_expired", "offline", "unreachable"):
            self.assertIn(f"setup.activation.help.{code}", i18n.STRINGS, code)  # every failure says what to do
        for n in range(1, 5):
            self.assertIn(f"setup.tour.{n}.title", i18n.STRINGS)
            self.assertIn(f"setup.tour.{n}.body", i18n.STRINGS)
        for kind in ("internal", "external", "network"):
            self.assertIn(f"setup.backup.kind.{kind}", i18n.STRINGS)
        self.assertIn("app.library", i18n.STRINGS)

    def test_browser_error_codes_blocked_reasons_features_and_states_have_text(self):
        for code in ("invalid_url", "not_found", "too_many_tabs", "insecure", "empty", "invalid_kind", "not_driving",
                     "agent_busy", "no_login", "wrong_site", "fill_failed", "failed"):
            self.assertIn(f"browser.error.{code}", i18n.STRINGS, code)
        for code in ("scheme", "social", "security", "invalid", "other"):
            self.assertIn(f"browser.blocked.{code}", i18n.STRINGS, code)
        for feature in ("camera", "microphone", "location"):
            self.assertIn(f"browser.permission.{feature}", i18n.STRINGS, feature)
        for state in ("progress", "done", "failed", "cancelled"):
            self.assertIn(f"browser.downloads.{state}", i18n.STRINGS, state)
        for section in ("bookmarks", "history", "downloads", "permissions", "logins", "clear"):
            self.assertIn(f"browser.panel.{section}", i18n.STRINGS, section)
            self.assertIn(f"browser.empty.{section}", i18n.STRINGS, section) if section != "clear" else None
        for kind in ("history", "cookies", "cache", "permissions", "downloads"):
            self.assertIn(f"browser.clear.{kind}", i18n.STRINGS, kind)
        self.assertIn("app.browser", i18n.STRINGS)

    def test_the_shell_regions_have_text(self):
        for state in ("idle", "listening", "thinking", "speaking", "working"):
            self.assertIn(f"presence.{state}", i18n.STRINGS, state)
        for key in ("load", "memory", "network", "storage", "cores"):
            self.assertIn(f"card.{key}", i18n.STRINGS, key)

    def test_settings_screen_uses_only_strings_that_exist(self):
        html = (qt_support.Path(__file__).resolve().parents[1] / "screens/settings/index.html").read_text()
        listed = lambda name: re.findall(rf'const {name} = \[([^\]]+)\]', html)[0].replace('"', "").replace(" ", "").split(",")   # noqa: E731
        keys = set(re.findall(r'\bt\("([a-z_.]+)"\)', html)) | {f"about.{k}" for k in listed("rows")} | set(listed("SECTIONS"))
        self.assertIn("about.kernel", keys)
        self.assertGreater(len(keys), 50)
        available = i18n.catalog("settings.", "en")
        for key in keys:
            self.assertIn(key, available, key)


if __name__ == "__main__":
    unittest.main()

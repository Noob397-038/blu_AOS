"""Accounts (bluaos/accounts.py): Blu's own accounts and who the admin is. Secrets go only into the vault, each with
its one reader, and are never shown back; who is who is kept in settings and in the vault for Blu's messenger;
nothing changes while the vault is locked. A stand-in vault (the real protocol's replies) and settings store."""

import json
import unittest

from bluaos import accounts
from bluaos.accounts import AccountsService


class Vault:
    def __init__(self, set_up=True, unlocked=True):
        self.set_up, self.unlocked = set_up, unlocked
        self.secrets: dict[str, tuple[str, str]] = {}
        self.asked: list[dict] = []

    def __call__(self, request: dict) -> dict:
        self.asked.append(request)
        op = request["op"]
        if op == "status":
            return {"ok": True, "set_up": self.set_up, "unlocked": self.unlocked, "names": sorted(self.secrets)}
        if not self.unlocked:
            return {"ok": False, "error": "locked"}
        if op == "put":
            self.secrets[request["name"]] = (request["value"], request["reader"])
            return {"ok": True}
        if op == "remove":
            self.secrets.pop(request["name"], None)
            return {"ok": True}
        return {"ok": False, "error": "unknown"}


class Store:
    def __init__(self):
        self.data = {}

    def get(self, key, default=None):
        return json.loads(json.dumps(self.data.get(key, default)))

    def put(self, key, value):
        self.data[key] = json.loads(json.dumps(value))
        return True


class AccountsTests(unittest.TestCase):
    def setUp(self):
        self.vault, self.store = Vault(), Store()
        self.accounts = AccountsService(vault=self.vault, store=self.store)

    def service(self, name):
        return next(s for s in self.accounts.snapshot()["services"] if s["id"] == name)

    def test_every_service_siam_named_is_there_in_order(self):
        self.assertEqual([s["id"] for s in self.accounts.snapshot()["services"]],
                         ["gmail", "whatsapp", "telegram", "discord", "facebook", "google"])

    def test_a_secret_goes_into_the_vault_with_its_reader_and_is_never_shown_back(self):
        result = self.accounts.save("gmail", {"address": "company@example.com", "app_password": "abcd efgh ijkl mnop",
                                              "admin": "siam@oceanblu.example"})
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.vault.secrets["account:gmail:app_password"], ("abcd efgh ijkl mnop", "blu-reach"))
        gmail = self.service("gmail")
        self.assertEqual(gmail["secrets"], {"app_password": True})
        self.assertNotIn("abcd", json.dumps(self.accounts.snapshot()))
        self.assertNotIn("abcd", json.dumps(self.store.data))                      # not in settings either
        self.assertEqual((gmail["blu"]["address"], gmail["admin"]), ("company@example.com", "siam@oceanblu.example"))

    def test_the_directory_tells_blus_messenger_who_the_admin_is(self):
        self.accounts.save_admin("  Hasibul  Alam Siam ")
        self.accounts.save("telegram", {"bot": "@OceanBluBot", "token": "123456:ABC-def_ghi", "admin": "@siam_obt"})
        self.accounts.save("discord", {"bot": "Blu", "token": "x" * 60, "admin": "123456789012345678"})
        value, reader = self.vault.secrets["account:directory"]
        self.assertEqual(reader, "blu-reach")
        directory = json.loads(value)
        self.assertEqual(directory["admin"], {"name": "Hasibul Alam Siam", "telegram": "siam_obt",
                                              "discord": "123456789012345678"})
        self.assertEqual(directory["blu"]["telegram"], {"bot": "OceanBluBot"})
        self.assertNotIn("123456:ABC", value)                                       # the token is not in it

    def test_google_and_facebook_passwords_are_for_the_shells_browser(self):
        self.accounts.save("google", {"address": "company@example.com", "password": "a long password"})
        self.assertEqual(self.vault.secrets["account:google:password"][1], "blu")
        self.assertIsNone(self.service("google")["admin"])                        # the admin has no Google entry here

    def test_an_empty_secret_keeps_the_one_there(self):
        self.accounts.save("telegram", {"bot": "OceanBluBot", "token": "123456:first"})
        self.accounts.save("telegram", {"bot": "OceanBluBot", "token": "", "admin": "siam_obt"})
        self.assertEqual(self.vault.secrets["account:telegram:token"][0], "123456:first")

    def test_bad_addresses_are_refused_and_nothing_is_kept(self):
        for service, values, error in (("gmail", {"address": "not an address"}, "bad_email"),
                                       ("whatsapp", {"number": "01712345678"}, "bad_phone"),
                                       ("whatsapp", {"number": "+8801712345678", "admin": "017"}, "bad_admin_phone"),
                                       ("discord", {"admin": "siam#1234"}, "bad_admin_digits"),
                                       ("nowhere", {}, "unknown_service")):
            self.assertEqual(self.accounts.save(service, values), {"ok": False, "error": error}, service)
        self.assertEqual((self.store.data, self.vault.secrets), ({}, {}))

    def test_nothing_changes_while_the_vault_is_locked_or_missing(self):
        self.vault.unlocked = False
        self.assertEqual(self.accounts.save("gmail", {"address": "a@b.cd"})["error"], "vault_locked")
        self.assertEqual(self.accounts.snapshot()["vault"], "locked")
        self.vault.set_up = False
        self.assertEqual(self.accounts.save_admin("Siam")["error"], "vault_not_set_up")
        none = AccountsService(vault=lambda request: {"ok": False, "error": "no_vault"}, store=self.store)
        self.assertEqual(none.remove("gmail")["error"], "no_vault")
        self.assertEqual(self.store.data, {})

    def test_removing_forgets_the_secrets_and_the_addresses(self):
        self.accounts.save("discord", {"bot": "Blu", "token": "t" * 50, "admin": "123456789012345678"})
        self.assertTrue(self.accounts.remove("discord")["ok"])
        self.assertNotIn("account:discord:token", self.vault.secrets)
        self.assertFalse(self.service("discord")["set"])
        self.assertEqual(self.service("discord")["admin"], "")

    def test_whatsapp_shows_its_link_state_links_with_both_numbers_and_removing_unlinks_it(self):
        said = []
        self.accounts.use_whatsapp(lambda: "needs_link", lambda: (said.append("link"), {"ok": True})[1],
                                   lambda: said.append("forget"))
        self.assertEqual(self.accounts.link_whatsapp(), {"ok": False, "error": "whatsapp_numbers"})
        self.assertTrue(self.accounts.save("whatsapp", {"number": "+8801711000002", "admin": "+8801711000001"})["ok"])
        self.assertEqual(self.accounts.whatsapp_numbers(), ("+8801711000002", "+8801711000001"))
        self.assertEqual(self.service("whatsapp")["link"], "needs_link")
        self.assertNotIn("link", self.service("gmail"))
        self.assertEqual(self.accounts.link_whatsapp(), {"ok": True})
        self.assertTrue(self.accounts.remove("whatsapp")["ok"])
        self.assertEqual(said, ["link", "forget"])
        self.assertEqual(self.accounts.whatsapp_numbers(), ("", ""))

    def test_blu_is_told_which_accounts_there_are_and_nothing_more(self):
        self.accounts.save("whatsapp", {"number": "+8801712345678", "admin": "+8801812345678"})
        told = self.accounts.for_blu()
        self.assertEqual(told["services"]["whatsapp"], {"blu": True, "admin": True})
        self.assertNotIn("+880", json.dumps(told))


if __name__ == "__main__":
    unittest.main()


class PeopleAndGoogleTests(unittest.TestCase):
    """Siam, 7 Nov: the people Blu may write to, and Blu's Google account being its Gmail's."""

    def setUp(self):
        self.vault, self.store = Vault(), Store()
        self.accounts = AccountsService(vault=self.vault, store=self.store)

    def test_people_go_to_the_messengers_directory_and_blu_learns_only_how_many(self):
        result = self.accounts.save_people([{"name": " Rahim  Uddin ", "email": "rahim@example.com"},
                                            {"name": "Rafid", "whatsapp": "+8801711000002"}, {"name": "", "email": ""}])
        self.assertEqual(result, {"ok": True})
        directory = json.loads(self.vault.secrets[accounts.DIRECTORY][0])
        self.assertEqual([p["name"] for p in directory["people"]], ["Rahim Uddin", "Rafid"])
        self.assertEqual(self.vault.secrets[accounts.DIRECTORY][1], "blu-reach")
        told = self.accounts.for_blu()
        self.assertEqual(told["people"], 2)
        self.assertNotIn("rahim@example.com", json.dumps(told))
        for bad, code in (([{"name": "A", "email": "nope"}], "bad_email"), ([{"name": "A"}], "person_no_address"),
                          ([{"name": "A", "email": "a@b.cd"}, {"name": "a", "email": "c@d.ef"}], "person_twice"),
                          ([{"email": "a@b.cd"}], "person_name"), ("x", "bad_people")):
            self.assertEqual(self.accounts.save_people(bad), {"ok": False, "error": code}, bad)
        self.vault.unlocked = False
        self.assertEqual(self.accounts.save_people([]), {"ok": False, "error": "vault_locked"})

    def test_google_is_the_gmails_account_unless_another_address_is_typed(self):
        self.accounts.save("gmail", {"address": "office@example.com", "app_password": "abcd efgh ijkl mnop"})
        self.assertEqual(self.accounts.google_address(), "office@example.com")
        self.assertFalse(self.accounts.for_blu()["services"]["google"]["blu"])          # no Google password yet
        self.accounts.save("google", {"password": "a google password"})
        told = self.accounts.for_blu()
        self.assertTrue(told["services"]["google"]["blu"])
        self.assertTrue(told["google_from_gmail"])
        google = next(s for s in self.accounts.snapshot()["services"] if s["id"] == "google")
        self.assertEqual(google["from_gmail"], "office@example.com")
        self.accounts.save("google", {"address": "meet@example.com"})
        self.assertEqual(self.accounts.google_address(), "meet@example.com")

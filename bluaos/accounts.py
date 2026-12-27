"""Accounts: Blu's own accounts (its Gmail, WhatsApp, Telegram, Discord, Facebook and Google) and who the admin is,
in Settings › Accounts and as a step of the setup wizard that may be skipped (Siam, 3-4 Nov 2026).

What is typed here goes two ways, never a third:

  - **Secrets** (Blu's mail app password, its bot tokens, its Google and Facebook passwords) go straight into Blu's
    vault (bluaos/bluvault.py, blu-theAGENT docs/VAULT.md), each under `account:<service>:<field>` with the one
    account that may read it back: `blu-reach` (Blu's messenger: it reads the admin's mail and messages) or the
    shell's own `blu` (its Browser signs Blu in to Google Meet). The shell keeps none of them, shows none back, and
    only ever says whether one is set.
  - **Who is who** (Blu's own addresses and numbers, the admin's name and their address on each service) is no
    secret: it is kept in Blu AOS's settings, for this page, and also in the vault as `account:directory` for
    `blu-reach`, which takes orders from the admin's accounts only.

**People** (Siam, 7 Nov 2026) are the ones Blu may write to when the admin tells it to: a name, a mail address, a
WhatsApp number. They are kept with "who is who" (settings, and the directory for `blu-reach`, which turns a name the
admin says into that person's address); Blu itself only ever learns their names.

Blu's Google account (for Google Meet) is the same account as its Gmail unless another address is typed for Google
(Siam, 7 Nov): its address is then Blu's Gmail address, and only its Google password is typed here.

WhatsApp has no secret here: Blu's number is linked as a device, by its QR code, in WhatsApp Web, which the shell
keeps open in a profile of its own (bluaos/whatsapppage.py). Its state shows here, with the button that shows its QR
code; removing WhatsApp here unlinks it there too.
Every change needs the vault set up and unlocked (the Security app); with it locked, nothing is changed.
"""

import json
import re

from bluaos import bluvault, settings

SETTING = "accounts"
REACH = "blu-reach"                 # Blu's messenger account: reads the admin's mail and messages
SHELL = bluvault.SHELL_ACCOUNT      # the shell's own: its Browser signs Blu in
DIRECTORY = "account:directory"
MIN_PASSPHRASE = 10
MAX_PEOPLE = 200

KINDS = {
    "email": re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}$"),
    "phone": re.compile(r"^\+[1-9][0-9]{7,14}$"),
    "username": re.compile(r"^@?[A-Za-z0-9_]{3,32}$"),
    "digits": re.compile(r"^[0-9]{5,24}$"),
    "text": re.compile(r"^[^\x00-\x1f]{1,120}$"),
    "secret": re.compile(r"^[^\x00-\x1f]{4,400}$"),
}

# Each service: Blu's own fields, its secrets (vault, with their reader), and how the admin is known there.
SERVICES = {
    "gmail": {"blu": {"address": "email"}, "secrets": {"app_password": REACH}, "admin": "email"},
    "whatsapp": {"blu": {"number": "phone"}, "secrets": {}, "admin": "phone"},
    "telegram": {"blu": {"bot": "username"}, "secrets": {"token": REACH}, "admin": "username"},
    "discord": {"blu": {"bot": "text"}, "secrets": {"token": REACH}, "admin": "digits"},
    "facebook": {"blu": {"address": "email"}, "secrets": {"password": SHELL}, "admin": "text"},
    "google": {"blu": {"address": "email"}, "secrets": {"password": SHELL}, "admin": None},
}
ORDER = tuple(SERVICES)


def secret_name(service: str, field: str) -> str:
    return f"account:{service}:{field}"


def _fail(code: str) -> dict:
    return {"ok": False, "error": code}


class AccountsService:
    def __init__(self, vault=None, store=None):
        self._ask = vault or bluvault.ask                 # (request) -> reply
        self._get = (store or settings).get
        self._put = (store or settings).put
        self._whatsapp = None                             # the shell's WhatsApp Web: (state(), link(), forget())

    def use_google_sign_in(self, open_sign_in) -> None:
        """The shell's way to show Google's sign-in in Blu's own Chrome (bluaos/chrome.py), for the admin to sign Blu
        in by hand once: Google asks a person, not a script, on a new device."""
        self._google_sign_in = open_sign_in

    def sign_in_google(self) -> dict:
        if getattr(self, "_google_sign_in", None) is None:
            return _fail("no_chrome")
        return self._google_sign_in()

    def use_whatsapp(self, state, link, forget) -> None:
        """The shell's WhatsApp Web (bluaos/whatsapppage.py): its state, showing its QR code, and unlinking it."""
        self._whatsapp = (state, link, forget)

    def whatsapp_numbers(self) -> tuple[str, str]:
        """(Blu's WhatsApp number, the admin's) as set here; "" for one not set."""
        kept = self._kept()
        return (str(kept["blu"].get("whatsapp", {}).get("number", "")), str(kept["admin"].get("whatsapp", "")))

    def link_whatsapp(self) -> dict:
        blu, admin = self.whatsapp_numbers()
        if not blu or not admin:
            return _fail("whatsapp_numbers")
        if self._whatsapp is None:
            return _fail("unavailable")
        return self._whatsapp[1]()

    # --- reading -------------------------------------------------------------------------------------------------

    def _kept(self) -> dict:
        kept = self._get(SETTING, {}) or {}
        return {"admin": dict(kept.get("admin") or {}), "blu": {k: dict(v) for k, v in (kept.get("blu") or {}).items()},
                "people": [dict(p) for p in (kept.get("people") or []) if isinstance(p, dict)]}

    def google_address(self) -> str:
        """Blu's Google account's address: the one typed for Google, else its Gmail's (the same account)."""
        blu = self._kept()["blu"]
        return str((blu.get("google") or {}).get("address", "") or (blu.get("gmail") or {}).get("address", ""))

    def vault_state(self) -> tuple[str, set[str]]:
        reply = self._ask({"op": "status"})
        if not reply.get("ok"):
            return "none", set()
        if not reply.get("set_up"):
            return "not-set-up", set()
        if not reply.get("unlocked"):
            return "locked", set(reply.get("names") or [])
        return "unlocked", set(reply.get("names") or [])

    def snapshot(self) -> dict:
        kept = self._kept()
        vault, names = self.vault_state()
        services = []
        for service in ORDER:
            spec = SERVICES[service]
            mine = kept["blu"].get(service, {})
            services.append({
                "id": service,
                "blu": {field: mine.get(field, "") for field in spec["blu"]},
                "kinds": dict(spec["blu"]),
                "secrets": {field: secret_name(service, field) in names for field in spec["secrets"]},
                "admin": kept["admin"].get(service, "") if spec["admin"] else None,
                "admin_kind": spec["admin"],
                "set": bool(any(mine.values()) or any(secret_name(service, f) in names for f in spec["secrets"])),
            })
            if service == "whatsapp" and self._whatsapp is not None:
                services[-1]["link"] = self._whatsapp[0]()
        for service in services:
            if service["id"] == "google" and not service["blu"].get("address"):
                service["from_gmail"] = kept["blu"].get("gmail", {}).get("address", "")
            if service["id"] == "google":
                service["sign_in"] = getattr(self, "_google_sign_in", None) is not None
        return {"ok": True, "vault": vault, "admin_name": kept["admin"].get("name", ""), "services": services,
                "people": kept["people"]}

    def for_blu(self) -> dict:
        """What Blu is told over the link: which accounts are there, never an address or a secret."""
        snap = self.snapshot()
        services = {s["id"]: {"blu": s["set"], "admin": bool(s["admin"])} for s in snap["services"]}
        google = next(s for s in snap["services"] if s["id"] == "google")
        # Meet needs the Google password and an address (its own, or Blu's Gmail's: the same account).
        services["google"]["blu"] = bool(google["secrets"].get("password") and self.google_address())
        return {"type": "accounts", "admin_name": snap["admin_name"], "services": services,
                "google_from_gmail": bool(google.get("from_gmail")), "people": len(snap["people"])}

    def set_up_vault(self, passphrase: str, confirm: str) -> dict:
        """Blu's vault, set up here when it is not yet (the setup wizard's Accounts step): its own passphrase, typed
        twice, never kept by the shell. The Security app does the same."""
        passphrase, confirm = str(passphrase or ""), str(confirm or "")
        if len(passphrase) < MIN_PASSPHRASE:
            return _fail("passphrase_short")
        if passphrase != confirm:
            return _fail("passphrase_mismatch")
        state, _ = self.vault_state()
        if state == "none":
            return _fail("no_vault")
        if state != "not-set-up":
            return _fail("vault_set_up_already")
        reply = self._ask({"op": "setup", "passphrase": passphrase})
        if not reply.get("ok"):
            return _fail("vault_refused")
        reply = self._ask({"op": "unlock", "passphrase": passphrase})
        return {"ok": True} if reply.get("ok") else _fail("vault_refused")

    # --- changing ------------------------------------------------------------------------------------------------

    def _unlocked(self) -> dict | None:
        state, _ = self.vault_state()
        if state != "unlocked":
            return _fail({"none": "no_vault", "not-set-up": "vault_not_set_up", "locked": "vault_locked"}[state])
        return None

    def save(self, service: str, values: dict) -> dict:
        """Blu's own account on one service, and the admin's address there. A secret left empty is left as it was."""
        if service not in SERVICES or not isinstance(values, dict):
            return _fail("unknown_service")
        refused = self._unlocked()
        if refused:
            return refused
        spec = SERVICES[service]
        mine, secrets = {}, {}
        for field, kind in spec["blu"].items():
            value = str(values.get(field, "") or "").strip()
            if value and not KINDS[kind].match(value):
                return _fail(f"bad_{kind}")
            mine[field] = value.lstrip("@") if kind == "username" else value
        for field in spec["secrets"]:
            value = str(values.get(field, "") or "")
            if value and not KINDS["secret"].match(value):
                return _fail("bad_secret")
            if value:
                secrets[field] = value
        admin = None
        if spec["admin"]:
            admin = str(values.get("admin", "") or "").strip()
            if admin and not KINDS[spec["admin"]].match(admin):
                return _fail(f"bad_admin_{spec['admin']}")
            if spec["admin"] == "username":
                admin = admin.lstrip("@")
        for field, value in secrets.items():
            reply = self._ask({"op": "put", "name": secret_name(service, field), "value": value,
                               "reader": spec["secrets"][field]})
            if not reply.get("ok"):
                return _fail("vault_refused")
        kept = self._kept()
        kept["blu"][service] = mine
        if admin is not None:
            kept["admin"][service] = admin
        return self._keep(kept)

    def save_admin(self, name: str) -> dict:
        name = " ".join(str(name or "").split())
        if name and not KINDS["text"].match(name):
            return _fail("bad_text")
        refused = self._unlocked()
        if refused:
            return refused
        kept = self._kept()
        kept["admin"]["name"] = name
        return self._keep(kept)

    def save_people(self, people) -> dict:
        """The people Blu may write to: [{"name", "email", "whatsapp"}], the whole list each time. Each needs a name and
        a mail address or a WhatsApp number; names are not repeated."""
        if not isinstance(people, list) or len(people) > MAX_PEOPLE:
            return _fail("bad_people")
        clean, names = [], set()
        for person in people:
            if not isinstance(person, dict):
                return _fail("bad_people")
            name = " ".join(str(person.get("name", "") or "").split())
            email = str(person.get("email", "") or "").strip()
            whatsapp = str(person.get("whatsapp", "") or "").replace(" ", "").strip()
            if not name and not email and not whatsapp:
                continue                                  # an empty row
            if not name or not KINDS["text"].match(name):
                return _fail("person_name")
            if name.lower() in names:
                return _fail("person_twice")
            if email and not KINDS["email"].match(email):
                return _fail("bad_email")
            if whatsapp and not KINDS["phone"].match(whatsapp):
                return _fail("bad_phone")
            if not email and not whatsapp:
                return _fail("person_no_address")
            names.add(name.lower())
            clean.append({"name": name, "email": email, "whatsapp": whatsapp})
        refused = self._unlocked()
        if refused:
            return refused
        kept = self._kept()
        kept["people"] = clean
        return self._keep(kept)

    def remove(self, service: str) -> dict:
        """Blu's account on this service forgotten: its secrets out of the vault, its addresses out of settings."""
        if service not in SERVICES:
            return _fail("unknown_service")
        refused = self._unlocked()
        if refused:
            return refused
        for field in SERVICES[service]["secrets"]:
            self._ask({"op": "remove", "name": secret_name(service, field)})
        kept = self._kept()
        kept["blu"].pop(service, None)
        kept["admin"].pop(service, None)
        done = self._keep(kept)
        if done.get("ok") and service == "whatsapp" and self._whatsapp is not None:
            self._whatsapp[2]()                           # Blu's number unlinked from this machine
        return done

    def _keep(self, kept: dict) -> dict:
        if not self._put(SETTING, kept):
            return _fail("not_saved")
        directory = {"admin": kept["admin"], "blu": kept["blu"], "people": kept.get("people", [])}
        reply = self._ask({"op": "put", "name": DIRECTORY, "value": json.dumps(directory, ensure_ascii=False),
                           "reader": REACH})
        if not reply.get("ok"):
            return _fail("vault_refused")
        return {"ok": True}

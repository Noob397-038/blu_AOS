"""Browser: the rules, with no web view in them.

`BrowserService` holds everything the Browser decides, over two small interfaces the real
system will implement (`PolicySource`, `VaultSource`). The web content itself is shown by
`bluaos.shell.browser_surface`, which asks this module before it does anything that matters.
The rules worth stating:

  * only http and https pages are browsed; anything else (file:, javascript:, data:, ...) and
    anything the organisation's policy blocks is refused with a reason the user can read;
  * a site is never given the camera, microphone or location without the user having been
    asked. A stored "always allow" is the user's own earlier answer, is listed and can be
    revoked, and is not honoured while Blu is driving the browser;
  * the password store is write-only to everyone: values go in, and the only thing that
    ever takes one out is `fill_login`, which hands it straight to the page it belongs to
    (same site, https) and returns nothing but whether it was done. Not the screen, not Blu;
  * a private window leaves no history, no remembered permissions, no cookies;
  * while Blu drives, the mode is visible and the user can take over at any moment.
"""

import json
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Protocol
from urllib.parse import quote, urlsplit

from bluaos import settings

HOME_URL = "https://duckduckgo.com/"
SEARCH_URL = "https://duckduckgo.com/?q={}"
FEATURES = ("camera", "microphone", "location")
CLEAR_KINDS = ("history", "cookies", "cache", "permissions", "downloads")
HISTORY_LIMIT = 2000
URL_LIMIT = 4096

_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:")
_HOST_PORT = re.compile(r"^[^\s/:@]+:\d+(/|\?|#|$)")


@dataclass(frozen=True)
class BlockRule:
    host: str      # this host and everything under it
    reason: str    # a code: the page words it as browser.blocked.<reason>


@dataclass(frozen=True)
class Login:
    origin: str
    username: str


class PolicySource(Protocol):
    """What the organisation's policy engine implements."""

    def rules(self) -> list[BlockRule]: ...


class VaultSource(Protocol):
    """Where saved logins really live (the system keyring). `reveal` is for `fill_login` alone."""

    def entries(self) -> list[Login]: ...
    def store(self, origin: str, username: str, password: str) -> None: ...
    def forget(self, origin: str, username: str) -> None: ...
    def reveal(self, origin: str, username: str) -> str | None: ...


class NoPolicy:
    """No organisation policy is set on this machine: nothing is blocked by one."""

    def rules(self) -> list[BlockRule]:
        return []


class MemoryVault:
    """Saved logins kept in memory: they work until the shell stops, and are written nowhere.
    (The system keyring is what belongs behind `VaultSource`; there is none on this machine yet.)"""

    def __init__(self):
        self._items: dict[tuple[str, str], str] = {}

    def entries(self) -> list[Login]:
        return [Login(origin, username) for origin, username in sorted(self._items)]

    def store(self, origin: str, username: str, password: str) -> None:
        self._items[(origin, username)] = password

    def forget(self, origin: str, username: str) -> None:
        self._items.pop((origin, username), None)

    def reveal(self, origin: str, username: str) -> str | None:
        return self._items.get((origin, username))


def _fail(code: str) -> dict:
    return {"ok": False, "error": code}


# --- addresses --------------------------------------------------------------

def normalize_input(text: str) -> str:
    """What the address bar was given, as a URL: an address stays one, anything else is a search.
    Schemes other than http(s) are returned as typed so the policy can refuse them out loud."""
    text = (text or "").strip()
    if not text:
        return ""
    if _SCHEME.match(text) and not _HOST_PORT.match(text):
        return text
    if " " not in text and ("." in text or text.split("/")[0].split(":")[0] == "localhost" or _HOST_PORT.match(text)):
        bare = text.split("/")[0].split(":")[0]
        local = bare == "localhost" or re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", bare) is not None
        return ("http://" if local else "https://") + text
    return SEARCH_URL.format(quote(text, safe=""))


def _host(url: str) -> str | None:
    """The host Chromium will contact, lower-case ASCII, or None if the URL is not one we can
    judge. Anything where Python and Chromium could disagree about the host is refused."""
    if len(url) > URL_LIMIT or any(ord(c) <= 0x20 or c in "\\" for c in url):
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
        _ = parts.port
    except ValueError:
        return None
    if not host or "@" in parts.netloc or "%" in host:
        return None
    try:
        return host.rstrip(".").encode("idna").decode("ascii").lower()
    except UnicodeError:
        return None


def origin_of(url: str) -> str:
    """scheme://host[:port] of an http(s) URL; "" for anything else."""
    host = _host(url)
    scheme = urlsplit(url).scheme.lower() if host else ""
    if scheme not in ("http", "https"):
        return ""
    port = urlsplit(url).port
    shown = f"[{host}]" if ":" in host else host
    return f"{scheme}://{shown}" + (f":{port}" if port and port != (443 if scheme == "https" else 80) else "")


def is_secure(origin: str) -> bool:
    return origin.startswith("https://") or urlsplit(origin).hostname in ("localhost", "127.0.0.1", "::1")


def check(url: str, rules: list[BlockRule]) -> dict | None:
    """None if the page may be shown; otherwise {code, host, url}."""
    if url in ("", "about:blank"):
        return None
    found = _SCHEME.match(url)
    scheme = found.group()[:-1].lower() if found else ""
    if scheme not in ("http", "https"):
        return {"code": "scheme", "host": "", "url": url}
    host = _host(url)
    if host is None:
        return {"code": "invalid", "host": "", "url": url}
    for rule in rules:
        blocked = rule.host.lower().rstrip(".")
        if host == blocked or host.endswith("." + blocked):
            return {"code": rule.reason, "host": host, "url": url}
    return None


# --- the service -----------------------------------------------------------

class BrowserService:
    def __init__(self, policy: PolicySource, vault: VaultSource):
        self._policy = policy
        self._vault = vault
        self._agent: dict | None = None   # {"task": str} while Blu drives

    # --- storage: one small JSON file next to settings.json ------------------

    @staticmethod
    def _path() -> Path:
        return settings.path().with_name("browser.json")

    def _load(self) -> dict:
        try:
            data = json.loads(self._path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self, data: dict) -> None:
        target = self._path()
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            scratch = target.with_suffix(".tmp")
            scratch.write_text(json.dumps(data), encoding="utf-8")
            os.replace(scratch, target)
        except OSError:
            pass  # best effort, like settings: the browser carries on

    def _list(self, key: str) -> list[dict]:
        value = self._load().get(key, [])
        return value if isinstance(value, list) else []

    def _put(self, key: str, value) -> None:
        data = self._load()
        data[key] = value
        self._save(data)

    # --- addresses and policy ------------------------------------------------

    def resolve(self, text: str) -> str:
        return normalize_input(text)

    def check(self, url: str) -> dict | None:
        return check(url, list(self._policy.rules()))

    # --- bookmarks -------------------------------------------------------------

    def bookmarks(self) -> list[dict]:
        return self._list("bookmarks")

    def bookmark_for(self, url: str) -> dict | None:
        return next((b for b in self.bookmarks() if b["url"] == url), None)

    def add_bookmark(self, url: str, title: str) -> dict:
        if not origin_of(url):
            return _fail("invalid_url")
        if self.bookmark_for(url):
            return {"ok": True}
        entry = {"id": uuid.uuid4().hex[:12], "url": url, "title": (title or url)[:200],
                 "added": datetime.now(timezone.utc).isoformat()}
        self._put("bookmarks", [*self.bookmarks(), entry])
        return {"ok": True, "id": entry["id"]}

    def remove_bookmark(self, bookmark_id: str) -> dict:
        kept = [b for b in self.bookmarks() if b["id"] != bookmark_id]
        if len(kept) == len(self.bookmarks()):
            return _fail("not_found")
        self._put("bookmarks", kept)
        return {"ok": True}

    # --- history ----------------------------------------------------------------

    def record_visit(self, url: str, title: str, *, private: bool, by: str = "user") -> None:
        if private or not origin_of(url):
            return
        history = self._list("history")
        now = datetime.now(timezone.utc).isoformat()
        if history and history[-1]["url"] == url:      # a reload or a late title, not a new visit
            history[-1].update(title=title or history[-1]["title"], visited=now)
        else:
            history.append({"id": uuid.uuid4().hex[:12], "url": url, "title": title or url,
                            "visited": now, "by": by})
        self._put("history", history[-HISTORY_LIMIT:])

    def history(self, query: str = "") -> list[dict]:
        needle = query.strip().casefold()
        rows = [h for h in self._list("history") if not needle or needle in f"{h['title']} {h['url']}".casefold()]
        return list(reversed(rows))

    def remove_history(self, entry_id: str) -> dict:
        kept = [h for h in self._list("history") if h["id"] != entry_id]
        if len(kept) == len(self._list("history")):
            return _fail("not_found")
        self._put("history", kept)
        return {"ok": True}

    # --- site permissions ---------------------------------------------------------

    def decide(self, origin: str, features: tuple[str, ...]) -> str:
        """"allow", "deny" or "ask" for a site wanting these features. Nothing is ever "allow"
        unless the user said so for this site and Blu is not driving; the default is "ask"."""
        stored = self._load().get("permissions", {}).get(origin, {})
        answers = [stored.get(f) for f in features]
        if "deny" in answers:
            return "deny"
        if all(a == "allow" for a in answers) and self._agent is None:
            return "allow"
        return "ask"

    def remember(self, origin: str, features: tuple[str, ...], allow: bool) -> None:
        data = self._load()
        sites = data.setdefault("permissions", {})
        for feature in features:
            if feature in FEATURES:
                sites.setdefault(origin, {})[feature] = "allow" if allow else "deny"
        self._save(data)

    def site_permissions(self) -> list[dict]:
        return [{"origin": origin, "feature": feature, "decision": decision}
                for origin, features in sorted(self._load().get("permissions", {}).items())
                for feature, decision in sorted(features.items())]

    def reset_permission(self, origin: str, feature: str) -> dict:
        data = self._load()
        sites = data.get("permissions", {})
        if feature not in sites.get(origin, {}):
            return _fail("not_found")
        del sites[origin][feature]
        if not sites[origin]:
            del sites[origin]
        self._save(data)
        return {"ok": True}

    # --- saved logins: write-only -------------------------------------------------

    def logins(self) -> list[dict]:
        return [{"origin": e.origin, "username": e.username} for e in self._vault.entries()]

    def save_login(self, url: str, username: str, password: str) -> dict:
        origin = origin_of(url)
        if not origin:
            return _fail("invalid_url")
        if not is_secure(origin):
            return _fail("insecure")
        if not username.strip() or not password:
            return _fail("empty")
        self._vault.store(origin, username.strip(), password)
        return {"ok": True}

    def forget_login(self, origin: str, username: str) -> dict:
        if not any(e.origin == origin and e.username == username for e in self._vault.entries()):
            return _fail("not_found")
        self._vault.forget(origin, username)
        return {"ok": True}

    def fill_login(self, url: str, sink: Callable[[str, str], bool]) -> dict:
        """Give the saved login for the page at `url` to `sink` (which puts it in that page) and
        report only whether that happened. The password is never part of what is returned."""
        origin = origin_of(url)
        if not origin:
            return _fail("wrong_site")
        if not is_secure(origin):
            return _fail("insecure")
        entry = next((e for e in self._vault.entries() if e.origin == origin), None)
        if entry is None:
            return _fail("no_login")
        secret = self._vault.reveal(entry.origin, entry.username)
        if secret is None:
            return _fail("no_login")
        try:
            done = sink(entry.username, secret)
        finally:
            del secret
        return {"ok": True} if done else _fail("fill_failed")

    # --- agent mode (the agent side is a stub; the mode is not) -----------------------

    def agent_start(self, task: str) -> dict:
        if self._agent is not None:
            return _fail("agent_busy")
        self._agent = {"task": (task or "").strip()[:200]}
        return {"ok": True}

    def agent_state(self) -> dict | None:
        return dict(self._agent) if self._agent else None

    def agent_driving(self) -> bool:
        return self._agent is not None

    def take_over(self) -> dict:
        """The user takes the browser back. From here every agent action is refused."""
        if self._agent is None:
            return _fail("not_driving")
        self._agent = None
        return {"ok": True}

    # --- clearing -----------------------------------------------------------------

    def clear(self, kinds: list[str]) -> dict:
        """Clear what the service itself keeps. (Cookies and cache are the surface's.)"""
        if not isinstance(kinds, list) or not kinds or any(k not in CLEAR_KINDS for k in kinds):
            return _fail("invalid_kind")
        data = self._load()
        if "history" in kinds:
            data["history"] = []
        if "permissions" in kinds:
            data["permissions"] = {}
        self._save(data)
        return {"ok": True, "cleared": list(kinds)}

    def web_generation(self) -> int:
        value = self._load().get("web_generation", 0)
        return value if isinstance(value, int) else 0

    def next_web_generation(self) -> int:
        """Site data lives in a numbered folder; clearing it moves to the next, empty, one."""
        value = self.web_generation() + 1
        self._put("web_generation", value)
        return value

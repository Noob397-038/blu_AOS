"""Blu in an online meeting: the fixed steps the Browser's Agent mode does on a meeting page (Google Meet).

Joined "the human way" (DECISIONS, 30 Oct): Blu's own browser profile (Agent mode), the camera and the microphone off,
asking to join; once admitted, one line in the meeting's chat saying Blu is recording. Later, when Blu is called by
name, its hand is raised (Meet's own button) and lowered; and it leaves. Nothing else: each step is one small fixed
script that presses a button the page names (its aria-label), never anything Blu wrote. The one line of chat is fixed
too: the shell posts no other text.

The page is found by what its controls are called (Meet's English labels; Blu's account is set to English). What a
step could not find is said back (`missing`), so a page that changed shows at once.

Blu joins with its own Google account (Settings › Accounts; its password in Blu's vault, read by the shell's account
only). When the link leads to Google's sign-in instead of the meeting, Blu signs in there: its address, Next, its
password, Next, at most twice; a page asking for more (a code sent to a phone, "verify it's you") stops it, and the
admin is told to sign Blu in once by hand (`needs_you`). The password goes only into that page's password box. Meet's
and Google's real pages need Blu's own account, which Siam is to make: the steps are proved on pages that stand in for
them (tests/data/meet-test/, tests/data/google-signin/).
"""

import json
import re

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

CHAT_LINE = {"en": "Blu (OceanBlu's assistant) is recording this meeting.",
             "bn": "Blu (OceanBlu-এর সহকারী) এই মিটিং রেকর্ড করছে।"}
ADMIT_MS = 2000             # how often it looks whether it has been let in
ADMIT_TRIES = 300           # for ten minutes
SIGNIN_MS = 3000            # Google's sign-in: how long each page is given
SIGNIN_TRIES = 2            # times the password is typed, at most (never a lockout)
MEET = re.compile(r"^https://meet\.google\.com/[a-z]{3}-[a-z]{4}-[a-z]{3}(\?.*)?$")

# The labels each step looks for (lower case; the first that is there is pressed).
LABELS = {
    "camera_off": ["turn off camera"],
    "microphone_off": ["turn off microphone"],
    "join": ["ask to join", "join now"],
    "in_call": ["leave call"],
    "chat_open": ["chat with everyone", "open chat"],
    "chat_box": ["send a message"],
    "raise_hand": ["raise hand"],
    "lower_hand": ["lower hand"],
    "leave": ["leave call"],
}

_FIND = """
const find = (names, tags) => {
  for (const name of names) {
    for (const node of document.querySelectorAll(tags || "button, [role=button]")) {
      const label = (node.getAttribute("aria-label") || node.textContent || "").trim().toLowerCase();
      if (label.startsWith(name) && node.getClientRects().length) return node;      // only what is on the page now
    }
  }
  return null;
};
"""


def _press(steps: list[str]) -> str:
    """A script pressing each named button that is there, in order; it says what it did and what it did not find."""
    body = "".join(f"""
  {{ const node = find({json.dumps(LABELS[step])}); if (node) {{ node.click(); did.push("{step}"); }} else missing.push("{step}"); }}"""
                   for step in steps)
    return f"(() => {{ {_FIND} const did = [], missing = [];{body}\n  return JSON.stringify({{did, missing}}); }})()"


_WHERE = """(() => {
  const shown = (node) => !!node && node.getClientRects().length > 0;
  const email = document.querySelector("input[type=email]"), password = document.querySelector("input[type=password]");
  const challenge = /verify it.s you|2-step verification|enter the code|check your phone|couldn.t sign you in/i
    .test(document.body ? document.body.innerText : "");
  return JSON.stringify({host: location.hostname, email: shown(email), password: shown(password), challenge});
})()"""


def _fill_next(selector: str, value: str) -> str:
    """Type `value` into the sign-in page's box and press its Next."""
    return f"""(() => {{ const box = document.querySelector({json.dumps(selector)});
  if (!box) return JSON.stringify({{did: [], missing: ["box"]}});
  box.focus(); box.value = {json.dumps(value)};
  box.dispatchEvent(new InputEvent("input", {{bubbles: true}}));
  const next = [...document.querySelectorAll("button, [role=button]")]
    .find((b) => /^next$/i.test((b.textContent || "").trim()) && b.getClientRects().length);
  if (!next) return JSON.stringify({{did: ["typed"], missing: ["next"]}});
  next.click(); return JSON.stringify({{did: ["typed", "next"], missing: []}}); }})()"""


def script(step: str, text: str = "") -> str:
    """The script for one step."""
    if step == "where":
        return _WHERE
    if step == "sign-in-email":
        return _fill_next("input[type=email]", text)
    if step == "sign-in-password":
        return _fill_next("input[type=password]", text)
    if step == "prepare":
        return _press(["camera_off", "microphone_off"])
    if step == "join":
        return _press(["join"])
    if step == "admitted":
        return (f"(() => {{ {_FIND} const there = !!find({json.dumps(LABELS['in_call'])});"
                " return JSON.stringify({did: there ? ['in_call'] : [], missing: there ? [] : ['in_call']}); })()")
    if step == "chat":
        return f"""(() => {{ {_FIND} const did = [], missing = [];
  let box = find({json.dumps(LABELS["chat_box"])}, "textarea, input, [contenteditable=true]");
  if (!box) {{ const open = find({json.dumps(LABELS["chat_open"])}); if (open) {{ open.click(); did.push("chat_open"); }}
             box = find({json.dumps(LABELS["chat_box"])}, "textarea, input, [contenteditable=true]"); }}
  if (!box) {{ missing.push("chat_box"); return JSON.stringify({{did, missing}}); }}
  box.focus();
  if ("value" in box) box.value = {json.dumps(text)}; else box.textContent = {json.dumps(text)};
  box.dispatchEvent(new InputEvent("input", {{bubbles: true}}));
  const send = find({json.dumps(LABELS["chat_box"])});
  if (send) {{ send.click(); did.push("chat"); }} else missing.push("chat_send");
  return JSON.stringify({{did, missing}}); }})()"""
    if step in ("raise-hand", "lower-hand", "leave"):
        return _press([step.replace("-", "_")])
    raise ValueError(step)


def is_meeting_link(url: str) -> bool:
    return bool(MEET.match(url or ""))


class MeetDriver(QObject):
    """Joins one online meeting in Agent mode and does Blu's steps there. `run` runs a script on the agent's tab and
    hands its result (a JSON text, or None) to a callback; `open` opens the link in the agent's tab."""

    said = pyqtSignal(str, object)       # a step was done: its name and what the page said ({"did", "missing"})

    needs_you = pyqtSignal(str)          # Blu could not sign in by itself ("no_account", "challenge", "refused")
    # What really happened, for Blu to say (it never says it is in before "in"): "waiting" (asked to join), "in"
    # (let in), "failed" (with why: not let in in time), "left".
    joined = pyqtSignal(str, str)

    def __init__(self, open_link, run, parent: QObject | None = None, credentials=None):
        super().__init__(parent)
        self._open = open_link
        self._run = run
        self._credentials = credentials or (lambda: ("", ""))     # () -> (Blu's Google address, its password)
        self._typed = 0
        self.link = ""
        self.language = "en"
        self.stage = "idle"              # idle, opening, waiting, in, left
        self._tries = 0
        self._admit = QTimer(self)
        self._admit.setInterval(ADMIT_MS)
        self._admit.timeout.connect(self._look)
        self.log: list[tuple[str, dict]] = []

    def join(self, link: str, language: str = "en") -> dict:
        if not is_meeting_link(link):
            return {"ok": False, "error": "not_a_meeting"}
        self.link, self.language = link, language if language in CHAT_LINE else "en"
        opened = self._open(link)
        if not opened.get("ok"):
            return opened
        self.stage = "opening"
        self._tries = 0
        self._typed = 0
        QTimer.singleShot(ADMIT_MS, self._prepare)
        return {"ok": True}

    def _do(self, step: str, then=None, text: str = "") -> None:
        def done(result) -> None:
            try:
                said = json.loads(result) if isinstance(result, str) else {}
            except ValueError:
                said = {}
            said = said if isinstance(said, dict) else {}
            self.log.append((step, said))
            self.said.emit(step, said)
            if then is not None:
                then(said)
        self._run(script(step, text), done)

    def _prepare(self) -> None:
        """The page is there: Google's sign-in first, if that is where the link went; then the meeting's own steps."""
        if self.stage != "opening":
            return
        self._do("where", self._signed_in_or_not)

    def _signed_in_or_not(self, page: dict) -> None:
        if self.stage != "opening":
            return
        if not (page.get("email") or page.get("password")):
            self._do("prepare", lambda _said: self._do("join", self._asked))
            return
        if page.get("challenge"):
            self._stuck("challenge")
            return
        address, password = self._credentials()
        if not address or not password:
            self._stuck("no_account")
            return
        if page.get("email"):
            self._do("sign-in-email", lambda _said: QTimer.singleShot(SIGNIN_MS, self._prepare), text=address)
        elif self._typed >= SIGNIN_TRIES:
            self._stuck("refused")                       # the password was not taken: never tried again and again
        else:
            self._typed += 1
            self._do("sign-in-password", lambda _said: QTimer.singleShot(SIGNIN_MS, self._prepare), text=password)

    def _stuck(self, why: str) -> None:
        self.stage = "idle"
        self.needs_you.emit(why)
        self.joined.emit("needs-you", why)

    def _asked(self, said: dict) -> None:
        if "join" not in said.get("did", []):
            self.stage = "idle"
            self.joined.emit("failed", "the meeting page had no join button (" +
                             ", ".join(said.get("missing", [])[:3]) + ")")
            return
        self.stage = "waiting"
        self.joined.emit("waiting", "")
        self._admit.start()

    def _look(self) -> None:
        self._tries += 1
        if self._tries > ADMIT_TRIES or self.stage != "waiting":
            self._admit.stop()
            if self.stage == "waiting":
                self.stage = "idle"
                self.joined.emit("failed", "no one let Blu in within ten minutes")
            return
        self._do("admitted", self._admitted)

    def _admitted(self, said: dict) -> None:
        if "in_call" in said.get("did", []) and self.stage == "waiting":
            self._admit.stop()
            self.stage = "in"
            self.joined.emit("in", "")
            self._do("chat", text=CHAT_LINE[self.language])

    def act(self, action: str, text: str = "") -> dict:
        """One of Blu's steps (`browser` on the link). The chat takes only the fixed line."""
        if action == "join":
            return self.join(text or self.link, self.language)
        if self.stage == "idle":
            return {"ok": False, "error": "not_in_a_meeting"}
        if action in ("raise-hand", "lower-hand"):
            self._do(action)
        elif action == "chat":
            if text not in CHAT_LINE.values():
                return {"ok": False, "error": "not_allowed"}
            self._do("chat", text=text)
        elif action == "leave":
            self._admit.stop()
            self._do("leave")
            self.stage = "left"
            self.joined.emit("left", "")
        else:
            return {"ok": False, "error": "unknown"}
        return {"ok": True}

    def stop(self) -> None:
        self._admit.stop()
        self.stage = "idle"

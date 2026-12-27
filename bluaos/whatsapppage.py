"""Blu's WhatsApp: Blu's own number, linked once as a device (its QR code scanned with the phone that has the number),
in WhatsApp Web, which the shell keeps open in a browser profile of its own (bluaos/shell/whatsapp_web.py). WhatsApp
has no API for a number like this, so the shell is the hands of Blu's messenger there (blu-theAGENT `blu/reach`,
docs/LINK.md "The messenger's socket"):

  - it opens the chat with the admin's number (Settings › Accounts) and no other chat, ever;
  - every LOOK_MS it reads the incoming messages there and hands the new ones to the messenger (`whatsapp-in`), which
    takes them only from the admin's number and does with them what it does with the admin's mail: the gate's text
    rules, a passcode out into the vault, then Blu;
  - it asks the messenger for Blu's answers (`whatsapp-out`), types each one into the admin's chat, presses Send, and
    says it was sent (`whatsapp-sent`).

Nothing else of WhatsApp is read: not the chat list, not another chat, not a group. What was in the admin's chat
before Blu's number was linked is never handed over: the first look only marks where "new" starts. Each step is a
small fixed script (as bluaos/meetpage.py's for Meet) that finds WhatsApp Web's parts by their roles and labels; what
it could not find is said back, so a page that changed shows at once. WhatsApp's real page needs Blu's own number,
which Siam is to give it: the steps are proved on a page that stands in for it (tests/data/whatsapp-test/).
"""

import json
import os
import re
import socket
import urllib.parse

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

WEB = "https://web.whatsapp.com/"
HOST = "web.whatsapp.com"
LOOK_MS = 8000              # how often the admin's chat is read, and Blu's answers asked for
REOPEN_MS = 60000           # the admin's chat is opened again at most this often, when it is not the one open
SEND_MS = 600               # between typing an answer and pressing Send
KEEP_SEEN = 300             # the ids already handed over (or there before), kept to know what is new
REACH_PATH = "/run/blu/reach.sock"
REACH_TIMEOUT_S = 3.0
STATES = ("off", "starting", "needs_link", "elsewhere", "linked", "reading")


def digits(number: str) -> str:
    return re.sub(r"[^0-9]", "", str(number or ""))


def chat_url(number: str, base: str = WEB) -> str:
    """The admin's chat, opened by their number (WhatsApp's own "click to chat" address)."""
    return base.rstrip("/") + "/send?" + urllib.parse.urlencode({"phone": digits(number)})


def reach_path() -> str:
    return os.environ.get("BLUAOS_BLU_REACH") or REACH_PATH


def ask_reach(request: dict, path: str | None = None, timeout: float = REACH_TIMEOUT_S) -> dict:
    """One request to Blu's messenger, one reply. {"ok": False, "error": "no_messenger"} when it is not there."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(timeout)
            conn.connect(path or reach_path())
            conn.sendall((json.dumps(request, ensure_ascii=False) + "\n").encode("utf-8"))
            reply = b""
            while not reply.endswith(b"\n"):
                part = conn.recv(65536)
                if not part:
                    break
                reply += part
    except OSError:
        return {"ok": False, "error": "no_messenger"}
    try:
        answer = json.loads(reply)
    except ValueError:
        return {"ok": False, "error": "bad_reply"}
    return answer if isinstance(answer, dict) else {"ok": False, "error": "bad_reply"}


# --- the steps ---------------------------------------------------------------------------------------------------

# Where the page is, and what is in the open chat. A message's id is WhatsApp's own (data-id): "false_…" is one that
# came in, "true_…" one Blu's number sent. In a chat with a phone number its id carries that number ("…@c.us").
_LOOK = """(() => {
  const shown = (n) => !!n && n.getClientRects().length > 0;
  const text = document.body ? document.body.innerText : "";
  const qr = shown(document.querySelector("canvas[aria-label*='QR' i], [data-ref] canvas"))
    || /scan (the|this) qr code|link with phone number/i.test(text);
  const elsewhere = /whatsapp is open (on another computer|in another window)/i.test(text);
  const list = shown(document.querySelector("#pane-side, [aria-label='Chat list' i], #side"));
  const main = document.querySelector("#main");
  const box = main && main.querySelector("footer [contenteditable='true'], [contenteditable='true'][role='textbox']");
  const invalid = /phone number shared via url is invalid/i.test(text);
  const words = (node) => {
    let out = "";
    for (const part of node.childNodes) {
      if (part.nodeType === 3) out += part.nodeValue;
      else if (part.nodeName === "IMG") out += part.getAttribute("alt") || "";
      else if (part.nodeName === "BR") out += "\\n";
      else out += words(part);
    }
    return out;
  };
  const messages = [];
  if (main) {
    for (const node of main.querySelectorAll("[data-id]")) {
      const id = node.getAttribute("data-id") || "";
      const incoming = id.startsWith("false_") || !!node.closest(".message-in") || !!node.querySelector(".message-in");
      if (!incoming || id.startsWith("true_")) continue;
      const body = node.querySelector(".copyable-text [data-pre-plain-text] .selectable-text, span.selectable-text")
        || node.querySelector(".selectable-text");
      const jid = (id.match(/^(?:false|true)_([^_]+)_/) || [])[1] || "";
      messages.push({id, jid, text: body ? words(body).trim() : ""});
    }
  }
  return JSON.stringify({host: location.hostname, qr, elsewhere, linked: list || !!main, chat: !!box, invalid,
                         messages: messages.slice(-40)});
})()"""

# The answer, typed into the open chat's box as the page's own editor takes typing (a line at a time, with a line
# break between, never Enter: Enter would send half of it).
def _type(text: str) -> str:
    return f"""(() => {{
  const main = document.querySelector("#main");
  const box = main && main.querySelector("footer [contenteditable='true'], [contenteditable='true'][role='textbox']");
  if (!box) return JSON.stringify({{did: [], missing: ["box"]}});
  box.focus();
  const lines = {json.dumps(text)}.split("\\n");
  lines.forEach((line, i) => {{
    if (i) box.dispatchEvent(new KeyboardEvent("keydown", {{key: "Enter", code: "Enter", shiftKey: true, bubbles: true}}));
    if (line) document.execCommand("insertText", false, line);
  }});
  return JSON.stringify({{did: ["typed"], missing: []}});
}})()"""


_SEND = """(() => {
  const main = document.querySelector("#main");
  const shown = (n) => !!n && n.getClientRects().length > 0;
  let send = main && [...main.querySelectorAll("button, [role=button]")].find((b) =>
    /^send$/i.test((b.getAttribute("aria-label") || "").trim()) && shown(b));
  if (!send && main) {
    const icon = main.querySelector("[data-icon='send'], [data-icon='wds-ic-send-filled']");
    send = icon && (icon.closest("button, [role=button]") || icon);
  }
  if (!send) return JSON.stringify({did: [], missing: ["send"]});
  send.click();
  return JSON.stringify({did: ["send"], missing: []});
})()"""


def script(step: str, text: str = "") -> str:
    if step == "look":
        return _LOOK
    if step == "type":
        return _type(text)
    if step == "send":
        return _SEND
    raise ValueError(step)


def _said(result) -> dict:
    try:
        said = json.loads(result) if isinstance(result, str) else {}
    except ValueError:
        said = {}
    return said if isinstance(said, dict) else {}


class WhatsAppDriver(QObject):
    """Keeps Blu's WhatsApp Web on the admin's chat and passes messages both ways. `open_url(url)` loads a page in
    WhatsApp's own view; `run(script, done)` runs a step there and hands `done` what it said (a JSON text, or None);
    `numbers()` gives (Blu's number, the admin's number) from Settings › Accounts; `reach(request)` asks Blu's messenger;
    `seen` is the store of what was already there ((get, put) of a list); `paused()` is True while the person has the
    page on the screen (the linking card): nothing is read or typed then, and the admin's chat is opened again after."""

    state_changed = pyqtSignal(str)

    def __init__(self, open_url, run, numbers, reach=ask_reach, seen=None, paused=lambda: False,
                 parent: QObject | None = None, base: str = WEB, look_ms: int = LOOK_MS):
        super().__init__(parent)
        self._open, self._run, self._numbers, self._reach = open_url, run, numbers, reach
        self._paused = paused               # () -> True while the person has the page on the screen (linking)
        self._seen_get, self._seen_put = seen or (lambda: None, lambda value: None)
        self.base = base
        self.state = "off"
        self.admin = ""
        self._opened_at = -REOPEN_MS
        self._clock = 0                     # ms since start, from the timer's own ticks (no wall clock in tests)
        self._busy = False                  # a step is running: the next tick waits
        self._sending: dict | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(look_ms)
        self._timer.timeout.connect(self.tick)
        self.log: list[tuple[str, dict]] = []

    # --- on and off --------------------------------------------------------------------------------------------

    def start(self) -> bool:
        """On when Settings › Accounts has both Blu's number and the admin's; off (and nothing loaded) when not."""
        blu, admin = self._numbers()
        if not digits(blu) or not digits(admin):
            self.stop()
            return False
        if self.state != "off" and digits(admin) == self.admin:
            return True
        self.admin = digits(admin)
        self._set("starting")
        self._open_chat()
        self._timer.start()
        return True

    def stop(self) -> None:
        self._timer.stop()
        self._busy, self._sending = False, None
        self._set("off")

    def _set(self, state: str) -> None:
        if state != self.state:
            self.state = state
            self.state_changed.emit(state)

    def _open_chat(self) -> None:
        self._opened_at = self._clock
        self._open(chat_url(self.admin, self.base))

    def reopen(self) -> None:
        """The admin's chat, opened again (the person had the page and may have clicked elsewhere in it)."""
        if self.state != "off":
            self._open_chat()

    # --- one look ----------------------------------------------------------------------------------------------

    def tick(self) -> None:
        self._clock += self._timer.interval()
        if self.state == "off" or self._busy or self._paused():
            return
        self._busy = True
        self._run(script("look"), self._looked)

    def _looked(self, result) -> None:
        page = _said(result)
        self.log.append(("look", page))
        try:
            if self.state == "off":
                return
            if page.get("host") != urllib.parse.urlsplit(self.base).hostname:
                self._set("starting")                     # still loading, or somewhere it should not be
                return
            if page.get("elsewhere"):
                self._set("elsewhere")                    # WhatsApp Web open elsewhere: never taken back here by itself
                return
            if page.get("qr") and not page.get("linked"):
                self._set("needs_link")
                return
            if not page.get("chat"):
                if page.get("linked") and self._clock - self._opened_at >= REOPEN_MS:
                    self._open_chat()                     # linked, but the admin's chat is not the one open
                self._set("linked" if page.get("linked") else "starting")
                return
            if not self._hand_over(page.get("messages") or []):
                if self._clock - self._opened_at >= REOPEN_MS:
                    self._open_chat()                     # another number's chat is open: never read, never typed in
                self._set("linked")
                return
            self._set("reading")
            self._answer()
        finally:
            if self._sending is None:
                self._busy = False

    def _hand_over(self, messages: list) -> bool:
        """The new messages handed to Blu's messenger. False when the chat open is not the admin's."""
        mine = [m for m in messages if isinstance(m, dict) and m.get("id")]
        # A chat with a phone number names it in every message's id: one that names another number is not the
        # admin's chat, and nothing of it is handed over (nor is anything typed into it).
        for m in mine:
            jid = str(m.get("jid", ""))
            if jid.endswith("@c.us") and digits(jid.split("@")[0]) != self.admin:
                return False
        stored = self._seen_get()
        seen = list(stored) if isinstance(stored, list) else None
        ids = [str(m["id"]) for m in mine]
        if seen is None:                                  # the first look: what is there was there before Blu
            self._seen_put(ids[-KEEP_SEEN:])
            return True
        new = [m for m in mine if str(m["id"]) not in seen and str(m.get("text", "")).strip()]
        if not new:
            return True
        reply = self._reach({"op": "whatsapp-in", "from": "+" + self.admin,
                             "messages": [{"id": str(m["id"]), "text": str(m["text"])[:4000]} for m in new]})
        if reply.get("ok") or reply.get("error") == "not-the-admin":
            self._seen_put((seen + [str(m["id"]) for m in new])[-KEEP_SEEN:])
        # Not taken (Blu's messenger not running, or the vault locked): they stay new and are handed over next time.
        return True

    def _answer(self) -> None:
        reply = self._reach({"op": "whatsapp-out"})
        answers = [a for a in (reply.get("answers") or []) if isinstance(a, dict) and a.get("ref") and a.get("text")]
        if not reply.get("ok") or not answers:
            return
        self._sending = answers[0]
        self._run(script("type", str(self._sending["text"])), self._typed)

    def _typed(self, result) -> None:
        said = _said(result)
        self.log.append(("type", said))
        if "typed" not in said.get("did", []):
            self._sending, self._busy = None, False
            return
        QTimer.singleShot(SEND_MS, lambda: self._run(script("send"), self._sent))

    def _sent(self, result) -> None:
        said = _said(result)
        self.log.append(("send", said))
        answer, self._sending, self._busy = self._sending, None, False
        if answer is not None and "send" in said.get("did", []):
            self._reach({"op": "whatsapp-sent", "refs": [answer["ref"]]})

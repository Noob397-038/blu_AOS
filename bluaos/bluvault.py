"""Blu's vault, as the shell asks it (Blu's docs/VAULT.md): one request, one reply, a JSON line each, on
`/run/blu/vault.sock`.

The vault (`blu-vault`, its own account) holds Blu's secrets under its own passphrase, separate from the device
password. The shell is where the admin types: the passphrase at setup (`setup`) and once after each start
(`unlock`), and a meeting's own passcode when the meeting starts (`put` meeting-passcode:<meeting id>; there is no
fixed passcode: the admin gives one for each meeting, with its invitation, Siam 3 Nov 2026). It checks a passcode
typed on the passcode page against that meeting's (`check`) and gets back only whether it matched; the passcode is
removed when the meeting ends (`remove`). Nothing typed is kept by the shell, written anywhere or logged: each value goes
straight into one request and the field is cleared.
"""

import json
import os
import socket

DEFAULT_PATH = "/run/blu/vault.sock"
TIMEOUT_S = 15.0           # an unlock works its key out (Argon2id): a second or two on an old machine
PASSCODE = "meeting-passcode"       # a meeting's passcode is kept as PASSCODE:<meeting id>
SHELL_ACCOUNT = "blu"      # who may check the passcode: the shell itself


def vault_path() -> str:
    return os.environ.get("BLUAOS_BLU_VAULT") or DEFAULT_PATH


def ask(request: dict, path: str | None = None, timeout: float = TIMEOUT_S) -> dict:
    """Send one request and wait for its reply. {"ok": False, "error": "no_vault"} when there is no vault to ask."""
    where = path or vault_path()
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(timeout)
            conn.connect(where)
            conn.sendall((json.dumps(request) + "\n").encode("utf-8"))
            reply = b""
            while not reply.endswith(b"\n"):
                part = conn.recv(65536)
                if not part:
                    break
                reply += part
    except OSError:
        return {"ok": False, "error": "no_vault"}
    try:
        answer = json.loads(reply)
    except ValueError:
        return {"ok": False, "error": "bad_reply"}
    return answer if isinstance(answer, dict) else {"ok": False, "error": "bad_reply"}


def status(path: str | None = None) -> dict:
    return ask({"op": "status"}, path, timeout=3.0)


def passcode_name(meeting_id: str) -> str:
    return f"{PASSCODE}:{meeting_id}"


def put_passcode(meeting_id: str, value: str, path: str | None = None) -> bool:
    """The admin's passcode for this meeting, into the vault (check-only: nobody can read it back)."""
    if not value or not meeting_id:
        return False
    return ask({"op": "put", "name": passcode_name(meeting_id), "value": value, "reader": ""}, path).get("ok") is True


def remove_passcode(meeting_id: str, path: str | None = None) -> bool:
    """The meeting has ended: its passcode goes."""
    return bool(meeting_id) and ask({"op": "remove", "name": passcode_name(meeting_id)}, path).get("ok") is True


def check_passcode(value: str, meeting_id: str = "", path: str | None = None) -> str:
    """The passcode page's answer: "ok", "failed", or "unavailable" (no vault, it is locked, or no passcode was given
    for this meeting)."""
    if not value:
        return "failed"
    reply = ask({"op": "check", "name": passcode_name(meeting_id), "value": value}, path)
    if not reply.get("ok"):
        return "unavailable"
    return "ok" if reply.get("match") is True else "failed"

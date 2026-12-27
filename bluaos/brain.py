"""Settings › Blu's brain (Siam, 7 Nov 2026): which model Blu thinks with, per job, and its OpenRouter key.

Blu Engine (blu-theAGENT blu/engine/service.py) keeps the table of which model does which task; only the shell's own
account may change it ("set-brain"). A job can be one of the local models on this computer (Qwen3.5-4B, Qwen3.5-2B, or
Whisper for speech) or any OpenRouter model ("cloud:<model id>"), which Blu's cloud service (blu-cloud) asks with the key
typed here: the key goes straight into Blu's vault as `account:openrouter:key`, readable by blu-cloud only, and is never
kept or shown by the shell. Gate 2's checks of outside content are never a job here: they always stay on the box.

Also kept here: what Blu does with a mail a meeting calls for ("ask" first, the default, or "send"), told to Blu over
the link.
"""

import json
import os
import re
import socket

from bluaos import bluvault, settings

ENGINE_PATH = "/run/blu/engine.sock"
KEY_NAME = "account:openrouter:key"
KEY_READER = "blu-cloud"
CLOUD = "cloud:"
SETTING = "brain"
MEETING_MAIL = ("ask", "send")
# The jobs on the page, in order: (engine task, what it is). Speech is Whisper's kind; the rest are language models.
JOBS = ("chat", "talk", "work", "act", "mail", "write", "plan", "summarise-meeting", "plan-live", "answer-in-meeting",
        "transcribe-live")
SPEECH = ("transcribe-live",)
MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{1,118}$")
TIMEOUT_S = 8.0


def engine_path() -> str:
    return os.environ.get("BLUAOS_BLU_ENGINE") or ENGINE_PATH


def ask_engine(request: dict, path: str | None = None, timeout: float = TIMEOUT_S) -> dict:
    """One request to Blu Engine, one reply; {"ok": False, "error": "no_engine"} when Blu is not running."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(timeout)
            conn.connect(path or engine_path())
            conn.sendall((json.dumps(request, ensure_ascii=False) + "\n").encode("utf-8"))
            reply = b""
            while not reply.endswith(b"\n"):
                part = conn.recv(1 << 20)
                if not part:
                    break
                reply += part
    except OSError:
        return {"ok": False, "error": "no_engine"}
    try:
        answer = json.loads(reply)
    except ValueError:
        return {"ok": False, "error": "bad_reply"}
    return answer if isinstance(answer, dict) else {"ok": False, "error": "bad_reply"}


def _fail(code: str) -> dict:
    return {"ok": False, "error": code}


class BrainService:
    def __init__(self, engine=None, vault=None, store=None):
        self._engine = engine or ask_engine
        self._vault = vault or bluvault.ask
        self._get = (store or settings).get
        self._put = (store or settings).put

    def meeting_mail(self) -> str:
        value = (self._get(SETTING, {}) or {}).get("meeting_mail", "ask")
        return value if value in MEETING_MAIL else "ask"

    def snapshot(self) -> dict:
        """The page: each job's model now and its default, the local models, whether the key is in the vault."""
        brain = self._engine({"task": "brain"}, timeout=4)
        vault = self._vault({"op": "status"})
        key = bool(vault.get("ok") and KEY_NAME in (vault.get("names") or []))
        vault_state = ("none" if not vault.get("ok") else "not-set-up" if not vault.get("set_up")
                       else "unlocked" if vault.get("unlocked") else "locked")
        if not brain.get("ok"):
            return {"ok": False, "error": "no_engine", "key": key, "vault": vault_state, "jobs": [],
                    "meeting_mail": self.meeting_mail()}
        tasks, defaults = brain.get("tasks") or {}, brain.get("defaults") or {}
        settable = set(brain.get("settable") or [])
        local = brain.get("local") or []
        jobs = []
        for job in JOBS:
            if job not in settable or job not in defaults:
                continue
            kind = "whisper" if job in SPEECH else "llm"
            jobs.append({"id": job, "model": tasks.get(job, defaults[job]), "default": defaults[job], "kind": kind,
                         "local": [m["id"] for m in local if m.get("kind") == kind and m.get("present", True)]})
        return {"ok": True, "jobs": jobs, "key": key, "vault": vault_state, "meeting_mail": self.meeting_mail()}

    def save(self, choices: dict) -> dict:
        """{job: model} for the jobs on the page: a local model's id, "cloud:<OpenRouter id>", or "" for the default."""
        if not isinstance(choices, dict):
            return _fail("bad_choice")
        clean = {}
        for job, model in choices.items():
            if job not in JOBS or not isinstance(model, str):
                return _fail("bad_choice")
            model = model.strip()
            if model.startswith(CLOUD) and not MODEL_ID.fullmatch(model[len(CLOUD):]):
                return _fail("bad_model")
            clean[job] = model
        reply = self._engine({"task": "set-brain", "tasks": clean})
        if not reply.get("ok"):
            return _fail(reply.get("error", "no_engine") if reply.get("error") == "no_engine" else "refused")
        wanted = {job: model for job, model in clean.items() if model}
        kept = reply.get("tasks") or {}
        if any(kept.get(job) != model for job, model in wanted.items()):
            return _fail("refused")                      # the engine took only some: the page shows what it has
        return {"ok": True}

    def set_key(self, key: str) -> dict:
        key = str(key or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_\-.:]{16,300}", key):
            return _fail("bad_key")
        reply = self._vault({"op": "put", "name": KEY_NAME, "value": key, "reader": KEY_READER})
        if not reply.get("ok"):
            return _fail({"locked": "vault_locked", "not set up": "vault_not_set_up"}.get(reply.get("error", ""),
                                                                                           "vault_refused"))
        return {"ok": True}

    def remove_key(self) -> dict:
        reply = self._vault({"op": "remove", "name": KEY_NAME})
        return {"ok": True} if reply.get("ok") else _fail("vault_refused")

    def check(self) -> dict:
        """Asks OpenRouter (through the engine and blu-cloud) whether the key works."""
        reply = self._engine({"task": "cloud-check"}, timeout=20)
        if reply.get("error") == "no_engine":
            return _fail("no_engine")
        if reply.get("key") is False:
            return _fail("no_key")
        if not reply.get("ok") or not reply.get("key"):          # refused, or the cloud service not reached
            return {"ok": False, "error": "cloud", "said": str(reply.get("error", ""))[:200]}
        return {"ok": True, "label": str(reply.get("label", ""))[:60]}

    def models(self, speech: bool = False) -> dict:
        """OpenRouter's models (its public list), for the page's list; those that hear audio only, for speech."""
        reply = self._engine({"task": "cloud-models"}, timeout=20)
        if not reply.get("ok"):
            return {"ok": False, "error": "cloud", "said": str(reply.get("error", ""))[:200], "models": []}
        models = [m for m in reply.get("models") or [] if isinstance(m, dict) and m.get("id")]
        if speech:
            models = [m for m in models if "audio" in (m.get("input") or [])]
        return {"ok": True, "models": [{"id": m["id"], "name": m.get("name", m["id"])} for m in models][:600]}

    def set_meeting_mail(self, mode: str) -> dict:
        if mode not in MEETING_MAIL:
            return _fail("bad_choice")
        kept = dict(self._get(SETTING, {}) or {})
        kept["meeting_mail"] = mode
        return {"ok": True} if self._put(SETTING, kept) else _fail("not_saved")

    def for_blu(self) -> dict:
        """What Blu is told over the link: what to do with a mail a meeting calls for."""
        return {"type": "preferences", "meeting_mail": self.meeting_mail()}

"""Settings › Blu's brain (bluaos/brain.py; Siam, 7 Nov 2026): the model for each job, local or OpenRouter, the key in
Blu's vault for blu-cloud only, what Blu does with a mail a meeting calls for. Blu Engine and the vault are stand-ins
speaking their real protocols."""

import json
import unittest

from bluaos.brain import BrainService, KEY_NAME, KEY_READER


class Engine:
    def __init__(self):
        self.tasks = {"chat": "qwen3.5-2b", "talk": "qwen3.5-4b", "transcribe-live": "whisper-bn", "review": "qwen3.5-2b"}
        self.asked = []

    def __call__(self, request, path=None, timeout=8.0):
        self.asked.append(request)
        task = request["task"]
        if task == "brain":
            return {"ok": True, "tasks": dict(self.tasks), "defaults": {"chat": "qwen3.5-2b", "talk": "qwen3.5-4b",
                    "transcribe-live": "whisper-bn", "review": "qwen3.5-2b"}, "settable": ["chat", "talk", "transcribe-live"],
                    "local": [{"id": "qwen3.5-4b", "kind": "llm", "present": True}, {"id": "qwen3.5-2b", "kind": "llm", "present": True},
                              {"id": "whisper-bn", "kind": "whisper", "present": True}]}
        if task == "set-brain":
            for job, model in request["tasks"].items():
                if model and not model.startswith("cloud:bad"):
                    self.tasks[job] = model
            return {"ok": True, "tasks": dict(self.tasks)}
        if task == "cloud-check":
            return {"ok": True, "key": True, "label": "blu"}
        if task == "cloud-models":
            return {"ok": True, "models": [{"id": "google/gemini-2.5-flash", "name": "Gemini", "input": ["text", "audio"]},
                                          {"id": "openai/gpt-4o-mini", "name": "4o mini", "input": ["text"]}]}
        return {"ok": False, "error": "unknown"}


class Vault:
    def __init__(self):
        self.secrets = {}

    def __call__(self, request):
        if request["op"] == "status":
            return {"ok": True, "set_up": True, "unlocked": True, "names": sorted(self.secrets)}
        if request["op"] == "put":
            self.secrets[request["name"]] = (request["value"], request["reader"])
            return {"ok": True}
        if request["op"] == "remove":
            self.secrets.pop(request["name"], None)
            return {"ok": True}
        return {"ok": False}


class Store:
    def __init__(self):
        self.data = {}

    def get(self, key, default=None):
        return json.loads(json.dumps(self.data.get(key, default)))

    def put(self, key, value):
        self.data[key] = value
        return True


class BrainTests(unittest.TestCase):
    def setUp(self):
        self.engine, self.vault, self.store = Engine(), Vault(), Store()
        self.brain = BrainService(engine=self.engine, vault=self.vault, store=self.store)

    def test_the_page_lists_only_the_settable_jobs_with_their_kind_of_local_models(self):
        page = self.brain.snapshot()
        self.assertEqual([j["id"] for j in page["jobs"]], ["chat", "talk", "transcribe-live"])   # never gate 2's review
        speech = page["jobs"][-1]
        self.assertEqual((speech["kind"], speech["local"]), ("whisper", ["whisper-bn"]))
        self.assertFalse(page["key"])

    def test_choices_go_to_the_engine_and_a_refused_one_is_said(self):
        self.assertEqual(self.brain.save({"talk": "cloud:anthropic/claude-sonnet-4.5", "chat": ""}), {"ok": True})
        self.assertEqual(self.engine.tasks["talk"], "cloud:anthropic/claude-sonnet-4.5")
        self.assertEqual(self.brain.save({"talk": "cloud:bad/x"}), {"ok": False, "error": "refused"})
        self.assertEqual(self.brain.save({"talk": "cloud:has spaces"}), {"ok": False, "error": "bad_model"})
        self.assertEqual(self.brain.save({"review": "cloud:a/b"}), {"ok": False, "error": "bad_choice"})

    def test_the_key_goes_to_the_vault_for_blu_cloud_only_and_is_never_shown(self):
        self.assertEqual(self.brain.set_key("short"), {"ok": False, "error": "bad_key"})
        self.assertEqual(self.brain.set_key("sk-or-v1-0123456789abcdef0123"), {"ok": True})
        self.assertEqual(self.vault.secrets[KEY_NAME], ("sk-or-v1-0123456789abcdef0123", KEY_READER))
        page = self.brain.snapshot()
        self.assertTrue(page["key"])
        self.assertNotIn("sk-or", json.dumps(page))
        self.assertEqual(self.brain.check(), {"ok": True, "label": "blu"})
        self.assertEqual([m["id"] for m in self.brain.models(speech=True)["models"]], ["google/gemini-2.5-flash"])

    def test_meeting_mails_ask_first_unless_set_to_send(self):
        self.assertEqual(self.brain.for_blu(), {"type": "preferences", "meeting_mail": "ask"})
        self.assertEqual(self.brain.set_meeting_mail("send"), {"ok": True})
        self.assertEqual(self.brain.for_blu()["meeting_mail"], "send")
        self.assertEqual(self.brain.set_meeting_mail("whatever"), {"ok": False, "error": "bad_choice"})

    def test_without_blu_the_page_says_so(self):
        brain = BrainService(engine=lambda r, path=None, timeout=8.0: {"ok": False, "error": "no_engine"},
                             vault=self.vault, store=self.store)
        self.assertEqual(brain.snapshot()["error"], "no_engine")
        self.assertEqual(brain.check(), {"ok": False, "error": "no_engine"})


class CheckWordsTests(unittest.TestCase):
    def test_a_refused_key_or_a_cloud_service_down_is_never_said_to_be_no_key(self):
        vault, store = Vault(), Store()
        for reply, code in (({"ok": True, "key": False}, "no_key"),
                            ({"ok": False, "key": True, "error": "OpenRouter said 401: User not found."}, "cloud"),
                            ({"ok": False, "error": "the cloud brain is not running"}, "cloud")):
            brain = BrainService(engine=lambda r, path=None, timeout=8.0, reply=reply: reply, vault=vault, store=store)
            self.assertEqual(brain.check()["error"], code, reply)

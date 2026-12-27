"""Talking to Blu (bluaos/talk.py): the conversation, Blu's lines and "what next", the approvals waiting, text sent as
`talk`, and push-to-talk recording into Blu's quarantine before `talk-voice`."""

import json
import os
import signal
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import qt_support  # noqa: F401  (sets up headless Qt; must come first)

from bluaos.blulink import BluLink
from bluaos.talk import TalkService, voice_command

T0 = datetime(2026, 10, 31, 9, 41, 5)


class HeardLink(BluLink):
    def __init__(self, up=True):
        super().__init__(None)
        self.up = up
        self.said: list[dict] = []

    def send(self, message: dict) -> bool:
        if not self.up:
            return False
        self.said.append(message)
        return True


class Process:
    def __init__(self, argv):
        self.argv = argv
        self.code = None
        self.signals = []

    def poll(self):
        return self.code

    def send_signal(self, sig):
        self.signals.append(sig)
        self.code = 0

    def kill(self):
        self.code = -9


class TalkTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="blu-root-")
        self.env = mock.patch.dict(os.environ, {"BLUAOS_BLU_ROOT": self.root})
        self.env.start()
        self.link = HeardLink()
        self.now = T0
        self.started: list[Process] = []
        self.talk = TalkService(self.link, launch=lambda argv: self.started.append(Process(argv)) or self.started[-1],
                                clock=lambda: self.now)

    def tearDown(self):
        self.env.stop()

    def test_a_message_goes_to_blu_and_stays_in_the_conversation(self):
        self.assertTrue(self.talk.send("  What is next?  ")["ok"])
        sent = self.link.said[-1]
        self.assertEqual((sent["type"], sent["text"]), ("talk", "What is next?"))
        self.assertEqual(sent["id"], self.talk.lines[-1]["id"])           # Blu's reply names it
        self.assertEqual([(l["who"], l["text"]) for l in self.talk.lines], [("you", "What is next?")])
        self.assertEqual(self.talk.send("   ")["error"], "empty")

    # --- "hello Blu": never silence --------------------------------------------------------------------------------

    def test_a_message_blu_has_not_answered_is_said_so_and_blus_answer_still_comes(self):
        self.talk._wait.setInterval(30)
        self.talk.send("hello Blu")
        self.assertTrue(self.talk.waiting)
        self.assertTrue(qt_support.wait_until(lambda: not self.talk.waiting, 3000))
        self.assertEqual(self.talk.lines[-1]["text"][:22], "Blu hasn't answered ye")
        self.link.take('{"type": "say", "id": "s1", "text": "Hello! I am here.", "kind": "reply"}')
        self.assertEqual(self.talk.lines[-1]["text"], "Hello! I am here.")

    def test_an_answer_in_time_says_nothing_more_and_an_update_keeps_the_wait_going(self):
        self.talk._wait.setInterval(200)
        self.talk.send("hello Blu")
        self.link.take('{"type": "say", "id": "u1", "text": "One moment, I am still thinking", "kind": "update"}')
        self.assertTrue(self.talk.waiting)
        self.link.take('{"type": "say", "id": "s1", "text": "Hello!", "kind": "reply"}')
        self.assertFalse(self.talk.waiting)
        qt_support.wait_until(lambda: False, 400)
        self.assertEqual([l["text"] for l in self.talk.lines], ["hello Blu", "One moment, I am still thinking", "Hello!"])

    def test_blu_stopping_before_its_answer_is_said_in_bangla_too(self):
        talk = TalkService(self.link, clock=lambda: self.now, language=lambda: "bn")
        talk.send("হ্যালো")
        self.link.connected.emit(False)
        self.assertFalse(talk.waiting)
        self.assertIn("Blu বন্ধ হয়ে গেছে", talk.lines[-1]["text"])

    def test_with_blu_away_nothing_is_lost_or_pretended(self):
        self.link.up = False
        self.assertEqual(self.talk.send("hello")["error"], "blu_down")
        self.assertEqual(list(self.talk.lines), [])
        self.assertFalse(self.talk.snapshot()["up"])

    def test_blus_lines_and_what_next_and_the_approvals_waiting(self):
        self.link.take('{"type": "say", "id": "s1", "text": "The notes are ready.", "kind": "update"}')
        self.link.take('{"type": "say", "id": "s2", "text": "Send Rahim the follow-up", "kind": "next"}')
        self.link.take('{"type": "say", "id": "s3", "text": "Hello!", "kind": "nonsense"}')
        self.link.take('{"type": "approvals", "cards": [{"id": "c1"}, {"id": "c2"}]}')
        snap = self.talk.snapshot()
        self.assertEqual([(l["who"], l["kind"]) for l in snap["lines"]], [("blu", "update"), ("blu", "next"), ("blu", "reply")])
        self.assertEqual([l["text"] for l in snap["next"]], ["Send Rahim the follow-up"])
        self.assertEqual(snap["waiting"], 2)

    # --- WhatsApp-style replies (Siam, 8 Nov) ---------------------------------------------------------------------

    def test_a_reply_to_a_chosen_message_carries_its_quote(self):
        self.link.take('{"type": "say", "id": "s1", "text": "Plan: 1. call 2. mail", "kind": "reply"}')
        self.talk.send("ok")
        self.assertTrue(self.talk.send("make step 2 a meeting", "s1")["ok"])
        sent = self.link.said[-1]
        self.assertEqual(sent["reply_to"], {"id": "s1", "who": "blu", "text": "Plan: 1. call 2. mail"})
        self.assertEqual(self.talk.lines[-1]["quote"]["id"], "s1")
        self.assertNotIn("reply_to", (self.talk.send("no such line", "zz"), self.link.said[-1])[1])

    def test_blus_reply_quotes_the_message_only_when_it_is_not_the_latest(self):
        self.talk.send("first")
        first = self.talk.lines[-1]["id"]
        self.talk.send("second")
        second = self.talk.lines[-1]["id"]
        self.link.take(json.dumps({"type": "say", "id": "s1", "text": "About the first", "kind": "reply",
                                   "reply_to": first}))
        self.assertEqual(self.talk.lines[-1]["quote"]["text"], "first")
        self.link.take(json.dumps({"type": "say", "id": "s2", "text": "About the second", "kind": "reply",
                                   "reply_to": second}))
        self.assertNotIn("quote", self.talk.lines[-1])

    def test_what_blu_heard_goes_into_the_voice_message(self):
        self.talk.hold()
        self.now = T0 + timedelta(seconds=3)
        self.talk.let_go()
        voice = self.talk.lines[-1]
        self.link.take(json.dumps({"type": "say", "id": "h1", "text": "what is next", "kind": "heard",
                                   "reply_to": voice["id"]}))
        self.assertEqual([(l["who"], l["text"]) for l in self.talk.lines], [("you", "🎤 what is next")])
        self.link.take('{"type": "say", "id": "h2", "text": "Blu, hello", "kind": "heard"}')   # said to Blu aloud
        self.assertEqual(self.talk.lines[-1]["who"], "you")

    def test_push_to_talk_records_into_the_quarantine_and_tells_blu_its_name(self):
        self.assertTrue(self.talk.hold()["ok"])
        self.assertTrue(self.talk.recording)
        path = self.started[0].argv[-1]
        self.assertEqual(path, str(Path(self.root) / "room/quarantine/talk/talk-20261031-094105.wav"))
        self.now = T0 + timedelta(seconds=3)
        result = self.talk.let_go()
        self.assertEqual(self.started[0].signals, [signal.SIGINT])
        sent = self.link.said[-1]
        self.assertEqual((sent["type"], sent["piece"]), ("talk-voice", "talk-20261031-094105.wav"))
        self.assertEqual(sent["id"], self.talk.lines[-1]["id"])
        self.assertTrue(result["ok"])
        self.assertFalse(self.talk.recording)

    def test_a_tap_is_not_speech(self):
        self.talk.hold()
        self.now = T0 + timedelta(seconds=0.2)
        self.assertEqual(self.talk.let_go()["error"], "too_short")
        self.assertEqual(self.link.said, [])

    def test_the_recorder_is_parecord_at_16_khz_mono(self):
        argv = voice_command(Path("/x/talk.wav"))
        self.assertEqual(argv, ["parecord", "--rate=16000", "--channels=1", "--format=s16le", "--file-format=wav", "/x/talk.wav"])


if __name__ == "__main__":
    unittest.main()

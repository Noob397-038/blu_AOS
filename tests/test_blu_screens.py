"""Blu's screens, in a real web view: the talk panel (the Voice Assistant's screen), R&D, Security and Blu Meet."""

import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import qt_support  # noqa: F401  (sets up headless Qt; must come first)
from app_screen import ScreenTestCase

from bluaos.blulink import BluLink
from bluaos.bridge import MeetBridge, RndBridge, SecurityBridge, TalkBridge
from bluaos.meeting import MeetingService
from bluaos.talk import TalkService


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


class TalkScreenTests(ScreenTestCase):
    SCREEN = "voice"

    def make_bridge(self):
        self.link = HeardLink()
        self.talk = TalkService(self.link)
        return "talk", TalkBridge(self.talk, self.keeper, self.prefs)

    def test_a_message_is_sent_and_blus_reply_and_what_next_show(self):
        self.assertEqual(self.text("title"), "Talk to Blu")
        self.q("document.getElementById('text').value = 'What is next?'")
        self.click("#send")
        self.assertTrue(qt_support.wait_until(lambda: self.link.said))
        sent = self.link.said[-1]
        self.assertEqual((sent["type"], sent["text"]), ("talk", "What is next?"))
        self.link.take(json.dumps({"type": "say", "id": "s1", "text": "Sunday: 40 units to Rahim", "kind": "reply",
                                   "reply_to": sent["id"]}))
        self.link.take('{"type": "say", "id": "s2", "text": "Send Rahim the follow-up", "kind": "next"}')
        self.link.take('{"type": "approvals", "cards": [{"id": "c1"}]}')
        self.link.take(json.dumps({"type": "upcoming", "items": [
            {"id": "r-1", "kind": "reminder", "what": "call the bank", "who": "admin", "when": "2026-11-09 11:00"},
            {"id": "t-2", "kind": "task", "what": "tidy the store", "who": "", "when": ""}]}))
        self.assertTrue(self.until("document.querySelectorAll('.line.blu').length === 1"))
        self.assertEqual(self.texts(".note"), ["Send Rahim the follow-up"])      # Blu's notes are not bubbles
        self.assertTrue(self.until("document.querySelectorAll('#upcoming-list li').length === 2"))
        self.assertIn("call the bank", self.texts("#upcoming-list li")[0])
        self.assertTrue(self.until("!document.getElementById('waiting').hidden"))
        self.q("document.querySelectorAll('#upcoming-list li button')[0].click()")
        self.assertTrue(qt_support.wait_until(lambda: self.link.said[-1] == {"type": "upcoming-done", "id": "r-1"}))

    def test_a_message_is_replied_to_whatsapp_style(self):
        self.link.take('{"type": "say", "id": "s1", "text": "Plan: call, then mail", "kind": "reply"}')
        self.assertTrue(self.until("document.querySelectorAll('.line.blu').length === 1"))
        self.q("document.querySelector('.row.blu .act').click()")
        self.assertTrue(self.until("!document.getElementById('replying').hidden"))
        self.q("document.getElementById('text').value = 'make it a meeting'")
        self.click("#send")
        self.assertTrue(qt_support.wait_until(lambda: self.link.said))
        self.assertEqual(self.link.said[-1]["reply_to"]["id"], "s1")
        self.assertTrue(self.until("document.querySelectorAll('.line.you .quote').length === 1"))
        self.assertTrue(self.until("document.getElementById('replying').hidden"))

    def test_with_blu_away_it_says_so(self):
        self.link.up = False
        self.talk.changed.emit()
        self.assertTrue(self.until("document.body.dataset.up === '0'"))
        self.assertTrue(self.q("document.getElementById('send').disabled"))


class RndScreenTests(ScreenTestCase):
    SCREEN = "rnd"

    def make_bridge(self):
        self.link = HeardLink()
        self.talk = TalkService(self.link)
        self.link.take(json.dumps({"type": "approvals", "cards": [{"id": "c1", "title": "Send the follow-up",
                                   "why": "Action item", "what": "A mail", "draft": "Dear Rahim", "risk": "high"}]}))
        return "rnd", RndBridge(self.talk, self.link, self.keeper, self.prefs)

    def test_a_card_is_approved_from_the_screen(self):
        self.assertEqual(self.texts(".approval h2"), ["Send the follow-up"])
        self.click(".approval [data-action=approve]")
        self.assertTrue(qt_support.wait_until(lambda: self.link.said))
        self.assertEqual(self.link.said[-1]["decision"], "approve")


class SecurityScreenTests(ScreenTestCase):
    SCREEN = "security"

    def make_bridge(self):
        seen = {"mode": "watch-only", "since": "2026-10-31T00:10:00+06:00",
                "circuits": [{"id": "meetings", "name": "Meetings", "in_bps": 1200, "out_bps": 300, "in_bytes": 10,
                              "out_bytes": 5, "peak_out_bps": 900}], "log": []}
        return "security", SecurityBridge(self.keeper, self.prefs, reader=lambda: seen)

    def test_the_circuits_show_and_it_says_it_only_watches(self):
        self.assertEqual(self.q("document.querySelectorAll('#circuits tr[data-id]').length"), 1)
        self.assertIn("Watching only.", self.text("watch"))


class MeetScreenTests(ScreenTestCase):
    SCREEN = "meet"

    def make_bridge(self):
        self.home = Path(tempfile.mkdtemp(prefix="bluaos-home-"))
        self.root = tempfile.mkdtemp(prefix="blu-root-")
        self.env = mock.patch.dict(os.environ, {"BLUAOS_BLU_ROOT": self.root})
        self.env.start()

        class Rec:
            code = None
            def poll(self): return self.code
            def send_signal(self, sig): self.code = 0
            def kill(self): self.code = -9

        self.meeting = MeetingService(lambda: self.home, launch=lambda argv, env: Rec(),
                                      clock=lambda: datetime(2026, 10, 31, 9, 30))
        self.meeting.start()
        self.meeting.stop()
        notes = Path(self.root) / "room/out/meet/2026-10-31-0930/notes.json"
        notes.parent.mkdir(parents=True)
        notes.write_text(json.dumps({"form": "meeting-notes", "meeting": "2026-10-31-0930", "summary": "Delivery on Sunday.",
                                     "decisions": ["40 units"], "actions": [{"who": "Rahim", "what": "Invoice", "when": "Sunday"}],
                                     "numbers": [{"text": "40 units", "value": 40, "found": True, "time": "00:03:12"}]}))
        self.link = HeardLink()
        return "meet", MeetBridge(self.meeting, mock.Mock(), self.link, self.keeper, self.prefs)

    def tearDown(self):
        super().tearDown()
        self.env.stop()

    def test_a_meetings_notes_show_and_its_recordings_can_be_deleted(self):
        self.assertTrue(self.until("document.querySelectorAll('#meetings button').length === 1"))
        self.assertTrue(self.until("document.querySelector('#detail p') !== null"))
        self.assertIn("Delivery on Sunday.", self.q("document.getElementById('detail').textContent"))
        self.click("[data-action=remove]")
        self.click("[data-action=remove-yes]")
        self.assertTrue(qt_support.wait_until(lambda: self.link.said))
        self.assertEqual(self.link.said[-1], {"type": "delete-recording", "id": "2026-10-31-0930"})


if __name__ == "__main__":
    unittest.main()

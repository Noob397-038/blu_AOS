"""Blu's apps in the shell: R&D's approval cards and the decisions sent back, Security's circuits (watching only, read
from what Blu's gate writes), Blu Meet's meetings, notes, playing and deleting."""

import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import qt_support  # noqa: F401  (sets up headless Qt; must come first)

from bluaos import breakers
from bluaos.blulink import BluLink
from bluaos.bridge import MeetBridge, RndBridge, SecurityBridge
from bluaos.meeting import MeetingService
from bluaos.preferences import Preferences
from bluaos.talk import TalkService
from bluaos.timekeeper import TimeKeeper


class HeardLink(BluLink):
    def __init__(self):
        super().__init__(None)
        self.up = True
        self.said: list[dict] = []

    def send(self, message: dict) -> bool:
        if not self.up:
            return False
        self.said.append(message)
        return True


CARD = {"id": "c-20261031-0930-1", "title": "Send the follow-up to Rahim", "agent": "Blu Meet", "kind": "send",
        "why": "Action item from the 31 Oct meeting", "what": "Mail with the 3 action items", "draft": "Dear Rahim, …",
        "risk": "high", "created": "2026-10-31T09:41:00+06:00", "meeting": "2026-10-31-0930"}


class RndTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.link = HeardLink()
        self.talk = TalkService(self.link)
        self.bridge = RndBridge(self.talk, self.link, TimeKeeper(), Preferences())
        self.link.take(json.dumps({"type": "approvals", "cards": [CARD]}))

    def test_the_cards_blu_sends_are_shown_and_each_decision_goes_back(self):
        state = json.loads(self.bridge.state())
        self.assertEqual([c["id"] for c in state["cards"]], [CARD["id"]])
        self.assertEqual(json.loads(self.bridge.decide(CARD["id"], "changes", "Add the delivery date"))["ok"], True)
        self.assertEqual(self.link.said[-1], {"type": "decision", "id": CARD["id"], "decision": "changes",
                                              "note": "Add the delivery date"})
        self.assertEqual(json.loads(self.bridge.state())["sent"], {CARD["id"]: "changes"})

    def test_nothing_is_decided_for_a_card_blu_did_not_send_or_while_blu_is_away(self):
        self.assertEqual(json.loads(self.bridge.decide("c-made-up", "approve", ""))["error"], "unknown")
        self.assertEqual(json.loads(self.bridge.decide(CARD["id"], "delete-everything", ""))["error"], "unknown")
        self.link.up = False
        self.assertEqual(json.loads(self.bridge.decide(CARD["id"], "approve", ""))["error"], "blu_down")
        self.assertEqual(self.link.said, [])


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="blu-root-"))
        (self.root / "breakers").mkdir()

    def test_the_circuits_as_last_measured_and_the_newest_of_the_log_first(self):
        state = {"mode": "watch-only", "since": "2026-10-31T00:10:00+06:00",
                 "circuits": [{"id": "meetings", "name": "Meetings", "units": ["blu-gate.service"], "in_bps": 1200,
                               "out_bps": 300, "in_bytes": 10, "out_bytes": 5, "peak_out_bps": 900, "updated": "x"}]}
        (self.root / "breakers/state.json").write_text(json.dumps(state))
        lines = [json.dumps({"t": f"2026-10-31T00:{m:02d}:00+06:00", "circuit": "meetings", "in_bps": m, "out_bps": 0,
                             "note": ""}) for m in range(80)]
        (self.root / "breakers/log.jsonl").write_text("\n".join(lines) + "\nnot json\n")
        seen = breakers.read(self.root)
        self.assertEqual(seen["mode"], "watch-only")
        self.assertEqual(seen["circuits"][0]["name"], "Meetings")
        self.assertEqual(len(seen["log"]), breakers.LOG_LINES)
        self.assertEqual(seen["log"][0]["in_bps"], 79)                    # the newest first

    def test_with_no_blu_there_is_nothing_and_it_says_so(self):
        seen = breakers.read(Path(tempfile.mkdtemp()))
        self.assertEqual(seen, {"mode": None, "since": None, "circuits": [], "log": []})
        bridge = SecurityBridge(TimeKeeper(), Preferences(), reader=lambda: seen)
        self.assertEqual(json.loads(bridge.circuits()), seen)


class Player:
    def __init__(self):
        self.played, self.stopped = [], 0

    def play(self, path, play_id=""):
        self.played.append(str(path))
        return {"ok": True}

    def stop(self):
        self.stopped += 1


class MeetTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.home = Path(tempfile.mkdtemp(prefix="bluaos-home-"))
        self.env = mock.patch.dict(os.environ, {"BLUAOS_BLU_ROOT": tempfile.mkdtemp(prefix="blu-root-")})
        self.env.start()

        class Rec:
            code = None
            def poll(self): return self.code
            def send_signal(self, sig): self.code = 0
            def kill(self): self.code = -9

        self.meeting = MeetingService(lambda: self.home, launch=lambda argv, env: Rec(),
                                      clock=lambda: datetime(2026, 10, 31, 9, 30))
        self.link = HeardLink()
        self.player = Player()
        self.bridge = MeetBridge(self.meeting, self.player, self.link, TimeKeeper(), Preferences())

    def tearDown(self):
        self.env.stop()
        super().tearDown()

    def test_a_meeting_is_listed_played_and_its_recordings_deleted_by_the_owner(self):
        self.meeting.start()
        (self.home / "Meetings/2026-10-31-0930/audio.flac").write_bytes(b"fLaC")
        self.meeting.stop()
        rows = json.loads(self.bridge.meetings())
        self.assertEqual(rows[0]["id"], "2026-10-31-0930")
        self.assertTrue(json.loads(self.bridge.play("2026-10-31-0930"))["ok"])
        self.assertEqual(self.player.played, [str(self.home / "Meetings/2026-10-31-0930/audio.flac")])
        self.assertTrue(json.loads(self.bridge.remove("2026-10-31-0930"))["ok"])
        self.assertEqual(self.link.said[-1], {"type": "delete-recording", "id": "2026-10-31-0930"})
        self.assertEqual(json.loads(self.bridge.meetings()), [])
        self.assertEqual(json.loads(self.bridge.play("2026-10-31-0930"))["error"], "unknown")


if __name__ == "__main__":
    unittest.main()

"""Meeting mode (bluaos/meeting.py): the recorder started and stopped as Blu's docs/LINK.md says, the meeting's folder
in Home, the language chosen before it starts, what Blu says of it, and deleting its recordings."""

import json
import os
import signal
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import qt_support  # noqa: F401  (sets up headless Qt; must come first)

from bluaos import meeting
from bluaos.meeting import MeetingService, new_id, recorder_command

T0 = datetime(2026, 10, 31, 9, 30, 12)


class FakeRecorder:
    def __init__(self, argv, env):
        self.argv, self.env = argv, env
        self.signals: list = []
        self.code = None
        self.killed = False

    def poll(self):
        return self.code

    def send_signal(self, sig):
        self.signals.append(sig)

    def kill(self):
        self.killed = True
        self.code = -9


class MeetingCase(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.home = Path(tempfile.mkdtemp(prefix="bluaos-home-"))
        self.root = Path(tempfile.mkdtemp(prefix="blu-root-"))
        self.env = mock.patch.dict(os.environ, {"BLUAOS_BLU_ROOT": str(self.root), "BLUAOS_BLU_CODE": "/opt/blu-test"})
        self.env.start()
        self.started: list[FakeRecorder] = []
        self.now = T0
        self.service = MeetingService(lambda: self.home, launch=self.launch, clock=lambda: self.now)

    def tearDown(self):
        self.env.stop()
        super().tearDown()

    def launch(self, argv, env):
        recorder = FakeRecorder(argv, env)
        self.started.append(recorder)
        return recorder


class StartAndStopTests(MeetingCase):
    def test_on_the_recorder_starts_at_once_as_the_link_says(self):
        result = self.service.start()
        self.assertTrue(result["ok"])
        self.assertEqual(result["id"], "2026-10-31-0930")
        argv = self.started[0].argv
        self.assertEqual(argv[1:3], ["-m", "blu.meet.recorder"])
        self.assertEqual(argv[3:], ["--id", "2026-10-31-0930", "--kind", "offline", "--language", "bn",
                                    "--out", str(self.home / "Meetings" / "2026-10-31-0930"),
                                    "--pieces", str(self.root / "room/quarantine/meet/2026-10-31-0930")])
        self.assertTrue(self.started[0].env["PYTHONPATH"].startswith("/opt/blu-test"))
        record = json.loads((self.home / "Meetings/2026-10-31-0930/meeting.json").read_text())
        self.assertEqual((record["kind"], record["language"], record["started"]), ("offline", "bn", "2026-10-31T09:30:12"))
        self.assertTrue(self.service.on)
        self.assertEqual(self.service.start()["error"], "already_on")

    def test_an_online_meeting_records_the_screen_too(self):
        self.service.start("online", "en", "https://meet.google.com/abc-defg-hij")
        self.assertIn("--screen", self.started[0].argv)
        self.assertEqual(self.service.current["link"], "https://meet.google.com/abc-defg-hij")

    def test_off_the_recorder_is_asked_to_finish_its_files(self):
        self.service.start()
        self.now = T0 + timedelta(minutes=42)
        result = self.service.stop()
        self.assertEqual(self.started[0].signals, [signal.SIGTERM])
        self.assertEqual((result["ended"], result["recorder"]), ("2026-10-31T10:12:12", "stopped"))
        self.assertFalse(self.service.on)
        record = json.loads((self.home / "Meetings/2026-10-31-0930/meeting.json").read_text())
        self.assertEqual(record["ended"], "2026-10-31T10:12:12")
        self.assertEqual(self.service.stop()["error"], "not_on")

    def test_a_recorder_that_does_not_stop_is_killed_after_its_grace(self):
        with mock.patch.object(meeting, "STOP_GRACE_MS", 30):
            self.service.start()
            self.service.stop()
            qt_support.settle(120)
        self.assertTrue(self.started[0].killed)

    def test_a_recorder_that_stops_by_itself_is_said(self):
        failed = []
        self.service.failed.connect(failed.append)
        self.service.start()
        self.started[0].code = 1
        self.service._look()
        self.assertEqual(failed, ["2026-10-31-0930"])
        self.assertEqual(self.service.current["recorder"], "failed")

    def test_two_meetings_in_one_minute_have_names_of_their_own(self):
        self.service.start()
        self.service.stop()
        self.service.start()
        self.assertEqual(self.service.current["id"], "2026-10-31-0930-2")
        self.assertEqual(new_id(T0, self.home / "nowhere"), "2026-10-31-0930")

    def test_the_language_is_chosen_before_the_meeting_and_kept(self):
        self.assertEqual(self.service.language, "bn")                  # Bangla unless English is chosen
        self.assertTrue(self.service.set_language("en"))
        self.assertFalse(self.service.set_language("fr"))
        self.service.start()
        self.assertEqual(self.service.current["language"], "en")
        self.assertFalse(self.service.set_language("bn"))              # not in the middle of one

    def test_the_interpreter_can_be_blus_own(self):
        with mock.patch.dict(os.environ, {"BLUAOS_BLU_PYTHON": "/opt/blu/venv/bin/python3"}):
            argv, _env = recorder_command("2026-10-31-0930", "offline", "bn", Path("/a"), Path("/b"))
        self.assertEqual(argv[0], "/opt/blu/venv/bin/python3")


class KeptTests(MeetingCase):
    def test_meetings_are_listed_newest_first_with_what_blu_said_and_its_notes(self):
        self.service.start()
        (self.home / "Meetings/2026-10-31-0930/audio.flac").write_bytes(b"f" * 1000)
        self.service.stop()
        self.now = T0 + timedelta(hours=2)
        self.service.start("online", "en")
        self.service.take_blu_state({"type": "meeting-state", "id": "2026-10-31-0930", "on": False, "pieces": 12,
                                     "transcribed": 12, "status": "notes ready", "notes": "x"})
        notes = self.root / "room/out/meet/2026-10-31-0930/notes.json"
        notes.parent.mkdir(parents=True)
        notes.write_text(json.dumps({"form": "meeting-notes", "meeting": "2026-10-31-0930", "summary": "Delivery on Sunday."}))
        rows = self.service.meetings()
        self.assertEqual([r["id"] for r in rows], ["2026-10-31-1130", "2026-10-31-0930"])
        self.assertTrue(rows[0]["on"])
        self.assertEqual(rows[1]["files"], {"audio.flac": 1000})
        self.assertEqual(rows[1]["blu"]["status"], "notes ready")
        self.assertEqual(rows[1]["notes"]["summary"], "Delivery on Sunday.")

    def test_deleting_takes_the_recordings_but_never_the_meeting_being_recorded(self):
        self.service.start()
        self.assertEqual(self.service.delete("2026-10-31-0930")["error"], "recording")
        self.service.stop()
        self.assertTrue(self.service.delete("2026-10-31-0930")["ok"])
        self.assertFalse((self.home / "Meetings/2026-10-31-0930").exists())
        for bad in ("../../etc", "", "2026-10-31-0930/../x", "nothing-here"):
            self.assertFalse(self.service.delete(bad)["ok"], bad)


if __name__ == "__main__":
    unittest.main()

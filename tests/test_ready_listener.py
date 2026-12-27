"""Blu always ready, the shell's side (bluaos/ready.py): Blu's ready recorder runs exactly while Blu is up, the
microphone switch is on, no meeting is recorded and push-to-talk is not held; it is stopped otherwise, and started
again, less and less often, when it stops by itself."""

import signal
import unittest

import qt_support  # noqa: F401  (sets up headless Qt; must come first)

from bluaos import ready
from bluaos.ready import ReadyListener
from test_talk import HeardLink, Process


class ReadyListenerTests(unittest.TestCase):
    def setUp(self):
        self.link = HeardLink(up=True)
        self.state = {"microphone": True, "meeting": False, "talking": False, "enabled": True, "language": "bn"}
        self.started: list[Process] = []
        self.listener = ReadyListener(
            self.link, microphone_on=lambda: self.state["microphone"], meeting_on=lambda: self.state["meeting"],
            talking=lambda: self.state["talking"], language=lambda: self.state["language"],
            launch=lambda argv, env: self.started.append(Process(argv)) or self.started[-1],
            is_enabled=lambda: self.state["enabled"])
        self.addCleanup(self.listener.close)

    def test_it_listens_from_the_start_with_the_microphone_on(self):
        self.listener.update()
        self.assertTrue(self.listener.listening)
        argv = self.started[0].argv
        self.assertEqual(argv[1:], ["-m", "blu.meet.recorder", "--kind", "ready", "--language", "bn"])
        self.listener.update()
        self.assertEqual(len(self.started), 1)                     # once, not again on every look

    def test_it_stops_for_a_meeting_the_microphone_off_push_to_talk_blu_away_or_the_setting(self):
        for key, value in (("meeting", True), ("microphone", False), ("talking", True), ("enabled", False)):
            self.listener.update()
            self.assertTrue(self.listener.listening, key)
            self.state[key] = value
            self.listener.update()
            self.assertFalse(self.listener.listening, key)
            self.assertEqual(self.started[-1].signals, [signal.SIGTERM], key)
            self.state[key] = not value
        self.listener.update()
        self.link.up = False
        self.link.connected.emit(False)
        self.assertFalse(self.listener.listening)

    def test_a_recorder_that_stops_by_itself_is_started_again_less_and_less_often(self):
        self.listener.update()
        self.started[0].code = 1
        self.listener._look()
        self.assertFalse(self.listener.listening)
        self.assertEqual(self.listener.retry_ms, ready.RETRY_MS * 2)
        self.listener._retry()
        self.assertTrue(self.listener.listening)
        self.assertEqual(len(self.started), 2)

    def test_the_command_runs_blus_own_code(self):
        argv, env = ready.ready_command("en")
        self.assertIn("--kind", argv)
        self.assertTrue(env["PYTHONPATH"].startswith(ready.blu_code()))
        self.assertEqual(ready.ready_command("xx")[0][-1], "bn")


if __name__ == "__main__":
    unittest.main()

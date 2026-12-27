"""Blu in the shell: meeting mode from the dock's Meeting button, and what Blu says over the link (the nucleus, the
microphone switch, notices), on the real ShellWindow (offscreen)."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import qt_support  # noqa: F401  (sets up headless Qt; must come first)

from bluaos import i18n
from bluaos.blulink import BluLink
from bluaos.shell.window import ShellWindow
from bluaos.state import BluState
from bluaos.stubs.controls import StubControlsSource
from bluaos.stubs.power import StubPowerSource


class HeardLink(BluLink):
    """A link that is up, and keeps what the shell says instead of sending it."""

    def __init__(self):
        super().__init__(None)
        self.up = True
        self.said: list[dict] = []

    def send(self, message: dict) -> bool:
        self.said.append(message)
        return True


class Recorder:
    def __init__(self):
        self.code = None
        self.signals = []

    def poll(self):
        return self.code

    def send_signal(self, sig):
        self.signals.append(sig)
        self.code = 0

    def kill(self):
        self.code = -9


class BluShellCase(qt_support.ConfigTestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix="blu-root-")
        cls.env = mock.patch.dict(os.environ, {"BLUAOS_BLU_ROOT": cls.root})
        cls.env.start()
        cls.link = HeardLink()
        cls.window = ShellWindow(power_source=StubPowerSource(), controls_source=StubControlsSource(), blu_link=cls.link)
        cls.window.resize(1600, 900)
        cls.window.windows.animate = False
        cls.window.show()
        cls.recorders: list = []
        cls.window.meeting._launch = lambda argv, env: cls.recorders.append(Recorder()) or cls.recorders[-1]
        qt_support.settle(200)

    @classmethod
    def tearDownClass(cls):
        if cls.window.meeting.on:
            cls.window.end_meeting()
        cls.window.windows.close_all()
        cls.window._leaving = True
        cls.window.close()
        cls.env.stop()

    def setUp(self):
        super().setUp()
        self.link.said.clear()
        if self.window.meeting.on:
            self.window.end_meeting()
        self.window.controls.set_on("microphone", False)
        self.link.said.clear()


class MeetingModeTests(BluShellCase):
    def test_the_meeting_button_records_at_once_with_the_microphone_on_and_blu_told(self):
        area = self.window.stage.areas["meeting"]
        area.toggle_asked.emit()                                  # (the button, pressed)
        meeting = self.window.meeting.current
        self.assertIsNotNone(meeting)
        self.assertEqual(len(self.recorders) and self.recorders[-1].code, None)
        self.assertTrue(self.window.controls.control("microphone").on)      # the top bar shows it
        self.assertEqual(self.window.presence.state, BluState.LISTENING)
        self.assertTrue(self.window.notice.is_up())
        self.assertEqual(self.window.notice.title, i18n.tr("meeting.consent.title", "en"))
        self.assertEqual(self.link.said[-1], {"type": "meeting", "on": True, "id": meeting["id"], "kind": "offline",
                                              "language": "bn", "link": None})
        self.assertEqual(area.meeting["id"], meeting["id"])

        area.toggle_asked.emit()
        self.assertIsNone(self.window.meeting.current)
        self.assertFalse(self.window.controls.control("microphone").on)     # back as it was
        self.assertEqual(self.window.presence.state, BluState.IDLE)
        self.assertEqual(self.link.said[-1]["on"], False)
        self.assertTrue((Path(self.window._storage.home()) / "Meetings" / meeting["id"] / "meeting.json").exists())

    def test_a_microphone_already_on_stays_on_after_the_meeting(self):
        self.window.controls.set_on("microphone", True)
        self.window.toggle_meeting()
        self.window.toggle_meeting()
        self.assertTrue(self.window.controls.control("microphone").on)

    def test_the_language_is_chosen_on_the_button_before_the_meeting(self):
        area = self.window.stage.areas["meeting"]
        area.language_asked.emit("en")
        self.assertEqual(area.chosen, "en")
        self.window.toggle_meeting()
        self.assertEqual(self.link.said[-1]["language"], "en")
        self.window.toggle_meeting()
        area.language_asked.emit("bn")

    def test_blu_coming_back_is_told_of_the_meeting_on(self):
        self.window.toggle_meeting()
        self.link.said.clear()
        self.link.connected.emit(True)
        told = [m for m in self.link.said if m["type"] == "meeting"]
        self.assertTrue(told and told[0]["on"])
        self.assertEqual(self.link.said[-1], {"type": "meeting-passcode", "meeting": told[0]["id"], "set": False})


class WhatBluSaysTests(BluShellCase):
    def test_blus_state_is_the_nucleus_and_an_unknown_one_is_ignored(self):
        self.link.take('{"type": "state", "state": "hand-raised"}')
        self.assertEqual(self.window.presence.state, BluState.HAND_RAISED)
        self.link.take('{"type": "state", "state": "dancing"}')
        self.assertEqual(self.window.presence.state, BluState.HAND_RAISED)
        self.link.take('{"type": "state", "state": "idle"}')

    def test_blu_asks_for_the_microphone_through_the_one_switch(self):
        self.link.take('{"type": "microphone", "want": true, "why": "talk"}')
        self.assertTrue(self.window.controls.control("microphone").on)
        self.link.take('{"type": "microphone", "want": false, "why": "talk"}')
        self.assertFalse(self.window.controls.control("microphone").on)

    def test_a_notice_from_blu_is_said_for_a_moment(self):
        self.link.take('{"type": "notice", "title": "Notes ready", "body": "The 31 Oct meeting", "level": "info"}')
        self.assertTrue(self.window.notice.is_up())
        self.assertEqual((self.window.notice.title, self.window.notice.body), ("Notes ready", "The 31 Oct meeting"))


class FakeVault:
    PASSCODE = "4321"

    def __init__(self):
        self.asked: list[dict] = []
        self.unlocked = False

    def status(self):
        return {"ok": True, "set_up": True, "unlocked": self.unlocked, "names": ["meeting-passcode"]}

    def ask(self, request):
        self.asked.append(request)
        return {"ok": True}

    def check_passcode(self, value, meeting_id=""):
        self.asked.append({"op": "check", "meeting": meeting_id})
        return "ok" if value == self.PASSCODE else "failed"

    def put_passcode(self, meeting_id, value):
        self.asked.append({"op": "put", "meeting": meeting_id})          # (the value is not kept, even here)
        return self.unlocked

    def remove_passcode(self, meeting_id):
        self.asked.append({"op": "remove", "meeting": meeting_id})
        return True


class PasscodeTests(BluShellCase):
    def setUp(self):
        super().setUp()
        self.window.vault = FakeVault()

    def test_blu_asks_and_only_the_result_goes_back(self):
        self.link.take('{"type": "passcode", "meeting": "2026-10-31-0930", "question": "the client\'s budget"}')
        self.assertTrue(self.window.secret.is_up())
        self.window.secret.fields["passcode"].setText("4321")
        self.window.secret.submit()
        self.assertFalse(self.window.secret.is_up())
        self.assertEqual(self.link.said[-1], {"type": "passcode", "meeting": "2026-10-31-0930", "result": "ok"})
        self.assertNotIn("4321", json.dumps(self.link.said))

    def test_a_wrong_one_and_a_cancelled_one(self):
        self.link.take('{"type": "passcode", "meeting": "m", "question": "salaries"}')
        self.window.secret.fields["passcode"].setText("0000")
        self.window.secret.submit()
        self.assertEqual(self.link.said[-1]["result"], "failed")
        self.link.take('{"type": "passcode", "meeting": "m", "question": "salaries"}')
        self.window.secret.dismiss()
        self.assertEqual(self.link.said[-1]["result"], "cancelled")

    def test_a_meeting_is_given_its_own_passcode_which_goes_when_it_ends(self):
        self.window.vault.unlocked = True
        meeting = self.window.toggle_meeting()                 # recording starts at once, then the card asks
        self.assertTrue(meeting["ok"])
        self.assertEqual(self.window.secret.mode, "meeting")
        self.window.secret.fields["passcode"].setText("7531")
        self.window.secret.fields["passcode_again"].setText("7531")
        self.window.secret.submit()
        self.assertIn({"op": "put", "meeting": meeting["id"]}, self.window.vault.asked)
        self.assertEqual(self.link.said[-1], {"type": "meeting-passcode", "meeting": meeting["id"], "set": True})
        self.assertNotIn("7531", json.dumps(self.link.said))
        self.link.take(json.dumps({"type": "passcode", "meeting": meeting["id"], "question": "the budget"}))
        self.window.secret.fields["passcode"].setText("7531")
        self.window.secret.submit()
        self.assertIn({"op": "check", "meeting": meeting["id"]}, self.window.vault.asked)
        self.window.toggle_meeting()
        self.assertEqual(self.window.vault.asked[-1], {"op": "remove", "meeting": meeting["id"]})

    def test_no_passcode_for_a_meeting_is_said_to_blu(self):
        meeting = self.window.toggle_meeting()
        self.window.secret.dismiss()                           # "No passcode"
        self.assertEqual(self.link.said[-1], {"type": "meeting-passcode", "meeting": meeting["id"], "set": False})
        self.window.toggle_meeting()

    def test_a_locked_vault_means_no_passcode(self):
        meeting = self.window.toggle_meeting()                 # the vault is locked (FakeVault.unlocked False)
        self.window.secret.fields["passcode"].setText("7531")
        self.window.secret.fields["passcode_again"].setText("7531")
        self.window.secret.submit()
        self.assertEqual(self.link.said[-1], {"type": "meeting-passcode", "meeting": meeting["id"], "set": False})
        self.window.toggle_meeting()

    def test_passcodes_left_from_a_meeting_the_shell_stopped_in_are_forgotten_on_unlock(self):
        names = ["meeting-passcode:2026-11-03-1025", "mail"]
        self.window.vault.status = lambda: {"ok": True, "set_up": True, "unlocked": True, "names": names}
        self.window._forget_old_passcodes()
        self.assertEqual(self.window.vault.asked, [{"op": "remove", "meeting": "2026-11-03-1025"}])

    def test_passcodes_the_messenger_keeps_for_meetings_still_to_come_are_not_forgotten(self):
        names = ["meeting-passcode:2026-11-03-1025", "meeting-passcode:te-20261104170000-1"]
        self.window.vault.status = lambda: {"ok": True, "set_up": True, "unlocked": True, "names": names}
        self.window._forget_old_passcodes()
        self.assertEqual(self.window.vault.asked, [{"op": "remove", "meeting": "2026-11-03-1025"}])

    def test_a_meeting_the_admin_sent_is_joined_with_its_kept_passcode_and_asks_for_none(self):
        joined = []
        self.window.meet_driver.join = lambda link, language="en": joined.append(link) or {"ok": True}
        self.link.take(json.dumps({"type": "join", "id": "s1-202611051030", "link": "https://meet.google.com/abc-defg-hij",
                                   "kind": "online", "language": "en", "title": "Sales", "passcode": "te-1"}))
        self.assertEqual(joined, ["https://meet.google.com/abc-defg-hij"])
        meeting = self.window.meeting.current
        self.assertEqual((meeting["kind"], meeting["link"]), ("online", "https://meet.google.com/abc-defg-hij"))
        self.assertFalse(self.window.secret.is_up())                     # no card: the passcode came with the invitation
        self.assertIn({"type": "meeting-passcode", "meeting": meeting["id"], "set": True}, self.link.said)
        self.link.take(json.dumps({"type": "passcode", "meeting": meeting["id"], "question": "the budget"}))
        self.window.secret.fields["passcode"].setText("4321")
        self.window.secret.submit()
        self.assertIn({"op": "check", "meeting": "te-1"}, self.window.vault.asked)   # checked against the kept one
        self.window.meet_driver.stage = "idle"
        self.window.toggle_meeting()
        self.assertIn({"op": "remove", "meeting": "te-1"}, self.window.vault.asked)

    def test_blus_google_account_comes_from_accounts_and_the_vault(self):
        from bluaos import settings
        settings.put("accounts", {"admin": {}, "blu": {"google": {"address": "company@example.com"}}})
        self.window.vault.ask = lambda request: ({"ok": True, "value": "pw"}
                                                 if request == {"op": "get", "name": "account:google:password"} else {"ok": False})
        self.assertEqual(self.window._google_credentials(), ("company@example.com", "pw"))

    def test_the_vault_app_unlocks_a_locked_vault(self):
        self.window.open_vault()                 # (Security's "Blu's vault" button)
        self.assertTrue(self.window.secret.is_up())
        self.assertEqual(self.window.secret.mode, "unlock")
        self.window.secret.fields["passphrase"].setText("a long passphrase")
        self.window.secret.submit()
        self.assertEqual(self.window.vault.asked[-1], {"op": "unlock", "passphrase": "a long passphrase"})
        self.assertFalse(self.window.secret.is_up())


if __name__ == "__main__":
    unittest.main()


class AgentCursorInTheShellTests(BluShellCase):
    """Blu's agent cursor through the shell: Blu takes the mouse over its link, its label follows its pointer, the person
    moving brings the card, and the choice goes back to Blu (a stand-in pointer: bluaos/system/pointers.py is proved on
    a real X server in tests/test_agentcursor.py)."""

    def setUp(self):
        super().setUp()
        from test_agentcursor import Pointers
        self.made = []
        self.window._make_agent_pointers = lambda label: self.made.append(Pointers(label)) or self.made[-1]

    def tearDown(self):
        self.window.agent_cursor.close()
        self.window.agent_card.hide()
        super().tearDown()

    def test_blu_takes_the_mouse_works_and_the_person_wins(self):
        self.link.take(json.dumps({"type": "cursor-take", "id": "t1", "why": "Filling the form", "can_background": False}))
        granted = self.link.said[-1]
        self.assertEqual(granted["type"], "cursor-granted")
        self.assertTrue(granted["screens"])                                     # the shell's own screens
        session = granted["session"]
        self.link.take(json.dumps({"type": "cursor-move", "id": "m", "session": session, "x": 300, "y": 200}))
        label = self.window._agent_labels[session]
        self.assertEqual((label.isVisible(), label.pos().x(), label.pos().y()), (True, 318, 220))
        self.window.agent_cursor.person_input("motion")
        self.assertEqual(self.link.said[-1]["type"], "cursor-paused")
        self.assertTrue(self.window.agent_card.isVisible())
        self.assertFalse(self.window.agent_card.buttons["background"].isEnabled())   # it said it can't
        self.window.agent_card.buttons["give-back"].click()
        self.assertEqual(self.link.said[-1], {"type": "cursor-revoked", "session": session, "reason": "person"})
        self.assertFalse(self.window.agent_card.isVisible())
        self.assertNotIn(session, self.window._agent_labels)

    def test_blu_going_away_ends_its_cursor(self):
        self.link.take(json.dumps({"type": "cursor-take", "id": "t1", "why": "x"}))
        self.assertEqual(len(self.window.agent_cursor.sessions), 1)
        self.window._blu_connected(False)
        self.assertEqual(self.window.agent_cursor.sessions, {})


class NoticeArtTests(unittest.TestCase):
    def test_every_notice_the_window_says_has_art_that_exists(self):
        """A notice draws its art from icons.ART; a name not there fails as it is drawn, which ends the shell (it did:
        1.2.25.5's first VM test, the meeting passcode's notice)."""
        import re
        from bluaos import icons
        text = (Path(__file__).resolve().parents[1] / "bluaos/shell/window.py").read_text()
        named = set(re.findall(r'notice\.say\(\s*"[^"]*",\s*"([^"]+)"', text))
        self.assertTrue(named)
        self.assertEqual(sorted(n for n in named if n not in icons.ART), [])

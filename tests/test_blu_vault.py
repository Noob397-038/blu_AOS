"""The passcode page and Blu's vault (bluaos/bluvault.py, bluaos/shell/secret.py): one request a line to the vault, the
passcode checked there and only the result told to Blu, what is typed never kept, the vault set up and unlocked."""

import json
import os
import socketserver
import tempfile
import threading
import unittest
from pathlib import Path

import qt_support  # noqa: F401  (sets up headless Qt; must come first)
from PyQt6.QtWidgets import QWidget

from bluaos import bluvault
from bluaos.shell.secret import SecretDialog


class FakeVault(socketserver.ThreadingUnixStreamServer):
    """A vault that knows one meeting's passcode and keeps every request it was asked."""

    daemon_threads = True

    def __init__(self, path: str):
        self.asked: list[dict] = []
        self.passcode = "4321"
        self.unlocked = False
        vault = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                request = json.loads(self.rfile.readline())
                vault.asked.append(request)
                op = request.get("op")
                if op == "status":
                    reply = {"ok": True, "set_up": True, "unlocked": vault.unlocked, "names": ["meeting-passcode"]}
                elif op == "check":
                    if request.get("name") != "meeting-passcode:m1":
                        reply = {"ok": False, "error": "no such secret"}
                    else:
                        reply = {"ok": True, "match": request.get("value") == vault.passcode}
                elif op in ("put", "remove"):
                    reply = {"ok": True}
                elif op == "unlock":
                    vault.unlocked = request.get("passphrase") == "a long passphrase"
                    reply = {"ok": True} if vault.unlocked else {"ok": False, "error": "wrong"}
                else:
                    reply = {"ok": False, "error": "unknown"}
                self.wfile.write((json.dumps(reply) + "\n").encode())

        super().__init__(path, Handler)


class VaultClientTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = str(Path(self.dir.name) / "vault.sock")
        self.vault = FakeVault(self.path)
        threading.Thread(target=self.vault.serve_forever, daemon=True).start()

    def tearDown(self):
        self.vault.shutdown()
        self.vault.server_close()
        self.dir.cleanup()

    def test_the_passcode_is_checked_by_the_vault_and_only_the_answer_comes_back(self):
        self.assertEqual(bluvault.check_passcode("4321", "m1", self.path), "ok")
        self.assertEqual(bluvault.check_passcode("0000", "m1", self.path), "failed")
        self.assertEqual(bluvault.check_passcode("", "m1", self.path), "failed")       # nothing typed: never asked
        self.assertEqual(bluvault.check_passcode("4321", "m2", self.path), "unavailable")   # none given for m2
        self.assertEqual([r["op"] for r in self.vault.asked], ["check", "check", "check"])
        self.assertEqual(self.vault.asked[0], {"op": "check", "name": "meeting-passcode:m1", "value": "4321"})

    def test_a_meetings_passcode_is_put_check_only_and_removed(self):
        self.assertTrue(bluvault.put_passcode("m1", "7531", self.path))
        self.assertFalse(bluvault.put_passcode("m1", "", self.path))                  # nothing typed: never asked
        self.assertTrue(bluvault.remove_passcode("m1", self.path))
        self.assertEqual(self.vault.asked, [{"op": "put", "name": "meeting-passcode:m1", "value": "7531", "reader": ""},
                                            {"op": "remove", "name": "meeting-passcode:m1"}])

    def test_status_and_unlock(self):
        self.assertTrue(bluvault.status(self.path)["set_up"])
        self.assertEqual(bluvault.ask({"op": "unlock", "passphrase": "wrong"}, self.path)["error"], "wrong")
        self.assertTrue(bluvault.ask({"op": "unlock", "passphrase": "a long passphrase"}, self.path)["ok"])

    def test_with_no_vault_it_says_so(self):
        self.assertEqual(bluvault.ask({"op": "status"}, str(Path(self.dir.name) / "none.sock")), {"ok": False, "error": "no_vault"})
        self.assertEqual(bluvault.check_passcode("4321", "m1", str(Path(self.dir.name) / "none.sock")), "unavailable")


class SecretDialogTests(qt_support.ConfigTestCase):
    def setUp(self):
        super().setUp()
        self.room = QWidget()
        self.room.resize(1200, 800)
        self.room.show()
        self.card = SecretDialog(self.room)
        self.answers, self.cancels = [], []
        self.card.answered.connect(lambda mode, values: self.answers.append((mode, dict(values))))
        self.card.cancelled.connect(self.cancels.append)

    def tearDown(self):
        self.room.close()
        super().tearDown()

    def test_the_passcode_is_masked_used_once_and_gone_from_the_screen(self):
        self.card.ask("passcode", "en", "the budget")
        field = self.card.fields["passcode"]
        self.assertEqual(field.echoMode(), field.EchoMode.Password)
        self.assertIn("the budget", self.card.body.text())
        field.setText("4321")
        self.card.submit()
        self.assertEqual(self.answers, [("passcode", {"passcode": "4321"})])
        self.assertEqual(field.text(), "")

    def test_setup_asks_twice_for_the_passphrase_only(self):
        self.card.ask("setup", "bn")
        f = self.card.fields
        self.assertEqual(set(f), {"passphrase", "passphrase_again"})          # no fixed meeting passcode any more
        f["passphrase"].setText("one"); f["passphrase_again"].setText("two")
        self.card.submit()
        self.assertEqual(self.answers, [])
        self.assertTrue(self.card.message.text())
        self.assertTrue(all(field.text() == "" for field in f.values()))
        f["passphrase"].setText("a long passphrase"); f["passphrase_again"].setText("a long passphrase")
        self.card.submit()
        self.assertEqual(self.answers, [("setup", {"passphrase": "a long passphrase"})])

    def test_a_meetings_passcode_is_asked_twice_and_none_is_a_choice(self):
        self.card.ask("meeting", "en")
        f = self.card.fields
        self.assertEqual(self.card.cancel.text(), "No passcode")
        f["passcode"].setText("7531"); f["passcode_again"].setText("7351")
        self.card.submit()
        self.assertEqual(self.answers, [])
        f["passcode"].setText("7531"); f["passcode_again"].setText("7531")
        self.card.submit()
        self.assertEqual(self.answers, [("meeting", {"passcode": "7531"})])
        self.card.ask("meeting", "bn")
        self.card.dismiss()
        self.assertEqual(self.cancels, ["meeting"])

    def test_cancel_says_so(self):
        self.card.ask("passcode", "en")
        self.card.dismiss()
        self.assertEqual(self.cancels, ["passcode"])
        self.assertFalse(self.card.is_up())


if __name__ == "__main__":
    unittest.main()

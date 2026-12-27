"""The link to Blu (bluaos/blulink.py): JSON lines over a Unix socket, each message of Blu's on its own signal, a
hello each time it comes up, and nothing at all when Blu is not there."""

import json
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

import qt_support  # noqa: F401  (sets up headless Qt; must come first)
from PyQt6.QtCore import QCoreApplication
from PyQt6.QtNetwork import QLocalServer

from bluaos.blulink import BluLink, link_path


class FakeBlu:
    """Blu's end of the link: a local server that keeps what it hears and says what it is told to."""

    def __init__(self, path: str):
        self.server = QLocalServer()
        QLocalServer.removeServer(path)
        assert self.server.listen(path), self.server.errorString()
        self.peer = None
        self.heard: list[dict] = []
        self.server.newConnection.connect(self._take)

    def _take(self):
        self.peer = self.server.nextPendingConnection()
        self.peer.readyRead.connect(self._read)

    def _read(self):
        for line in bytes(self.peer.readAll()).decode().splitlines():
            self.heard.append(json.loads(line))

    def tell(self, *lines: str) -> None:
        deadline = time.monotonic() + 10                     # on a busy machine the connection may not be taken yet
        while self.peer is None and time.monotonic() < deadline:
            QCoreApplication.processEvents()
            time.sleep(0.01)
        self.peer.write("".join(line + "\n" for line in lines).encode())
        self.peer.flush()

    def close(self):
        if self.peer is not None:
            self.peer.disconnectFromServer()
        self.server.close()


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = str(Path(self.dir.name) / "link.sock")
        self.blu = FakeBlu(self.path)
        self.link = BluLink(self.path, hello=lambda: {"language": "bn", "version": "1.2.21.1"})
        self.seen: list[tuple] = []
        for name in ("state", "notice", "say", "approvals", "microphone", "passcode", "play", "meeting_state", "browser"):
            getattr(self.link, name).connect(lambda message, name=name: self.seen.append((name, message)))
        self.link.chime.connect(lambda: self.seen.append(("chime", None)))
        qt_support.settle(150)

    def tearDown(self):
        self.link.close()
        self.blu.close()
        self.dir.cleanup()

    def test_it_comes_up_and_says_hello_first(self):
        self.assertTrue(self.link.up)
        self.assertEqual(self.blu.heard[0], {"type": "hello", "language": "bn", "version": "1.2.21.1"})

    def test_each_of_blus_messages_comes_on_its_own_signal(self):
        self.blu.tell('{"type": "state", "state": "hand-raised"}',
                      '{"type": "notice", "title": "Notes ready", "body": "31 Oct", "level": "info"}',
                      '{"type": "say", "id": "s1", "text": "Done.", "kind": "reply"}',
                      '{"type": "approvals", "cards": [{"id": "c1"}, "not a card"]}',
                      '{"type": "microphone", "want": true, "why": "meeting"}',
                      '{"type": "passcode", "meeting": "2026-10-31-0930", "question": "the budget"}',
                      '{"type": "play", "id": "p1", "path": "/var/lib/blu/room/out/voice/p1.wav"}',
                      '{"type": "chime"}',
                      '{"type": "meeting-state", "id": "2026-10-31-0930", "on": true, "pieces": 3}',
                      '{"type": "browser", "action": "raise-hand"}')
        qt_support.settle(150)
        self.assertEqual([name for name, _ in self.seen],
                         ["state", "notice", "say", "approvals", "microphone", "passcode", "play", "chime",
                          "meeting_state", "browser"])
        self.assertEqual(self.seen[0][1], "hand-raised")
        self.assertEqual(self.seen[3][1], [{"id": "c1"}])                 # only cards: the rest is dropped

    def test_what_is_not_a_message_is_dropped_and_a_line_may_come_in_parts(self):
        self.blu.tell("not json", "[1, 2]", '{"no": "type"}', '{"type": "unknown-yet"}')
        self.blu.peer.write(b'{"type": "sta')
        self.blu.peer.flush()
        qt_support.settle(80)
        self.blu.tell('te", "state": "thinking"}')
        qt_support.settle(120)
        self.assertEqual(self.seen, [("state", "thinking")])

    def test_it_says_what_the_shell_sends_and_nothing_while_blu_is_away(self):
        self.assertTrue(self.link.send({"type": "talk", "text": "কেমন আছ?"}))
        qt_support.settle(100)
        self.assertEqual(self.blu.heard[-1], {"type": "talk", "text": "কেমন আছ?"})
        downs = []
        self.link.connected.connect(downs.append)
        self.blu.close()
        qt_support.settle(150)
        self.assertEqual(downs, [False])
        self.assertFalse(self.link.up)
        self.assertFalse(self.link.send({"type": "talk", "text": "lost"}))

    def test_it_comes_back_when_blu_does(self):
        self.blu.close()
        qt_support.settle(100)
        self.blu = FakeBlu(self.path)
        self.link._try()                         # (the five-second retry, at once)
        qt_support.settle(150)
        self.assertTrue(self.link.up)
        self.assertEqual(self.blu.heard[0]["type"], "hello")


class NoBluTests(unittest.TestCase):
    def test_a_link_with_no_path_never_connects_and_sends_nothing(self):
        link = BluLink(None)
        qt_support.settle(50)
        self.assertFalse(link.up)
        self.assertFalse(link.send({"type": "talk", "text": "hello"}))
        link.close()

    def test_the_machines_link_unless_told_otherwise(self):
        with unittest.mock.patch.dict("os.environ", {}, clear=False) as env:
            env.pop("BLUAOS_BLU_LINK", None)
            self.assertEqual(link_path(), "/run/blu/link.sock")
            env["BLUAOS_BLU_LINK"] = "/tmp/elsewhere.sock"
            self.assertEqual(link_path(), "/tmp/elsewhere.sock")


if __name__ == "__main__":
    unittest.main()

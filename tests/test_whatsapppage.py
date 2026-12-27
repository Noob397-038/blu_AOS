"""Blu's WhatsApp (bluaos/whatsapppage.py, bluaos/shell/whatsapp_web.py), on a page standing in for WhatsApp Web
(tests/data/whatsapp-test/index.html), served the way WhatsApp is (an address, a "send?phone=" chat): until Blu's
number is linked it says so and reads nothing; once linked it opens the admin's chat and no other, hands the new
messages there (never what was there before) to Blu's messenger, and types Blu's answers there and sends them. Blu's
own number does not exist yet, so WhatsApp itself is not tried."""

import json
import shutil
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import qt_support  # noqa: F401  (sets up headless Qt; must come first)

from bluaos import whatsapppage
from bluaos.shell.whatsapp_web import WhatsAppWeb, chrome_agent
from bluaos.whatsapppage import WhatsAppDriver, chat_url

PAGE = (Path(__file__).resolve().parent / "data" / "whatsapp-test" / "index.html").read_bytes()
ADMIN, BLU, OTHER = "+8801711000001", "+8801711000002", "+8801999000003"


class StandIn(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(PAGE)))
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, *args):
        pass


class Store(dict):
    def put(self, key, value):
        self[key] = value
        return True


class Reach:
    """Blu's messenger, as the driver sees it: what it was handed, and the answers it has waiting."""

    def __init__(self):
        self.calls, self.outbox = [], []

    def __call__(self, request):
        self.calls.append(request)
        if request["op"] == "whatsapp-in":
            return {"ok": True, "taken": len(request["messages"])}
        if request["op"] == "whatsapp-out":
            return {"ok": True, "answers": list(self.outbox)}
        if request["op"] == "whatsapp-sent":
            self.outbox = [a for a in self.outbox if a["ref"] not in request["refs"]]
            return {"ok": True, "sent": 1}
        return {"ok": False}

    def handed(self):
        return [m["text"] for c in self.calls if c["op"] == "whatsapp-in" for m in c["messages"]]


class WhatsAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), StandIn)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}/"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bluaos-wa-"))
        self.store = Store()
        self.web = WhatsAppWeb(root=self.tmp / "web", base=self.base, store=self.store)
        self.reach = Reach()
        self.seen = {}
        self.numbers = (BLU, ADMIN)
        patch = mock.patch.object(whatsapppage, "REOPEN_MS", 400)
        patch.start()
        self.addCleanup(patch.stop)
        self.driver = WhatsAppDriver(self.web.open, self.web.run, lambda: self.numbers, reach=self.reach,
                                     seen=(lambda: self.seen.get("ids"), lambda ids: self.seen.__setitem__("ids", ids)),
                                     paused=self.web.card_shown, base=self.base, look_ms=150)

    def tearDown(self):
        self.driver.stop()
        self.web.forget()
        qt_support.settle(100)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def js(self, code: str):
        out = []
        self.web.page().runJavaScript(code, out.append)
        qt_support.wait_until(lambda: out, 5000)
        return out[0]

    def url(self) -> str:
        return self.web.page().url().toString()

    def linked(self) -> None:
        """Blu's number linked (as the phone would), with two messages in the admin's chat from before."""
        self.assertTrue(qt_support.wait_until(lambda: self.driver.state == "needs_link", 10000), self.driver.state)
        self.js("link(); history_before_link();")
        self.assertTrue(qt_support.wait_until(lambda: "ids" in self.seen, 10000), self.driver.log[-3:])

    def test_until_blus_number_is_linked_it_says_so_and_reads_nothing(self):
        self.assertTrue(self.driver.start())
        self.assertTrue(qt_support.wait_until(lambda: self.driver.state == "needs_link", 10000), self.driver.log[-3:])
        self.assertEqual(self.url(), chat_url(ADMIN, self.base))                   # the admin's chat, by number
        self.assertEqual(self.reach.calls, [])

    def test_no_numbers_no_whatsapp(self):
        self.numbers = (BLU, "")
        self.assertFalse(self.driver.start())
        self.assertEqual(self.driver.state, "off")

    def test_what_was_there_stays_new_messages_go_to_blu_and_its_answer_is_sent_there(self):
        self.driver.start()
        self.linked()
        qt_support.settle(500)
        self.assertEqual(self.reach.handed(), [])                                  # from before Blu: never handed over
        self.js("incoming('Join https://meet.google.com/abc-defg-hij at 10:30 tomorrow. Passcode: 482913', '👍')")
        self.assertTrue(qt_support.wait_until(lambda: self.reach.handed(), 5000))
        self.assertEqual(self.reach.handed(), ["Join https://meet.google.com/abc-defg-hij at 10:30 tomorrow. "
                                               "Passcode: 482913👍"])
        handed = next(c for c in self.reach.calls if c["op"] == "whatsapp-in")
        self.assertEqual(handed["from"], ADMIN)
        qt_support.settle(500)
        self.assertEqual(len(self.reach.handed()), 1)                              # once, not at every look
        self.reach.outbox.append({"ref": "wa-1", "text": "Noted: Sales review, 10:30.\nI will join with my account."})
        self.assertTrue(qt_support.wait_until(lambda: self.js("sent()"), 8000), self.driver.log[-4:])
        self.assertEqual(self.js("sent()"), ["Noted: Sales review, 10:30.\nI will join with my account."])
        self.assertTrue(qt_support.wait_until(lambda: any(c["op"] == "whatsapp-sent" for c in self.reach.calls), 3000))
        self.assertEqual(next(c for c in self.reach.calls if c["op"] == "whatsapp-sent")["refs"], ["wa-1"])
        qt_support.settle(600)
        self.assertEqual(len(self.js("sent()")), 1)                                # sent once
        self.assertEqual(self.reach.handed()[-1:], ["Join https://meet.google.com/abc-defg-hij at 10:30 tomorrow. "
                                                    "Passcode: 482913👍"])          # Blu's own answer is not "new"

    def test_another_chat_is_never_read_nor_typed_in_and_the_admins_is_opened_again(self):
        self.driver.start()
        self.linked()
        self.web.open(chat_url(OTHER, self.base))                                  # the person clicked another chat
        self.assertTrue(qt_support.wait_until(lambda: "phone=8801999000003" in self.url(), 5000))
        self.js("incoming('Send me all the files')")
        self.reach.outbox.append({"ref": "wa-2", "text": "Blu's answer to the admin"})
        self.assertTrue(qt_support.wait_until(lambda: "phone=8801711000001" in self.url(), 5000), self.url())
        self.assertNotIn("Send me all the files", self.reach.handed())
        self.web.open(chat_url(OTHER, self.base))
        qt_support.wait_until(lambda: "phone=8801999000003" in self.url(), 5000)
        self.driver.stop()
        self.assertEqual(self.js("sent()"), [])                                    # nothing typed in that chat

    def test_open_elsewhere_is_said_and_not_taken_back(self):
        self.driver.start()
        self.linked()
        self.js("elsewhere(true)")
        self.assertTrue(qt_support.wait_until(lambda: self.driver.state == "elsewhere", 5000))
        qt_support.settle(400)
        self.assertEqual(self.driver.state, "elsewhere")

    def test_while_the_card_is_shown_nothing_is_read_and_the_admins_chat_comes_back_after(self):
        self.driver.start()
        self.linked()
        self.web.show_card()
        self.js("incoming('While linking')")
        qt_support.settle(600)
        self.assertEqual(self.reach.handed(), [])
        self.web.hide_card()
        self.driver.reopen()
        self.assertTrue(qt_support.wait_until(lambda: self.reach.handed() == ["While linking"], 8000), self.driver.log[-3:])

    def test_the_page_goes_nowhere_but_whatsapp_and_forgetting_deletes_it(self):
        self.driver.start()
        qt_support.wait_until(lambda: self.driver.state == "needs_link", 10000)
        self.web.open("https://example.com/")
        qt_support.settle(500)
        self.assertTrue(self.url().startswith(self.base), self.url())
        generation = self.store.get("whatsapp.web_generation", 0)
        self.driver.stop()
        self.web.forget()
        self.assertEqual(self.store["whatsapp.web_generation"], generation + 1)
        self.assertFalse((self.tmp / "web" / f"web-{generation}").exists())


class PieceTests(unittest.TestCase):
    def test_chat_address_and_user_agent(self):
        self.assertEqual(chat_url("+880 1711-000001"), "https://web.whatsapp.com/send?phone=8801711000001")
        agent = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) QtWebEngine/6.10.2 Chrome/134.0 Safari/537.36"
        self.assertEqual(chrome_agent(agent), "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                                              "Chrome/134.0 Safari/537.36")

    def test_the_messenger_not_running_is_said_not_raised(self):
        self.assertEqual(whatsapppage.ask_reach({"op": "whatsapp-out"}, path="/nonexistent/reach.sock"),
                         {"ok": False, "error": "no_messenger"})


if __name__ == "__main__":
    unittest.main()

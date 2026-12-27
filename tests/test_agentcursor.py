"""The agent cursor's rules (bluaos/agentcursor.py, docs/contract/AGENT-CURSOR.md), with a stand-in pointer; and the
X server's side (bluaos/system/pointers.py) on a private Xvnc: the agent's own pointer moves, the person's does not,
and the person's own input is told apart from the agent's."""

import ctypes
import os
import shutil
import socket
import struct
import subprocess
import time
import unittest

import qt_support  # noqa: F401  (sets up headless Qt; must come first)

from bluaos import agentcursor
from bluaos.agentcursor import AgentCursorService


class Pointers:
    def __init__(self, label):
        self.label, self.done, self.cursor, self.closed = label, [], None, False

    def move(self, x, y): self.done.append(("move", x, y))
    def click(self, button=1, count=1): self.done.append(("click", button, count))
    def button(self, number, press): self.done.append(("button", number, press))
    def scroll(self, dx, dy): self.done.append(("scroll", dx, dy))
    def type(self, text): self.done.append(("type", text))
    def combo(self, keys): self.done.append(("key", keys)); return True
    def set_cursor(self, visible): self.cursor = visible
    def close(self): self.closed = True
    grabbed = False
    def grab_right(self, on): self.grabbed = on; return True
    def replay_right(self): self.done.append(("replay", "click"))


class Clock:
    def __init__(self): self.now = 1000.0
    def __call__(self): return self.now


class RulesTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.made: list[Pointers] = []
        self.service = AgentCursorService(lambda label: self.made.append(Pointers(label)) or self.made[-1],
                                          desk=lambda: ":21", clock=self.clock)
        self.cards, self.panels = [], []
        self.service.card_wanted.connect(self.cards.append)
        self.service.panel_wanted.connect(lambda: self.panels.append(True))
        self.said = {"blu": [], "com.oceanblu.docs": []}

    def send(self, agent, message, label="Blu", allowed=True):
        self.service.handle(agent, label, message, self.said[agent].append, allowed)
        return self.said[agent][-1]

    def take(self, agent="blu", can_background=True, label="Blu"):
        granted = self.send(agent, {"type": "cursor-take", "id": "t1", "why": "Joining the 10:30 meeting",
                                    "can_background": can_background}, label)
        self.assertEqual(granted["type"], "cursor-granted", granted)
        return granted["session"]

    def test_an_agent_takes_the_mouse_with_its_own_labelled_cursor_and_its_input_goes_to_it(self):
        session = self.take()
        self.assertEqual((self.made[0].label, self.made[0].cursor), ("Blu", True))
        self.assertEqual(self.send("blu", {"type": "cursor-move", "id": "1", "session": session, "x": 200, "y": 120}),
                         {"type": "ok", "re": "1"})
        self.send("blu", {"type": "cursor-click", "id": "2", "session": session, "button": "left", "count": 2})
        self.send("blu", {"type": "cursor-type", "id": "3", "session": session, "text": "hello"})
        self.send("blu", {"type": "cursor-key", "id": "4", "session": session, "keys": "ctrl+s"})
        self.assertEqual(self.made[0].done, [("move", 200, 120), ("click", 1, 2), ("type", "hello"), ("key", "ctrl+s")])

    def test_one_agent_at_a_time_on_the_screen_and_an_app_needs_its_access(self):
        self.take()
        busy = self.send("com.oceanblu.docs", {"type": "cursor-take", "id": "t"}, "Blu Docs")
        self.assertEqual((busy["code"], busy["holder"]), ("busy", "Blu"))
        refused = self.send("com.oceanblu.docs", {"type": "cursor-take", "id": "t"}, "Blu Docs", allowed=False)
        self.assertEqual(refused["code"], "not-granted")

    def test_the_person_moving_pauses_the_agent_at_once_and_asks_with_the_card(self):
        session = self.take()
        self.service.person_input("motion")
        self.assertEqual(self.said["blu"][-1], {"type": "cursor-paused", "session": session, "reason": "person", "until": None})
        self.assertEqual([c.id for c in self.cards], [session])
        refused = self.send("blu", {"type": "cursor-move", "id": "9", "session": session, "x": 1, "y": 1})
        self.assertEqual(refused["code"], "paused")                         # nothing of its gets through now
        self.assertEqual(self.made[0].done, [])

    def test_run_in_background_hides_its_cursor_and_gives_its_hidden_desk(self):
        session = self.take()
        self.service.person_input("key")
        self.assertTrue(self.service.choose(session, "background")["ok"])
        resumed = self.said["blu"][-1]
        self.assertEqual((resumed["type"], resumed["desk"], resumed["display"]), ("cursor-resumed", "background", ":21"))
        self.assertFalse(self.made[0].cursor)
        self.service.person_input("motion")                                 # the screen is the person's now
        self.assertEqual(self.said["blu"][-1]["type"], "cursor-resumed")
        self.assertEqual(self.send("blu", {"type": "cursor-move", "id": "5", "session": session, "x": 3, "y": 4})["type"], "ok")

    def test_an_agent_that_cannot_work_out_of_sight_cannot_be_sent_there(self):
        session = self.take(can_background=False)
        self.service.person_input("press", 1)
        self.assertEqual(self.service.choose(session, "background"), {"ok": False, "error": "cannot_background"})

    def test_pause_five_minutes_then_back_where_it_was(self):
        session = self.take()
        self.service.person_input("motion")
        self.service.choose(session, "pause")
        self.assertEqual((self.said["blu"][-1]["type"], self.said["blu"][-1]["reason"]), ("cursor-paused", "pause"))
        self.clock.now += agentcursor.PAUSE_S - 1
        self.service._wake()
        self.assertEqual(self.service.sessions[session].state, "paused")
        self.clock.now += 2
        self.service._wake()
        self.assertEqual((self.said["blu"][-1]["type"], self.said["blu"][-1]["desk"]), ("cursor-resumed", "screen"))
        self.assertTrue(self.made[0].cursor)

    def test_give_mouse_back_ends_it_and_it_may_not_ask_again_for_five_minutes(self):
        session = self.take()
        self.service.person_input("motion")
        self.service.choose(session, "give-back")
        self.assertEqual(self.said["blu"][-1], {"type": "cursor-revoked", "session": session, "reason": "person"})
        self.assertTrue(self.made[0].closed)
        self.assertEqual(self.send("blu", {"type": "cursor-take", "id": "t2"})["code"], "refused-recently")
        self.assertEqual(self.send("blu", {"type": "cursor-move", "id": "6", "session": session, "x": 1, "y": 1})["code"],
                         "revoked")
        self.clock.now += agentcursor.REFUSED_S + 1
        self.take()

    def test_the_long_press_shows_agents_at_work_only_while_there_are_some(self):
        self.service.person_input("press", 3)
        self.service._long_press()
        self.assertEqual(self.panels, [])                                   # no agent at work: the button is the person's
        session = self.take()
        self.service.person_input("motion")
        self.service.choose(session, "background")
        self.service.person_input("press", 3)
        self.service._long_press()
        self.assertEqual(self.panels, [True])
        self.service.person_input("press", 3)
        self.service.person_input("release", 3)                             # a short one is an ordinary right click
        self.service._long_press()
        self.assertEqual(self.panels, [True])

    def background(self, agent="blu", label="Blu"):
        session = self.send(agent, {"type": "cursor-take", "id": "t", "can_background": True}, label)["session"]
        self.service.person_input("motion")
        self.service.choose(session, "background")
        return session

    def replays(self, pointers):
        return [kind for what, kind in [d[:2] for d in pointers.done] if what == "replay"]

    def test_the_right_button_is_grabbed_only_while_an_agent_is_at_work(self):
        session = self.take()
        self.assertFalse(self.made[0].grabbed)                              # on the screen: the button is the person's
        self.service.person_input("motion")
        self.service.choose(session, "background")
        self.assertTrue(self.made[0].grabbed)
        self.service.choose(session, "show")
        self.assertFalse(self.made[0].grabbed)

    def test_a_long_press_opens_the_panel_alone_and_a_short_one_is_a_right_click(self):
        self.background()
        grab = self.made[0]
        self.service.person_input("press", 3)
        self.service._long_press()
        self.service.person_input("release", 3)
        self.assertEqual((self.panels, self.replays(grab)), ([True], []))   # nothing reached the window
        self.service.person_input("press", 3)
        self.service.person_input("release", 3)
        self.assertEqual((self.panels, self.replays(grab)), ([True], ["click"]))

    def test_a_right_press_that_moves_is_not_the_long_press_and_is_a_right_click(self):
        where = [(100, 100)]
        self.service._person_pointer = lambda: where[0]
        self.background()
        grab = self.made[0]
        self.service.person_input("press", 3)
        where[0] = (100 + agentcursor.LONG_PRESS_PX + 1, 100)
        self.service.person_input("motion")
        self.service._long_press()
        self.service.person_input("release", 3)
        self.assertEqual((self.panels, self.replays(grab)), ([], ["click"]))

    def test_only_the_first_sessions_watch_counts_and_the_grab_moves_when_it_ends(self):
        first = self.background()
        self.background("com.oceanblu.docs", "Blu Docs")
        one, two = self.made
        self.service.person_events(two, [("press", 0, 3), ("release", 0, 3)])          # seen by both watches: once
        self.service.person_events(one, [("press", 0, 3), ("release", 0, 3)])
        self.assertEqual((self.replays(one), self.replays(two)), (["click"], []))
        self.service.choose(first, "stop")
        self.assertTrue(two.grabbed)
        self.service.person_events(two, [("press", 0, 3), ("release", 0, 3)])
        self.assertEqual(self.replays(two), ["click"])

    def test_status_is_shown_and_the_agent_going_away_ends_its_session(self):
        session = self.take()
        self.send("blu", {"type": "cursor-status", "id": "s", "session": session, "text": "Typing the minutes"})
        self.assertEqual(self.service.snapshot()[0]["status"], "Typing the minutes")
        self.service.agent_gone("blu")
        self.assertEqual(self.said["blu"][-1]["reason"], "quit")
        self.assertEqual(self.service.snapshot(), [])
        self.assertNotIn("Typing", str([e for e in self.service.history if e["what"] == "took"]))

    def test_no_more_than_sixty_input_messages_a_second(self):
        session = self.take()
        codes = [self.send("blu", {"type": "cursor-move", "id": str(n), "session": session, "x": n, "y": 0})["type"]
                 for n in range(61)]
        self.assertEqual(codes.count("ok"), 60)


@unittest.skipUnless(shutil.which("Xvnc"), "no Xvnc here")
class XServerTests(unittest.TestCase):
    DISPLAY = ":58"

    @classmethod
    def setUpClass(cls):
        cls.server = subprocess.Popen(["Xvnc", cls.DISPLAY, "-localhost", "yes", "-SecurityTypes", "None",
                                       "-geometry", "1280x800"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1.5)

    @classmethod
    def tearDownClass(cls):
        cls.server.terminate()
        cls.server.wait(10)

    def test_the_agents_pointer_moves_and_the_persons_stays(self):
        from bluaos.system.pointers import X11Pointers
        pointers = X11Pointers("Blu", self.DISPLAY)
        self.addCleanup(pointers.close)
        person = pointers.position(2)                         # the Virtual core pointer: the person's
        pointers.set_cursor(True)
        pointers.move(400, 300)
        self.assertEqual(pointers.position(), (400, 300))
        self.assertEqual(pointers.position(2), person)

    def test_the_persons_input_is_told_from_the_agents(self):
        import ctypes
        from bluaos.system.pointers import X11Pointers
        pointers = X11Pointers("Blu", self.DISPLAY)
        self.addCleanup(pointers.close)
        pointers.watch_person()
        pointers.move(410, 310)
        pointers.click(1)
        xtst = ctypes.CDLL("libXtst.so.6")
        xtst.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
        xtst.XTestFakeMotionEvent(pointers.display, -1, 50, 60, 0)        # as the person's mouse would
        pointers.x.XFlush(pointers.display)
        time.sleep(0.3)
        events = pointers.read_events()
        self.assertTrue(events)
        self.assertTrue(all(source not in pointers.agent_devices() for _, source, _ in events))
        self.assertIn("motion", [kind for kind, _, _ in events])



class VncMouse:
    """The person's own mouse, through the VNC server: RFB pointer events, which come in on Xvnc's own input device
    (attached to the Virtual core pointer), as a person's do. No XTEST."""

    def __init__(self, port: int):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        self._exact(12)
        self.sock.sendall(b"RFB 003.008\n")
        types = self._exact(self._exact(1)[0])
        assert 1 in types, types                               # "None": the server was started with no password
        self.sock.sendall(b"\x01")
        assert struct.unpack(">I", self._exact(4))[0] == 0
        self.sock.sendall(b"\x01")                              # shared
        head = self._exact(24)
        self._exact(struct.unpack(">I", head[20:24])[0])
        self.mask, self.at = 0, (0, 0)

    def _exact(self, n: int) -> bytes:
        data = b""
        while len(data) < n:
            part = self.sock.recv(n - len(data))
            if not part:
                raise OSError("VNC closed")
            data += part
        return data

    def _send(self) -> None:
        self.sock.sendall(struct.pack(">BBHH", 5, self.mask, *self.at))

    def move(self, x: int, y: int) -> None:
        self.at = (x, y)
        self._send()

    def right(self, press: bool) -> None:
        self.mask = 4 if press else 0
        self._send()

    def close(self) -> None:
        self.sock.close()


class XButtonEvent(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("root", ctypes.c_ulong),
                ("subwindow", ctypes.c_ulong), ("time", ctypes.c_ulong), ("x", ctypes.c_int), ("y", ctypes.c_int),
                ("x_root", ctypes.c_int), ("y_root", ctypes.c_int), ("state", ctypes.c_uint), ("button", ctypes.c_uint),
                ("same_screen", ctypes.c_int)]


class AnyEvent(ctypes.Union):
    _fields_ = [("type", ctypes.c_int), ("xbutton", XButtonEvent), ("pad", ctypes.c_long * 24)]


class Window:
    """A plain X window over the whole screen, as an app's would be: which right-button events reach it."""

    def __init__(self, display: str):
        self.x = ctypes.CDLL("libX11.so.6")
        self.x.XOpenDisplay.restype = ctypes.c_void_p
        self.x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self.x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        self.x.XDefaultRootWindow.restype = ctypes.c_ulong
        self.x.XCreateSimpleWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_int] * 2 + [ctypes.c_uint] * 3 + [ctypes.c_ulong] * 2
        self.x.XCreateSimpleWindow.restype = ctypes.c_ulong
        self.x.XSelectInput.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_long]
        self.x.XMapRaised.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self.x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.x.XPending.argtypes = [ctypes.c_void_p]
        self.x.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.POINTER(AnyEvent)]
        self.x.XCloseDisplay.argtypes = [ctypes.c_void_p]
        self.display = self.x.XOpenDisplay(display.encode())
        root = self.x.XDefaultRootWindow(self.display)
        self.window = self.x.XCreateSimpleWindow(self.display, root, 0, 0, 1280, 800, 0, 0, 0xFFFFFF)
        self.x.XSelectInput(self.display, self.window, (1 << 2) | (1 << 3))     # ButtonPress, ButtonRelease
        self.x.XMapRaised(self.display, self.window)
        self.x.XSync(self.display, 0)
        self.got: list[tuple[str, int]] = []

    def read(self) -> list[tuple[str, int]]:
        event = AnyEvent()
        while self.x.XPending(self.display):
            self.x.XNextEvent(self.display, ctypes.byref(event))
            if event.type in (4, 5):
                self.got.append(("press" if event.type == 4 else "release", event.xbutton.button))
        return [g for g in self.got if g[1] == 3]

    def close(self) -> None:
        self.x.XCloseDisplay(self.display)


@unittest.skipUnless(shutil.which("Xvnc"), "no Xvnc here")
class RightButtonTests(unittest.TestCase):
    """The long press on a real X server, with the person's input coming in through VNC (the way a person's does):
    while an agent is at work, a right press held long opens the panel and the window under it gets nothing; a short
    one, or one that moves, reaches the window as one right click when it is let go; with no agent at work, the
    window gets the press the moment it is pressed."""

    DISPLAY, PORT = ":59", 5959

    @classmethod
    def setUpClass(cls):
        cls.server = subprocess.Popen(["Xvnc", cls.DISPLAY, "-localhost", "yes", "-SecurityTypes", "None",
                                       "-geometry", "1280x800", "-rfbport", str(cls.PORT)],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1.5)

    @classmethod
    def tearDownClass(cls):
        cls.server.terminate()
        cls.server.wait(10)

    def setUp(self):
        from bluaos.system.pointers import X11Pointers
        self.window = Window(self.DISPLAY)
        self.addCleanup(self.window.close)
        self.mouse = VncMouse(self.PORT)
        self.addCleanup(self.mouse.close)
        self.pointers = X11Pointers("Blu", self.DISPLAY)
        self.pointers.watch_person()
        self.service = AgentCursorService(lambda label: self.pointers, clock=time.monotonic,
                                          person_pointer=lambda: self.pointers.position(self.pointers.person_pointer))
        self.addCleanup(self.service.close)
        self.panels = []
        self.service.panel_wanted.connect(lambda: self.panels.append(True))
        self.said = []
        self.service.handle("blu", "Blu", {"type": "cursor-take", "id": "t", "can_background": True}, self.said.append)
        self.session = self.said[-1]["session"]
        self.mouse.move(500, 400)
        self.pump(0.3)
        self.service.choose(self.session, "background")                    # Blu at work, out of sight
        self.pump(0.2)
        self.window.got.clear()

    def pump(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            qt_support.settle(10)
            self.service.person_events(self.pointers, self.pointers.read_events())
            self.window.read()

    def test_a_long_press_opens_the_panel_and_the_window_gets_nothing(self):
        self.mouse.right(True)
        self.pump(agentcursor.LONG_PRESS_S + 0.3)
        self.assertEqual(self.panels, [True])
        self.mouse.right(False)
        self.pump(0.4)
        self.assertEqual(self.window.read(), [])

    def test_a_short_press_is_one_right_click_on_the_window(self):
        self.mouse.right(True)
        self.pump(0.15)
        self.assertEqual(self.window.read(), [])                           # held back until it is let go
        self.mouse.right(False)
        self.pump(0.5)
        self.assertEqual(self.window.read(), [("press", 3), ("release", 3)])
        self.assertEqual(self.panels, [])
        self.mouse.right(True)                                             # and again: the grab is back
        self.pump(0.1)
        self.mouse.right(False)
        self.pump(0.5)
        self.assertEqual(self.window.read(), [("press", 3), ("release", 3)] * 2)

    def test_a_press_that_moves_is_a_right_click_where_it_ends_not_the_panel(self):
        self.mouse.right(True)
        self.pump(0.1)
        self.mouse.move(560, 400)
        self.pump(agentcursor.LONG_PRESS_S + 0.2)
        self.assertEqual((self.window.read(), self.panels), ([], []))
        self.mouse.right(False)
        self.pump(0.5)
        self.assertEqual(self.window.read(), [("press", 3), ("release", 3)])

    def test_with_no_agent_at_work_the_button_is_never_touched(self):
        self.service.choose(self.session, "stop")
        self.pump(0.2)
        self.mouse.right(True)
        self.pump(0.2)
        self.assertEqual(self.window.read(), [("press", 3)])               # at once, while still held
        self.mouse.right(False)
        self.pump(0.2)
        self.assertEqual(self.window.read(), [("press", 3), ("release", 3)])


if __name__ == "__main__":
    unittest.main()

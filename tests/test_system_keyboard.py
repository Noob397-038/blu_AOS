"""The X server's keyboard, as the real source sets it: first against scripted tools, then, where this
machine has a VNC server to make a private screen with, against a real X server."""

import ctypes.util
import os
import shutil
import subprocess
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

import qt_support  # noqa: F401
from machine import Tools

from bluaos.keyboard import BUILT_IN, ENGLISH, PACK_PREFIX, KeyboardError, KeyboardService, Layout
from bluaos.system.keyboard import Xkb, XkbKeyboardSource, keymap, keysym_text
from bluaos.system.run import Result

PROBHAT = next(layout for layout in BUILT_IN if layout.id == "bd-probhat")
NATIONAL = Layout("bd-national", "Bangla (National)", "বাংলা (জাতীয়)", "বাং", "bd")      # another of XKB's own, as a third
FOLDER = Path("/somewhere/layouts")


class FakeXkb:
    def __init__(self, there: bool = True):
        self.there, self.at = there, 0

    def usable(self) -> bool:
        return self.there

    def group(self):
        return self.at if self.there else None

    def lock_group(self, index: int) -> bool:
        if self.there:
            self.at = index
        return self.there

    def keysym(self, keycode: int, group: int, level: int) -> int:
        return {(38, 0): ord("a"), (38, 1): ord("A"), (24, 0): 0x1000995}.get((keycode, level), 0) if group == 0 else 0

    def close(self) -> None:
        pass


class KeymapTests(unittest.TestCase):
    def test_every_layout_is_a_group_of_its_own_after_the_usual_keys(self):
        text = keymap([ENGLISH, PROBHAT, NATIONAL])
        self.assertIn('xkb_symbols  { include "pc+us+bd(probhat):2+bd:3+inet(evdev)" };', text)
        self.assertIn('xkb_keycodes { include "evdev+aliases(qwerty)" };', text)
        self.assertTrue(text.startswith("xkb_keymap {") and text.rstrip().endswith("};"))

    def test_one_layout_is_just_itself(self):
        self.assertIn('include "pc+us+inet(evdev)"', keymap([ENGLISH]))

    def test_a_keysym_is_read_as_the_character_it_types(self):
        self.assertEqual([keysym_text(ord("a")), keysym_text(ord("~")), keysym_text(0xE9), keysym_text(0x1000995)],
                         ["a", "~", "é", "ক"])
        self.assertEqual([keysym_text(0), keysym_text(0xFFE1), keysym_text(0xFF51)], ["", "", ""])     # nothing, Shift, Left

    def test_what_a_key_types_in_english_is_its_first_group_with_caps_lock_turning_only_letters(self):
        source = XkbKeyboardSource(runner=Tools({}), installed=lambda tool: True, xkb=FakeXkb(), display=":5")
        self.assertEqual([source.latin(38, False, False), source.latin(38, True, False), source.latin(38, False, True),
                          source.latin(38, True, True)], ["a", "A", "A", "a"])
        self.assertEqual(source.latin(77, False, False), "")


class ScriptedKeyboardTests(unittest.TestCase):
    def source(self, tools: Tools, xkb: FakeXkb | None = None) -> XkbKeyboardSource:
        self.xkb = xkb or FakeXkb()
        return XkbKeyboardSource(runner=tools, installed=tools.have, xkb=self.xkb, display=":5")

    def test_the_layouts_are_tried_on_a_file_and_then_loaded_onto_the_screen(self):
        tools = Tools({"xkbcomp": ""})
        self.source(tools).apply([ENGLISH, PROBHAT], FOLDER)
        tried, loaded = tools.calls
        self.assertEqual(tried[:5], ("xkbcomp", "-w0", f"-I{FOLDER}", "-xkm", "-"))
        self.assertEqual(loaded, ("xkbcomp", "-w0", f"-I{FOLDER}", "-", ":5"))

    def test_what_is_loaded_is_the_keymap_with_both_groups(self):
        handed = []

        def xkbcomp(*argv, timeout=5.0, stdin=None):
            handed.append(stdin)
            return Result(True)
        XkbKeyboardSource(runner=xkbcomp, installed=lambda tool: True, xkb=FakeXkb(), display=":5").apply([ENGLISH, PROBHAT], FOLDER)
        self.assertEqual(handed, [keymap([ENGLISH, PROBHAT])] * 2)

    def test_a_layout_xkb_cannot_read_never_reaches_the_screen(self):
        # xkbcomp exits as if all were well and goes on without the layout: loaded, that is a keyboard with no letters.
        said = 'Error: Can\'t find file "nowhere" for symbols include\n Exiting\n Abandoning symbols file "(null)"'
        tools = Tools({"xkbcomp": Result(True, err=said, code=0)})
        with self.assertRaises(KeyboardError) as refused:
            self.source(tools).apply([ENGLISH, Layout("x", "X", "X", "X", "nowhere")], FOLDER)
        self.assertIn("nowhere", str(refused.exception))
        self.assertEqual(len(tools.calls), 1)
        self.assertIn("-xkm", tools.calls[0])                        # the try on a file; the screen was never handed it

    def test_a_keymap_the_server_will_not_take_is_an_error_with_what_it_said(self):
        tools = Tools({"xkbcomp -w0 -I/somewhere/layouts - :5": Result(False, err="Cannot open display", code=1), "xkbcomp": ""})
        with self.assertRaises(KeyboardError) as refused:
            self.source(tools).apply([ENGLISH, PROBHAT], FOLDER)
        self.assertIn("Cannot open display", str(refused.exception))

    def test_the_group_is_asked_of_the_server_and_set_on_it(self):
        source = self.source(Tools({"xkbcomp": ""}))
        self.assertEqual(source.group(), 0)
        source.set_group(1)
        self.assertEqual((self.xkb.at, source.group()), (1, 1))

    def test_a_server_that_cannot_be_reached_says_so(self):
        source = self.source(Tools({"xkbcomp": ""}), FakeXkb(there=False))
        self.assertFalse(source.usable())
        self.assertIsNone(source.group())
        with self.assertRaises(KeyboardError):
            source.set_group(1)

    def test_it_is_usable_only_with_a_screen_the_tool_and_the_server(self):
        self.assertTrue(self.source(Tools({"xkbcomp": ""})).usable())
        self.assertFalse(self.source(Tools({})).usable())                                   # no xkbcomp
        nowhere = XkbKeyboardSource(runner=Tools({"xkbcomp": ""}), installed=lambda tool: True, xkb=FakeXkb(), display="")
        with unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DISPLAY", None)
            self.assertFalse(nowhere.usable())                                              # no screen

    def test_a_pack_is_checked_by_compiling_it_to_a_file_that_is_thrown_away(self):
        tools = Tools({"xkbcomp": ""})
        pack = Layout("ne-test", "Nepali", "नेपाली", "ने", PACK_PREFIX + "ne-test", pack=True)
        self.assertTrue(self.source(tools).compiles(pack, FOLDER))
        call = tools.calls[0]
        self.assertEqual(call[:5], ("xkbcomp", "-w0", f"-I{FOLDER}", "-xkm", "-"))
        self.assertTrue(call[5].endswith("layout.xkm"))
        self.assertFalse(Path(call[5]).exists())
        broken = Tools({"xkbcomp": Result(False, err="syntax error", code=1)})
        self.assertFalse(self.source(broken).compiles(pack, FOLDER))

    def test_a_machine_with_no_keyboard_tool_changes_nothing_through_the_service(self):
        tools = Tools({})
        keyboard = KeyboardService(self.source(tools), folder=lambda: FOLDER)
        keyboard.start()
        keyboard.switch()
        self.assertEqual(tools.calls, [])
        self.assertFalse(keyboard.available())


def free_display() -> int | None:
    for number in range(60, 90):
        if not Path(f"/tmp/.X11-unix/X{number}").exists() and not Path(f"/tmp/.X{number}-lock").exists():
            return number
    return None


XVNC = shutil.which("Xtigervnc") or shutil.which("Xvnc")


@unittest.skipUnless(XVNC and shutil.which("xkbcomp") and ctypes.util.find_library("X11"), "needs a VNC server, xkbcomp and libX11")
class RealServerTests(unittest.TestCase):
    """A private X server (a VNC server's, seen by nobody), given layouts the way the shell gives them."""

    @classmethod
    def setUpClass(cls):
        number = free_display()
        if number is None:
            raise unittest.SkipTest("no free display number")
        cls.display = f":{number}"
        cls.server = subprocess.Popen([XVNC, cls.display, "-geometry", "640x480", "-rfbport", str(5900 + number),
                                       "-localhost", "yes", "-SecurityTypes", "None"],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            if Path(f"/tmp/.X11-unix/X{number}").exists():
                break
            if cls.server.poll() is not None:
                raise unittest.SkipTest("the VNC server would not start")
            time.sleep(0.1)
        else:
            cls.server.kill()
            raise unittest.SkipTest("the VNC server did not come up")
        cls.source = XkbKeyboardSource(display=cls.display)

    @classmethod
    def tearDownClass(cls):
        cls.source.close()
        cls.server.terminate()
        try:
            cls.server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            cls.server.kill()

    def loaded(self) -> str:
        """The keyboard as the server has it now, read back from it."""
        return subprocess.run(["xkbcomp", "-w0", self.display, "-"], capture_output=True, text=True, timeout=10).stdout

    def test_english_and_bangla_are_loaded_together_and_the_group_switches(self):
        self.assertTrue(self.source.usable())
        self.source.apply([ENGLISH, PROBHAT], FOLDER)
        now = self.loaded()
        self.assertIn('name[group1]="English (US)"', now.replace("Group", "group"))
        self.assertIn('name[group2]="Bangla (Probhat)"', now.replace("Group", "group"))
        self.assertIn("U0995", now)                                  # ক is on the keyboard
        self.source.set_group(1)
        self.assertEqual(self.source.group(), 1)
        self.source.set_group(0)
        self.assertEqual(self.source.group(), 0)

    def test_the_service_drives_it_end_to_end(self):
        with tempfile.TemporaryDirectory() as folder:
            keyboard = KeyboardService(self.source, folder=lambda: Path(folder))
            keyboard.start()
            self.assertEqual(self.source.group(), 0)
            self.assertEqual(keyboard.switch().id, "bd-avro")
            self.assertEqual(self.source.group(), 0)                 # Avro is typed on English's keys
            self.assertEqual(keyboard.choose("bd-probhat"), {"ok": True})
            self.assertEqual(self.source.group(), 1)
            keyboard.refresh()                                       # as after a keyboard is plugged in
            self.assertEqual(self.source.group(), 1)
            self.assertIn("U0995", self.loaded())

    def test_what_a_key_types_in_english_is_read_off_the_keyboard_whichever_layout_is_in_use(self):
        self.source.apply([ENGLISH, PROBHAT], FOLDER)
        self.source.set_group(1)
        a_key = 38                                                   # <AC01>, where English has a
        self.assertNotIn(Xkb(self.display).keysym(a_key, 1, 0), (0, ord("a")))      # Probhat has a Bangla letter there
        self.assertEqual([self.source.latin(a_key, False, False), self.source.latin(a_key, True, False),
                          self.source.latin(a_key, False, True), self.source.latin(10, True, False)], ["a", "A", "A", "!"])
        self.assertEqual(self.source.latin(50, False, False), "")   # Shift itself types nothing
        self.source.set_group(0)

    def test_a_pack_is_compiled_checked_and_loaded_as_a_third_layout(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as arriving:
            keyboard = KeyboardService(self.source, folder=lambda: Path(folder))
            keyboard.start()
            Path(arriving, "layout.json").write_text('{"id": "test-greek", "name": "Test Greek", "short": "ΕΛ", "file": "gr"}')
            Path(arriving, "gr").write_text('default partial alphanumeric_keys\nxkb_symbols "basic" {\n'
                                            '    name[Group1]= "Test Greek";\n    key <AC01> { [ Greek_alpha, Greek_ALPHA ] };\n};\n')
            self.assertEqual(keyboard.install(Path(arriving)), {"ok": True, "id": "test-greek"})
            self.assertEqual(keyboard.set_on("test-greek", True), {"ok": True})
            self.assertIn("Greek_alpha", self.loaded())
            self.assertEqual(keyboard.choose("test-greek"), {"ok": True})
            self.assertEqual(self.source.group(), 2)

    def test_a_layout_that_cannot_be_read_leaves_the_keyboard_as_it_was(self):
        self.source.apply([ENGLISH, PROBHAT], FOLDER)
        with self.assertRaises(KeyboardError):
            self.source.apply([ENGLISH, Layout("x", "X", "X", "X", "there_is_no_such_layout")], FOLDER)
        now = self.loaded()
        self.assertIn("U0995", now)                                  # Bangla is still there
        self.assertIn("symbols[group1]= [               a,               A ]", now.replace("Group", "group"))    # and so are the letters

    def test_a_pack_xkb_cannot_read_is_refused_by_the_real_compiler(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as arriving:
            keyboard = KeyboardService(self.source, folder=lambda: Path(folder))
            Path(arriving, "layout.json").write_text('{"id": "test-broken", "name": "Broken", "file": "x"}')
            Path(arriving, "x").write_text('xkb_symbols "basic" { key <AC01> { [ this is not a layout \n')
            self.assertEqual(keyboard.install(Path(arriving))["error"], "unreadable")
            self.assertEqual(keyboard.packs(), [])


if __name__ == "__main__":
    unittest.main()

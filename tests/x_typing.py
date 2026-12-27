"""Typing on a real X server, with real key presses (XTest): run by test_typing.OnARealXServerTests, on a
private display of its own, and prints what was typed where, as JSON.

    DISPLAY=:NN python3 x_typing.py boxes      Qt's own boxes, in a window Qt never counts as active
    DISPLAY=:NN python3 x_typing.py shell      the shell itself, shown as bluaos/__main__.py shows it, at first boot

There is no window manager on the machine's own screen, and none here, so this is the way keys really arrive
there: through the X server, with the layout's own keys (Probhat's in its own XKB group).
"""

import ctypes
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "xcb"
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--no-sandbox --disable-gpu")
os.environ["BLUAOS_CONFIG_DIR"] = tempfile.mkdtemp(prefix="bluaos-x-typing-")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PyQt6 import QtWebEngineWidgets  # noqa: E402,F401  (before the QApplication)
from PyQt6.QtCore import QEventLoop, QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication, QLineEdit, QVBoxLayout, QWidget  # noqa: E402

app = QApplication(sys.argv[:1])

from bluaos import fonts  # noqa: E402
from bluaos.avro import Avro  # noqa: E402
from bluaos.keyboard import KeyboardService  # noqa: E402
from bluaos.system.keyboard import XkbKeyboardSource  # noqa: E402

fonts.load()
SHIFT, SUPER, SPACE = 50, 133, 65
CODES = {letter: 38 + i for i, letter in enumerate("asdfghjkl")}
CODES.update({letter: 24 + i for i, letter in enumerate("qwertyuiop")})
CODES.update({letter: 52 + i for i, letter in enumerate("zxcvbnm")})
CODES.update({" ": SPACE, "1": 10, "2": 11, "3": 12, ".": 60})


def spin(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


class Keys:
    def __init__(self):
        self.x, self.test = ctypes.CDLL("libX11.so.6"), ctypes.CDLL("libXtst.so.6")
        self.x.XOpenDisplay.restype = ctypes.c_void_p
        self.x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self.x.XFlush.argtypes = [ctypes.c_void_p]
        self.test.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        self.display = self.x.XOpenDisplay(os.environ["DISPLAY"].encode())

    def press(self, code: int, *held: int) -> None:
        for key in (*held, code):
            self.test.XTestFakeKeyEvent(self.display, key, True, 0)
        for key in (code, *reversed(held)):
            self.test.XTestFakeKeyEvent(self.display, key, False, 0)
        self.x.XFlush(self.display)
        spin(50)

    def type(self, text: str) -> None:
        for letter in text:
            self.press(CODES[letter.lower()], *((SHIFT,) if letter.isupper() else ()))
        spin(200)


def boxes(keys: Keys) -> dict:
    source = XkbKeyboardSource()
    keyboard = KeyboardService(source, folder=lambda: Path(tempfile.mkdtemp()))
    keyboard.start()
    from bluaos.shell.typing import Typing
    typing = Typing(keyboard, Avro(choices=Path(tempfile.mkdtemp()) / "avro.json"))
    app.installEventFilter(typing)
    window = QWidget()
    rows = QVBoxLayout(window)
    box, password = QLineEdit(), QLineEdit()
    password.setEchoMode(QLineEdit.EchoMode.Password)
    rows.addWidget(box)
    rows.addWidget(password)
    window.setGeometry(0, 0, 1366, 768)     # under the pointer: with no window manager, that is where keys go
    window.show()
    spin(800)
    seen = {"active": window.isActiveWindow()}
    box.setFocus()
    keyboard.choose("bd-avro")
    spin(300)
    keys.type("ami bangladesher ")
    seen["avro"] = box.text()
    password.setFocus()
    keys.type("Ami12")
    seen["avro password"] = password.text()
    keyboard.choose("bd-probhat")
    seen["group"] = source.group()
    password.clear()
    keys.type("asDf1")
    seen["probhat password"] = password.text()
    box.clear()
    box.setFocus()
    keys.type("as")
    seen["probhat"] = box.text()
    keyboard.choose("us")
    return seen


def shell(keys: Keys) -> dict:
    from bluaos.shell.window import ShellWindow
    from bluaos.stubs.controls import StubControlsSource
    from bluaos.stubs.display import StubDisplaySource
    from bluaos.stubs.power import StubPowerSource
    source = XkbKeyboardSource()
    window = ShellWindow(power_source=StubPowerSource(), controls_source=StubControlsSource(),
                         display_source=StubDisplaySource(), first_boot=True, keyboard_source=source,
                         avro=Avro(choices=Path(tempfile.mkdtemp()) / "avro.json"))
    window.showFullScreen()                  # as bluaos/__main__.py does: nothing else asks for the keyboard
    window.boot.finish()                     # the start-up animation, drawn without a graphics card, is slow here
    page = window.wizard.page()

    def js(code: str):
        out = []
        page.runJavaScript(code, out.append)
        for _ in range(200):
            if out:
                return out[0]
            spin(25)
        return None

    def until(code: str) -> bool:
        for _ in range(200):
            if js(code):
                return True
            spin(25)
        return False

    def step(name: str, field: str) -> None:
        window.setup._index = window.setup._steps.index(name)
        js("refresh().then(() => 0)")
        until(f"document.getElementById('{field}') !== null")

    until("document.body?.dataset.ready === '1'")
    spin(1500)
    seen = {"active": window.isActiveWindow()}
    step("company", "company-name")
    window.wizard.setFocus()
    js("document.getElementById('company-name').focus()")
    spin(400)
    keys.press(SPACE, SUPER)
    seen["after super space"] = window.keyboard.active().id
    keys.type("amader dokan ")
    spin(300)
    seen["company"] = js("document.getElementById('company-name').value")
    step("owner", "owner-pass")
    js("document.getElementById('owner-pass').focus()")
    spin(300)
    keys.type("Rohim123")
    seen["avro password"] = js("document.getElementById('owner-pass').value")
    window.choose_layout("bd-probhat")
    js("const p = document.getElementById('owner-pass'); p.value = ''; p.focus()")
    spin(300)
    keys.type("asdf")
    seen["probhat password"] = js("document.getElementById('owner-pass').value")
    js("document.getElementById('owner-name').focus()")
    spin(300)
    keys.type("as")
    seen["probhat name"] = js("document.getElementById('owner-name').value")
    window.keyboard.choose("us")
    return seen


if __name__ == "__main__":
    what = {"boxes": boxes, "shell": shell}[sys.argv[1]](Keys())
    print("SEEN " + json.dumps(what, ensure_ascii=False), flush=True)
    os._exit(0)

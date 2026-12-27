"""Shared Qt setup for the UI tests: headless, one QApplication for the whole run.

QtWebEngineWidgets has to be imported before the QApplication exists, so that
happens here, once, before any test module builds a widget.
"""

import atexit
import os
import shutil
import sys
import tempfile
import unittest
import unittest.signals
from pathlib import Path

# Tests never read or write the real ~/.config/bluaos.
os.environ["BLUAOS_CONFIG_DIR"] = tempfile.mkdtemp(prefix="bluaos-test-config-")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--no-sandbox --disable-gpu")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bluaos import webengine  # noqa: E402
webengine.prepare()          # the engine as the shell starts it (sound in this process)

from PyQt6 import QtWebEngineWidgets  # noqa: E402,F401  (must precede QApplication)
from PyQt6.QtCore import QPoint, Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QWidget  # noqa: E402

app = QApplication.instance() or QApplication(["bluaos-tests"])

# Garbage is collected between events on this thread, as in the shell itself (bluaos/collector.py):
# a run that kept several shells alive at once died now and then when Python collected inside an event.
from bluaos import collector  # noqa: E402
collector.take_over(app)


@atexit.register
def _skip_qt_teardown() -> None:
    """Leave without tearing Qt down. With QtWebEngine, interpreter shutdown crashes now and then
    (a segfault after "OK"), which would make a passing suite look failed and block the commit hook.
    The exit status is what unittest would have returned: 0 only if every result was successful."""
    results = list(unittest.signals._results)   # every result a TextTestRunner has run
    if not results:
        return  # not a unittest run (a script importing this module): exit normally
    status = 0 if all(r.wasSuccessful() for r in results) else 1
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(status)


class ConfigTestCase(unittest.TestCase):
    """Each test gets an empty settings directory, and Blu's accent is put back afterwards."""

    def setUp(self):
        from bluaos import theme
        self._config_dir = tempfile.mkdtemp(prefix="bluaos-test-")
        self._previous = os.environ.get("BLUAOS_CONFIG_DIR")
        os.environ["BLUAOS_CONFIG_DIR"] = self._config_dir
        theme.set_accent(theme.DEFAULT_ACCENT)

    def tearDown(self):
        from bluaos import theme
        if self._previous is None:
            os.environ.pop("BLUAOS_CONFIG_DIR", None)
        else:
            os.environ["BLUAOS_CONFIG_DIR"] = self._previous
        shutil.rmtree(self._config_dir, ignore_errors=True)
        theme.set_accent(theme.DEFAULT_ACCENT)


def eval_js(page, code: str, timeout_ms: int = 3000):
    """Run JavaScript in a web page and return its result, spinning the event loop meanwhile."""
    from PyQt6.QtCore import QEventLoop, QTimer
    result = []
    loop = QEventLoop()
    page.runJavaScript(code, lambda value: (result.append(value), loop.quit()))
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec()
    if not result:
        raise TimeoutError(f"no result from: {code}")
    return result[0]


def wait_until(condition, timeout_ms: int = 5000, step_ms: int = 25) -> bool:
    waited = 0
    while waited < timeout_ms:
        if condition():
            return True
        QTest.qWait(step_ms)
        waited += step_ms
    return bool(condition())


def click_at(widget: QWidget, pos: QPoint) -> None:
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton, pos=pos)


def settle(ms: int = 30) -> None:
    QTest.qWait(ms)

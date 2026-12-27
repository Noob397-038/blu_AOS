"""Shared harness for tests that drive a system app's web screen end to end."""

import json

import qt_support
from bluaos.shell.screen_host import ScreenHost
from bluaos.timekeeper import TimeKeeper
from bluaos.preferences import Preferences

js = qt_support.eval_js


class ScreenTestCase(qt_support.ConfigTestCase):
    SCREEN = ""

    def make_bridge(self):  # -> (name, bridge)
        raise NotImplementedError

    def setUp(self):
        super().setUp()
        self.keeper = TimeKeeper()
        self.keeper.set_timezone("UTC")
        self.prefs = Preferences()
        name, self.bridge = self.make_bridge()
        self.host = ScreenHost()
        self.host.resize(1100, 700)
        self.host.expose(name, self.bridge, {self.SCREEN})
        self.host.show()
        self.host.load_screen(self.SCREEN)
        self.page = self.host.page()
        self.assertTrue(
            qt_support.wait_until(lambda: js(self.page, "document.body?.dataset.ready === '1'")),
            f"{self.SCREEN} screen never became ready",
        )

    def tearDown(self):
        self.host.close()
        super().tearDown()

    def q(self, expression: str):
        return js(self.page, expression)

    def until(self, expression: str) -> bool:
        return qt_support.wait_until(lambda: self.q(expression))

    def click(self, selector: str) -> None:
        self.assertTrue(self.q(f"(() => {{ const e = document.querySelector({json.dumps(selector)}); "
                               "if (!e) return false; e.click(); return true; })()"), selector)

    def select(self, selector: str, value: str) -> None:
        self.q(f"(() => {{ const e = document.querySelector({json.dumps(selector)}); e.value = {json.dumps(value)};"
               " e.dispatchEvent(new Event('change')); })()")

    def texts(self, selector: str) -> list[str]:
        return self.q(f"[...document.querySelectorAll({json.dumps(selector)})].map(e => e.textContent.trim())")

    def text(self, element_id: str) -> str:
        """What the element with this id says."""
        return self.q(f"document.getElementById({json.dumps(element_id)}).textContent")


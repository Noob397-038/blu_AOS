"""The web screen area: where HTML screens from /screens are shown."""

from pathlib import Path

from PyQt6.QtCore import QObject, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWebChannel import QWebChannel
from PyQt6.QtWebEngineCore import QWebEngineScript, QWebEngineSettings
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QWidget

from bluaos import icons, theme

SCREENS_DIR = Path(__file__).resolve().parents[2] / "screens"
BOOT_SCREEN = "blank"
THEME_SCRIPT = "blu-theme"
ICONS_SCRIPT = "blu-icons"


class ScreenHost(QWebEngineView):
    screen_changed = pyqtSignal(str)  # the name of the screen just asked for

    def __init__(self, parent: QWidget | None = None, screen: str | None = BOOT_SCREEN):
        """`screen` is what it shows first; None leaves it empty until `load_screen` is called."""
        super().__init__(parent)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)

        page = self.page()
        page.setBackgroundColor(QColor(theme.BACKGROUND))  # no white flash before first paint

        settings = page.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.ErrorPageEnabled, False)  # no Chromium error pages
        settings.setAttribute(QWebEngineSettings.WebAttribute.ShowScrollBars, False)

        # Objects the shell exposes to every screen (see bluaos/bridge.py) travel over a web channel.
        self._channel = QWebChannel(self)
        page.setWebChannel(self._channel)
        self._exposed: dict[str, tuple[QObject, frozenset[str]]] = {}  # name -> (object, screens)
        self._registered: set[str] = set()
        self._screen = ""

        self._install_theme_script()
        self._install_icons_script()

        if screen is not None:
            self.load_screen(screen)

    @staticmethod
    def _theme_js() -> str:
        # A constructable stylesheet works at document creation, before <html> exists.
        return (
            f"const sheet = new CSSStyleSheet(); sheet.replaceSync('{theme.css()}');"
            "document.adoptedStyleSheets = [sheet];"
        )

    def _install_theme_script(self) -> None:
        """Every screen gets the palette as CSS variables, as it is created."""
        script = QWebEngineScript()
        script.setName(THEME_SCRIPT)
        script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        script.setSourceCode(self._theme_js())
        self.page().scripts().insert(script)

    def _install_icons_script(self) -> None:
        """Every screen gets the shell's icons (bluaos/icons.py), the line ones and the drawn ones, so
        an icon is the same drawing in a web screen as in the sidebar. screens/_shared/app.js turns a
        name into an <svg>."""
        script = QWebEngineScript()
        script.setName(ICONS_SCRIPT)
        script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        script.setSourceCode(f"window.BLU_ICONS = {icons.as_json()}; window.BLU_ART = {icons.art_json()};")
        self.page().scripts().insert(script)

    def refresh_theme(self) -> None:
        """The palette changed (the accent): new screens get it, and the one showing is updated live."""
        scripts = self.page().scripts()
        for old in scripts.find(THEME_SCRIPT):
            scripts.remove(old)
        self._install_theme_script()
        self.page().runJavaScript(f"(() => {{ {self._theme_js()} }})()")

    def expose(self, name: str, obj: QObject, screens: set[str] | frozenset[str]) -> None:
        """Make `obj` reachable as a QWebChannel object called `name`, from those screens only.
        A screen never sees objects meant for another, so Files cannot reach Settings' bridge or
        the other way round."""
        self._exposed[name] = (obj, frozenset(screens))
        self._apply_exposure()

    def _apply_exposure(self) -> None:
        for name, (obj, screens) in self._exposed.items():
            wanted = self._screen in screens
            if wanted and name not in self._registered:
                self._channel.registerObject(name, obj)
                self._registered.add(name)
            elif not wanted and name in self._registered:
                self._channel.deregisterObject(obj)
                self._registered.discard(name)

    def exposed_names(self) -> set[str]:
        """The channel objects the current screen can see. (Ask this rather than the channel's own
        registeredObjects(): under PyQt6 that call takes ownership of the objects, and they are
        destroyed when its result is.)"""
        return set(self._registered)

    def load_screen(self, name: str) -> None:
        """Show screens/<name>/index.html."""
        self._screen = name
        self._apply_exposure()  # before the page loads, so its channel sees exactly its own objects
        self.load(QUrl.fromLocalFile(str(SCREENS_DIR / name / "index.html")))
        self.screen_changed.emit(name)

"""Blu's WhatsApp Web (bluaos/whatsapppage.py): one page, in a browser profile of its own, which the person never
browses in and the Browser's own profile never sees. It stays loaded while the shell runs, unseen; the card that
shows it (to scan the QR code that links Blu's number) is the only time it is on the screen.

It goes nowhere but WhatsApp Web: any other address is refused, no window opens, nothing is downloaded, and every
permission (notifications, camera, microphone, the screen) is refused. Forgetting it (Settings › Accounts › Remove
for WhatsApp) deletes the profile from the disk: Blu's number is no longer linked here.
"""

import shutil
import urllib.parse
from pathlib import Path

from PyQt6.QtCore import QCoreApplication, QObject, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from bluaos.webengine import present_as_chrome
from bluaos import i18n, settings, theme
from bluaos.whatsapppage import WEB


GENERATION = "whatsapp.web_generation"


def web_root() -> Path:
    return settings.path().parent / "whatsapp-web"


def chrome_agent(agent: str) -> str:
    """The browser's own user agent without its "QtWebEngine/…" word: WhatsApp Web serves Chromium as Chrome."""
    return " ".join(part for part in agent.split() if not part.startswith("QtWebEngine/"))


class _Page(QWebEnginePage):
    def __init__(self, profile: QWebEngineProfile, allowed: str, parent: QObject):
        super().__init__(profile, parent)
        self._allowed = allowed

    def acceptNavigationRequest(self, url: QUrl, kind, is_main_frame: bool) -> bool:
        if not is_main_frame:
            return True
        return url.scheme() in ("https", "http") and url.host() == self._allowed

    def createWindow(self, kind):
        return None                                  # a link that would open a window opens nothing

    def javaScriptConsoleMessage(self, level, message, line, source):
        pass                                         # WhatsApp's own console lines are not the shell's log


class WhatsAppWeb(QObject):
    card_closed = pyqtSignal()           # the person closed the card (and may have clicked about in WhatsApp)

    def __init__(self, language=lambda: i18n.DEFAULT_LANGUAGE, root: Path | None = None, base: str = WEB,
                 store=settings, parent: QObject | None = None):
        super().__init__(parent)
        self._language = language
        self.root = Path(root) if root is not None else web_root()
        self.base = base
        self._store = store
        self._profile: QWebEngineProfile | None = None
        self._page: _Page | None = None
        self._card: QWidget | None = None
        self._view: QWebEngineView | None = None

    # --- the page ------------------------------------------------------------------------------------------------

    def page(self) -> _Page:
        if self._page is None:
            generation = int(self._store.get(GENERATION, 0) or 0)
            self._remove_stale(generation)
            # The profile outlives its page (Chromium's rule): it is the application's, the page this object's.
            profile = QWebEngineProfile(f"bluaos-whatsapp-{generation}", QCoreApplication.instance())
            profile.setPersistentStoragePath(str(self.root / f"web-{generation}"))
            profile.setCachePath(str(self.root / f"cache-{generation}"))
            profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)
            profile.setPersistentPermissionsPolicy(QWebEngineProfile.PersistentPermissionsPolicy.AskEveryTime)
            present_as_chrome(profile)
            profile.downloadRequested.connect(lambda download: download.cancel())
            page = _Page(profile, urllib.parse.urlsplit(self.base).hostname or "", self)
            s = page.settings()
            for attribute, value in (
                (QWebEngineSettings.WebAttribute.JavascriptCanAccessClipboard, False),
                (QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False),
                (QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, False),
                (QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False),
                (QWebEngineSettings.WebAttribute.ScreenCaptureEnabled, False),
                (QWebEngineSettings.WebAttribute.PluginsEnabled, False),
                (QWebEngineSettings.WebAttribute.WebRTCPublicInterfacesOnly, True),
            ):
                s.setAttribute(attribute, value)
            page.permissionRequested.connect(lambda permission: permission.deny())
            page.setBackgroundColor(QColor("#FFFFFF"))
            page.setVisible(True)                    # unseen, but not a background tab: it is not slowed down
            self._profile, self._page = profile, page
        return self._page

    def open(self, url: str) -> dict:
        self.page().load(QUrl(url))
        return {"ok": True}

    def run(self, script: str, done) -> None:
        if self._page is None:
            done(None)
            return
        self._page.runJavaScript(script, done)

    # --- the card that shows it, to link Blu's number -------------------------------------------------------------

    def show_card(self) -> None:
        page = self.page()
        if self._card is None:
            card = QWidget(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
            card.setObjectName("whatsappCard")
            card.setStyleSheet(f"#whatsappCard {{ background: {theme.PANEL}; border: 1px solid {theme.LINE_STRONG};"
                               f" border-radius: 12px; }} QLabel {{ color: {theme.TEXT}; font: 13px '{theme.FONT}'; }}"
                               f" QPushButton {{ color: {theme.TEXT}; background: {theme.SURFACE};"
                               f" border: 1px solid {theme.HAIRLINE}; border-radius: 8px; padding: 6px 12px; }}")
            self._title, self._hint = QLabel(card), QLabel(card)
            self._hint.setWordWrap(True)
            self._close = QPushButton(card)
            self._close.clicked.connect(self.hide_card)
            self._view = QWebEngineView(card)
            self._view.setMinimumSize(900, 640)
            row = QHBoxLayout()
            row.addWidget(self._title, 1)
            row.addWidget(self._close)
            box = QVBoxLayout(card)
            box.setContentsMargins(18, 16, 18, 16)
            box.addLayout(row)
            box.addWidget(self._hint)
            box.addWidget(self._view, 1)
            self._card = card
        words = self._language()
        self._title.setText(i18n.tr("settings.accounts.whatsapp.card.title", words))
        self._hint.setText(i18n.tr("settings.accounts.whatsapp.card.hint", words))
        self._close.setText(i18n.tr("settings.accounts.whatsapp.card.close", words))
        self._view.setPage(page)
        self._card.adjustSize()
        screen = self._card.screen().availableGeometry() if self._card.screen() else None
        if screen is not None:
            self._card.move(screen.center().x() - self._card.width() // 2, max(screen.top() + 40,
                            screen.center().y() - self._card.height() // 2))
        self._card.show()
        self._card.raise_()

    def hide_card(self) -> None:
        shown = self.card_shown()
        if self._card is not None:
            self._card.hide()
        if self._page is not None:
            self._page.setVisible(True)
        if shown:
            self.card_closed.emit()

    def card_shown(self) -> bool:
        return self._card is not None and self._card.isVisible()

    # --- forgetting ----------------------------------------------------------------------------------------------

    def _remove_stale(self, keep: int) -> None:
        if not self.root.is_dir():
            return
        for entry in self.root.iterdir():
            if entry.name not in (f"web-{keep}", f"cache-{keep}"):
                shutil.rmtree(entry, ignore_errors=True)

    def forget(self) -> None:
        """Blu's number unlinked here: the page closed and its profile (WhatsApp's keys for this device) gone. The
        next page is a new profile; the old one's folders are deleted now, and again at the next start if Chromium
        still held them."""
        self.hide_card()
        if self._view is not None:
            self._view.setPage(None)
        old = int(self._store.get(GENERATION, 0) or 0)
        self._store.put(GENERATION, old + 1)
        if self._page is not None:
            self._page.deleteLater()
            self._page = None
        if self._profile is not None:
            self._profile.deleteLater()
            self._profile = None
        self._remove_stale(old + 1)

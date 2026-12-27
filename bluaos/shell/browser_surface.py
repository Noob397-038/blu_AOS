"""The Browser's web content: one real web view per tab, laid over the stage below the
Browser screen's own chrome (tabs, address bar, prompts), which is an HTML screen like the rest.

Page content never gets a bridge: it lives in views of its own, with no web channel, so a
site cannot reach anything of Blu AOS's. Every navigation is put to `BrowserService.check`
first, and everything the service decides (permissions, logins, the agent mode) is enforced here.

Full screen: a video's own full-screen button (any page's requestFullscreen) is let fill the shell's screen, for the
page being looked at only, while the Browser is in front. Esc always leaves it, whatever has the keyboard, and the
screen says so as it comes (`full_screen_changed`: the shell's key hint, "Esc  Leave full screen"); so does the page's
own button. It ends, too, when the tab is left or closed, when the
Browser's window goes, and when the screen locks (ShellWindow.lock). The page fills the shell's own window, nothing
beyond it: the locked screen, the repair screen and what the machine says for a moment still come over it.
"""

import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from PyQt6.QtCore import QEvent, QObject, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWebEngineCore import (
    QWebEngineDownloadRequest, QWebEngineLoadingInfo, QWebEnginePage, QWebEnginePermission, QWebEngineProfile,
    QWebEngineSettings,
)
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QDialogButtonBox, QLabel, QListWidget, QStackedWidget, QVBoxLayout, QWidget,
)

from bluaos.webengine import present_as_chrome
from bluaos import i18n, settings, theme
from bluaos.browser import HOME_URL, BrowserService, origin_of
from bluaos.filesystem import DOWNLOAD_LIMIT, DownloadSink

MAX_TABS = 20
MAX_DOWNLOADS = 50
_FEATURES_OF = {
    QWebEnginePermission.PermissionType.MediaAudioCapture: ("microphone",),
    QWebEnginePermission.PermissionType.MediaVideoCapture: ("camera",),
    QWebEnginePermission.PermissionType.MediaAudioVideoCapture: ("camera", "microphone"),
    QWebEnginePermission.PermissionType.Geolocation: ("location",),
}


def _web_root() -> Path:
    return settings.path().parent / "browser"


class SandboxPicker(QDialog):
    """What a page's file input opens: the files in the sandbox folder and nothing else. There is
    no way to browse elsewhere, so a page never sees the rest of the disk."""

    def __init__(self, directory: Path, multiple: bool, language: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(i18n.tr("browser.picker.title", language))
        self.setModal(True)
        self.setStyleSheet(f"QDialog, QListWidget {{ background: {theme.PANEL}; color: {theme.TEXT}; }}"
                           f"QListWidget {{ border: 1px solid {theme.HAIRLINE}; }}")
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection if multiple
                                   else QAbstractItemView.SelectionMode.SingleSelection)
        self._paths: list[str] = []
        for entry in sorted(directory.iterdir()) if directory.is_dir() else []:
            if entry.is_file() and not entry.is_symlink() and not entry.name.startswith("."):
                self.list.addItem(entry.name)
                self._paths.append(str(entry))
        self.empty = QLabel(i18n.tr("browser.picker.empty", language))
        self.empty.setVisible(not self._paths)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Open | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Open).setText(i18n.tr("browser.picker.choose", language))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(i18n.tr("browser.picker.cancel", language))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.list.itemDoubleClicked.connect(lambda _item: self.accept())
        column = QVBoxLayout(self)
        column.addWidget(self.list)
        column.addWidget(self.empty)
        column.addWidget(buttons)
        self.resize(420, 320)

    def chosen(self) -> list[str]:
        return [self._paths[self.list.row(item)] for item in self.list.selectedItems()]


class BrowserPage(QWebEnginePage):
    """A page that asks the surface before it navigates, and never shows its own dialogs."""

    def __init__(self, profile: QWebEngineProfile, tab: "Tab", surface: "BrowserSurface", parent: QObject):
        super().__init__(profile, parent)
        self._tab = tab
        self._surface = surface
        self.fullScreenRequested.connect(lambda request: surface._full_screen_requested(self._tab, request))

    def acceptNavigationRequest(self, url: QUrl, kind, is_main_frame: bool) -> bool:
        if not is_main_frame:
            return True
        return self._surface._allow_navigation(self._tab, encoded(url))

    def createWindow(self, _kind):
        tab = self._surface._open_tab("", private=self._tab.private, by=self._tab.by, agent=self._tab.agent)
        return tab.view.page() if tab else None

    def chooseFiles(self, mode, _old, _mime_types) -> list[str]:
        multiple = mode == QWebEnginePage.FileSelectionMode.FileSelectOpenMultiple
        return self._surface.pick_files(multiple)

    # A site cannot stop the shell with a dialog of its own.
    def javaScriptAlert(self, _origin, _message) -> None:
        pass

    def javaScriptConfirm(self, _origin, _message) -> bool:
        return False

    def javaScriptPrompt(self, _origin, _message, _default):
        return False, ""


class BrowserView(QWebEngineView):
    user_input = pyqtSignal()   # the user clicked, typed or scrolled in the page

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)

    def event(self, event) -> bool:
        # The page draws into a child widget that appears lazily; watch each child as it does.
        if event.type() == QEvent.Type.ChildAdded and isinstance(event.child(), QWidget):
            event.child().installEventFilter(self)
        return super().event(event)

    def eventFilter(self, obj, event) -> bool:
        if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress, QEvent.Type.Wheel):
            self.user_input.emit()
        return super().eventFilter(obj, event)


@dataclass
class Tab:
    id: str
    private: bool
    by: str = "user"          # "user" or "blu": who is navigating, for the history
    agent: bool = False       # the tab Blu works in
    view: BrowserView | None = None
    loading: bool = False
    blocked: dict | None = None
    failed: str | None = None
    answered: bool = False    # not a failure after all: the server's own error page, or a load that stopped
    requested: str = ""       # what was asked for, until the page commits to a URL of its own
    recorded: str = ""        # the URL last written to history
    pending: list = field(default_factory=list)   # permission prompts: {id, origin, features, permission}


class BrowserSurface(QWidget):
    changed = pyqtSignal()
    full_screen_changed = pyqtSignal(bool)     # a page has begun (True) or stopped (False) filling the screen

    def __init__(self, service: BrowserService, sink: DownloadSink | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.service = service
        self.sink = sink or DownloadSink()
        self._stack = QStackedWidget(self)
        self._tabs: dict[str, Tab] = {}
        self._order: dict[bool, list[str]] = {False: [], True: []}
        self._active: dict[bool, str] = {False: "", True: ""}
        self._private = False
        self._counter = 0
        self._prompt_counter = 0
        self._download_counter = 0
        self.language = i18n.DEFAULT_LANGUAGE   # for the one native dialog; the window keeps it current
        self._downloads: list[dict] = []
        self._coming: dict[str, QWebEngineDownloadRequest] = {}   # downloads still coming, by their record's id
        self._chrome_height = 0
        self._screen_on = False
        self._started = False     # the profile and the first tab wait for the Browser to be used
        self._profiles: dict[bool, QWebEngineProfile | None] = {False: None, True: None}
        self._full: Tab | None = None           # the tab whose page fills the screen, if one does
        self._home: QWidget | None = None       # where the surface goes back to when it does not any more

        self.hide()
        if parent is not None:
            parent.installEventFilter(self)

    def attach(self, parent: QWidget | None) -> None:
        """Move into the Browser's window, or out of it (None, once `end` has closed every tab)."""
        old = self.parentWidget()
        if old is not None:
            old.removeEventFilter(self)
        self.hide()
        self.setParent(parent)
        if parent is not None:
            parent.installEventFilter(self)
        self._place()

    def _ensure(self) -> None:
        if not self._started:
            self._started = True
            self._open_tab("", private=False)

    # --- profiles -----------------------------------------------------------------

    def _profile(self, private: bool) -> QWebEngineProfile:
        profile = self._profiles[private]
        if profile is not None:
            return profile
        if private:
            profile = QWebEngineProfile(self)     # unnamed: off the record, nothing on disk
        else:
            root = _web_root()
            generation = self.service.web_generation()
            profile = QWebEngineProfile(f"bluaos-browser-{generation}", self)
            profile.setPersistentStoragePath(str(root / f"web-{generation}"))
            profile.setCachePath(str(root / f"cache-{generation}"))
            profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)
            self._remove_stale(root, generation)
        present_as_chrome(profile)                # sites see current Chrome (WhatsApp Web, Google's sign-in)
        # Permissions are the service's to remember, not Chromium's.
        profile.setPersistentPermissionsPolicy(QWebEngineProfile.PersistentPermissionsPolicy.AskEveryTime)
        profile.downloadRequested.connect(self._on_download)
        self._profiles[private] = profile
        return profile

    @staticmethod
    def _remove_stale(root: Path, keep: int) -> None:
        if not root.is_dir():
            return
        for entry in root.iterdir():
            if entry.name not in (f"web-{keep}", f"cache-{keep}"):
                shutil.rmtree(entry, ignore_errors=True)

    # --- tabs ---------------------------------------------------------------------

    def _open_tab(self, url: str, *, private: bool, by: str = "user", agent: bool = False,
                  activate: bool = True) -> Tab | None:
        if len(self._order[private]) >= MAX_TABS:
            return None
        self._counter += 1
        tab = Tab(f"t{self._counter}", private, by=by, agent=agent)
        view = BrowserView(self._stack)
        page = BrowserPage(self._profile(private), tab, self, view)
        s = page.settings()
        for attribute, value in (
            (QWebEngineSettings.WebAttribute.ErrorPageEnabled, False),       # our message, not Chromium's page
            (QWebEngineSettings.WebAttribute.FullScreenSupportEnabled, True),    # a video's own full-screen button
            (QWebEngineSettings.WebAttribute.PluginsEnabled, False),
            (QWebEngineSettings.WebAttribute.JavascriptCanAccessClipboard, False),
            (QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, False),
            (QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False),
            (QWebEngineSettings.WebAttribute.ScreenCaptureEnabled, False),
            (QWebEngineSettings.WebAttribute.WebRTCPublicInterfacesOnly, True),
        ):
            s.setAttribute(attribute, value)
        page.setBackgroundColor(QColor("#FFFFFF"))      # a page that sets no background of its own is white, as in
                                                         # every browser (on the dark one its black text was unreadable)
        view.setPage(page)
        tab.view = view
        self._stack.addWidget(view)
        self._tabs[tab.id] = tab
        self._order[private].append(tab.id)

        page.loadStarted.connect(lambda: self._load_started(tab))
        page.loadFinished.connect(lambda ok: self._load_finished(tab, ok))
        page.loadingChanged.connect(lambda info: self._loading_changed(tab, info))
        page.titleChanged.connect(lambda _t: self._title_changed(tab))
        page.urlChanged.connect(lambda _u: self._url_changed(tab))
        page.permissionRequested.connect(lambda permission: self._permission_requested(tab, permission))
        view.user_input.connect(lambda: self._user_input(tab))

        if activate:
            self._active[private] = tab.id
        self._sync_stack()
        if url:
            self._go(tab, url)
        self.changed.emit()
        return tab

    def _close_tab(self, tab: Tab) -> None:
        if tab is self._full:
            self.leave_full_screen()
        self._refuse_prompts(tab)
        private = tab.private
        self._order[private].remove(tab.id)
        del self._tabs[tab.id]
        self._stack.removeWidget(tab.view)
        tab.view.setParent(None)
        tab.view.deleteLater()
        if self._active[private] == tab.id:
            self._active[private] = self._order[private][-1] if self._order[private] else ""
        if not self._order[private]:
            if private:
                self._end_private()
            else:
                self._open_tab("", private=False)
        self._sync_stack()
        self.changed.emit()

    def _sync_stack(self) -> None:
        tab = self._tabs.get(self._active[self._private])
        if tab:
            self._stack.setCurrentWidget(tab.view)
        for t in self._tabs.values():  # a hidden page is a silent page
            t.view.page().setAudioMuted(not (self._screen_on and t is tab))

    def _current(self) -> Tab | None:
        self._ensure()
        return self._tabs.get(self._active[self._private])

    # --- navigation ---------------------------------------------------------------

    def _allow_navigation(self, tab: Tab, url: str) -> bool:
        blocked = self.service.check(url)
        if blocked:
            tab.blocked = blocked
            tab.failed = None
            tab.loading = False
            self.changed.emit()
            return False
        return True

    def _go(self, tab: Tab, url: str) -> None:
        blocked = self.service.check(url)
        if blocked:
            tab.blocked, tab.failed, tab.loading = blocked, None, False
            self.changed.emit()
            return
        tab.blocked, tab.failed = None, None
        tab.requested, tab.loading = url, True
        tab.view.load(QUrl(url))

    def _url_changed(self, tab: Tab) -> None:
        tab.requested = ""
        self.changed.emit()

    def _load_started(self, tab: Tab) -> None:
        tab.loading, tab.blocked, tab.failed = True, None, None
        self._refuse_prompts(tab)       # a question about the page that is going away is moot
        self.changed.emit()

    def _loading_changed(self, tab: Tab, info) -> None:
        # Two loads the engine reports as not loaded are, as in any browser, not "could not be loaded":
        #   - the server answered with an error status: its own page is shown (a missing page, or a "too many
        #     requests" check a person can pass, as Google gives YouTube's visitors on some networks);
        #   - the load stopped: a link that became a download, Stop, or a video or sound file opened by its own
        #     address (the engine plays it in the page, and calls the load stopped).
        # The engine says so after loadFinished, so the notice already set is taken back.
        status = info.status()
        if status == QWebEngineLoadingInfo.LoadStatus.LoadStartedStatus:
            tab.answered = False
            return
        served = status == QWebEngineLoadingInfo.LoadStatus.LoadFailedStatus \
            and info.errorDomain() == QWebEngineLoadingInfo.ErrorDomain.HttpStatusCodeDomain
        stopped = status == QWebEngineLoadingInfo.LoadStatus.LoadStoppedStatus
        if served or stopped:
            tab.answered = True
            if tab.failed is not None:
                tab.failed = None
                if served:
                    self._remember_visit(tab)
                self.changed.emit()

    def _load_finished(self, tab: Tab, ok: bool) -> None:
        tab.loading = False
        url = tab.view.url().toString() or tab.requested
        tab.requested = ""
        if ok or tab.answered:
            self._remember_visit(tab)
        elif tab.blocked is None and url:
            tab.failed = url
        self.changed.emit()

    def _title_changed(self, tab: Tab) -> None:
        if tab.recorded and tab.recorded == tab.view.url().toString():
            self._remember_visit(tab)
        self.changed.emit()

    def _remember_visit(self, tab: Tab) -> None:
        url = tab.view.url().toString()
        if origin_of(url):
            self.service.record_visit(url, tab.view.title(), private=tab.private, by=tab.by)
            tab.recorded = url

    def _user_input(self, tab: Tab) -> None:
        if tab.agent and self.service.agent_driving():
            self.take_over()

    # --- what the screen asks (user actions) ------------------------------------------

    def user_acted(self) -> None:
        """Anything the user does with the browser's controls takes it back from Blu."""
        if self.service.agent_driving():
            self.take_over()

    def take_over(self) -> dict:
        result = self.service.take_over()
        self.changed.emit()
        return result

    def new_tab(self, url: str = "") -> dict:
        self._ensure()
        self.user_acted()
        tab = self._open_tab(self.service.resolve(url), private=self._private)
        return {"ok": True, "id": tab.id} if tab else {"ok": False, "error": "too_many_tabs"}

    def close_tab(self, tab_id: str) -> dict:
        self.user_acted()
        tab = self._tabs.get(tab_id)
        if tab is None or tab.private != self._private:
            return {"ok": False, "error": "not_found"}
        self._close_tab(tab)
        return {"ok": True}

    def activate(self, tab_id: str) -> dict:
        tab = self._tabs.get(tab_id)
        if tab is None or tab.private != self._private:
            return {"ok": False, "error": "not_found"}
        if self._full is not None and tab is not self._full:
            self.leave_full_screen()
        self._active[self._private] = tab_id
        self._sync_stack()
        self.changed.emit()
        return {"ok": True}

    def navigate(self, text: str) -> dict:
        self.user_acted()
        tab = self._current()
        url = self.service.resolve(text)
        if not url:
            return {"ok": False, "error": "invalid_url"}
        tab.by = "user"
        self._go(tab, url)
        return {"ok": True}

    def _history_step(self, step: str) -> dict:
        self.user_acted()
        tab = self._current()
        history = tab.view.page().history()
        if step == "back" and history.canGoBack():
            tab.blocked = tab.failed = None
            tab.view.back()
        elif step == "forward" and history.canGoForward():
            tab.blocked = tab.failed = None
            tab.view.forward()
        else:
            return {"ok": False, "error": "not_found"}
        return {"ok": True}

    def back(self) -> dict:
        return self._history_step("back")

    def forward(self) -> dict:
        return self._history_step("forward")

    def reload(self) -> dict:
        self.user_acted()
        tab = self._current()
        if tab.failed:
            self._go(tab, tab.failed)
        else:
            tab.view.reload()
        return {"ok": True}

    def stop(self) -> dict:
        self.user_acted()
        self._current().view.stop()
        return {"ok": True}

    def home(self) -> dict:
        return self.navigate(HOME_URL)

    def dismiss_notice(self) -> dict:
        """Put away a "blocked" or "couldn't load" message and show what was there before."""
        self.user_acted()
        tab = self._current()
        tab.blocked = tab.failed = None
        self.changed.emit()
        return {"ok": True}

    # --- private window ----------------------------------------------------------------

    def open_private(self) -> dict:
        self._ensure()
        self.user_acted()
        self.leave_full_screen()
        self._private = True
        if not self._order[True]:
            self._open_tab("", private=True)
        self._sync_stack()
        self.changed.emit()
        return {"ok": True}

    def close_private(self) -> dict:
        self.user_acted()
        self._end_private()
        self.changed.emit()
        return {"ok": True}

    def _end_private(self) -> None:
        if self._full is not None and self._full.private:
            self.leave_full_screen()
        for tab_id in list(self._order[True]):
            tab = self._tabs.pop(tab_id)
            self._refuse_prompts(tab)
            self._stack.removeWidget(tab.view)
            tab.view.setParent(None)
            tab.view.deleteLater()
        self._order[True], self._active[True] = [], ""
        self._private = False
        profile, self._profiles[True] = self._profiles[True], None
        if profile is not None:   # after the views: cookies and cache go with the profile
            profile.deleteLater()
        self._sync_stack()

    def leave(self) -> None:
        """The Browser screen is no longer in front. A private window does not outlive it."""
        if self._order[True]:
            self._end_private()
            self.changed.emit()

    def end(self) -> None:
        """The Browser's window has closed: the Browser ends. Every tab goes, its page with it (and so its web process,
        its sound and its network), a download still coming is stopped (its half-file taken away), and Blu lets go of
        it. The next window starts afresh, with one new tab. History, bookmarks, logins and the sites' own storage are
        kept: they are on disk, the service's and the profile's."""
        self.leave_full_screen()
        if self._order[True]:
            self._end_private()
        for tab_id in list(self._order[False]):
            tab = self._tabs.pop(tab_id)
            self._refuse_prompts(tab)
            self._stack.removeWidget(tab.view)
            tab.view.setParent(None)
            tab.view.deleteLater()
        self._order[False], self._active[False] = [], ""
        for item in list(self._coming.values()):
            item.cancel()
        self._coming.clear()
        if self.service.agent_driving():
            self.service.take_over()
        self._started = False
        self.changed.emit()

    def running(self) -> bool:
        """Whether the Browser has anything open: a tab (and so a web process of its own)."""
        return bool(self._tabs)

    # --- permission prompts ---------------------------------------------------------------

    def _permission_requested(self, tab: Tab, permission: QWebEnginePermission) -> None:
        features = _FEATURES_OF.get(permission.permissionType())
        if features is None:
            permission.deny()           # not something the Browser offers at all
            return
        origin = origin_of(permission.origin().toString().rstrip("/"))
        decision = self.service.decide(origin, features) if origin else "deny"
        if decision == "allow":
            permission.grant()
        elif decision == "deny":
            permission.deny()
        else:
            self._prompt_counter += 1
            # The signal's argument is only good inside the handler; keep a copy to answer later.
            tab.pending.append({"id": f"p{self._prompt_counter}", "origin": origin,
                                "features": list(features), "permission": QWebEnginePermission(permission)})
            self.changed.emit()

    def _refuse_prompts(self, tab: Tab) -> None:
        pending, tab.pending = tab.pending, []
        for prompt in pending:
            try:
                prompt["permission"].deny()
            except RuntimeError:
                pass

    def answer_permission(self, prompt_id: str, allow: bool, remember: bool) -> dict:
        self.user_acted()
        for tab in self._tabs.values():
            for prompt in tab.pending:
                if prompt["id"] != prompt_id:
                    continue
                tab.pending.remove(prompt)
                if remember and not tab.private:    # a private window remembers nothing
                    self.service.remember(prompt["origin"], tuple(prompt["features"]), allow)
                if allow:
                    prompt["permission"].grant()
                else:
                    prompt["permission"].deny()
                self.changed.emit()
                return {"ok": True}
        return {"ok": False, "error": "not_found"}

    # --- files a page may ask for --------------------------------------------------------------

    def pick_files(self, multiple: bool) -> list[str]:
        """The user's answer to a page's file input, from the sandbox folder only."""
        dialog = SandboxPicker(self.sink.directory, multiple, self.language, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return []
        root = self.sink.directory.resolve()
        return [p for p in dialog.chosen() if Path(p).resolve().parent == root]

    # --- downloads (to the same folder Files uses) -------------------------------------------

    def _on_download(self, item: QWebEngineDownloadRequest) -> None:
        self._download_counter += 1
        record = {"id": f"d{self._download_counter}", "name": "", "state": "progress",
                  "received": 0, "total": None, "saved_to": ""}
        url = encoded(item.url())
        if self.service.check(url) or (item.totalBytes() or 0) > DOWNLOAD_LIMIT:
            item.cancel()
            return
        try:
            path = self.sink.reserve(item.suggestedFileName() or "download")
        except OSError:
            item.cancel()
            return
        item.setDownloadDirectory(str(path.parent))
        item.setDownloadFileName(path.name)
        record.update(name=path.name, saved_to=str(path))
        self._downloads.append(record)
        del self._downloads[:-MAX_DOWNLOADS]

        def progress() -> None:
            record["received"] = item.receivedBytes()
            record["total"] = item.totalBytes() if item.totalBytes() > 0 else None
            if (item.totalBytes() or 0) > DOWNLOAD_LIMIT or item.receivedBytes() > DOWNLOAD_LIMIT:
                item.cancel()
            self.changed.emit()

        def state() -> None:
            S = QWebEngineDownloadRequest.DownloadState
            now = item.state()
            record["state"] = {S.DownloadCompleted: "done", S.DownloadCancelled: "cancelled",
                               S.DownloadInterrupted: "failed"}.get(now, "progress")
            if record["state"] != "done" and record["state"] != "progress":
                Path(record["saved_to"]).unlink(missing_ok=True)   # no half-file left in the folder
            if record["state"] != "progress":
                self._coming.pop(record["id"], None)
            self.changed.emit()

        item.receivedBytesChanged.connect(progress)
        item.totalBytesChanged.connect(progress)
        item.stateChanged.connect(state)
        self._coming[record["id"]] = item
        item.accept()
        self.changed.emit()

    def downloads(self) -> list[dict]:
        return [dict(d) for d in reversed(self._downloads)]

    # --- clearing browsing data --------------------------------------------------------------

    def clear(self, kinds: list[str]) -> dict:
        self.user_acted()
        result = self.service.clear(kinds)
        if not result.get("ok"):
            return result
        if "downloads" in kinds:
            self._downloads = [d for d in self._downloads if d["state"] == "progress"]
        if "cache" in kinds:
            for profile in self._profiles.values():
                if profile is not None:
                    profile.clearHttpCache()
        if "cookies" in kinds:
            self._reset_site_data()
        self.changed.emit()
        return result

    def _reset_site_data(self) -> None:
        """Cookies, local storage, IndexedDB and the rest are in the profile's folder. Move every
        normal tab to a fresh profile in a new, empty folder, and let the old one go."""
        if not self._started:       # nothing is open: the next start finds an empty folder
            self.service.next_web_generation()
            return
        old = self._profiles[False]
        keep = [(t.id, t.view.url().toString(), t.agent, t.by) for t in self._tabs.values() if not t.private]
        for tab_id, *_ in keep:
            tab = self._tabs.pop(tab_id)
            self._refuse_prompts(tab)
            self._stack.removeWidget(tab.view)
            tab.view.setParent(None)
            tab.view.deleteLater()
        self._order[False] = []
        active = self._active[False]
        self._profiles[False] = None
        self.service.next_web_generation()
        if old is not None:
            old.deleteLater()           # queued after the views, so no page outlives its profile
        for tab_id, url, agent, by in keep:
            tab = self._open_tab(url if origin_of(url) else "", private=False, agent=agent, by=by,
                                 activate=False)
            if tab_id == active and tab:
                self._active[False] = tab.id
        if not self._order[False]:
            self._open_tab("", private=False)
        if not self._active[False]:
            self._active[False] = self._order[False][0]
        self._sync_stack()

    # --- Blu driving (the agent side is a stub; these are its hands) ----------------------------

    def agent_begin(self, task: str) -> dict:
        return self.service.agent_start(task)

    def _agent_tab(self) -> Tab | None:
        self._ensure()
        for tab in self._tabs.values():
            if tab.agent:
                return tab
        return None

    def agent_navigate(self, url: str) -> dict:
        if not self.service.agent_driving():
            return {"ok": False, "error": "not_driving"}
        target = self.service.resolve(url)
        tab = self._agent_tab()
        if tab is None:
            tab = self._open_tab("", private=False, by="blu", agent=True, activate=True)
            if tab is None:
                return {"ok": False, "error": "too_many_tabs"}
            self._private = False
            self._active[False] = tab.id
            self._sync_stack()
        self._go(tab, target)
        self.changed.emit()
        return {"ok": True}

    def agent_open(self, url: str, task: str) -> dict:
        """Blu begins a task in Agent mode and opens `url` in its own tab (an online meeting it joins)."""
        if not self.service.agent_driving():
            begun = self.service.agent_start(task)
            if not begun.get("ok"):
                return begun
        return self.agent_navigate(url)

    def agent_run(self, script: str, done) -> None:
        """Run one of Blu's fixed steps (bluaos/meetpage.py) on the page in its tab; `done` gets what it said, or
        None when there is no such page (or Blu no longer drives: the person took over)."""
        tab = self._agent_tab() if self.service.agent_driving() else None
        if tab is None:
            done(None)
            return
        tab.view.page().runJavaScript(script, done)

    def agent_login(self) -> dict:
        """Sign in on the page Blu has open, using the saved login for that site. What comes
        back says whether it was done; the password is only ever handed to the page."""
        if not self.service.agent_driving():
            return {"ok": False, "error": "not_driving"}
        tab = self._agent_tab()
        if tab is None or tab.blocked or tab.failed:
            return {"ok": False, "error": "no_login"}
        url = tab.view.url().toString()

        def put(username: str, password: str) -> bool:
            tab.view.page().runJavaScript(_fill_script(origin_of(url), username, password))
            return True

        return self.service.fill_login(url, put)

    # --- what the screen is shown -----------------------------------------------------------------

    def in_use(self) -> bool:
        """Whether the Browser is running: its screen is showing, or it has tabs open."""
        return self._started or self._screen_on

    def at_rest(self) -> dict:
        """What `state` says while the Browser is not running, opening nothing to say it."""
        return {"private": False, "tabs": [], "active": "", "prompt": None, "agent": self.service.agent_state(),
                "bookmark": None, "downloads": self.downloads(), "home": HOME_URL}

    def state(self) -> dict:
        self._ensure()
        current = self._current()
        tabs = []
        for tab_id in self._order[self._private]:
            tab = self._tabs[tab_id]
            history = tab.view.page().history()
            url = tab.view.url().toString() or tab.requested
            tabs.append({
                "id": tab.id,
                "url": tab.blocked["url"] if tab.blocked else (tab.failed or url),
                "title": tab.view.title() if url and not tab.blocked else "",
                "loading": tab.loading,
                "can_back": history.canGoBack(),
                "can_forward": history.canGoForward(),
                "agent": tab.agent and self.service.agent_driving(),
                "blocked": tab.blocked,
                "failed": tab.failed,
            })
        prompt = None
        if current and current.pending:
            first = current.pending[0]
            prompt = {"id": first["id"], "origin": first["origin"], "features": first["features"],
                      "can_remember": not current.private}
        shown = current.view.url().toString() if current else ""
        return {
            "private": self._private,
            "tabs": tabs,
            "active": current.id if current else "",
            "prompt": prompt,
            "agent": self.service.agent_state(),
            "bookmark": (self.service.bookmark_for(shown) or {}).get("id") if shown else None,
            "downloads": self.downloads(),
            "home": HOME_URL,
        }

    # --- placement -------------------------------------------------------------------------------

    def set_chrome_height(self, height: int) -> None:
        """The screen's own chrome takes this much of the top of the stage; the page gets the rest."""
        self._chrome_height = max(0, int(height))
        self._place()

    def set_screen_active(self, active: bool) -> None:
        if not active:
            self.leave_full_screen()
        self._screen_on = active
        if active:
            self._ensure()
        else:
            self.leave()
        self._place()
        self._sync_stack()

    def _place(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        if self._full is not None:                     # the whole of the shell's window, over the rail and the top bar
            self.setGeometry(parent.rect())            # (raised once, as it began: what comes over it later stays over it)
            self._stack.setGeometry(self.rect())
            self.show()
            return
        room = parent.height() - self._chrome_height
        visible = self._screen_on and room > 1
        if visible:
            self.setGeometry(0, self._chrome_height, parent.width(), room)
            self._stack.setGeometry(0, 0, parent.width(), room)
            self.show()
            self.raise_()
        else:
            self.hide()

    def eventFilter(self, obj, event) -> bool:
        if self._full is not None and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.leave_full_screen()                 # whatever has the keyboard: Esc is the way out, always
            return True
        if obj is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self._place()
        return False

    # --- full screen ------------------------------------------------------------------------------

    def is_full_screen(self) -> bool:
        return self._full is not None

    def _full_screen_requested(self, tab: Tab, request) -> None:
        if not request.toggleOn():
            request.accept()
            self._end_full()
            return
        # Only the page being looked at, while the Browser is in front in a window of the shell, may fill the screen.
        shown = self._tabs.get(self._active[self._private])
        if tab is not shown or not self._screen_on or self.parentWidget() is None:
            request.reject()
            return
        request.accept()
        began = self._full is None
        if began:
            self._home = self.parentWidget()
            self._home.removeEventFilter(self)
            top = self._home.window()
            self.hide()
            self.setParent(top)
            top.installEventFilter(self)
            QApplication.instance().installEventFilter(self)       # Esc, whatever has the keyboard
        self._full = tab
        self._place()
        if began:
            self.raise_()
        tab.view.setFocus()
        if began:
            self.full_screen_changed.emit(True)
        self.changed.emit()

    def leave_full_screen(self) -> None:
        """Out of full screen: Esc, and the tab, the window or the screen going. The page is told, as its own button
        tells it, and the surface goes back into the Browser's window at once."""
        tab = self._full
        if tab is None:
            return
        tab.view.page().triggerAction(QWebEnginePage.WebAction.ExitFullScreen)
        self._end_full()

    def _end_full(self) -> None:
        if self._full is None:
            return
        self._full = None
        QApplication.instance().removeEventFilter(self)
        top = self.parentWidget()
        if top is not None:
            top.removeEventFilter(self)
        home, self._home = self._home, None
        self.hide()
        self.setParent(home)
        if home is not None:
            home.installEventFilter(self)
        self._place()
        self.full_screen_changed.emit(False)
        self.changed.emit()


def encoded(url: QUrl) -> str:
    """An address as it goes out, percent-encoded, for the policy to judge. QUrl's plain toString() gives it
    back for reading, with "%20" as a space: the policy would refuse that (bluaos/browser.py, _host), and with
    it every search of more than one word and every link with a space in it."""
    return url.toString(QUrl.ComponentFormattingOption.FullyEncoded)


def _fill_script(origin: str, username: str, password: str) -> str:
    """Page script: put a login into the form, once, and only if the page is still that site."""
    return (
        "(() => {"
        f"if (location.origin !== {json.dumps(origin)}) return;"
        "const pw = document.querySelector('input[type=password]'); if (!pw) return;"
        "const set = (el, v) => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, v);"
        "  el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); };"
        "let user = null;"
        "for (const el of document.querySelectorAll('input')) {"
        "  if (el === pw) break;"
        "  if (['text', 'email', 'tel', ''].includes(el.type)) user = el;"
        "}"
        f"if (user) set(user, {json.dumps(username)});"
        f"set(pw, {json.dumps(password)});"
        "})()"
    )

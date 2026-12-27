"""Apps, the shell's side (docs/contract/): the App Library's apps from the app server, installing them through the
system's installer (bluaos/appinstall.py), and running each in its sandbox (bluaos/appsandbox.py) with its own broker
(bluaos/appsdk/broker.py) answered by the shell: the person's cards, notices, the picker, Blu over its link, the agent
cursor.

    AppLibrarySource   a LibrarySource (bluaos/library.py) of kind "app": the catalogue (bluaos/appcatalogue.py) from
                       the server in Settings › Apps (settings "apps.server"), what is installed (installed.json); an
                       install, update, removal or rollback is started and goes on in the background, and is said in a
                       notice when it is done
    AppHost            the running apps: launch(id), each with its socket, sandbox and broker; quit(id)

Grants (the access asked at first use, "always") are kept in settings "apps.grants": {app id: {access: "always"}}.
"""

import json
import logging
import os
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path

from PyQt6.QtCore import QObject, Qt, pyqtSignal, pyqtSlot

from bluaos import appcatalogue, appfiles, appinstall, appkg, appsandbox, settings, version
from bluaos.appsdk import broker
from bluaos.library import Installed, LibraryError, LibraryOffline, Package

log = logging.getLogger(__name__)

SERVER_SETTING = "apps.server"
GRANTS_SETTING = "apps.grants"
ANSWER_S = 120                          # how long the installer has to answer a request
DATA = Path.home() / ".local/share/bluaos/apps"


def runtime() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()) / "bluaos" / "apps"


class AppLibrarySource:
    """The App Library's apps (LibraryService's source). Network work runs off the screen's thread."""

    available = True

    def __init__(self, apps: Path = appinstall.APPS, status: Path = appinstall.STATUS, notify=None, store=None,
                 catalogue_factory=None):
        self.apps, self.status = Path(apps), Path(status)
        self.notify = notify or (lambda title, body: None)        # (title, body): a notice
        self._store = store or settings
        self._make = catalogue_factory or (lambda address: appcatalogue.Catalogue(
            address, bluaos_version=version.current().number))
        self._listed: list[dict] = []
        self._withdrawn: dict[str, set] = {}                    # app id -> its versions taken back (installed ones)
        self._listed_at = 0.0
        self._lock = threading.Lock()
        self.busy: dict[str, str] = {}                            # app id -> what is being done ("install", ...)

    # --- reading -----------------------------------------------------------------------------------------------------

    def server(self) -> str:
        return str(self._store.get(SERVER_SETTING, "") or "")

    def online(self) -> bool:
        if not self.server():
            return False
        try:
            self._refresh()
        except LibraryOffline:
            return False
        return True

    def _refresh(self, force: bool = False) -> None:
        if not force and time.monotonic() - self._listed_at < 30:
            return
        try:
            catalogue = self._make(self.server())
            self._listed = catalogue.apps()
            self._listed_at = time.monotonic()
        except appcatalogue.CatalogueError as error:
            raise LibraryOffline() from error
        withdrawn = {}
        for app_id in appinstall.read_record(self.apps):             # contract 1.1: an installed copy taken back
            try:
                withdrawn[app_id] = catalogue.withdrawn(app_id)
            except appcatalogue.CatalogueError:
                withdrawn[app_id] = self._withdrawn.get(app_id, set())
        self._withdrawn = withdrawn

    def catalogue(self) -> list[Package]:
        self._refresh()
        keys = appkg.trusted_keys(test=version.current().key == "test")
        language = "en"
        out = []
        for entry in self._listed:
            trusted = entry.get("signer") in keys
            out.append(Package(id=entry["id"], name=(entry.get("name") or {}).get(language, entry["id"]), kind="app",
                               category=str(entry.get("category", "tools")),
                               description=(entry.get("summary") or {}).get(language, ""),
                               access=tuple(entry.get("access", [])), price_cents=None, currency="", period="",
                               version=str(entry.get("version", "")), signature="valid" if trusted else "invalid",
                               signer=str((entry.get("publisher") or {}).get("name", "")) + (" (test)" if entry.get("test") else "")))
        return out

    def installed(self) -> list[Installed]:
        return [Installed(id=app_id, name=(entry.get("name") or {}).get("en", app_id), kind="app",
                          version=entry.get("version", ""), previous=entry.get("previous"),
                          withdrawn=entry.get("version", "") in self._withdrawn.get(app_id, set()))
                for app_id, entry in appinstall.read_record(self.apps).items()]

    # --- doing (each in the background) ------------------------------------------------------------------------

    def install(self, package_id: str, via: str | None = None) -> None:
        self._start("install", package_id)

    def update(self, package_id: str, batch: int | None = None) -> None:
        self._start("update", package_id)

    def remove(self, package_id: str) -> None:
        if package_id not in appinstall.read_record(self.apps):
            raise KeyError(package_id)
        self._start("remove", package_id)

    def rollback(self, package_id: str) -> None:
        self._start("rollback", package_id)

    def _start(self, op: str, app_id: str) -> None:
        with self._lock:
            if app_id in self.busy:
                raise LibraryError("busy")
            self.busy[app_id] = op
        threading.Thread(target=self._job, args=(op, app_id), daemon=True, name=f"app {op} {app_id}").start()

    def _job(self, op: str, app_id: str) -> None:
        try:
            request = {"op": op, "id": app_id}
            if op in ("install", "update"):
                entry = next((e for e in self._listed if e["id"] == app_id), None)
                if entry is None:
                    raise LibraryError("not_found")
                path = self._make(self.server()).download(entry, self.apps / "incoming")
                request.update(file=path.name, version=entry["version"], sha256=entry["sha256"],
                               access=entry.get("access", []))
            result = self.ask(request)
            name = app_id
            record = appinstall.read_record(self.apps).get(app_id)
            if record:
                name = (record.get("name") or {}).get("en", app_id)
            if result.get("ok"):
                self.notify(f"{name}: {op} done", f"Version {result.get('version', '')}".strip())
            else:
                self.notify(f"{name}: {op} not done", str(result.get("code", "failed")))
        except (appcatalogue.CatalogueError, LibraryError, OSError) as error:
            self.notify(f"{app_id}: {op} not done", getattr(error, "code", str(error)))
        finally:
            with self._lock:
                self.busy.pop(app_id, None)

    def ask(self, request: dict) -> dict:
        """One request to the system's installer (bluaos-apps.path starts it), and its answer."""
        name = f"{time.strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:8]}.json"
        folder = self.apps / "requests"
        temp = folder / (name + ".part")
        temp.write_text(json.dumps(request))
        temp.replace(folder / name)
        answer = self.status / name
        end = time.monotonic() + ANSWER_S
        while time.monotonic() < end:
            if answer.exists():
                try:
                    return json.loads(answer.read_text())
                except ValueError:
                    pass
            time.sleep(0.5)
        return {"ok": False, "code": "no-answer"}


class GuiCall(QObject):
    """Run a callable on the shell's own thread and wait for what it returns (the broker's threads may not touch the
    screen or Blu's link themselves)."""

    _asked = pyqtSignal(object)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._asked.connect(self._run, Qt.ConnectionType.QueuedConnection)

    @pyqtSlot(object)
    def _run(self, job) -> None:
        call, args, done, out = job
        try:
            out.append(call(*args))
        except Exception as error:            # noqa: BLE001 - handed back to the waiting thread
            out.append(error)
        done.set()

    def __call__(self, call, *args, timeout: float | None = None):
        done, out = threading.Event(), []
        self._asked.emit((call, args, done, out))
        if not done.wait(timeout):
            return None
        if isinstance(out[0], Exception):
            raise out[0]
        return out[0]


class BluWork(QObject):
    """Work for an app, to Blu over its link (app-work) and its answer back (app-work-progress, app-work-result)."""

    def __init__(self, link, gui: GuiCall, parent: QObject | None = None):
        super().__init__(parent)
        self._link, self._gui = link, gui
        self._waiting: dict[str, tuple[threading.Event, list, object]] = {}
        link.received.connect(self._heard)

    def _heard(self, message: dict) -> None:
        waiting = self._waiting.get(str(message.get("id", "")))
        if waiting is None:
            return
        done, out, progress = waiting
        if message.get("type") == "app-work-progress":
            progress(str(message.get("status", "")), None)
        elif message.get("type") == "app-work-result":
            out.append(message)
            done.set()

    def __call__(self, app_id, name, task, data, language, progress, timeout: float = 1800) -> dict:
        wid = f"aw-{uuid.uuid4().hex[:12]}"
        done, out = threading.Event(), []
        self._waiting[wid] = (done, out, progress)
        try:
            sent = self._gui(self._link.send, {"type": "app-work", "id": wid, "app": {"id": app_id, "name": name},
                                              "task": task, "input": data, "language": language})
            if not sent:
                return {"ok": False, "text": "", "code": "blu-not-running"}
            if not done.wait(timeout):
                return {"ok": False, "text": "", "code": "failed"}
            answer = out[0]
            return {"ok": bool(answer.get("ok")), "text": answer.get("text", ""), "data": answer.get("data"),
                    "files": [], "code": answer.get("code")}
        finally:
            self._waiting.pop(wid, None)


class ShellBackend:
    """The broker's backend for one app, answered by the shell. Called on the broker's threads: what needs the screen
    is handed to the shell's thread by `ask_card` (it waits for the person's answer)."""

    def __init__(self, app_id: str, name: str, ask_card, notice, pick, work, cursor, language, blu_running,
                 material=None):
        self.app_id, self.name = app_id, name
        self._ask_card, self._notice, self._pick, self._work = ask_card, notice, pick, work
        self._cursor, self._language, self._blu = cursor, language, blu_running
        self._material = material          # (app id, input) -> input with a file's text: AppHost.material

    def ask(self, access, why):
        return self._ask_card(self.app_id, self.name, access, why)

    def notice(self, title, body, level):
        self._notice(self.name, title, body, level)

    def pick(self, title, kinds, write):
        return self._pick(self.app_id, title, kinds, write)

    def work(self, task, data, language, progress):
        if data.get("file"):
            # Blu never opens the app's folders: the file's text goes to Blu instead (bluaos/appfiles.py).
            try:
                if self._material is None:
                    raise appfiles.FileRefused("not-granted", "no files here")
                data = self._material(self.app_id, data)
            except appfiles.FileRefused as refused:
                return {"ok": False, "text": "", "data": None, "files": [], "code": refused.code}
        return self._work(self.app_id, self.name, task, data, language, progress)

    def cursor(self, message, reply):
        self._cursor(self.app_id, self.name, message, reply)

    def language(self):
        return self._language()

    def blu_running(self):
        return self._blu()

    def bluaos_version(self):
        return version.current().number or "development"


class AppHost(QObject):
    """The apps that run: each in its sandbox, with its broker on a socket of its own."""

    changed = pyqtSignal()

    def __init__(self, backend_for, apps: Path = appinstall.APPS, data: Path = DATA, store=None, display=None,
                 home: Path | None = None, parent: QObject | None = None):
        super().__init__(parent)
        self._backend_for = backend_for          # (app id, name) -> ShellBackend
        self.apps, self.data = Path(apps), Path(data)
        self.home = Path(home) if home is not None else Path.home()       # the person's folders (/files/<place>)
        self._store = store or settings
        self._display = display if display is not None else os.environ.get("DISPLAY", "")
        self.running: dict[str, tuple] = {}      # app id -> (process, server, socket)
        self.runs: dict[str, appsandbox.AppRun] = {}   # app id -> what its sandbox has
        self.picks: dict[str, appfiles.Picks] = {}     # app id -> what the person handed it (bluaos/appfiles.py)

    def grants(self, app_id: str) -> dict:
        return dict((self._store.get(GRANTS_SETTING, {}) or {}).get(app_id, {}))

    def keep_grants(self, app_id: str, granted: dict) -> None:
        everything = dict(self._store.get(GRANTS_SETTING, {}) or {})
        everything[app_id] = {k: v for k, v in granted.items() if v == "always"}
        self._store.put(GRANTS_SETTING, everything)

    def take_back(self, app_id: str, access: str) -> None:
        granted = self.grants(app_id)
        granted.pop(access, None)
        self.keep_grants(app_id, granted)

    def launch(self, app_id: str) -> dict:
        record = appinstall.read_record(self.apps).get(app_id)
        if record is None:
            return {"ok": False, "error": "not_installed"}
        if app_id in self.running and self.running[app_id][0].poll() is None:
            return {"ok": True, "already": True}
        folder = runtime()
        folder.mkdir(parents=True, exist_ok=True)
        os.chmod(folder, 0o700)
        sock = folder / f"{app_id}.sock"
        sock.unlink(missing_ok=True)
        granted = self.grants(app_id)
        name = (record.get("name") or {}).get("en", app_id)
        server = broker.serve(str(sock), app_id, record["access"], granted, self._backend_for(app_id, name),
                              on_end=lambda: self.keep_grants(app_id, granted))
        language = "bn" if settings.get("language", "en") == "bn" else "en"
        cookie = appsandbox.app_cookie(self._display, folder / f"{app_id}.xauth") if self._display else None
        pulse = Path(os.environ.get("XDG_RUNTIME_DIR", "/run/user/%d" % os.getuid())) / "pulse/native"
        # What its sandbox has from the start: everything listed that is not asked at first use, and what the person
        # allowed "always" (an access allowed while it runs is there from its next start).
        at_start = {a for a in record["access"] if a not in broker.ASKED or granted.get(a) == "always"}
        picks = appfiles.Picks(folder / f"{app_id}.picked")
        shutil.rmtree(picks.folder, ignore_errors=True)      # nothing of an earlier run's picks
        run = appsandbox.AppRun(app_id, self.apps / app_id / record["version"], self.data / app_id, sock,
                                record["entry"]["run"], record["entry"].get("args", []),
                                access=at_start, home=self.home, picked=picks.folder, language=language,
                                version=record["version"], display=self._display, xauthority=cookie,
                                pulse=pulse if pulse.exists() else None)
        try:
            process = appsandbox.launch(run)
        except OSError as error:
            server.close()
            log.warning("app %s did not start: %s", app_id, error)
            return {"ok": False, "error": "failed"}
        self.running[app_id] = (process, server, sock)
        self.runs[app_id], self.picks[app_id] = run, picks
        self.changed.emit()
        return {"ok": True}

    # --- its files --------------------------------------------------------------------------------------------------

    def hand(self, app_id: str, source: Path, write: bool) -> str | None:
        """The file the person picked, handed to the running app: the path it sees (/picked/<n>/<name>)."""
        picks = self.picks.get(app_id)
        if picks is None or app_id not in self.running:
            return None
        try:
            return picks.add(Path(source), write)
        except OSError as error:
            log.warning("app %s: the picked file could not be handed over: %s", app_id, error)
            return None

    def material(self, app_id: str, data: dict) -> dict:
        """A work's input with the file the app named read for Blu: its text (and its name), never the file."""
        run = self.runs.get(app_id)
        if run is None:
            raise appfiles.FileRefused("not-granted", "not running")
        path = appfiles.host_path(str(data.get("file")), run.picked, run.data, run.home, run.access)
        text = appfiles.text_of(path)
        if data.get("text"):
            text = str(data["text"]) + "\n\n" + text
        return {**{k: v for k, v in data.items() if k != "file"}, "text": text[:appfiles.TEXT_MOST],
                "file_name": path.name}

    def _ended(self, app_id: str) -> None:
        self.runs.pop(app_id, None)
        picks = self.picks.pop(app_id, None)
        if picks is not None:
            picks.end()                                      # the last of what it saved goes back

    def look(self) -> None:
        """What running apps saved over a file they were let write goes back to the person's file; apps that have
        ended: their broker and socket go."""
        for app_id, picks in list(self.picks.items()):
            if app_id in self.running:
                picks.sync()
        for app_id, (process, server, sock) in list(self.running.items()):
            if process.poll() is not None:
                server.close()
                sock.unlink(missing_ok=True)
                self.running.pop(app_id)
                self._ended(app_id)
                self.changed.emit()

    def stop(self, app_id: str) -> None:
        """End one app (its window was closed in the shell)."""
        entry = self.running.get(app_id)
        if entry is None:
            return
        process = entry[0]
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(3)
            except Exception:                  # noqa: BLE001 - it is going anyway
                process.kill()
        self.look()

    def name(self, app_id: str, language: str = "en") -> str:
        record = appinstall.read_record(self.apps).get(app_id) or {}
        names = record.get("name") or {}
        return str(names.get(language) or names.get("en") or app_id)

    def quit_all(self) -> None:
        for app_id, (process, server, sock) in list(self.running.items()):
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(5)
                except Exception:              # noqa: BLE001 - it is going anyway
                    pass
            server.close()
            sock.unlink(missing_ok=True)
            self._ended(app_id)
        self.running.clear()

"""Apps in the shell (bluaos/apphost.py): the App Library's source over a stand-in app server and installer, the grants
kept, and an installed app run in its sandbox with its broker (bubblewrap, on this machine)."""

import json
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path

import qt_support  # noqa: F401  (sets up headless Qt; must come first)

from bluaos import apphost, appinstall, appkg
from bluaos.appsdk import standin
from test_apps_contract import CatalogueTests, ServerStandIn


class Store:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def get(self, key, default=None):
        return json.loads(json.dumps(self.data.get(key, default)))

    def put(self, key, value):
        self.data[key] = json.loads(json.dumps(value))
        return True


class SourceTests(CatalogueTests):
    def setUp(self):
        super().setUp()
        self.apps = self.tmp / "apps"
        for folder in ("incoming", "requests"):
            (self.apps / folder).mkdir(parents=True)
        self.status = self.tmp / "status"
        self.notices = []
        self.store = Store({"apps.server": self.address})
        self.source = apphost.AppLibrarySource(self.apps, self.status, notify=lambda t, b: self.notices.append((t, b)),
                                               store=self.store)
        installer = appinstall.Installer(self.apps, self.status, keys=self.keys, release=False, bluaos_version="1.2.29.6")
        self.stop = threading.Event()

        def system():                       # bluaos-apps.path and its service, stood in
            while not self.stop.is_set():
                installer.run()
                time.sleep(0.05)
        threading.Thread(target=system, daemon=True).start()
        self.addCleanup(self.stop.set)

    def wait(self, condition, seconds=20):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not condition():
            time.sleep(0.05)
        self.assertTrue(condition())

    def test_the_library_lists_installs_and_removes_an_app_in_the_background(self):
        self.assertTrue(self.source.online())
        [package] = self.source.catalogue()
        self.assertEqual((package.id, package.kind, package.signature), ("com.oceanblu.hello", "app", "invalid"))
        self.source.install("com.oceanblu.hello")
        self.wait(lambda: self.source.installed() and not self.source.busy)
        self.assertEqual(self.source.installed()[0].version, "1.0.0")
        self.assertIn("install done", self.notices[-1][0])
        self.source.remove("com.oceanblu.hello")
        self.wait(lambda: not self.source.installed() and not self.source.busy)

    def test_an_installed_version_withdrawn_is_shown_so_and_no_older_one_is_an_update(self):
        from bluaos.library import LibraryService
        self.source.online()
        self.source.install("com.oceanblu.hello")
        self.wait(lambda: self.source.installed() and not self.source.busy)
        package = ServerStandIn.packages[f"{self.entry['id']} 1.0.0"]
        package["withdrawn"] = True
        self.source._refresh(force=True)
        self.assertTrue(self.source.installed()[0].withdrawn)
        [item] = LibraryService(self.source).snapshot()["items"]
        self.assertEqual((item["withdrawn"], item["blocked"], item["can_remove"]), (True, "withdrawn", True))
        self.assertFalse(LibraryService._newer("1.0.0", "1.1.0"))          # an older one, listed instead: no update
        self.assertTrue(LibraryService._newer("1.10.0", "1.9.3"))

    def test_with_no_server_set_there_is_nothing_online(self):
        self.store.data.pop("apps.server")
        self.assertFalse(self.source.online())


class HostTests(unittest.TestCase):
    def test_grants_kept_only_when_always_and_taken_back(self):
        host = apphost.AppHost(lambda *_: None, apps=Path("/nonexistent"), data=Path("/nonexistent"), store=Store())
        host.keep_grants("com.x.y", {"blu.work": "always", "camera": "once", "microphone": "never-for-now"})
        self.assertEqual(host.grants("com.x.y"), {"blu.work": "always"})
        host.take_back("com.x.y", "blu.work")
        self.assertEqual(host.grants("com.x.y"), {})

    @unittest.skipUnless(shutil.which("bwrap"), "no bubblewrap here")
    def test_an_installed_app_runs_in_its_sandbox_and_its_broker_answers(self):
        root = Path(tempfile.mkdtemp(prefix="apphost-"))
        self.addCleanup(shutil.rmtree, root, True)
        app = root / "apps/com.oceanblu.hello/1.0.0"
        shutil.copytree(Path(__file__).resolve().parent / "data/apps/hello/tree", app)
        (root / "apps/installed.json").write_text(json.dumps({"com.oceanblu.hello": {
            "version": "1.0.0", "name": {"en": "Hello", "bn": "হ্যালো"}, "access": ["blu.work", "notices"],
            "entry": {"run": "bin/hello", "args": []}}}))
        backend = standin.StandInBackend(say=lambda *_: None)
        host = apphost.AppHost(lambda app_id, name: backend, apps=root / "apps", data=root / "data", store=Store(),
                               display="")
        self.assertTrue(host.launch("com.oceanblu.hello")["ok"])
        process = host.running["com.oceanblu.hello"][0]
        self.assertEqual(process.wait(60), 0)
        self.assertEqual(backend.notices, [("Hello", "The test app started", "info")])
        self.assertEqual(backend.asked, ["blu.work"])                     # asked at first use
        host.look()
        self.assertEqual(host.running, {})
        self.assertEqual(host.launch("com.oceanblu.none")["error"], "not_installed")


EDITOR = """#!/usr/bin/env python3
import bluaos_app
app = bluaos_app.connect()
mine = app.pick("The report to edit", kinds=["txt"], write=True)
with open(mine, "w") as out:
    out.write("edited in the app")
read = app.pick("A document for Blu", kinds=["docx"])
print(app.work("summarise", file=read, instructions="One line")["text"])
try:
    open(read, "w").write("x")
    print("WROTE")
except OSError:
    print("read-only")
app.bye()
"""


class PickTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("bwrap"), "no bubblewrap here")
    def test_a_picked_file_is_saved_over_when_the_app_may_and_blu_gets_a_documents_text(self):
        from test_appfiles import W, office
        root = Path(tempfile.mkdtemp(prefix="apphost-pick-"))
        self.addCleanup(shutil.rmtree, root, True)
        home = root / "home"
        (home / "Documents").mkdir(parents=True)
        report = home / "Documents" / "report.txt"
        report.write_text("as the person wrote it")
        notes = office(home / "Documents" / "notes.docx", {"word/document.xml":
                       f'<w:document {W}><w:body><w:p><w:r><w:t>Ship 40 units on Sunday</w:t></w:r></w:p></w:body></w:document>'})
        app = root / "apps/com.oceanblu.editor/1.0.0"
        (app / "bin").mkdir(parents=True)
        (app / "bin/editor").write_text(EDITOR)
        (app / "bin/editor").chmod(0o755)
        (root / "apps/installed.json").write_text(json.dumps({"com.oceanblu.editor": {
            "version": "1.0.0", "name": {"en": "Editor", "bn": "এডিটর"}, "access": ["blu.work", "files.pick"],
            "entry": {"run": "bin/editor", "args": []}}}))
        chosen, blu = [report, notes], []
        holder = {}

        def backend(app_id, name):
            return apphost.ShellBackend(
                app_id, name, ask_card=lambda *_: "always", notice=lambda *_: None,
                pick=lambda _id, title, kinds, write: holder["host"].hand(app_id, chosen.pop(0), write),
                work=lambda _id, _name, task, data, language, progress: (blu.append(data), {"ok": True, "text": "One line."})[1],
                cursor=lambda *_: None, language=lambda: "en", blu_running=lambda: True,
                material=holder["host"].material)
        host = holder["host"] = apphost.AppHost(backend, apps=root / "apps", data=root / "data", store=Store(), display="",
                                                home=home)
        self.assertTrue(host.launch("com.oceanblu.editor")["ok"])
        process = host.running["com.oceanblu.editor"][0]
        self.assertEqual(process.wait(60), 0)
        host.look()                                                      # it ended: the last of what it saved goes back
        self.assertEqual(report.read_text(), "edited in the app")
        self.assertEqual(len(blu), 1)
        self.assertEqual((blu[0]["text"], blu[0]["file_name"], blu[0]["instructions"]),
                         ("Ship 40 units on Sunday", "notes.docx", "One line"))
        self.assertNotIn("file", blu[0])                                 # Blu never gets a path to the app's folders
        self.assertTrue(notes.exists() and zipfile_ok(notes))           # the one picked to read is as it was


def zipfile_ok(path):
    import zipfile
    with zipfile.ZipFile(path) as archive:
        return archive.testzip() is None


if __name__ == "__main__":
    unittest.main()

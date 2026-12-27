"""The contract's reference tools (docs/contract/): app packages (bluaos/appkg.py), the SDK's broker and stand-in
(bluaos/appsdk) with the app's module (sdk/bluaos_app), and the catalogue client and probe (bluaos/appcatalogue.py)
against a stand-in app server speaking CATALOGUE-API.md."""

import hashlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sdk"))
import bluaos_app  # noqa: E402
from bluaos import appcatalogue, appkg  # noqa: E402
from bluaos.appsdk import broker, standin  # noqa: E402

HELLO = ROOT / "tests/data/apps/hello"


def new_key() -> tuple[bytes, bytes]:
    key = Ed25519PrivateKey.generate()
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    public = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    return private, public


class Packages(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bluaos-apps-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.private, self.public = new_key()
        (self.tmp / "keys/test").mkdir(parents=True)
        (self.tmp / "keys/test" / f"{appkg.key_id(self.public)}.pub").write_bytes(self.public)
        self.keys = appkg.trusted_keys(self.tmp / "keys", test=True)
        self.meta = json.loads((HELLO / "app.json").read_text())

    def pack(self, meta=None, tree=HELLO / "tree", icon=None, out=None) -> Path:
        out = out or Path(tempfile.mkdtemp(dir=self.tmp))
        return appkg.pack(meta or self.meta, icon or (HELLO / "icon.png").read_bytes(), tree, self.private, out, test=True)

    def refused(self, code, path=None, **checks):
        with self.assertRaises(appkg.Refused) as caught:
            checks.setdefault("keys", self.keys)
            appkg.check(path or self.pack(), **checks)
        self.assertEqual(caught.exception.code, code, caught.exception)


class AppPackageTests(Packages):
    def test_a_package_made_here_checks_as_blu_aos_checks_it(self):
        path = self.pack()
        self.assertEqual(path.name, "com.oceanblu.hello-1.0.0.bluapp")
        manifest = appkg.check(path, sha256=appkg.sha256_file(path), keys=self.keys, bluaos_version="1.2.29.6", blu_build=6)
        self.assertEqual((manifest["id"], manifest["signer"], manifest["test"]), ("com.oceanblu.hello", appkg.key_id(self.public), True))
        with tarfile.open(path) as tar:
            self.assertEqual(tar.getnames(), list(appkg.MEMBERS))

    def test_every_refusal_of_the_contract_has_its_code(self):
        path = self.pack()
        self.refused("checksum-mismatch", path, sha256="0" * 64)
        self.refused("untrusted-signer", path, keys={})
        self.refused("test-signed", path, release=True)
        self.refused("wrong-package", path, catalogue={"id": "com.oceanblu.other", "version": "1.0.0", "access": []})
        self.refused("access-mismatch", path, catalogue={"id": "com.oceanblu.hello", "version": "1.0.0", "access": ["notices"]})
        self.refused("needs-newer-bluaos", path, bluaos_version="1.2.28.5", blu_build=5)
        self.refused("needs-blu", path, bluaos_version="1.1.30.0", blu_build=None)

    def test_contract_1_1_changes_required_an_optional_category_and_times_with_their_offset(self):
        with tarfile.open(self.pack()) as tar:
            made = json.loads(tar.extractfile("manifest.json").read())
        self.assertRegex(made["made"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")
        appkg.check_manifest(made)
        for change, why in (({"changes": None}, "changes"), ({"category": "games"}, "category"),
                            ({"made": "2026-11-04 18:00"}, "made")):
            broken = {k: v for k, v in {**made, **change}.items() if v is not None}
            with self.assertRaises(appkg.Refused, msg=why) as caught:
                appkg.check_manifest(broken)
            self.assertIn(why, caught.exception.detail)
        self.assertEqual(appkg.inner_name("./bin/hello"), "bin/hello")
        self.assertEqual(appkg.inner_name(".config/x"), ".config/x")             # lstrip("./") made it "config/x"
        appkg.check(self.pack({**self.meta, "version": "1.0.1", "entry": {"run": "./bin/hello", "args": []}}), keys=self.keys)

    def test_a_changed_byte_in_the_manifest_breaks_its_signature(self):
        path = self.pack()
        data = path.read_bytes()
        at = data.index(b'"version": "1.0.0"')
        path.write_bytes(data[:at] + b'"version": "1.0.1"' + data[at + 18:])
        self.refused("signature-invalid", path)

    def test_unknown_access_and_unsafe_trees_are_refused(self):
        with self.assertRaises(appkg.Refused) as caught:
            self.pack({**self.meta, "access": ["root"]})
        self.assertEqual(caught.exception.code, "access-unknown")
        for bad in ("setuid", "dotdot"):
            tree = io.BytesIO()
            with tarfile.open(fileobj=tree, mode="w") as tar:
                info = tarfile.TarInfo("bin/hello" if bad == "setuid" else "../escape")
                info.size, info.mode = 3, (0o4755 if bad == "setuid" else 0o755)
                tar.addfile(info, io.BytesIO(b"x\n\n"))
            with self.assertRaises(appkg.Refused) as caught:
                appkg.check_tree(tree.getvalue())
            self.assertEqual(caught.exception.code, "unsafe-files", bad)

    def test_a_link_is_never_packed_and_the_entry_must_be_executable(self):
        tree = self.tmp / "tree"
        shutil.copytree(HELLO / "tree", tree)
        (tree / "lib").mkdir()
        (tree / "lib/link").symlink_to("/etc/passwd")
        with self.assertRaises(SystemExit):
            self.pack(tree=tree)
        (tree / "lib/link").unlink()
        os.chmod(tree / "bin/hello", 0o644)
        self.refused("bad-package", self.pack(tree=tree))

    def test_the_icon_must_be_256_square(self):
        small = (HELLO / "icon.png").read_bytes()
        small = small[:16] + (128).to_bytes(4, "big") + (128).to_bytes(4, "big") + small[24:]
        self.refused("bad-package", self.pack(icon=small))

    def test_the_command_line_says_ok_or_the_code(self):
        path = self.pack()
        keys = str(self.tmp / "keys")
        ok = subprocess.run([sys.executable, "-m", "bluaos.appkg", "check", str(path), "--keys", keys],
                            capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertTrue(ok.stdout.startswith("OK com.oceanblu.hello 1.0.0"))
        bad = subprocess.run([sys.executable, "-m", "bluaos.appkg", "check", str(path), "--keys", keys, "--sha256", "0" * 64],
                             capture_output=True, text=True, cwd=ROOT)
        self.assertEqual((bad.returncode, bad.stdout.split()[:2]), (1, ["REFUSED", "checksum-mismatch"]))

    def test_the_builders_app_test_keys_are_trusted_as_test_keys_only(self):
        keys = appkg.trusted_keys(test=True)
        # blu2's own, and Builder 1's (blu-apps keys/app-test.pub, eff6137: Blu Docs 1.0.0 is signed with it)
        for key_id in ("cec73f8324e2d001", "1df03283dc4c0900"):
            self.assertIn(key_id, keys)
            self.assertTrue(keys[key_id][1], key_id)
            self.assertEqual(appkg.key_id(keys[key_id][0]), key_id)
        self.assertFalse(any(is_test for _pem, is_test in appkg.trusted_keys(test=False).values()))


class SDKTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="sdk-"))
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.backend = standin.StandInBackend(deny={"cursor"}, pick="/picked/1/report.docx", say=lambda *_: None)
        self.path = str(self.folder / "app.sock")
        self.server = broker.serve(self.path, "com.oceanblu.hello", ["blu.work", "notices", "files.pick", "cursor"], {},
                                   self.backend)
        self.addCleanup(self.server.close)
        self.app = bluaos_app.connect(self.path, version="1.0.0")
        self.addCleanup(self.app.bye)

    def test_welcome_notice_pick_and_work_through_the_apps_module(self):
        self.assertEqual((self.app.welcome["sdk"], self.app.welcome["bluaos"], self.app.welcome["blu"]), (1, "1.2.29.6", True))
        self.assertIn("notices", self.app.granted)
        self.assertNotIn("blu.work", self.app.granted)                     # asked at first use, not before
        self.app.notice("Saved", "The report is ready")
        self.assertEqual(self.backend.notices, [("Saved", "The report is ready", "info")])
        self.assertEqual(self.app.pick("Open", ["docx"]), "/picked/1/report.docx")
        heard = []
        result = self.app.work("summarise", text="One. Two. Three. Four.", progress=lambda s, p: heard.append(p))
        self.assertEqual((result["ok"], result["text"]), (True, "One. Two. Three."))
        self.assertEqual(self.backend.asked, ["blu.work"])
        self.assertEqual(heard, [50])

    def test_what_the_person_refuses_or_the_manifest_lacks_is_not_granted(self):
        with self.assertRaises(bluaos_app.SDKError) as caught:
            self.app._ask({"type": "cursor-take", "why": "x"})
        self.assertEqual(caught.exception.code, "not-granted")
        self.assertFalse(self.app.permission("microphone", "to record"))  # not in its manifest at all

    def test_unknown_messages_too_big_work_and_two_works_at_once(self):
        with self.assertRaises(bluaos_app.SDKError) as caught:
            self.app._ask({"type": "format-the-disk"})
        self.assertEqual(caught.exception.code, "unknown-type")
        with self.assertRaises(bluaos_app.SDKError) as caught:
            self.app.work("pay", text="x")
        self.assertEqual(caught.exception.code, "not-allowed")             # Blu reads and writes for apps, never acts
        with self.assertRaises(bluaos_app.SDKError) as caught:
            self.app.work("summarise", text="x" * (broker.TEXT_MOST + 1))
        self.assertEqual(caught.exception.code, "too-big")

    def test_nothing_before_hello_and_no_blu_means_no_work(self):
        raw = socket.socket(socket.AF_UNIX)
        raw.connect(self.path)
        raw.sendall(b'{"type": "notice", "id": "1", "title": "x"}\n')
        self.assertEqual(json.loads(raw.makefile().readline())["code"], "bad-message")
        raw.close()
        self.backend._blu = False
        with self.assertRaises(bluaos_app.SDKError) as caught:
            self.app.permission("blu.work") and self.app.work("summarise", text="x")
        self.assertEqual(caught.exception.code, "blu-not-running")

    def test_the_stand_in_runs_an_app_and_its_exit_code_is_the_apps(self):
        done = subprocess.run([sys.executable, "-m", "bluaos.appsdk.standin", "--manifest", str(HELLO / "app.json"),
                               "--run", str(HELLO / "tree/bin/hello")], capture_output=True, text=True, cwd=ROOT, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Blu AOS is built for Blu. Blu is OceanBlu's agent. It runs on the machine.", done.stdout)
        self.assertIn("[stand-in] notice (info): Hello", done.stdout)


class ServerStandIn(BaseHTTPRequestHandler):
    """CATALOGUE-API.md, as much as the client uses: a folder of packages."""
    packages: dict = {}
    product = appcatalogue.PRODUCT
    api = 1

    def log_message(self, *_):
        pass

    def reply(self, status, body, kind="application/json", headers=None):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0].removeprefix("/catalogue/v1")
        if path == "/server":
            return self.reply(200, json.dumps({"api": self.api, "product": self.product, "name": "test", "version": "0"}).encode())
        if path == "/apps":
            return self.reply(200, json.dumps({"api": 1, "apps": [p["entry"] for p in self.packages.values()
                                                                  if not p.get("withdrawn")]}).encode())
        versions = [{**p["entry"], **({"withdrawn": True} if p.get("withdrawn") else {})}
                    for p in self.packages.values() if path == f"/apps/{p['entry']['id']}"]
        if versions:
            return self.reply(200, json.dumps({"api": 1, "id": versions[0]["id"], "versions": versions[::-1]}).encode())
        for key, package in self.packages.items():
            if package.get("withdrawn") and path in (package["entry"]["icon"]["path"], package["entry"]["package"]):
                return self.reply(410, json.dumps({"error": {"code": "withdrawn", "message": path}}).encode())
            if path == package["entry"]["icon"]["path"]:
                return self.reply(200, package["icon"], "image/png")
            if path == package["entry"]["package"]:
                data = package["data"]
                start = int(self.headers["Range"].split("=")[1].split("-")[0]) if self.headers.get("Range") else 0
                return self.reply(206 if start else 200, data[start:], "application/vnd.oceanblu.bluapp")
        self.reply(404, json.dumps({"error": {"code": "not-found", "message": path}}).encode())


class CatalogueTests(Packages):
    def setUp(self):
        super().setUp()
        path = self.pack()
        with tarfile.open(path) as tar:
            manifest = json.loads(tar.extractfile("manifest.json").read())
            icon = tar.extractfile("icon.png").read()
        data = path.read_bytes()
        entry = {k: manifest[k] for k in ("id", "version", "name", "summary", "changes", "publisher", "access", "bluaos",
                                          "installed_size", "signer", "test", "made")}
        entry.update(category="tools", size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                     icon={"path": f"/apps/{entry['id']}/1.0.0/icon.png", "sha256": hashlib.sha256(icon).hexdigest()},
                     package=f"/apps/{entry['id']}/1.0.0/package")
        ServerStandIn.packages = {f"{entry['id']} 1.0.0": {"entry": entry, "icon": icon, "data": data}}
        ServerStandIn.product, ServerStandIn.api = appcatalogue.PRODUCT, 1
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), ServerStandIn)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.address = f"127.0.0.1:{self.server.server_address[1]}"
        self.entry = entry

    def test_the_probe_lists_fetches_and_checks_everything(self):
        said = []
        self.assertEqual(appcatalogue.probe(self.address, keys=self.keys, say=said.append), 0, said)
        self.assertTrue(said[-1].startswith("OK   com.oceanblu.hello 1.0.0: icon and package checked"))

    def test_only_a_local_address_is_taken_and_only_a_blu_app_server(self):
        for address in ("8.8.8.8", "https://192.168.0.10", "example.com"):
            with self.assertRaises(appcatalogue.CatalogueError) as caught:
                appcatalogue.base_url(address)
            self.assertEqual(caught.exception.code, "not-local", address)
        self.assertEqual(appcatalogue.base_url("blu.local"), "http://blu.local:8480/catalogue/v1")
        ServerStandIn.product = "Something else"
        with self.assertRaises(appcatalogue.CatalogueError) as caught:
            appcatalogue.Catalogue(self.address).server()
        self.assertEqual(caught.exception.code, "not-a-server")
        ServerStandIn.product, ServerStandIn.api = appcatalogue.PRODUCT, 2
        with self.assertRaises(appcatalogue.CatalogueError) as caught:
            appcatalogue.Catalogue(self.address).server()
        self.assertEqual(caught.exception.code, "api-unsupported")
        with self.assertRaises(appcatalogue.CatalogueError) as caught:
            appcatalogue.Catalogue("127.0.0.1:1").server()
        self.assertEqual(caught.exception.code, "server-unreachable")

    def test_a_broken_download_resumes_and_a_wrong_file_is_thrown_away(self):
        folder = Path(tempfile.mkdtemp(dir=self.tmp))
        data = ServerStandIn.packages[f"{self.entry['id']} 1.0.0"]["data"]
        (folder / "com.oceanblu.hello-1.0.0.bluapp").write_bytes(data[:1000])          # stopped part way
        path = appcatalogue.Catalogue(self.address).download(self.entry, folder)
        self.assertEqual(path.read_bytes(), data)
        path.unlink()
        with self.assertRaises(appcatalogue.CatalogueError) as caught:
            appcatalogue.Catalogue(self.address).download({**self.entry, "sha256": "0" * 64}, folder)
        self.assertEqual(caught.exception.code, "checksum-mismatch")
        self.assertFalse(path.exists())

    def test_a_withdrawn_version_is_left_out_marked_and_answers_410(self):
        older = dict(ServerStandIn.packages[f"{self.entry['id']} 1.0.0"])
        newer = {**self.entry, "version": "1.1.0", "icon": {**self.entry["icon"], "path": "/apps/com.oceanblu.hello/1.1.0/icon.png"},
                 "package": "/apps/com.oceanblu.hello/1.1.0/package"}
        ServerStandIn.packages[f"{self.entry['id']} 1.1.0"] = {**older, "entry": newer, "withdrawn": True}
        catalogue = appcatalogue.Catalogue(self.address)
        self.assertEqual([a["version"] for a in catalogue.apps()], ["1.0.0"])
        self.assertEqual(catalogue.withdrawn(self.entry["id"]), {"1.1.0"})
        for fetch in (lambda: catalogue.icon(newer), lambda: catalogue.download(newer, self.tmp)):
            with self.assertRaises(appcatalogue.CatalogueError) as caught:
                fetch()
            self.assertEqual(caught.exception.code, "withdrawn")
        said = []
        self.assertEqual(appcatalogue.probe(self.address, keys=self.keys, say=said.append), 0, said)
        self.assertIn("OK   com.oceanblu.hello 1.1.0: withdrawn (left out of /apps; icon and package 410)", said)

    def test_a_tailscale_address_is_local_and_the_rest_of_100_is_not(self):
        self.assertEqual(appcatalogue.base_url("100.64.9.9"), "http://100.64.9.9:8480/catalogue/v1")
        with self.assertRaises(appcatalogue.CatalogueError):
            appcatalogue.base_url("100.128.0.1")

    def test_a_missing_version_is_the_servers_own_code(self):
        with self.assertRaises(appcatalogue.CatalogueError) as caught:
            appcatalogue.Catalogue(self.address).versions("com.oceanblu.none")
        self.assertEqual(caught.exception.code, "not-found")


if __name__ == "__main__":
    unittest.main()

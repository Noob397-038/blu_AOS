"""Updates (bluaos/updatepkg.py, bluaos/update.py): a package is taken only when OceanBlu's key signed it and every
file is the one signed; it goes into the copy that is not running, is read back and checked against its root hash, and
GRUB is asked to try it once; a new copy that comes up is kept, one that does not leaves the old copy starting, and the
old copy says so. The disk is files here (two copies, their hash trees, a boot partition), the server a real HTTP
server on this machine, the keys made for the test (the real signing key is on the build laptop only)."""

import hashlib
import http.server
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from bluaos import update, updatepkg
from bluaos.installer import bootcfg

ROOT = Path(__file__).resolve().parents[1]
VERITY = shutil.which("veritysetup")


def key_pair() -> tuple[bytes, bytes]:
    private = Ed25519PrivateKey.generate()
    return (private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()),
            private.public_key().public_bytes(serialization.Encoding.PEM,
                                              serialization.PublicFormat.SubjectPublicKeyInfo))


PRIVATE, PUBLIC = key_pair()
STRANGER, _ = key_pair()


def system_copy(folder: Path, size: int = 2 << 20, seed: bytes = b"blu") -> Path:
    """A small system copy: the image, its hash tree (veritysetup's own, when it is here) and root hash, a kernel and
    an initrd."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "system.erofs").write_bytes((hashlib.sha256(seed).digest() * (size // 32 + 1))[:size])
    if VERITY:
        done = subprocess.run([VERITY, "format", str(folder / "system.erofs"), str(folder / "system.verity")],
                              capture_output=True, text=True, check=True)
        roothash = next(line.split()[-1] for line in done.stdout.splitlines() if line.startswith("Root hash"))
    else:
        (folder / "system.verity").write_bytes(b"\x01" * 4096)
        roothash = hashlib.sha256(seed).hexdigest()
    (folder / "roothash").write_text(roothash + "\n")
    (folder / "vmlinuz").write_bytes(b"kernel " + seed * 100)
    (folder / "initrd").write_bytes(b"initrd " + seed * 300)
    return folder


def package(folder: Path, version: str, key: bytes = PRIVATE, change=None) -> tuple[Path, bytes, bytes]:
    """A package of the copy in `folder`; `change(name, data) -> data` alters a file after it was signed."""
    files = {name: updatepkg.file_digest(folder / name) for name in updatepkg.FILES}
    manifest = updatepkg.make_manifest(version, (folder / "roothash").read_text().strip(), files, commit="abc1234",
                                       date="2026-10-27")
    signature = updatepkg.sign(manifest, key)
    sources = {name: folder / name for name in updatepkg.FILES}
    if change is not None:
        changed = folder.parent / (folder.name + "-changed")
        changed.mkdir(exist_ok=True)
        for name in updatepkg.FILES:
            (changed / name).write_bytes(change(name, (folder / name).read_bytes()))
        sources = {name: changed / name for name in updatepkg.FILES}
    target = folder.parent / f"bluaos-{version}{'-changed' if change else ''}.update"
    target.unlink(missing_ok=True)
    updatepkg.write_package(target, manifest, signature, sources)
    return target, manifest, signature


class Collect:
    def __init__(self, into: dict, name: str):
        self.into, self.name, self.buffer = into, name, io.BytesIO()

    def write(self, data: bytes) -> int:
        return self.buffer.write(data)

    def close(self) -> None:
        self.into[self.name] = self.buffer.getvalue()


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.copy = system_copy(self.dir / "copy")

    def read(self, path: Path, current: str = "1.1.12.0", key: bytes = PUBLIC, expect: bytes | None = None) -> dict:
        got: dict = {}
        with open(path, "rb") as handle:
            manifest = updatepkg.read_package(handle, current, lambda name, size: Collect(got, name), key, expect)
        self.got = got
        return manifest

    def test_a_package_signed_with_the_key_is_taken_whole(self):
        path, manifest_bytes, _ = package(self.copy, "1.1.13.0")
        manifest = self.read(path, expect=manifest_bytes)
        self.assertEqual(manifest["version"], "1.1.13.0")
        self.assertEqual(manifest["build"], {"commit": "abc1234", "date": "2026-10-27"})
        for name in updatepkg.FILES:
            self.assertEqual(self.got[name], (self.copy / name).read_bytes(), name)
        with tarfile.open(path) as tar:                             # in the order a stream can take them
            self.assertEqual(tar.getnames(), ["manifest.json", "manifest.sig", *updatepkg.FILES])
        self.assertEqual(updatepkg.check_file(path, PUBLIC)["version"], "1.1.13.0")

    def test_another_key_or_a_changed_manifest_is_refused_before_anything_is_written(self):
        path, _, _ = package(self.copy, "1.1.13.0", key=STRANGER)
        with self.assertRaises(updatepkg.Refused) as refused:
            self.read(path)
        self.assertEqual((refused.exception.code, self.got if hasattr(self, "got") else {}), ("signature", {}))
        path, manifest, signature = package(self.copy, "1.1.13.0")
        with self.assertRaises(updatepkg.Refused) as refused:
            updatepkg.verify(manifest.replace(b"1.1.13.0", b"1.1.99.0"), signature, PUBLIC)
        self.assertEqual(refused.exception.code, "signature")

    def test_a_file_changed_after_signing_is_refused(self):
        def flip(name, data):
            return data[:100] + bytes([data[100] ^ 1]) + data[101:] if name == "system.erofs" else data
        path, _, _ = package(self.copy, "1.1.13.0", change=flip)
        with self.assertRaises(updatepkg.Refused) as refused:
            self.read(path)
        self.assertEqual(refused.exception.code, "hash")
        self.assertIn("system.erofs", str(refused.exception))

    def test_only_a_newer_version_of_the_same_generation_is_taken(self):
        cases = {"1.1.11.0": "older", "1.1.12.0": "same", "2.1.13.0": "generation"}
        for version, code in cases.items():
            path, _, _ = package(self.copy, version)
            with self.assertRaises(updatepkg.Refused) as refused:
                self.read(path)
            self.assertEqual(refused.exception.code, code, version)
        path, _, _ = package(self.copy, "1.1.13.0")
        with self.assertRaises(updatepkg.Refused) as refused:
            self.read(path, current="")
        self.assertEqual(refused.exception.code, "development")
        self.assertTrue(updatepkg.newer("1.1.10.0", "1.1.9.0"))            # part by part, not as text

    def test_a_package_out_of_order_with_more_in_it_or_another_manifest_is_refused(self):
        path, manifest, signature = package(self.copy, "1.1.13.0")
        for variant in ("order", "extra"):
            odd = self.dir / f"{variant}.update"
            with tarfile.open(path) as source, tarfile.open(odd, "w", format=tarfile.PAX_FORMAT) as tar:
                members = source.getmembers()
                if variant == "order":
                    members[2], members[3] = members[3], members[2]
                for member in members:
                    tar.addfile(member, source.extractfile(member))
                if variant == "extra":
                    tar.addfile(tarfile.TarInfo("more"), io.BytesIO(b""))
            with self.assertRaises(updatepkg.Refused) as refused:
                self.read(odd)
            self.assertEqual(refused.exception.code, "damaged", variant)
        other, _, _ = package(system_copy(self.dir / "other", seed=b"x"), "1.1.13.0")
        with self.assertRaises(updatepkg.Refused) as refused:
            self.read(other, expect=manifest)
        self.assertEqual(refused.exception.code, "changed")

    def test_a_download_that_breaks_off_is_said_to_have_stopped_not_to_be_damaged(self):
        """The final test (28 Oct 2026): a server gone half way through a download was said to have sent a package
        that "did not match what OceanBlu signed"."""
        path, _, _ = package(self.copy, "1.1.13.0")
        cut = self.dir / "cut.update"
        cut.write_bytes(path.read_bytes()[: path.stat().st_size // 2])
        with self.assertRaises(updatepkg.Refused) as refused:
            self.read(cut)
        self.assertEqual(refused.exception.code, "incomplete")

    def test_a_manifest_with_a_file_larger_than_its_place_is_refused(self):
        files = {name: (updatepkg.LIMITS[name] + (name == "system.erofs"), "0" * 64) for name in updatepkg.FILES}
        manifest = json.loads(updatepkg.make_manifest("1.1.13.0", "a" * 64, files))
        with self.assertRaises(updatepkg.Refused) as refused:
            updatepkg.check_offer(manifest, "1.1.12.0")
        self.assertEqual(refused.exception.code, "size")

    def test_the_public_key_built_in_is_an_ed25519_key_and_no_private_key_is_in_the_repository(self):
        updatepkg.public_key()                                              # the one in bluaos/data
        listed = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                                capture_output=True, check=True).stdout.split(b"\0")
        pem = re.compile(b"-----BEGIN [A-Z ]*" + b"PRIVATE" + b" KEY-----")         # put together here, not written
        for name in filter(None, listed):
            path = ROOT / name.decode()
            if path.is_file() and not path.is_symlink() and "design-ref" not in path.parts:
                self.assertIsNone(pem.search(path.read_bytes()), str(path))


class Index(http.server.BaseHTTPRequestHandler):
    """An update server's two answers, from what the test put in `served`."""
    served: dict = {}

    def do_GET(self):
        body = self.served.get(self.path)
        if body is None:
            self.send_error(404)
            return
        data = body.read_bytes() if isinstance(body, Path) else body
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class QuietServer(http.server.ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        pass                                                   # a client that stopped reading a refused package


def index_of(*packages: tuple[Path, bytes, bytes]) -> bytes:
    updates = [{"version": json.loads(manifest)["version"], "manifest": updatepkg.encode_signature(manifest),
                "signature": updatepkg.encode_signature(signature), "size": path.stat().st_size}
               for path, manifest, signature in packages]
    return json.dumps({"format": 1, "updates": updates}).encode()


class MachineCase(unittest.TestCase):
    """A machine on copy A (1.1.12.0), its other copy and boot partition files, and an update server serving it."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        devices = self.dir / "dev"
        devices.mkdir()
        for slot in "ab":
            (devices / f"system-{slot}").write_bytes(b"\0" * (3 << 20))
            (devices / f"hash-{slot}").write_bytes(b"\0" * (1 << 20))
        self.boot = self.dir / "boot"
        (self.boot / "boot/grub").mkdir(parents=True)
        (self.boot / "bluaos/a").mkdir(parents=True)
        (self.boot / "boot/grub/grubenv").write_bytes(bootcfg.grubenv("a"))
        (self.boot / "boot/grub/grub.cfg").write_text(bootcfg.main_cfg())
        (self.boot / "bluaos/a/boot.cfg").write_text(bootcfg.slot_cfg("b" * 64))
        self.places = update.Places(request=self.dir / "request.json", status=self.dir / "run/status.json",
                                    state=self.dir / "state/state.json", staging=self.dir / "state/staging",
                                    ready=self.dir / "session/ready", devices=devices, cmdline=self.dir / "cmdline",
                                    boot=self.boot)
        self.on("a")
        self.copy = system_copy(self.dir / "new")
        Index.served = {}
        self.server = QuietServer(("127.0.0.1", 0), Index)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.address = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.requests = 0
        self.rebooted = []

    def on(self, slot: str) -> None:
        self.places.cmdline.write_text(f"root=off bluaos.root=disk bluaos.slot={slot} quiet\n")

    def updater(self, current: str = "1.1.12.0", **kw) -> update.Updater:
        verify = kw.pop("verify_copy", None)
        if verify is None and not VERITY:
            verify = lambda data, tree, roothash: None                      # noqa: E731
        return update.Updater(self.places, current=current, public_key_pem=PUBLIC, verify_copy=verify,
                              reboot=lambda: self.rebooted.append(1), **kw)

    def serve(self, *packages) -> None:
        Index.served = {"/v1/index.json": index_of(*packages)}
        for path, manifest, _ in packages:
            Index.served[f"/v1/packages/bluaos-{json.loads(manifest)['version']}.update"] = path

    def ask(self, what: str, **fields) -> dict:
        self.requests += 1
        self.places.request.write_text(json.dumps({"id": self.requests, "do": what, "server": self.address, **fields}))
        self.updater().handle_requests()
        return json.loads(self.places.status.read_text())

    def env(self) -> dict:
        return bootcfg.read_grubenv((self.boot / "boot/grub/grubenv").read_bytes())

    def state(self) -> dict:
        return json.loads(self.places.state.read_text())


class InstallTests(MachineCase):
    def test_a_check_says_what_is_offered(self):
        self.serve(package(self.copy, "1.1.13.0"))
        status = self.ask("check")
        self.assertEqual((status["job"]["phase"], status["job"]["result"]), ("done", "available"))
        self.assertEqual(status["job"]["offer"]["version"], "1.1.13.0")
        self.serve(package(self.copy, "1.1.12.0"), package(self.copy, "1.1.11.0"))
        self.assertEqual(self.ask("check")["job"]["result"], "up-to-date")

    def test_an_install_goes_into_the_other_copy_is_checked_and_waits_for_the_next_start(self):
        self.serve(package(self.copy, "1.1.13.0"))
        status = self.ask("install", version="1.1.13.0")
        self.assertEqual((status["job"]["phase"], status["job"]["result"]), ("done", "ready"), status["job"])
        devices = self.places.devices
        image = (self.copy / "system.erofs").read_bytes()
        self.assertEqual((devices / "system-b").read_bytes()[:len(image)], image)
        self.assertEqual((devices / "system-a").read_bytes(), b"\0" * (3 << 20))   # the running copy: never touched
        for name in ("vmlinuz", "initrd"):
            self.assertEqual((self.boot / "bluaos/b" / name).read_bytes(), (self.copy / name).read_bytes())
        roothash = (self.copy / "roothash").read_text().strip()
        self.assertEqual((self.boot / "bluaos/b/boot.cfg").read_text(), bootcfg.slot_cfg(roothash))
        self.assertEqual(self.env(), {"bluaos_slot": "a", "bluaos_try": "b"})       # A still the one GRUB keeps
        self.assertEqual(status["ready"], {"version": "1.1.13.0"})
        self.assertEqual(self.state()["pending"]["slot"], "b")
        self.assertFalse(any(self.places.staging.iterdir()))
        self.assertEqual(os.stat(self.places.status).st_mode & 0o777, 0o644)
        self.assertEqual(os.stat(self.places.state).st_mode & 0o777, 0o600)

    def test_a_package_changed_after_signing_is_refused_and_nothing_is_left_to_start(self):
        def flip(name, data):
            return data[:-1] + bytes([data[-1] ^ 1]) if name == "system.erofs" else data
        good = package(self.copy, "1.1.13.0")
        changed = package(self.copy, "1.1.13.0", change=flip)
        self.serve(good)
        Index.served["/v1/packages/bluaos-1.1.13.0.update"] = changed[0]          # the index's manifest, other bytes
        (self.boot / "bluaos/b").mkdir()
        (self.boot / "bluaos/b/boot.cfg").write_text(bootcfg.slot_cfg("c" * 64))  # what an older update left there
        status = self.ask("install", version="1.1.13.0")
        self.assertEqual((status["job"]["phase"], status["job"]["error"]), ("failed", "hash"))
        self.assertFalse((self.boot / "bluaos/b/boot.cfg").exists())
        self.assertEqual(self.env(), {"bluaos_slot": "a", "bluaos_try": ""})
        self.assertIsNone(status["ready"])

    @unittest.skipUnless(VERITY, "no veritysetup here")
    def test_a_copy_that_does_not_read_back_as_its_root_hash_is_never_started(self):
        self.serve(package(self.copy, "1.1.13.0"))
        real = update.Updater._veritysetup

        def broken_disk(data, tree, roothash):
            with open(data, "r+b") as handle:                              # the disk lost a block after it was written
                handle.seek(4096)
                handle.write(b"\xff" * 16)
            real(data, tree, roothash)
        self.places.request.write_text(json.dumps({"id": 1, "do": "install", "server": self.address,
                                                   "version": "1.1.13.0"}))
        self.updater(verify_copy=broken_disk).handle_requests()
        status = json.loads(self.places.status.read_text())
        self.assertEqual(status["job"]["error"], "verify")
        self.assertEqual(self.env()["bluaos_try"], "")
        self.assertFalse((self.boot / "bluaos/b/boot.cfg").exists())

    def test_a_package_signed_by_another_key_is_never_offered(self):
        self.serve(package(self.copy, "1.1.13.0", key=STRANGER))
        status = self.ask("check")
        self.assertEqual((status["job"]["result"], status["job"]["offer"]), ("signature", None))
        status = self.ask("install", version="1.1.13.0")
        self.assertEqual((status["job"]["phase"], status["job"]["error"]), ("failed", "gone"))
        self.assertFalse((self.boot / "bluaos/b").exists())

    def test_only_a_server_on_the_local_network_is_asked(self):
        for address, error in (("http://8.8.8.8", "not-local"), ("https://192.168.1.5", "server"),
                               ("http://192.168.1.5/elsewhere", "server"), ("http://user@192.168.1.5", "server"),
                               ("ftp://10.0.0.1", "server")):
            self.places.request.write_text(json.dumps({"id": self.requests + 1, "do": "check", "server": address}))
            self.requests += 1
            self.updater().handle_requests()
            self.assertEqual(json.loads(self.places.status.read_text())["job"]["error"], error, address)
        self.assertEqual(update.server_address("http://10.0.2.2"), ("10.0.2.2", update.PORT))

    def test_a_request_that_is_a_link_or_a_pipe_is_not_followed_or_waited_on(self):
        secret = self.dir / "root-only.json"
        secret.write_text(json.dumps({"id": 9, "do": "check", "server": self.address}))
        self.places.request.symlink_to(secret)
        self.updater().handle_requests()
        self.assertNotIn("job", json.loads(self.places.status.read_text()))  # what the shell sees, and no job done
        self.places.request.unlink()
        os.mkfifo(self.places.request)
        self.updater().handle_requests()                                   # returns: nothing was waited for
        self.assertNotIn("job", json.loads(self.places.status.read_text()))

    def test_an_install_can_be_cancelled_and_leaves_nothing_to_start(self):
        self.serve(package(system_copy(self.dir / "big", size=24 << 20), "1.1.13.0"))
        for slot in "ab":
            (self.places.devices / f"system-{slot}").write_bytes(b"\0" * (26 << 20))
        writes = []
        original = update.Device.write

        def slow(device, data):
            writes.append(len(data))
            if len(writes) == 2:                                           # the person presses Cancel half way
                self.places.request.write_text(json.dumps({"id": 2, "do": "cancel"}))
            return original(device, data)
        update.Device.write = slow
        self.addCleanup(setattr, update.Device, "write", original)
        self.places.request.write_text(json.dumps({"id": 1, "do": "install", "server": self.address,
                                                   "version": "1.1.13.0"}))
        self.updater().handle_requests()
        status = json.loads(self.places.status.read_text())
        self.assertEqual(status["job"]["id"], 1)
        self.assertEqual(status["job"]["result"], "cancelled")
        self.assertFalse((self.boot / "bluaos/b/boot.cfg").exists())
        self.assertEqual(self.env()["bluaos_try"], "")

    def test_nothing_is_installed_while_a_new_copy_is_still_on_trial(self):
        self.on("b")
        self.serve(package(self.copy, "1.1.13.0"))
        status = self.ask("install", version="1.1.13.0")
        self.assertEqual(status["job"]["error"], "busy")


class StartTests(MachineCase):
    """What happens at the next starts: the bluaos-update-commit.service side."""

    def staged(self) -> None:
        self.serve(package(self.copy, "1.1.13.0"))
        self.assertEqual(self.ask("install", version="1.1.13.0")["job"]["result"], "ready")

    def test_a_new_copy_that_comes_up_is_kept_and_writes_the_boot_config_as_it_has_it(self):
        self.staged()
        self.env_after_grub()
        self.on("b")
        (self.boot / "boot/grub/grub.cfg").write_text("# an older version's boot config\n")
        self.places.ready.parent.mkdir(parents=True)
        self.places.ready.write_text("up\n")
        self.updater(current="1.1.13.0").commit()
        self.assertEqual(self.env(), {"bluaos_slot": "b", "bluaos_try": ""})
        self.assertEqual((self.boot / "boot/grub/grub.cfg").read_text(), bootcfg.main_cfg())
        state = self.state()
        self.assertEqual((state["last"]["result"], state["last"]["version"], state["last"]["from"]),
                         ("installed", "1.1.13.0", "1.1.12.0"))
        self.assertIsNone(state["pending"])
        self.assertEqual(state["slots"], {"a": {"version": "1.1.12.0"}, "b": {"version": "1.1.13.0"}})
        self.assertEqual(self.rebooted, [])

    def env_after_grub(self) -> None:
        """What GRUB does at the start: the try is cleared, and the copy it named is started."""
        env = self.env()
        (self.boot / "boot/grub/grubenv").write_bytes(bootcfg.grubenv(env["bluaos_slot"], ""))

    def test_a_new_copy_whose_shell_never_comes_up_starts_the_old_one_again(self):
        self.staged()
        self.env_after_grub()
        self.on("b")
        ticks = iter(range(0, 10_000, 30))
        self.updater(current="1.1.13.0", sleep=lambda s: None, clock=lambda: next(ticks)).commit()
        self.assertEqual(self.rebooted, [1])
        self.assertEqual(self.env(), {"bluaos_slot": "a", "bluaos_try": ""})     # A is what starts next

    def test_the_old_copy_started_again_says_the_update_did_not_start(self):
        self.staged()
        self.env_after_grub()                                               # B was tried, and never kept
        self.on("a")
        self.updater().commit()
        status = json.loads(self.places.status.read_text())
        self.assertEqual((status["last"]["result"], status["last"]["version"], status["last"]["back_on"]),
                         ("fell-back", "1.1.13.0", "1.1.12.0"))
        self.assertIsNone(status["ready"])
        self.assertIsNone(self.state()["pending"])
        self.assertEqual(self.env(), {"bluaos_slot": "a", "bluaos_try": ""})

    def test_before_the_restart_the_update_is_still_ready(self):
        self.staged()
        self.updater().commit()                                             # a start of A before anything was tried
        status = json.loads(self.places.status.read_text())
        self.assertEqual(status["ready"], {"version": "1.1.13.0"})
        self.assertIsNone(status["last"])

    def test_the_boot_config_grub_reads_tries_once_and_its_syntax_is_grubs(self):
        config = bootcfg.main_cfg()
        self.assertIn("load_env --file /boot/grub/grubenv bluaos_slot bluaos_try", config)
        tried = config.index("save_env --file /boot/grub/grubenv bluaos_try")
        self.assertLess(tried, config.index("source /bluaos/$bluaos_slot/boot.cfg"))   # cleared before it starts
        self.assertIn("panic=10", config)                                   # a kernel that panics starts again
        checker = shutil.which("grub-script-check")
        if checker:
            path = self.dir / "grub.cfg"
            path.write_text(config)
            self.assertEqual(subprocess.run([checker, str(path)]).returncode, 0)
        editor = shutil.which("grub-editenv")
        if editor:                                                          # GRUB's own tools read what we write
            path = self.dir / "grubenv"
            path.write_bytes(bootcfg.grubenv("a", "b"))
            listed = subprocess.run([editor, str(path), "list"], capture_output=True, text=True).stdout.split()
            self.assertEqual(listed, ["bluaos_slot=a", "bluaos_try=b"])


if __name__ == "__main__":
    unittest.main()

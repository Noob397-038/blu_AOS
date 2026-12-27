"""The build laptop's update server (image/update-server.py): it offers only packages that check as a Blu AOS checks
them, answers only the local network, serves nothing but its index and its packages, and a machine installs from it."""

import http.client
import importlib.util
import json
import os
import shutil
import tarfile
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from bluaos import updatepkg
from test_update import PUBLIC, STRANGER, MachineCase, key_pair, package, system_copy

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("update_server", ROOT / "image/update-server.py")
server_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server_module)


def flip(name, data):
    return data[:10] + bytes([data[10] ^ 1]) + data[11:] if name == "initrd" else data


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.store = self.dir / "Versions"
        copy = system_copy(self.dir / "copy")

        def put(version: str, made: tuple) -> None:
            folder = self.store / f"BluAOS-{version}"
            folder.mkdir(parents=True)
            shutil.copy(made[0], folder / f"bluaos-{version}.update")

        put("1.1.13.0", package(copy, "1.1.13.0"))
        put("1.1.14.0", package(copy, "1.1.14.0", key=STRANGER))           # someone else's key
        put("1.1.15.0", package(copy, "1.1.15.0", change=flip))            # a file changed after signing
        put("1.1.16.0", package(copy, "1.1.13.0"))                         # 1.1.13.0's, in 1.1.16.0's folder
        (self.store / "BluAOS-1.1.17.0").mkdir()
        (self.store / "BluAOS-1.1.17.0/bluaos-1.1.17.0.update").symlink_to(self.store / "BluAOS-1.1.13.0/bluaos-1.1.13.0.update")
        (self.store / "BluAOS-1.1.18.0").mkdir()                           # a version with no package
        self.lines = []
        self.offers = server_module.Offers(self.store, self.dir / "cache.json", PUBLIC, log=self.lines.append)
        self.offers.scan()


class OfferTests(StoreCase):
    def test_only_a_package_that_checks_is_offered(self):
        index = json.loads(self.offers.index())
        self.assertEqual([entry["version"] for entry in index["updates"]], ["1.1.13.0"])
        entry = index["updates"][0]
        manifest = updatepkg.verify(updatepkg.decode_signature(entry["manifest"]),
                                    updatepkg.decode_signature(entry["signature"]), PUBLIC)
        self.assertEqual((manifest["version"], entry["build"]["commit"], entry["package"]),
                         ("1.1.13.0", "abc1234", "/v1/packages/bluaos-1.1.13.0.update"))
        said = "\n".join(self.lines)
        for reason in ("1.1.14.0.update: signature", "1.1.15.0.update: hash", "misplaced", "1.1.17.0.update is not a plain file"):
            self.assertIn(reason, said)

    def test_the_test_channel_offers_only_packages_signed_with_its_test_key(self):
        test_private, test_public = key_pair()
        store = self.dir / "Test"
        copy = system_copy(self.dir / "copy2", seed=b"test")
        for version, key in (("1.2.32.7", test_private), ("1.2.31.7", None)):           # None: the release test key
            folder = store / f"BluAOS-{version}"
            folder.mkdir(parents=True)
            made = package(copy, version, **({"key": key} if key else {}))
            shutil.copy(made[0], folder / f"bluaos-{version}.update")
        offers = server_module.Offers(store, self.dir / "cache-test.json", test_public, log=lambda line: None)
        offers.scan()
        self.assertEqual([e["version"] for e in json.loads(offers.index())["updates"]], ["1.2.32.7"])
        pem = self.dir / "test.pub"
        pem.write_bytes(test_public)
        served = []
        with mock.patch.object(server_module, "serve", lambda *a, **k: served.append((a, k))):
            self.assertEqual(server_module.main(["x", "--store", str(store), "--port", "8470", "--public", str(pem)]), 2)
            self.assertEqual(served, [])                                    # never a TEST key on the real port
            self.assertEqual(server_module.main(["x", "--store", str(store), "--port", "8471", "--public", str(pem)]), 0)
        (args, kwargs), = served
        self.assertEqual((args[1], kwargs["public_key_pem"]), (8471, test_public))
        self.assertTrue(str(kwargs["cache"]).endswith("update-server-cache-8471.json"))   # its own, apart from 8470's

    def test_a_package_changed_after_it_was_checked_is_not_served_until_checked_again(self):
        path = self.store / "BluAOS-1.1.13.0/bluaos-1.1.13.0.update"
        self.assertIsNotNone(self.offers.package("1.1.13.0"))
        with tarfile.open(path) as tar:
            at = tar.getmember("system.erofs").offset_data + 100
        data = bytearray(path.read_bytes())
        data[at] ^= 1                                                       # a byte of the system image
        path.write_bytes(bytes(data))
        self.assertIsNone(self.offers.package("1.1.13.0"))
        self.offers.scan()
        self.assertEqual(json.loads(self.offers.index())["updates"], [])

    def test_a_package_checked_once_is_not_read_again_on_the_next_start(self):
        with mock.patch.object(server_module.updatepkg, "check_file", side_effect=AssertionError("read again")):
            again = server_module.Offers(self.store, self.dir / "cache.json", PUBLIC, log=lambda line: None)
            again.scan()
        self.assertEqual(list(again.offered), ["1.1.13.0"])

    def test_only_the_local_network_is_answered(self):
        for address in ("127.0.0.1", "10.0.2.2", "192.168.1.5", "172.20.0.9", "fe80::1", "::1", "::ffff:192.168.1.5"):
            self.assertTrue(server_module.local_client(address), address)
        for address in ("8.8.8.8", "2001:4860:4860::8888", "100.1.2.3", "0.0.0.0", "224.0.0.1", "nonsense"):
            self.assertFalse(server_module.local_client(address), address)


class StartingTests(unittest.TestCase):
    def test_it_says_the_address_to_type_as_it_is_to_be_typed(self):
        with mock.patch.object(server_module, "lan_addresses", return_value=["192.168.1.33", "10.1.2.3"]):
            said = server_module.type_this("", 8470)
        self.assertEqual(said[0], "Type this in Settings › Updates: 192.168.1.33")
        self.assertIn("10.1.2.3", said[1])
        self.assertIn("same network", said[-1])
        with mock.patch.object(server_module, "lan_addresses", return_value=["192.168.1.33"]):
            self.assertEqual(server_module.type_this("", 9000)[0], "Type this in Settings › Updates: 192.168.1.33:9000")
        with mock.patch.object(server_module, "lan_addresses", return_value=[]):
            self.assertIn("on no network", server_module.type_this("", 8470)[0])
        self.assertIn("10.0.2.2", server_module.type_this("127.0.0.1", 8470)[0])          # the VM's way to this laptop

    def test_its_own_addresses_are_those_on_the_local_network_only(self):
        listing = ("2: wlp1s0    inet 192.168.1.33/24 brd 192.168.0.255 scope global dynamic wlp1s0\n"
                   "3: tun0    inet 100.64.1.2/10 scope global tun0\n")
        with mock.patch.object(server_module.subprocess, "run", return_value=mock.Mock(stdout=listing)):
            self.assertEqual(server_module.lan_addresses(), ["192.168.1.33"])


class HttpTests(StoreCase):
    def setUp(self):
        super().setUp()
        handler = type("Bound", (server_module.Handler,), {"offers": self.offers, "log_message": lambda *a: None})
        self.server = server_module.Quiet(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]

    def get(self, path: str, method: str = "GET") -> tuple[int, bytes]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        connection.request(method, path)
        response = connection.getresponse()
        return response.status, response.read()

    def test_the_index_and_the_offered_package_and_nothing_else(self):
        status, body = self.get("/v1/index.json")
        self.assertEqual((status, [u["version"] for u in json.loads(body)["updates"]]), (200, ["1.1.13.0"]))
        status, body = self.get("/v1/packages/bluaos-1.1.13.0.update")
        self.assertEqual((status, body), (200, (self.store / "BluAOS-1.1.13.0/bluaos-1.1.13.0.update").read_bytes()))
        for path in ("/v1/packages/bluaos-1.1.14.0.update", "/v1/packages/bluaos-1.1.17.0.update", "/",
                     "/v1/", "/v1/packages/../../etc/passwd", "/BluAOS-1.1.13.0/bluaos-1.1.13.0.update"):
            self.assertEqual(self.get(path)[0], 404, path)
        self.assertEqual(self.get("/v1/index.json", "POST")[0], 405)

    def test_a_computer_off_the_local_network_is_refused(self):
        with mock.patch.object(server_module, "local_client", return_value=False):
            self.assertEqual(self.get("/v1/index.json")[0], 403)


class MachineFromTheServerTests(MachineCase):
    def test_a_machine_installs_an_update_from_the_server(self):
        store = self.dir / "Versions"
        (store / "BluAOS-1.1.13.0").mkdir(parents=True)
        made = package(self.copy, "1.1.13.0")
        shutil.copy(made[0], store / "BluAOS-1.1.13.0/bluaos-1.1.13.0.update")
        started = threading.Event()
        holder = {}

        def ready(server):
            holder["server"] = server
            started.set()
        threading.Thread(target=server_module.serve, args=(store, 0, "127.0.0.1", None, PUBLIC, ready),
                         daemon=True).start()
        self.assertTrue(started.wait(30))
        real = holder["server"]
        self.addCleanup(real.server_close)
        self.addCleanup(real.shutdown)
        self.address = f"http://127.0.0.1:{real.server_address[1]}"
        self.assertEqual(self.ask("check")["job"]["offer"]["version"], "1.1.13.0")
        status = self.ask("install", version="1.1.13.0")
        self.assertEqual(status["job"]["result"], "ready", status["job"])
        self.assertEqual(status["ready"], {"version": "1.1.13.0"})


if __name__ == "__main__":
    unittest.main()

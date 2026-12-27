"""Apps, the system's side (bluaos/appinstall.py): every package checked again in full before anything is unpacked,
an update keeps one version to go back to, a removal takes all of them away, and every request is answered."""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from bluaos import appinstall, appkg
from test_apps_contract import HELLO, Packages


class InstallerTests(Packages):
    def setUp(self):
        super().setUp()
        self.apps = self.tmp / "apps"
        (self.apps / "incoming").mkdir(parents=True)
        (self.apps / "requests").mkdir()
        self.status = self.tmp / "status"
        self.installer = appinstall.Installer(self.apps, self.status, keys=self.keys, release=False,
                                              bluaos_version="1.2.29.6")
        self.n = 0

    def ask(self, op, version="1.0.0", meta=None, sha=True, tamper=False, access=None):
        request = {"op": op, "id": "com.oceanblu.hello"}
        if op in ("install", "update"):
            meta = {**self.meta, "version": version, **(meta or {})}
            path = self.pack(meta)
            target = self.apps / "incoming" / path.name
            shutil.move(path, target)
            listed = appkg.sha256_file(target)                     # what the catalogue lists for it
            if tamper:                                             # then a byte of the app's own files changes
                data = bytearray(target.read_bytes())
                data[data.index(b"OceanBlu's agent")] ^= 1
                target.write_bytes(bytes(data))
            request.update(file=target.name, version=version, access=access if access is not None else meta["access"],
                           sha256=listed if sha else None)
        self.n += 1
        (self.apps / "requests" / f"{self.n:04d}.json").write_text(json.dumps(request))
        self.assertEqual(self.installer.run(), 1)
        return json.loads((self.status / f"{self.n:04d}.json").read_text())

    def record(self):
        return appinstall.read_record(self.apps)["com.oceanblu.hello"]

    def test_installed_read_only_recorded_and_the_package_gone(self):
        result = self.ask("install")
        self.assertTrue(result["ok"], result)
        app = self.apps / "com.oceanblu.hello/1.0.0"
        self.assertTrue((app / "bin/hello").is_file())
        self.assertEqual(oct(os.stat(app / "bin/hello").st_mode & 0o777), "0o755")
        self.assertEqual(self.record()["access"], ["blu.work", "notices"])
        self.assertEqual(list((self.apps / "incoming").iterdir()), [])          # nothing left behind
        self.assertEqual(list((self.apps / "requests").iterdir()), [])

    def test_a_package_changed_after_the_shell_fetched_it_is_refused_and_nothing_unpacked(self):
        result = self.ask("install", tamper=True)
        self.assertEqual((result["ok"], result["code"]), (False, "checksum-mismatch"))
        result = self.ask("install", tamper=True, sha=False)          # even with no checksum: its signed sums
        self.assertEqual((result["ok"], result["code"]), (False, "bad-package"))
        self.assertFalse((self.apps / "com.oceanblu.hello").exists())
        result = self.ask("install", access=["notices"])                        # the catalogue showed other access
        self.assertEqual(result["code"], "access-mismatch")

    def test_update_keeps_one_version_to_go_back_to_and_only_goes_forward(self):
        self.ask("install")
        self.assertEqual(self.ask("update", "1.1.0")["version"], "1.1.0")
        self.assertEqual(self.record()["previous"], "1.0.0")
        self.assertEqual(self.ask("update", "1.0.5")["code"], "not-newer")
        self.ask("update", "1.2.0")
        self.assertEqual(sorted(p.name for p in (self.apps / "com.oceanblu.hello").iterdir()), ["1.1.0", "1.2.0"])
        self.assertEqual(self.ask("rollback")["version"], "1.1.0")
        self.assertEqual((self.record()["version"], self.record()["previous"]), ("1.1.0", None))
        self.assertEqual(self.ask("rollback")["code"], "nothing-to-roll-back")

    def test_removal_takes_every_version_and_bad_requests_are_answered(self):
        self.ask("install")
        self.assertTrue(self.ask("remove")["ok"])
        self.assertFalse((self.apps / "com.oceanblu.hello").exists())
        self.assertEqual(self.ask("remove")["code"], "not-installed")
        (self.apps / "requests" / "9999.json").write_text(json.dumps({"op": "install", "id": "../etc", "file": "x"}))
        self.installer.run()
        self.assertEqual(json.loads((self.status / "9999.json").read_text())["code"], "bad-request")

    def test_a_release_blu_aos_refuses_a_test_signed_app(self):
        self.installer.release = True
        self.assertEqual(self.ask("install")["code"], "test-signed")

    def test_blus_build_is_read_from_the_version(self):
        installer = appinstall.Installer(self.apps, self.status, keys=self.keys, release=False, bluaos_version="1.2.29.6")
        self.assertEqual(installer.blu_build, 6)
        self.assertIsNone(appinstall.Installer(self.apps, self.status, keys=self.keys, release=False,
                                               bluaos_version="1.1.30.0").blu_build)


if __name__ == "__main__":
    unittest.main()

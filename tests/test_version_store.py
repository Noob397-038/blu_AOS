"""Putting a build into the version store (image/store.sh, docs/VERSIONING.md), run for real on a store in a
temporary folder: the image is copied and checked, each version gets its own record and log even after
later builds, and nothing stored is ever overwritten. Also the copy to the second store on the portable SSD,
which is exFAT: no owners and no read-only locks, so the rules must hold without them."""

import hashlib
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STORE_SH = ROOT / "image/store.sh"


class VersionStoreTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        base = Path(self._dir.name)
        self.base = base
        self.work, self.store, self.ssd = base / "work", base / "store", base / "ssd"
        self.out = self.work / "out"
        self.out.mkdir(parents=True)
        self.store.mkdir()
        self.ssd.mkdir()

    def tearDown(self):
        for path in self.base.rglob("*"):           # stored images are made read-only; let them be removed
            path.chmod(path.stat().st_mode | stat.S_IWUSR)
        self._dir.cleanup()

    def build(self, version: str, commit: str, image: bytes = b"an image") -> None:
        """What image/build.sh leaves behind for one build."""
        iso = self.out / f"bluaos-{version}.iso"
        iso.write_bytes(image)
        (self.out / f"bluaos-{version}.iso.sha256").write_text(f"{hashlib.sha256(image).hexdigest()}  {iso.name}\n")
        record = f'{{"version": "{version}", "channel": "Internal", "commit": "{commit}", "date": "2026-10-21"}}\n'
        (self.out / "version.json").write_text(record)
        (self.out / f"version-{version}.json").write_text(record)
        (self.work / f"build-{version}.log").write_text(f"building {version}\n")

    def run_store(self, *args: str, store: Path | None = None, ssd: Path | None = None,
                  path: str | None = None) -> subprocess.CompletedProcess:
        env = {**os.environ, "BLUAOS_BUILD": str(self.work), "BLUAOS_STORE": str(store or self.store),
               "BLUAOS_SSD_STORE": str(ssd or self.ssd)}
        if path:
            env["PATH"] = f"{path}:{env['PATH']}"
        return subprocess.run(["sh", str(STORE_SH), *args], capture_output=True, text=True, env=env, timeout=30)

    def stored(self, version: str, commit: str, image: bytes = b"an image") -> Path:
        """A version in the laptop's store, with notes and a test folder written after it went in."""
        self.build(version, commit, image)
        self.assertEqual(self.run_store(version).returncode, 0)
        home = self.store / f"BluAOS-{version}"
        (home / "docs/CHANGES.md").write_text(f"# {version}\n")
        (home / "docs/tests/vm").mkdir(parents=True)
        (home / "docs/tests/vm/01-installer.png").write_bytes(b"a photo")
        return home

    def unlocked(self, folder: Path) -> None:
        """What exFAT gives: every file writable, whatever the store meant."""
        for path in folder.rglob("*"):
            path.chmod(path.stat().st_mode | stat.S_IWUSR)

    def test_an_older_build_is_stored_with_its_own_record_and_log(self):
        self.build("1.1.4.0", "34a0ed6", b"four")
        self.build("1.1.5.0", "027e085", b"five")               # version.json now speaks of 1.1.5.0
        done = self.run_store("1.1.4.0")
        self.assertEqual(done.returncode, 0, done.stderr)
        home = self.store / "BluAOS-1.1.4.0"
        self.assertEqual((home / "bluaos-1.1.4.0.iso").read_bytes(), b"four")
        self.assertFalse((home / "bluaos-1.1.4.0.iso").stat().st_mode & stat.S_IWUSR)    # read-only once stored
        self.assertIn('"1.1.4.0"', (home / "docs/version.json").read_text())
        self.assertIn('"34a0ed6"', (home / "docs/version.json").read_text())
        self.assertEqual((home / "docs/build.log").read_text(), "building 1.1.4.0\n")
        self.assertTrue((home / "docs/bluaos-1.1.4.0.iso.sha256").is_file())
        self.assertTrue((home / "docs/tests").is_dir())

    def test_nothing_stored_is_ever_overwritten(self):
        self.build("1.1.5.0", "027e085", b"five")
        self.assertEqual(self.run_store("1.1.5.0").returncode, 0)
        self.build("1.1.5.0", "0000000", b"something else")
        again = self.run_store("1.1.5.0")
        self.assertNotEqual(again.returncode, 0)
        home = self.store / "BluAOS-1.1.5.0"
        self.assertEqual((home / "bluaos-1.1.5.0.iso").read_bytes(), b"five")
        self.assertIn('"027e085"', (home / "docs/version.json").read_text())

    def test_an_image_that_does_not_match_its_sum_is_refused(self):
        self.build("1.1.5.0", "027e085", b"five")
        (self.out / "bluaos-1.1.5.0.iso").write_bytes(b"changed since")
        done = self.run_store("1.1.5.0")
        self.assertNotEqual(done.returncode, 0)
        self.assertFalse((self.store / "BluAOS-1.1.5.0/bluaos-1.1.5.0.iso").exists())

    def test_without_the_store_nothing_is_made(self):
        self.build("1.1.5.0", "027e085")
        done = self.run_store("1.1.5.0", store=self.store / "missing")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("no version store", done.stderr)
        self.assertFalse((self.store / "missing").exists())

    def test_a_store_that_cannot_lock_files_still_never_overwrites(self):
        fake = self.base / "bin"                                  # chmod fails, as it does on exFAT
        fake.mkdir()
        (fake / "chmod").write_text("#!/bin/sh\nexit 1\n")
        (fake / "chmod").chmod(0o755)
        self.build("1.1.5.0", "027e085", b"five")
        done = self.run_store("1.1.5.0", path=str(fake))
        self.assertEqual(done.returncode, 0, done.stderr)
        home = self.store / "BluAOS-1.1.5.0"
        self.assertTrue((home / "bluaos-1.1.5.0.iso").stat().st_mode & stat.S_IWUSR)    # nothing locked it
        self.build("1.1.5.0", "0000000", b"something else")
        self.assertNotEqual(self.run_store("1.1.5.0", path=str(fake)).returncode, 0)
        self.assertEqual((home / "bluaos-1.1.5.0.iso").read_bytes(), b"five")

    def test_a_version_goes_to_the_ssd_in_the_same_layout(self):
        home = self.stored("1.1.5.0", "027e085", b"five")
        done = self.run_store("--to-ssd", "1.1.5.0")
        self.assertEqual(done.returncode, 0, done.stderr)
        there = self.ssd / "BluAOS-1.1.5.0"
        mine = sorted(p.relative_to(home) for p in home.rglob("*"))
        self.assertEqual(sorted(p.relative_to(there) for p in there.rglob("*")), mine)
        for name in mine:
            if (home / name).is_file():
                self.assertEqual((there / name).read_bytes(), (home / name).read_bytes(), name)
        self.assertIn(hashlib.sha256(b"five").hexdigest(), done.stdout)
        self.assertFalse((self.ssd / "BluAOS-1.1.5.0.part").exists())

    def test_nothing_goes_to_the_ssd_unless_asked(self):
        self.stored("1.1.5.0", "027e085")
        self.build("1.1.6.0", "1234567")
        self.assertEqual(self.run_store("1.1.6.0").returncode, 0)
        self.assertEqual(list(self.ssd.iterdir()), [])

    def test_a_version_on_the_ssd_is_never_overwritten_though_nothing_is_locked(self):
        self.stored("1.1.5.0", "027e085", b"five")
        self.assertEqual(self.run_store("--to-ssd", "1.1.5.0").returncode, 0)
        there = self.ssd / "BluAOS-1.1.5.0"
        self.unlocked(there)
        (there / "docs/CHANGES.md").write_text("notes made on the SSD\n")
        again = self.run_store("--to-ssd", "1.1.5.0")
        self.assertNotEqual(again.returncode, 0)
        self.assertIn("nothing changed", again.stdout)
        self.assertIn("docs/CHANGES.md: differs on the SSD: left as it is", again.stderr)
        self.assertEqual((there / "docs/CHANGES.md").read_text(), "notes made on the SSD\n")
        self.assertEqual((there / "bluaos-1.1.5.0.iso").read_bytes(), b"five")

    def test_a_version_on_the_ssd_gets_the_records_added_since_and_nothing_else_changes(self):
        home = self.stored("1.1.5.0", "027e085", b"five")
        self.assertEqual(self.run_store("--to-ssd", "1.1.5.0").returncode, 0)
        there = self.ssd / "BluAOS-1.1.5.0"
        before = {p: p.read_bytes() for p in there.rglob("*") if p.is_file()}
        self.unlocked(home)
        (home / "docs/tests/vm/installer-logs").mkdir(parents=True)
        (home / "docs/tests/vm/installer-logs/install-done.tar.xz").write_bytes(b"a log bundle")
        (home / "docs/tests/vm/serial.log").write_text("serial\n")
        done = self.run_store("--to-ssd", "1.1.5.0")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("2 added", done.stdout)
        self.assertEqual((there / "docs/tests/vm/installer-logs/install-done.tar.xz").read_bytes(), b"a log bundle")
        self.assertEqual({p: p.read_bytes() for p in before}, before)            # what was there: as it was
        self.assertEqual(list(there.rglob("*.part")), [])

    def test_a_record_only_added_to_is_brought_up_to_date_and_nothing_else_is_replaced(self):
        home = self.stored("1.1.5.0", "027e085", b"five")
        self.assertEqual(self.run_store("--to-ssd", "1.1.5.0").returncode, 0)
        there = self.ssd / "BluAOS-1.1.5.0"
        self.unlocked(home)
        (home / "docs/CHANGES.md").write_text("# 1.1.5.0\n\n## Record notes\n- a package added\n")      # only added to
        sums = home / "docs/bluaos-1.1.5.0.iso.sha256"
        sums.write_text(sums.read_text() + "# a note\n")                        # a sum file: never replaced
        (home / "docs/tests/vm/01-installer.png").write_bytes(b"a photo, and more")   # a test record, added to
        done = self.run_store("--to-ssd", "1.1.5.0")
        self.assertNotEqual(done.returncode, 0)                                   # the sum file is reported
        self.assertIn("brought up to date (only added to): docs/CHANGES.md", done.stdout)
        self.assertEqual((there / "docs/CHANGES.md").read_text(), "# 1.1.5.0\n\n## Record notes\n- a package added\n")
        self.assertEqual((there / "docs/tests/vm/01-installer.png").read_bytes(), b"a photo, and more")
        self.assertIn("docs/bluaos-1.1.5.0.iso.sha256: differs on the SSD: left as it is", done.stderr)
        self.assertNotIn("# a note", (there / "docs/bluaos-1.1.5.0.iso.sha256").read_text())
        self.assertEqual((there / "bluaos-1.1.5.0.iso").read_bytes(), b"five")
        self.assertEqual(list(there.rglob("*.part")), [])

    def test_an_image_that_grew_is_never_replaced_on_the_ssd(self):
        home = self.stored("1.1.5.0", "027e085", b"five")
        self.assertEqual(self.run_store("--to-ssd", "1.1.5.0").returncode, 0)
        self.unlocked(home)
        (home / "bluaos-1.1.5.0.iso").write_bytes(b"five and more")
        done = self.run_store("--to-ssd", "1.1.5.0")
        self.assertIn("bluaos-1.1.5.0.iso: differs on the SSD: left as it is", done.stderr)
        self.assertEqual((self.ssd / "BluAOS-1.1.5.0/bluaos-1.1.5.0.iso").read_bytes(), b"five")

    def test_an_update_package_goes_in_with_its_version_and_is_never_overwritten(self):
        self.build("1.1.12.0", "abc1234", b"twelve")
        package = self.out / "bluaos-1.1.12.0.update"
        package.write_bytes(b"a signed package")
        (self.out / "bluaos-1.1.12.0.update.sha256").write_text(
            f"{hashlib.sha256(b'a signed package').hexdigest()}  bluaos-1.1.12.0.update\n")
        done = self.run_store("1.1.12.0")
        self.assertEqual(done.returncode, 0, done.stderr)
        home = self.store / "BluAOS-1.1.12.0"
        self.assertEqual((home / "bluaos-1.1.12.0.update").read_bytes(), b"a signed package")
        self.assertEqual((home / "docs/bluaos-1.1.12.0.update.sha256").read_text().split(),
                         [hashlib.sha256(b"a signed package").hexdigest(), "bluaos-1.1.12.0.update"])
        self.assertEqual(sorted(p.name for p in home.iterdir()), ["bluaos-1.1.12.0.iso", "bluaos-1.1.12.0.update", "docs"])
        self.assertNotEqual(self.run_store("--package", "1.1.12.0").returncode, 0)   # it has one: none made

    def test_a_version_stored_before_packages_gets_one_made_from_its_own_image(self):
        home = self.stored("1.1.11.0", "331a46a", b"eleven")
        fake = self.base / "bin"
        fake.mkdir()
        # The package maker stands in here (it needs a real image and the signing key): it writes what it would.
        (fake / "python3").write_text("#!/bin/sh\n"
                                      "case \"$1\" in *update-package.py) ;; *) exec /usr/bin/python3 \"$@\" ;; esac\n"
                                      "out=$(echo \"$@\" | sed 's/.*--out \\([^ ]*\\).*/\\1/')\n"
                                      "printf 'package of %s' \"$2\" > \"$out/bluaos-$3.update\"\n"
                                      "sum=$(sha256sum \"$out/bluaos-$3.update\" | cut -d' ' -f1)\n"
                                      "printf '%s  bluaos-%s.update\\n' \"$sum\" \"$3\" > \"$out/bluaos-$3.update.sha256\"\n")
        (fake / "python3").chmod(0o755)
        done = self.run_store("--package", "1.1.11.0", path=str(fake))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((home / "bluaos-1.1.11.0.update").read_text(), f"package of {home / 'bluaos-1.1.11.0.iso'}")
        self.assertTrue((home / "docs/bluaos-1.1.11.0.update.sha256").is_file())
        self.assertEqual((home / "bluaos-1.1.11.0.iso").read_bytes(), b"eleven")

    def test_an_image_that_no_longer_matches_its_sum_is_not_copied(self):
        home = self.stored("1.1.5.0", "027e085", b"five")
        self.unlocked(home)
        (home / "bluaos-1.1.5.0.iso").write_bytes(b"damaged")
        done = self.run_store("--to-ssd", "1.1.5.0")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("does not match", done.stderr)
        self.assertEqual(list(self.ssd.iterdir()), [])

    def test_an_unfinished_copy_is_reported_and_left_alone(self):
        self.stored("1.1.5.0", "027e085")
        part = self.ssd / "BluAOS-1.1.5.0.part"
        part.mkdir()
        (part / "half.iso").write_bytes(b"half")
        done = self.run_store("--to-ssd", "1.1.5.0")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("unfinished", done.stderr)
        self.assertEqual((part / "half.iso").read_bytes(), b"half")
        self.assertFalse((self.ssd / "BluAOS-1.1.5.0").exists())

    def test_without_the_ssd_nothing_is_made(self):
        self.stored("1.1.5.0", "027e085")
        done = self.run_store("--to-ssd", "1.1.5.0", ssd=self.ssd / "missing")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("no SSD store", done.stderr)
        self.assertFalse((self.ssd / "missing").exists())

    def test_a_version_not_in_the_store_is_not_copied(self):
        done = self.run_store("--to-ssd", "1.1.9.0")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("not in the version store", done.stderr)
        self.assertEqual(list(self.ssd.iterdir()), [])

    def test_the_build_keeps_each_versions_record(self):
        script = (ROOT / "image/build.sh").read_text()
        self.assertIn('cp "$OUT/version.json" "$OUT/version-$VERSION.json"', script)


if __name__ == "__main__":
    unittest.main()

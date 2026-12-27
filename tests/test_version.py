"""The version, as docs/VERSIONING.md says it is written."""

import json
import tempfile
import unittest
from pathlib import Path

from bluaos import version


class VersionTests(unittest.TestCase):
    def write(self, **fields) -> Path:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "version.json"
        path.write_text(json.dumps(fields))
        return path

    def test_a_build_says_every_form_the_standard_names(self):
        made = version.read(self.write(version="1.1.3.0", channel="Internal", commit="e6e3621", date="2026-10-18"))
        self.assertEqual(made.short, "Blu AOS 1")
        self.assertEqual(made.name, "Blu AOS 1.1.3.0 · Internal")
        self.assertEqual(made.build_id, "e6e3621 · 18 Oct 2026")
        self.assertEqual(made.for_logs, "Blu AOS 1.1.3.0 · Internal, build e6e3621 · 18 Oct 2026")

    def test_the_generation_is_the_first_number(self):
        self.assertEqual(version.read(self.write(version="2.2.40.12", commit="abcdef1", date="2027-01-02")).short,
                         "Blu AOS 2")

    def test_a_copy_with_no_build_says_so_and_invents_nothing(self):
        made = version.read(Path("/nonexistent/version.json"))
        self.assertEqual(made.number, "")
        self.assertIn("development copy", made.name)
        self.assertEqual(made.build_id, "")
        self.assertEqual(made.short, f"Blu AOS {version.GENERATION}")

    def test_what_is_not_a_version_is_not_shown(self):
        made = version.read(self.write(version="1.1.3", channel="Beta", commit="not-hex", date="18 Oct"))
        self.assertEqual((made.number, made.channel, made.commit, made.date), ("", "Internal", "", ""))
        self.assertEqual(version.read(self.write(version="1.1.4.0", commit="e6e3621+", date="2026-10-21")).build_id,
                         "e6e3621+ · 21 Oct 2026")

    def test_the_repository_carries_the_standard(self):
        standard = Path(__file__).resolve().parents[1] / "docs/VERSIONING.md"
        self.assertIn("A.B.C.D", standard.read_text())


if __name__ == "__main__":
    unittest.main()


class BuildNamesTests(unittest.TestCase):
    """The names a build gives itself: the same version gets the same system UUID wherever it is built."""

    def test_the_system_uuid_is_the_versions_own_and_the_same_everywhere(self):
        import uuid
        from bluaos.version import lineage, system_uuid
        self.assertRegex(lineage(), r"^[0-9a-f]{64}$")
        self.assertEqual(system_uuid("1.2.29.6"), system_uuid("1.2.29.6"))
        self.assertNotEqual(system_uuid("1.2.29.6"), system_uuid("1.2.30.6"))
        self.assertEqual(uuid.UUID(system_uuid("1.2.29.6")).version, 5)

    def test_the_build_and_the_image_name_whose_they_are(self):
        root = Path(__file__).resolve().parents[1]
        self.assertIn('-U"$fsuuid"', (root / "image/build.sh").read_text())
        iso = (root / "image/iso.sh").read_text()
        self.assertIn('-publisher "OceanBlu Technologies & Ventures Ltd." -A "Blu AOS"', iso)
        self.assertIn('VENDOR_NAME="OceanBlu Technologies & Ventures Ltd."', (root / "image/configure.sh").read_text())
        self.assertIn("All Mokite Khandaker Nayeem", (root / "NOTICE.md").read_text())


class TestKeyTests(unittest.TestCase):
    def test_a_build_signed_with_a_test_key_says_so(self):
        from bluaos import version
        with tempfile.TemporaryDirectory() as folder:
            record = Path(folder) / "version.json"
            record.write_text(json.dumps({"version": "1.2.29.6", "channel": "Internal", "commit": "abc1234",
                                          "date": "2026-11-04", "key": "test"}))
            self.assertEqual(version.read(record).key, "test")
            record.write_text(json.dumps({"version": "1.2.29.6", "key": "anything else"}))
            self.assertEqual(version.read(record).key, "")

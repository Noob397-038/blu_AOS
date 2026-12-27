"""Files' rules, on a real file system (in a temporary place): what can be seen, what can be changed,
and what can be reached by no path at all."""

import dataclasses
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import qt_support  # noqa: F401
from bluaos import filesystem, reserved
from bluaos.filesystem import BIN, HOME, DownloadSink, FileService, Volume
from bluaos.stubs.files import PNG, StubStorage, sample_home


class FilesCase(unittest.TestCase):
    def setUp(self):
        self.home = sample_home()
        self.outside = Path(tempfile.mkdtemp(prefix="bluaos-outside-"))
        (self.outside / "passwords.txt").write_text("root:hunter2\n")
        self.downloads = Path(tempfile.mkdtemp(prefix="bluaos-downloads-"))
        self.storage = StubStorage(self.home)
        self.service = FileService(self.storage, DownloadSink(self.downloads))

    def names(self, place=HOME, path=""):
        listing = self.service.list(place, path)
        self.assertTrue(listing["ok"], listing)
        return [e["name"] for e in listing["entries"]]

    def entry(self, name, place=HOME, path=""):
        return next(e for e in self.service.list(place, path)["entries"] if e["name"] == name)

    def stick(self) -> Path:
        usb = Path(tempfile.mkdtemp(prefix="bluaos-usb-"))
        (usb / "holiday.jpg").write_bytes(b"\xff\xd8\xff" + b"\x00" * 32)
        (usb / "Work").mkdir()
        (usb / "Work" / "plan.txt").write_text("the plan\n")
        self.storage.plug_in(usb)
        return usb


class LocalStorageTests(FilesCase):
    def test_every_drive_is_listed_and_numbered_with_its_label_size_free_space_and_file_system(self):
        drives = self.service.volumes()
        self.assertEqual([d["number"] for d in drives], [1, 2, 3])
        self.assertEqual([d["kind"] for d in drives], ["computer", "own", "reserved"])     # this computer's first
        home = drives[1]
        self.assertEqual((home["label"], home["filesystem"], home["size"], home["free"], home["kind"], home["role"]),
                         ("Home", "ext4", 200 * 1024 ** 3, 150 * 1024 ** 3, "own", "home"))
        self.assertEqual(home["used"], 50 * 1024 ** 3)
        self.assertEqual(home["place"], HOME)                     # its card opens Home

    def test_the_reserved_area_is_listed_as_reserved_and_leads_nowhere(self):
        area = next(d for d in self.service.volumes() if d["kind"] == "reserved")
        self.assertEqual((area["read_only"], area["place"]), (True, ""))
        self.assertNotIn("drive:/dev/loop9", [p["id"] for p in self.service.places()])
        self.assertEqual(self.service.list("drive:/dev/loop9"), {"ok": False, "error": "not_found"})

    def test_a_locked_drive_of_this_computers_is_shown_and_leads_nowhere(self):
        locked = next(d for d in self.service.volumes() if d["kind"] == "computer")
        self.assertEqual((locked["label"], locked["filesystem"], locked["locked"], locked["read_only"], locked["place"]),
                         ("Windows", "BitLocker", True, True, ""))
        self.assertEqual([p["id"] for p in self.service.places()], [HOME, BIN])
        self.assertEqual(self.service.list("drive:/dev/nvme0n1p3"), {"ok": False, "error": "not_found"})

    def test_this_computers_own_drive_is_browsed_from_local_storage_and_is_read_only_whatever_is_asked(self):
        windows = Path(tempfile.mkdtemp(prefix="bluaos-windows-"))
        (windows / "Users").mkdir()
        (windows / "report.txt").write_text("quarterly\n")
        (windows / "$RECYCLE.BIN").mkdir()
        (windows / "System Volume Information").mkdir()
        self.storage.this_computers(windows)
        drive = next(d for d in self.service.volumes() if d["id"] == "/dev/nvme0n1p4")
        self.assertEqual((drive["kind"], drive["read_only"], drive["place"]), ("computer", True, "drive:/dev/nvme0n1p4"))
        self.assertNotIn("drive:/dev/nvme0n1p4", [p["id"] for p in self.service.places()])   # opened from its card
        self.assertEqual(self.names("drive:/dev/nvme0n1p4"), ["Users", "report.txt"])      # Windows' own folders hidden
        report = self.entry("report.txt", "drive:/dev/nvme0n1p4")
        self.assertFalse(report["can_rename"] or report["can_delete"] or report["for_good"])
        self.assertTrue(report["can_download"])                                          # a copy into Home
        self.assertEqual(self.service.rename(report["id"], "mine.txt"), {"ok": False, "error": "read_only"})
        self.assertEqual(self.service.delete(report["id"], confirm=True), {"ok": False, "error": "read_only"})
        self.assertTrue((windows / "report.txt").exists())
        # even if the storage were wrong about it, this computer's own drive is never written
        self.storage.shown[-1] = Volume("/dev/nvme0n1p4", "New Volume", "ntfs", 1, 1, "computer", str(windows), read_only=False)
        self.assertEqual(self.service.delete(report["id"], confirm=True), {"ok": False, "error": "read_only"})
        self.assertTrue(self.service.volumes()[-1]["read_only"])

    def test_where_a_drive_is_mounted_is_not_told_to_the_page(self):
        self.assertTrue(all("mount" not in d for d in self.service.volumes()))

    def test_meta_has_the_drives_the_places_and_the_reserved_area(self):
        meta = self.service.meta()
        self.assertEqual(set(meta), {"volumes", "places", "reserved"})
        self.assertEqual(meta["reserved"]["intended"], 64 * 1024 ** 3)

    def test_nothing_here_can_format_partition_or_mount(self):
        for name in (n for n in dir(self.service) if not n.startswith("_")):
            for word in ("format", "partition", "mount", "resize", "mkfs", "wipe"):
                self.assertNotIn(word, name.lower(), name)


class BrowsingTests(FilesCase):
    def test_the_users_own_area_is_listed_folders_first_then_by_name(self):
        self.assertEqual(self.names(), ["Documents", "Pictures", "setup.sh", "todo.md"])

    def test_nothing_is_invented(self):
        on_disk = sorted(n for n in os.listdir(self.home) if not n.startswith("."))
        self.assertEqual(sorted(self.names()), on_disk)
        (self.home / "new.txt").write_text("just made")
        self.assertIn("new.txt", self.names())

    def test_a_folder_can_be_gone_into_with_the_way_back_marked(self):
        listing = self.service.list(HOME, "Documents/Reports")
        self.assertEqual([e["name"] for e in listing["entries"]], ["q3.csv"])
        self.assertEqual(listing["crumbs"], [{"name": "Documents", "path": "Documents"}, {"name": "Reports", "path": "Documents/Reports"}])

    def test_a_row_says_what_it_is_its_size_and_when_it_changed(self):
        note = self.entry("notes.txt", path="Documents")
        self.assertEqual((note["kind"], note["size"], note["previewable"]), ("file", 19, True))
        self.assertTrue(note["modified"].endswith("+00:00"))
        folder = self.entry("Documents")
        self.assertEqual((folder["kind"], folder["size"]), ("folder", None))

    def test_hidden_things_are_not_listed_and_do_not_exist(self):
        self.assertNotIn(".secret", self.names())
        self.assertEqual(self.service.preview("home|.secret"), {"ok": False, "error": "not_found"})
        (self.home / ".ssh").mkdir()
        (self.home / ".ssh" / "id_key.txt").write_text("private")
        self.assertEqual(self.service.list(HOME, ".ssh"), {"ok": False, "error": "not_found"})
        self.assertEqual(self.service.preview("home|.ssh/id_key.txt"), {"ok": False, "error": "not_found"})
        self.assertEqual(self.service.delete("home|.secret", confirm=True), {"ok": False, "error": "not_found"})

    def test_a_drives_own_lost_and_found_is_not_the_persons(self):
        # An installed Blu AOS's Home is a file system of its own, and the 1.1.4.0 VM showed its "lost+found".
        (self.home / "lost+found").mkdir()
        self.assertNotIn("lost+found", self.names())
        self.assertEqual(self.service.list(HOME, "lost+found"), {"ok": False, "error": "not_found"})
        self.assertFalse(self.service.valid_name("lost+found"))

    def test_a_user_area_that_does_not_exist_yet_is_empty_not_an_error(self):
        service = FileService(StubStorage(self.home / "nobody-made-this"), DownloadSink(self.downloads))
        self.assertEqual(service.list(HOME)["entries"], [])

    def test_a_folder_that_is_not_there(self):
        self.assertEqual(self.service.list(HOME, "Nope"), {"ok": False, "error": "not_found"})
        self.assertEqual(self.service.list(HOME, "todo.md"), {"ok": False, "error": "not_found"})       # a file is not a folder
        self.assertEqual(self.service.list("nowhere"), {"ok": False, "error": "not_found"})


class ConfinementTests(FilesCase):
    """No id reaches outside its place, whatever it is made of."""

    def test_dots_do_not_climb_out(self):
        for attempt in ("..", "../", "Documents/..", "Documents/../..", "Documents/../../" + self.outside.name, "./.", "%2e%2e"):
            self.assertEqual(self.service.list(HOME, attempt).get("error"), "not_found", attempt)
        for attempt in ("home|../" + self.outside.name + "/passwords.txt", "home|%2e%2e/" + self.outside.name + "/passwords.txt",
                        "home|/etc/passwd", "home|//etc/passwd", "home", "|", "", "bin|../../todo.md"):
            self.assertEqual(self.service.preview(attempt).get("error"), "not_found", attempt)

    def test_a_link_that_leads_out_is_not_listed_and_cannot_be_followed(self):
        os.symlink(self.outside, self.home / "way-out")
        os.symlink(self.outside / "passwords.txt", self.home / "innocent.txt")
        self.assertNotIn("way-out", self.names())
        self.assertNotIn("innocent.txt", self.names())
        self.assertEqual(self.service.list(HOME, "way-out"), {"ok": False, "error": "not_found"})
        self.assertEqual(self.service.preview("home|innocent.txt"), {"ok": False, "error": "not_found"})
        self.assertEqual(self.service.preview("home|way-out/passwords.txt"), {"ok": False, "error": "not_found"})

    def test_a_link_that_stays_inside_is_fine(self):
        os.symlink(self.home / "Documents" / "notes.txt", self.home / "shortcut.txt")
        self.assertIn("shortcut.txt", self.names())
        self.assertEqual(self.service.preview("home|shortcut.txt")["text"], "Remember the milk.\n")

    def test_the_reserved_area_cannot_be_reached_by_any_path(self):
        area = self.home / "Documents"                  # pretend Blu AOS's area is inside the user's own, the worst case
        with mock.patch.dict(os.environ, {reserved.PATH_ENV: str(area)}):
            self.assertNotIn("Documents", self.names())
            self.assertEqual(self.service.list(HOME, "Documents"), {"ok": False, "error": "not_found"})
            self.assertEqual(self.service.preview("home|Documents/notes.txt"), {"ok": False, "error": "not_found"})
            self.assertEqual(self.service.rename("home|Documents/notes.txt", "mine.txt"), {"ok": False, "error": "not_found"})
            self.assertEqual(self.service.delete("home|Documents", confirm=True), {"ok": False, "error": "not_found"})
            os.symlink(area, self.home / "side-door")
            self.assertEqual(self.service.delete("home|side-door/notes.txt", confirm=True), {"ok": False, "error": "not_found"})
        self.assertTrue((area / "notes.txt").exists())


class OpenTests(FilesCase):
    def test_text_is_handed_over_as_inert_text(self):
        result = self.service.preview(self.entry("notes.txt", path="Documents")["id"])
        self.assertEqual((result["ok"], result["kind"], result["text"]), (True, "text", "Remember the milk.\n"))

    def test_a_picture_is_handed_over_as_data(self):
        result = self.service.preview(self.entry("logo.png", path="Pictures")["id"])
        self.assertEqual((result["kind"], result["mime"]), ("image", "image/png"))

    def test_scripts_and_everything_else_are_never_opened(self):
        self.assertFalse(self.entry("setup.sh")["previewable"])
        self.assertEqual(self.service.preview("home|setup.sh"), {"ok": False, "error": "not_previewable"})
        for name in ("page.html", "drawing.svg", "paper.pdf", "program.exe"):
            (self.home / name).write_text("<script>alert(1)</script>")
            self.assertEqual(self.service.preview(f"home|{name}")["error"], "not_previewable", name)

    def test_a_picture_that_is_not_one_is_refused(self):
        (self.home / "fake.png").write_text("<script>alert(1)</script>")
        self.assertEqual(self.service.preview("home|fake.png"), {"ok": False, "error": "unreadable"})

    def test_binary_under_a_text_name_is_refused(self):
        (self.home / "blob.txt").write_bytes(b"abc\x00def")
        self.assertEqual(self.service.preview("home|blob.txt"), {"ok": False, "error": "unreadable"})

    def test_long_text_is_cut_and_says_so(self):
        (self.home / "long.log").write_text("x" * (filesystem.PREVIEW_TEXT_LIMIT + 50))
        result = self.service.preview("home|long.log")
        self.assertTrue(result["truncated"])
        self.assertEqual(len(result["text"]), filesystem.PREVIEW_TEXT_LIMIT)

    def test_a_huge_picture_is_not_read(self):
        (self.home / "huge.png").write_bytes(PNG + b"\x00" * filesystem.PREVIEW_IMAGE_LIMIT)
        self.assertEqual(self.service.preview("home|huge.png"), {"ok": False, "error": "too_large"})

    def test_a_folder_is_not_a_file(self):
        self.assertEqual(self.service.preview("home|Documents"), {"ok": False, "error": "not_found"})


class RenameTests(FilesCase):
    def test_a_file_is_renamed_where_it_is(self):
        result = self.service.rename("home|Documents/notes.txt", "shopping.txt")
        self.assertEqual(result, {"ok": True, "id": "home|Documents/shopping.txt", "name": "shopping.txt"})
        self.assertEqual(self.names(path="Documents"), ["Reports", "shopping.txt"])
        self.assertEqual((self.home / "Documents" / "shopping.txt").read_text(), "Remember the milk.\n")

    def test_a_folder_is_renamed_with_what_is_in_it(self):
        self.assertTrue(self.service.rename("home|Documents", "Papers")["ok"])
        self.assertEqual(self.names(path="Papers/Reports"), ["q3.csv"])

    def test_names_that_cannot_be_used(self):
        for bad in ("", " ", "a/b", "..", ".", ".hidden", "a\\b", "x\ny", " spaced", "x" * 300, None, 7):
            self.assertEqual(self.service.rename("home|todo.md", bad), {"ok": False, "error": "invalid_name"}, repr(bad))
        self.assertTrue((self.home / "todo.md").exists())

    def test_a_name_never_moves_a_file_somewhere_else(self):
        self.assertEqual(self.service.rename("home|todo.md", "../escaped.md")["error"], "invalid_name")
        self.assertEqual(self.service.rename("home|todo.md", "Documents/moved.md")["error"], "invalid_name")
        self.assertFalse((self.home.parent / "escaped.md").exists())

    def test_nothing_is_written_over(self):
        self.assertEqual(self.service.rename("home|todo.md", "setup.sh"), {"ok": False, "error": "exists"})
        self.assertEqual((self.home / "setup.sh").read_text(), "#!/bin/sh\necho hello\n")

    def test_the_same_name_is_no_change(self):
        self.assertTrue(self.service.rename("home|todo.md", "todo.md")["ok"])

    def test_a_link_is_renamed_itself_not_what_it_points_at(self):
        os.symlink(self.home / "Documents" / "notes.txt", self.home / "shortcut.txt")
        self.assertTrue(self.service.rename("home|shortcut.txt", "quick.txt")["ok"])
        self.assertTrue((self.home / "quick.txt").is_symlink())
        self.assertTrue((self.home / "Documents" / "notes.txt").exists())

    def test_the_place_itself_cannot_be_renamed(self):
        self.assertEqual(self.service.rename("home|", "mine"), {"ok": False, "error": "not_allowed"})


class DeleteTests(FilesCase):
    def test_nothing_is_deleted_without_a_yes(self):
        self.assertEqual(self.service.delete("home|todo.md"), {"ok": False, "error": "confirmation_required"})
        self.assertTrue((self.home / "todo.md").exists())

    def test_deleting_moves_it_to_the_bin(self):
        self.assertEqual(self.service.delete("home|todo.md", confirm=True), {"ok": True, "binned": True})
        self.assertFalse((self.home / "todo.md").exists())
        self.assertEqual(self.names(BIN), ["todo.md"])
        self.assertNotIn("todo.md", self.names())

    def test_a_folder_goes_whole(self):
        self.service.delete("home|Documents", confirm=True)
        self.assertEqual(self.names(BIN), ["Documents"])
        self.assertEqual(self.names(BIN, "Documents/Reports"), ["q3.csv"])

    def test_it_can_be_put_back_where_it_was(self):
        self.service.delete("home|Documents/notes.txt", confirm=True)
        self.assertEqual(self.service.restore("bin|notes.txt"), {"ok": True, "name": "notes.txt"})
        self.assertEqual((self.home / "Documents" / "notes.txt").read_text(), "Remember the milk.\n")
        self.assertEqual(self.names(BIN), [])

    def test_two_things_of_one_name_both_fit_in_the_bin_and_go_back_to_their_own_places(self):
        (self.home / "Documents" / "todo.md").write_text("another")
        self.service.delete("home|todo.md", confirm=True)
        self.service.delete("home|Documents/todo.md", confirm=True)
        self.assertEqual(self.names(BIN), ["todo (2).md", "todo.md"])
        self.service.restore("bin|todo (2).md")
        self.assertEqual((self.home / "Documents" / "todo.md").read_text(), "another")

    def test_putting_back_never_writes_over_what_is_there_now(self):
        self.service.delete("home|todo.md", confirm=True)
        (self.home / "todo.md").write_text("a new one")
        self.assertEqual(self.service.restore("bin|todo.md"), {"ok": False, "error": "exists"})
        self.assertEqual((self.home / "todo.md").read_text(), "a new one")

    def test_only_from_the_bin_is_something_deleted_for_good_and_only_with_a_yes(self):
        self.service.delete("home|todo.md", confirm=True)
        self.assertEqual(self.service.delete("bin|todo.md"), {"ok": False, "error": "confirmation_required"})
        self.assertEqual(self.service.delete("bin|todo.md", confirm=True), {"ok": True, "binned": False})
        self.assertEqual(self.names(BIN), [])
        self.assertEqual(self.service.restore("bin|todo.md"), {"ok": False, "error": "not_found"})

    def test_emptying_the_bin_needs_a_yes_and_takes_everything(self):
        self.service.delete("home|todo.md", confirm=True)
        self.service.delete("home|Documents", confirm=True)
        self.assertEqual(self.service.empty_bin(), {"ok": False, "error": "confirmation_required"})
        self.assertEqual(len(self.names(BIN)), 2)
        self.assertTrue(self.service.empty_bin(confirm=True)["ok"])
        self.assertEqual(self.names(BIN), [])

    def test_the_bin_is_the_ordinary_one_so_nothing_is_lost_to_another_file_manager(self):
        self.service.delete("home|todo.md", confirm=True)
        trash = self.home / ".local" / "share" / "Trash"
        self.assertTrue((trash / "files" / "todo.md").exists())
        note = (trash / "info" / "todo.md.trashinfo").read_text()
        self.assertTrue(note.startswith("[Trash Info]\nPath="))
        self.assertIn("DeletionDate=", note)

    def test_a_note_that_points_outside_the_users_area_restores_nothing(self):
        self.service.delete("home|todo.md", confirm=True)
        note = self.home / ".local" / "share" / "Trash" / "info" / "todo.md.trashinfo"
        note.write_text(f"[Trash Info]\nPath={self.outside}/planted.md\nDeletionDate=2026-01-01T00:00:00\n")
        self.assertEqual(self.service.restore("bin|todo.md"), {"ok": False, "error": "no_origin"})
        self.assertFalse((self.outside / "planted.md").exists())

    def test_the_places_themselves_cannot_be_deleted(self):
        self.assertEqual(self.service.delete("home|", confirm=True), {"ok": False, "error": "not_allowed"})
        self.assertEqual(self.service.delete("bin|", confirm=True), {"ok": False, "error": "not_allowed"})
        self.assertTrue(self.home.exists())

    def test_a_link_is_deleted_itself_not_what_it_points_at(self):
        os.symlink(self.home / "Documents", self.home / "docs-link")
        self.service.delete("home|docs-link", confirm=True)
        self.assertTrue((self.home / "Documents" / "notes.txt").exists())


class ExternalDriveTests(FilesCase):
    def test_a_drive_plugged_in_appears_in_local_storage_and_as_a_place(self):
        self.assertEqual(len(self.service.places()), 2)
        self.stick()
        drive = next(d for d in self.service.volumes() if d["id"] == "/dev/sdb1")
        self.assertEqual((drive["number"], drive["kind"], drive["read_only"], drive["place"]), (4, "usb", False, "drive:/dev/sdb1"))
        self.assertEqual([d["kind"] for d in self.service.volumes()], ["computer", "own", "reserved", "usb"])   # as shown
        self.assertEqual([(p["kind"], p["drive"]) for p in self.service.places()], [("home", ""), ("drive", "usb"), ("bin", "")])
        self.assertEqual(self.names("drive:/dev/sdb1"), ["Work", "holiday.jpg"])

    def test_a_drive_plugged_in_may_be_written_and_what_is_deleted_there_goes_for_good(self):
        usb = self.stick()
        photo = self.entry("holiday.jpg", "drive:/dev/sdb1")
        self.assertTrue(photo["can_rename"] and photo["can_delete"] and photo["for_good"])
        self.assertTrue(self.service.rename(photo["id"], "beach.jpg")["ok"])
        self.assertTrue((usb / "beach.jpg").is_file())
        work = self.entry("Work", "drive:/dev/sdb1")
        self.assertEqual(self.service.delete(work["id"], confirm=True), {"ok": True, "binned": False})
        self.assertFalse((usb / "Work").exists())
        self.assertEqual(self.names(BIN), [])                     # not in the bin: the bin is in the user's area

    def test_pulled_out_it_is_gone_and_so_is_everything_that_was_on_it(self):
        self.stick()
        ident = self.entry("holiday.jpg", "drive:/dev/sdb1")["id"]
        self.storage.pull_out()
        self.assertEqual(len(self.service.volumes()), 3)
        self.assertEqual(self.service.list("drive:/dev/sdb1"), {"ok": False, "error": "not_found"})
        self.assertEqual(self.service.preview(ident), {"ok": False, "error": "not_found"})

    def test_one_that_is_read_only_itself_stays_so_whatever_is_asked(self):
        usb = self.stick()
        self.storage.shown[-1] = dataclasses.replace(self.storage.shown[-1], read_only=True)   # its switch on, or a disc
        photo = self.entry("holiday.jpg", "drive:/dev/sdb1")
        self.assertFalse(photo["can_rename"] or photo["can_delete"])
        self.assertEqual(self.service.rename(photo["id"], "mine.jpg"), {"ok": False, "error": "read_only"})
        self.assertEqual(self.service.delete(photo["id"], confirm=True), {"ok": False, "error": "read_only"})
        self.assertTrue((usb / "holiday.jpg").exists())

    def test_the_ssds_own_part_may_be_written_when_blu_aos_runs_from_it_and_deletes_for_good(self):
        files = Path(tempfile.mkdtemp(prefix="bluaos-ssd-"))
        (files / "family.jpg").write_bytes(b"\xff\xd8\xff" + b"\x00" * 32)
        (files / "Old").mkdir()
        (files / "Old" / "notes.txt").write_text("notes\n")
        self.storage.plug_in(files, "BLU_FILES", "/dev/sdb3", kind="own")
        self.stick()                                              # and another drive, plugged in beside it
        self.storage.shown[-1] = dataclasses.replace(self.storage.shown[-1], read_only=True)
        self.assertEqual([(p["name"], p["drive"], p["read_only"]) for p in self.service.places() if p["kind"] == "drive"],
                         [("BLU_FILES", "own", False), ("USB STICK", "usb", True)])
        photo = self.entry("family.jpg", "drive:/dev/sdb3")
        self.assertTrue(photo["can_rename"] and photo["can_delete"] and photo["for_good"])
        self.assertEqual(self.service.rename(photo["id"], "family-2026.jpg")["ok"], True)
        self.assertTrue((files / "family-2026.jpg").is_file())
        folder = self.entry("Old", "drive:/dev/sdb3")
        self.assertEqual(self.service.delete(folder["id"]), {"ok": False, "error": "confirmation_required"})
        self.assertEqual(self.service.delete(folder["id"], confirm=True), {"ok": True, "binned": False})
        self.assertFalse((files / "Old").exists())
        self.assertEqual(self.names(BIN), [])                     # not in the bin: the bin is in the user's area
        # the other drive is still read-only, whatever is asked
        other = self.entry("holiday.jpg", "drive:/dev/sdb1")
        self.assertFalse(other["can_rename"] or other["can_delete"] or other["for_good"])
        self.assertEqual(self.service.delete(other["id"], confirm=True), {"ok": False, "error": "read_only"})
        self.assertFalse(self.entry("todo.md")["for_good"])       # the user's own area still goes to the bin

    def test_its_files_open_in_the_same_sandbox_and_its_scripts_do_not_open_at_all(self):
        usb = self.stick()
        (usb / "autorun.sh").write_text("rm -rf ~\n")
        (usb / "autorun.inf").write_text("[autorun]\nopen=evil.exe\n")
        self.assertEqual(self.service.preview("drive:/dev/sdb1|Work/plan.txt")["text"], "the plan\n")
        self.assertEqual(self.service.preview("drive:/dev/sdb1|autorun.sh")["error"], "not_previewable")
        self.assertEqual(self.service.preview("drive:/dev/sdb1|autorun.inf")["error"], "not_previewable")

    def test_a_drive_cannot_lead_into_the_machine(self):
        usb = self.stick()
        os.symlink(self.home, usb / "your-files")
        os.symlink("/etc/passwd", usb / "readme.txt")
        self.assertEqual(self.names("drive:/dev/sdb1"), ["Work", "holiday.jpg"])
        self.assertEqual(self.service.preview("drive:/dev/sdb1|readme.txt"), {"ok": False, "error": "not_found"})
        self.assertEqual(self.service.list("drive:/dev/sdb1", "your-files"), {"ok": False, "error": "not_found"})

    def test_download_copies_a_file_off_the_drive(self):
        self.stick()
        photo = self.entry("holiday.jpg", "drive:/dev/sdb1")
        self.assertTrue(photo["can_download"])
        result = self.service.download(photo["id"])
        self.assertEqual((result["ok"], result["name"]), (True, "holiday.jpg"))
        self.assertEqual((self.downloads / "holiday.jpg").read_bytes()[:3], b"\xff\xd8\xff")
        self.assertEqual(self.service.download(photo["id"])["name"], "holiday (1).jpg")       # never written over

    def test_what_is_already_on_the_machine_is_not_downloaded(self):
        self.assertFalse(self.entry("todo.md")["can_download"])
        self.assertEqual(self.service.download("home|todo.md"), {"ok": False, "error": "not_external"})

    def test_a_drive_that_would_not_mount_is_listed_and_cannot_be_opened(self):
        self.storage.shown.append(Volume("/dev/sdc1", "BROKEN", "ntfs", 8 * 1024 ** 3, None, "usb", "", True))
        drive = next(d for d in self.service.volumes() if d["id"] == "/dev/sdc1")
        self.assertEqual((drive["label"], drive["place"], drive["free"], drive["used"]), ("BROKEN", "", None, None))
        self.assertEqual(len(self.service.places()), 2)


class ReservedAreaTests(unittest.TestCase):
    def test_it_is_meant_to_be_sixty_four_gigabytes_at_a_fixed_place(self):
        self.assertEqual(reserved.SIZE, 64 * 1024 ** 3)
        self.assertEqual(reserved.DEFAULT_PATH, "/opt/bluaos")

    def test_a_machine_without_it_says_so(self):
        with mock.patch.dict(os.environ, {reserved.PATH_ENV: "/nowhere/at/all"}):
            state = reserved.state()
        self.assertEqual((state["installed"], state["protected"], state["intended"]), (False, False, reserved.SIZE))

    def mounts(self, line: str) -> Path:
        table = Path(tempfile.mkdtemp()) / "mounts"
        table.write_text("proc /proc proc rw 0 0\n" + line)
        return table

    def test_mounted_read_only_and_not_writable_it_is_protected(self):
        area = Path(tempfile.mkdtemp())
        area.chmod(0o555)
        self.addCleanup(lambda: area.chmod(0o755))
        with mock.patch.dict(os.environ, {reserved.PATH_ENV: str(area)}):
            state = reserved.state(self.mounts(f"/dev/loop9 {area} ext4 ro,nosuid,nodev,relatime 0 0\n"))
        self.assertEqual((state["installed"], state["protected"]), (True, True))
        self.assertGreater(state["size"], 0)

    def test_mounted_writable_it_is_installed_but_not_protected(self):
        area = Path(tempfile.mkdtemp())
        with mock.patch.dict(os.environ, {reserved.PATH_ENV: str(area)}):
            state = reserved.state(self.mounts(f"/dev/loop9 {area} ext4 rw,relatime 0 0\n"))
        self.assertEqual((state["installed"], state["protected"]), (True, False))

    def test_a_read_only_mount_this_account_could_still_write_to_is_not_called_protected(self):
        area = Path(tempfile.mkdtemp())                          # writable by us
        with mock.patch.dict(os.environ, {reserved.PATH_ENV: str(area)}):
            state = reserved.state(self.mounts(f"/dev/loop9 {area} ext4 ro 0 0\n"))
        self.assertFalse(state["protected"])

    def test_a_machine_installed_from_the_image_has_its_whole_system_as_the_reserve(self):
        with mock.patch.dict(os.environ, {reserved.PATH_ENV: "/nowhere/at/all"}):
            state = reserved.state(self.mounts("/dev/mapper/bluaos-root / erofs ro,relatime 0 0\n"
                                               "bluaos-etc /etc overlay rw 0 0\n"))
            other = reserved.state(self.mounts("/dev/sda2 / ext4 rw 0 0\n"))
        self.assertTrue(state["installed"])
        self.assertEqual(state["size"], reserved.SIZE)
        self.assertGreater(state["used"], 0)
        self.assertEqual(state["protected"], not os.access("/", os.W_OK))
        self.assertFalse(other["installed"])

    def test_inside(self):
        area = Path(tempfile.mkdtemp())
        (area / "bluaos").mkdir()
        elsewhere = Path(tempfile.mkdtemp())
        os.symlink(area / "bluaos", elsewhere / "link")
        with mock.patch.dict(os.environ, {reserved.PATH_ENV: str(area)}):
            self.assertTrue(reserved.inside(area))
            self.assertTrue(reserved.inside(area / "bluaos" / "x.py"))
            self.assertTrue(reserved.inside(elsewhere / "link"))          # however it is reached
            self.assertFalse(reserved.inside(elsewhere))
            self.assertFalse(reserved.inside(str(area) + "-not"))

    def test_nothing_in_the_module_can_change_it(self):
        for name in (n for n in dir(reserved) if not n.startswith("_")):
            for word in ("write", "resize", "format", "create", "mount", "remove", "partition"):
                self.assertNotIn(word, name.lower(), name)


class DownloadSinkTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp(prefix="bluaos-sink-"))
        self.sink = DownloadSink(self.directory)

    def test_never_overwrites(self):
        first = self.sink.save("a.txt", b"one")
        second = self.sink.save("a.txt", b"two")
        self.assertNotEqual(first, second)
        self.assertEqual((first.read_bytes(), second.read_bytes()), (b"one", b"two"))

    def test_strips_paths_from_names(self):
        self.assertEqual(self.sink.save("../../etc/passwd", b"x").parent, self.directory)
        self.assertEqual(DownloadSink.safe_name("..\\..\\boot.ini"), "boot.ini")
        self.assertEqual(DownloadSink.safe_name(".hidden"), "hidden")
        self.assertEqual(DownloadSink.safe_name(""), "download")

    def test_does_not_follow_a_planted_link(self):
        target = self.directory.parent / "victim.txt"
        target.write_text("precious")
        self.addCleanup(target.unlink)
        os.symlink(target, self.directory / "a.txt")
        saved = self.sink.save("a.txt", b"attack")
        self.assertNotEqual(saved.name, "a.txt")
        self.assertEqual(target.read_text(), "precious")


if __name__ == "__main__":
    unittest.main()


class DownloadSortingTests(unittest.TestCase):
    """The final test (28 Oct 2026): a song downloaded in the Browser could not be got into Music. A song now lands in
    Home's Music folder, everything else in Downloads; and what Music plays is what the sink sorts by."""

    def test_a_song_goes_to_music_and_anything_else_to_downloads(self):
        import tempfile
        from bluaos import filesystem, sound
        with tempfile.TemporaryDirectory() as home:
            sink = filesystem.DownloadSink(music=Path(home) / "Music", directory=Path(home) / "Downloads")
            self.assertEqual(sink.reserve("02 - A 440.FLAC").parent.name, "Music")
            self.assertEqual(sink.reserve("keep-me.txt").parent.name, "Downloads")
            sink.reserve("01 - Blu test tones.mp3")
            self.assertEqual(sink.reserve("01 - Blu test tones.mp3").name, "01 - Blu test tones (1).mp3")   # never over
        self.assertEqual(filesystem.SONGS, sound.FORMATS)


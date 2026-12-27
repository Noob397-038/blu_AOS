"""The Files web screen, end to end, over a real folder (in a temporary place)."""

import os
import tempfile
import unittest
from pathlib import Path

import qt_support
from app_screen import ScreenTestCase
from bluaos import i18n
from bluaos.bridge import FilesBridge
from bluaos.filesystem import DownloadSink, FileService
from bluaos.stubs.files import StubStorage, sample_home


class FilesScreenTests(ScreenTestCase):
    SCREEN = "files"

    def make_bridge(self):
        self.home = sample_home()
        self.downloads = Path(tempfile.mkdtemp(prefix="bluaos-downloads-"))
        self.storage = StubStorage(self.home)
        self.service = FileService(self.storage, DownloadSink(self.downloads))
        return "files", FilesBridge(self.service, self.keeper, self.prefs)

    def setUp(self):
        super().setUp()
        self.q("setView('list')")             # most of these read the list; the tiles have tests of their own
        qt_support.settle(60)

    def names(self) -> list[str]:
        return self.texts("#list tbody tr .fname")

    def row(self, name: str) -> str:
        return f'#list tr[data-name="{name}"]'

    def go(self, place: str, path: str = "") -> None:
        self.q(f"go({place!r}, {path!r}).then(() => 0)")
        qt_support.settle(120)

    def press(self, name: str, action: str) -> None:
        self.click(f'{self.row(name)} button[data-action="{action}"]')

    def asked(self) -> bool:
        return self.q("document.getElementById('ask').classList.contains('on')")

    def stick(self) -> Path:
        usb = Path(tempfile.mkdtemp(prefix="bluaos-usb-"))
        (usb / "plan.txt").write_text("the plan\n")
        (usb / "run-me.sh").write_text("rm -rf ~\n")
        self.storage.plug_in(usb)
        self.q("watchStorage().then(() => 0)")
        qt_support.settle(150)
        return usb

    # --- local storage ---------------------------------------------------------------------------

    def test_local_storage_is_at_the_top_with_every_drive_numbered(self):
        self.assertEqual(self.text("h-storage"), "Local Storage")
        self.assertEqual(self.texts("#storage .drive .top b"), ["Drive 1", "Drive 2", "Drive 3"])
        self.assertLess(self.q("document.getElementById('storage').getBoundingClientRect().right"),     # at the left
                        self.q("document.getElementById('list').getBoundingClientRect().left"))

    def test_a_drive_shows_its_label_size_free_space_and_file_system_under_whose_it_is(self):
        home = self.q("document.querySelector('#storage .drive[data-number=\"2\"]').textContent")
        for part in ("Drive 2", "Home", "150 GiB free of 200 GiB", "ext4"):
            self.assertIn(part, home)
        self.assertNotIn("Internal", home)                       # a card says whose it is by its group
        self.assertEqual(self.q("document.querySelector('#storage .drive[data-number=\"2\"] .bar div').style.width"), "25%")
        self.assertEqual(self.texts("#storage .group-head"), ["This computer", "Blu AOS disk"])

    def test_the_reserved_area_is_shown_marked_and_cannot_be_opened_or_changed(self):
        card = '#storage .drive[data-kind="reserved"]'
        text = self.q(f"document.querySelector('{card}').textContent")
        self.assertIn("Blu AOS system space", text)
        self.assertIn("Reserved for Blu AOS", text)
        self.assertEqual(self.q(f"document.querySelector('{card}').tagName"), "DIV")                 # not a button: it leads nowhere
        self.assertEqual(self.q(f"document.querySelectorAll('{card} button, {card} input').length"), 0)

    def test_homes_card_opens_home_and_a_locked_drive_is_not_a_button(self):
        self.assertEqual(self.q("[...document.querySelectorAll('#storage button.drive')].map(b => b.dataset.kind)"), ["own"])
        self.go("bin")
        self.click('#storage button.drive[data-kind="own"]')
        self.assertTrue(self.until("document.querySelector('#crumbs button').textContent === 'Home'"))
        locked = '#storage .drive.locked'
        self.assertEqual(self.q(f"document.querySelector('{locked}').tagName"), "DIV")
        text = self.q(f"document.querySelector('{locked}').textContent")
        for part in ("Windows", "BitLocker", "Locked", "Encrypted. Blu AOS can't open it."):
            self.assertIn(part, text)
        self.assertIn("Read-only. Blu AOS never changes these drives.", self.q("document.querySelector('.group-note').textContent"))

    def test_this_computers_drive_opens_from_its_card_and_nothing_on_it_can_be_changed(self):
        windows = Path(tempfile.mkdtemp())
        (windows / "report.txt").write_text("quarterly\n")
        self.storage.this_computers(windows)
        self.q("watchStorage().then(() => 0)")
        qt_support.settle(150)
        self.assertEqual(self.texts("#places button"), ["Home", "Bin"])          # opened from Local Storage only
        card = '#storage button.drive[data-kind="computer"]'
        self.assertEqual(self.q(f"document.querySelector('{card}').getAttribute('aria-description')"), "Read-only")
        self.assertEqual(self.q(f"document.querySelectorAll('{card} .ro').length"), 1)       # the eye: only to be read
        self.click(card)
        self.assertTrue(self.until("document.querySelector('#crumbs button').textContent === 'New Volume'"))
        self.assertFalse(self.q("document.getElementById('ro').hidden"))           # said where the files are
        self.assertEqual(self.text("ro"), "Read-only")
        self.assertEqual(self.q(f"[...document.querySelectorAll('{self.row('report.txt')} button')].map(b => b.dataset.action)"),
                         ["open", "download"])
        self.assertTrue(self.q(f"document.querySelector('{card}').classList.contains('on')"))
        self.q("watchStorage().then(() => 0)")
        qt_support.settle(150)
        self.assertEqual(self.texts("#crumbs button"), ["New Volume"])            # still there: not sent home
        # two of this computer's drives with one name are told apart by their numbers, as on the ASUS
        self.storage.this_computers(windows, device="/dev/nvme0n1p5")
        self.q("watchStorage().then(() => go(place, path)).then(() => 0)")
        qt_support.settle(200)
        self.assertEqual(self.texts("#crumbs button"), ["New Volume (Drive 1)"])
        self.go("home")
        self.assertTrue(self.q("document.getElementById('ro').hidden"))

    def test_there_is_nothing_anywhere_to_partition_or_format_with(self):
        self.stick()
        shown = self.q("document.body.innerText").lower()
        said = " ".join(v["en"].lower() for k, v in i18n.STRINGS.items() if k.startswith(("files.", "settings.")))
        for word in ("partition", "format", "mkfs", "resize", "erase", "wipe", "mount"):
            self.assertNotIn(word, shown, word)
            self.assertNotIn(word, said, word)
        asked = [n for n in dir(FilesBridge) if not n.startswith("_")]
        for word in ("partition", "format", "resize", "mount", "erase"):
            self.assertFalse([n for n in asked if word in n.lower()], word)

    # --- the user's own area ------------------------------------------------------------------------

    def test_the_real_contents_of_the_users_area_are_listed(self):
        self.assertEqual(self.names(), ["Documents", "Pictures", "setup.sh", "todo.md"])
        self.assertEqual(sorted(self.names()), sorted(n for n in os.listdir(self.home) if not n.startswith(".")))

    def test_columns_are_name_size_and_when_it_changed(self):
        self.assertEqual(self.texts("#list thead th")[:3], ["Name", "Size", "Changed"])
        self.assertIn("Folder", self.q(f"document.querySelector('{self.row('Documents')}').textContent"))
        self.assertIn("8 B", self.q(f"document.querySelector('{self.row('todo.md')}').textContent"))

    def test_a_folder_is_gone_into_by_pressing_it_and_come_back_from_by_the_crumbs(self):
        self.click(self.row("Documents"))
        self.assertTrue(self.until("document.querySelectorAll('#crumbs button').length === 2"))
        self.assertEqual(self.names(), ["Reports", "notes.txt"])
        self.click(self.row("Reports"))
        self.assertTrue(self.until("document.querySelectorAll('#crumbs button').length === 3"))
        self.assertEqual(self.texts("#crumbs button"), ["Home", "Documents", "Reports"])
        self.click('#crumbs button[data-path="Documents"]')
        self.assertTrue(self.until("document.querySelectorAll('#crumbs button').length === 2"))
        self.click('#crumbs button[data-path=""]')
        self.assertTrue(self.until("document.querySelectorAll('#crumbs button').length === 1"))
        self.assertEqual(self.names(), ["Documents", "Pictures", "setup.sh", "todo.md"])

    def test_an_empty_folder_says_so_on_purpose(self):
        (self.home / "Empty").mkdir()
        self.go("home", "Empty")
        self.assertEqual(self.q("document.querySelector('#list .empty').textContent"), "This folder is empty")

    def test_a_folder_that_was_deleted_under_us_goes_back_home(self):
        self.go("home", "Documents/Reports")
        import shutil
        shutil.rmtree(self.home / "Documents")
        self.go("home", "Documents/Reports")
        self.assertEqual(self.texts("#crumbs button"), ["Home"])

    # --- open -----------------------------------------------------------------------------------------

    def test_open_shows_a_file_in_a_sandboxed_frame_with_no_script(self):
        self.go("home", "Documents")
        self.press("notes.txt", "open")
        self.assertTrue(self.until("document.getElementById('preview').classList.contains('on')"))
        self.assertEqual(self.q("document.getElementById('frame').getAttribute('sandbox')"), "")
        document = self.q("document.getElementById('frame').srcdoc")
        self.assertIn("default-src 'none'", document)
        self.assertIn("Remember the milk.", document)
        self.assertNotIn("<script", document)

    def test_what_is_in_a_file_is_shown_as_text_never_run(self):
        (self.home / "evil.txt").write_text("<script>document.title='pwned'</script><img src=x onerror=alert(1)>")
        self.go("home")
        self.press("evil.txt", "open")
        self.assertTrue(self.until("document.getElementById('preview').classList.contains('on')"))
        self.assertIn("&lt;script&gt;", self.q("document.getElementById('frame').srcdoc"))
        qt_support.settle(150)
        self.assertEqual(self.q("document.title"), "File Manager")          # nothing in the file ran

    def test_a_script_has_no_open_at_all(self):
        buttons = self.q(f"[...document.querySelectorAll('{self.row('setup.sh')} button')].map(b => b.dataset.action)")
        self.assertEqual(buttons, ["rename", "delete"])

    # --- rename ---------------------------------------------------------------------------------------

    def test_rename_asks_for_the_new_name_and_changes_the_real_file(self):
        self.press("todo.md", "rename")
        self.assertTrue(self.asked())
        self.assertEqual(self.q("document.getElementById('ask-name').value"), "todo.md")
        self.q("document.getElementById('ask-name').value = 'done.md'")
        self.click("#ask-yes")
        self.assertTrue(qt_support.wait_until(lambda: (self.home / "done.md").exists()))
        self.assertFalse((self.home / "todo.md").exists())
        self.assertTrue(self.until("!document.getElementById('ask').classList.contains('on')"))
        self.assertIn("done.md", self.names())

    def test_a_name_that_cannot_be_used_is_said_in_the_dialog_and_nothing_changes(self):
        self.press("todo.md", "rename")
        self.q("document.getElementById('ask-name').value = '../escape.md'")
        self.click("#ask-yes")
        self.assertTrue(self.until("document.getElementById('ask-error').textContent !== ''"))
        self.assertEqual(self.text("ask-error"), "That name can't be used.")
        self.assertTrue(self.asked())
        self.assertTrue((self.home / "todo.md").exists())
        self.q("document.getElementById('ask-name').value = 'setup.sh'")
        self.click("#ask-yes")
        self.assertTrue(self.until("document.getElementById('ask-error').textContent.includes('already there')"))

    def test_cancel_and_escape_change_nothing(self):
        self.press("todo.md", "rename")
        self.click("#ask-no")
        self.assertFalse(self.asked())
        self.press("todo.md", "delete")
        self.q("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}))")
        self.assertFalse(self.asked())
        self.assertTrue((self.home / "todo.md").exists())

    # --- delete, and the bin ----------------------------------------------------------------------------

    def test_delete_asks_first_then_moves_the_real_file_to_the_bin(self):
        self.press("todo.md", "delete")
        self.assertTrue(self.asked())
        self.assertEqual(self.text("ask-title"), "Delete todo.md?")
        self.assertTrue((self.home / "todo.md").exists())                     # nothing yet
        self.click("#ask-yes")
        self.assertTrue(qt_support.wait_until(lambda: not (self.home / "todo.md").exists()))
        self.assertTrue(self.until("!document.querySelector('#list tr[data-name=\"todo.md\"]')"))
        self.assertEqual(self.text("status"), "Moved to the bin.")
        self.click('#places button[data-place="bin"]')
        self.assertTrue(self.until("document.querySelectorAll('#list tr[data-name=\"todo.md\"]').length === 1"))

    def test_from_the_bin_it_can_be_put_back(self):
        self.service.delete("home|todo.md", confirm=True)
        self.go("bin")
        self.press("todo.md", "restore")
        self.assertTrue(qt_support.wait_until(lambda: (self.home / "todo.md").exists()))
        self.assertTrue(self.until("document.querySelector('#list .empty') !== null"))
        self.assertEqual(self.q("document.querySelector('#list .empty').textContent"), "The bin is empty")

    def test_from_the_bin_it_can_be_deleted_for_good_after_being_asked(self):
        self.service.delete("home|todo.md", confirm=True)
        self.go("bin")
        self.press("todo.md", "delete")
        self.assertEqual(self.text("ask-title"), "Delete todo.md for good?")
        self.assertEqual(self.text("ask-body"), "This can't be undone.")
        self.click("#ask-yes")
        self.assertTrue(qt_support.wait_until(lambda: self.service.list("bin")["entries"] == []))

    def test_emptying_the_bin_asks_first(self):
        self.assertTrue(self.q("document.getElementById('empty-bin').hidden"))       # not offered outside the bin
        self.service.delete("home|todo.md", confirm=True)
        self.service.delete("home|Pictures", confirm=True)
        self.go("bin")
        self.assertFalse(self.q("document.getElementById('empty-bin').hidden"))
        self.click("#empty-bin")
        self.assertEqual(self.text("ask-title"), "Empty the bin?")
        self.assertEqual(len(self.service.list("bin")["entries"]), 2)
        self.click("#ask-yes")
        self.assertTrue(qt_support.wait_until(lambda: self.service.list("bin")["entries"] == []))

    # --- external drives ---------------------------------------------------------------------------------

    def test_a_drive_plugged_in_appears_by_itself_as_a_drive_and_as_a_place(self):
        self.assertEqual(self.texts("#places button"), ["Home", "Bin"])
        self.stick()
        self.assertEqual(self.texts("#places button"), ["Home", "USB STICK", "Bin"])
        card = '#storage .drive[data-kind="usb"]'
        for part in ("Drive 4", "USB STICK", "8 GiB free of 16 GiB"):
            self.assertIn(part, self.q(f"document.querySelector('{card}').textContent"))
        self.assertEqual(self.q(f"document.querySelectorAll('{card} .ro').length"), 0)   # a drive plugged in may be written
        self.assertEqual(self.texts("#storage .group-head"), ["This computer", "Blu AOS disk", "USB drives"])
        self.assertEqual(self.text("status"), "A drive was connected.")
        self.assertEqual(self.names(), ["Documents", "Pictures", "setup.sh", "todo.md"])      # and nothing on it was opened

    def test_its_card_opens_it_and_what_is_on_it_may_be_renamed_and_deleted_but_never_run(self):
        self.stick()
        self.click('#storage button.drive[data-kind="usb"]')
        self.assertTrue(self.until("document.querySelector('#crumbs button').textContent === 'USB STICK'"))
        self.assertEqual(self.names(), ["plan.txt", "run-me.sh"])
        self.assertTrue(self.q("document.getElementById('ro').hidden"))
        actions = lambda name: self.q(f"[...document.querySelectorAll('{self.row(name)} button')].map(b => b.dataset.action)")   # noqa: E731
        self.assertEqual(actions("plan.txt"), ["open", "download", "rename", "delete"])
        self.assertEqual(actions("run-me.sh"), ["download", "rename", "delete"])     # never opened, never run

    def test_download_copies_a_file_off_the_drive_and_says_where(self):
        self.stick()
        self.go("drive:/dev/sdb1")
        self.press("plan.txt", "download")
        self.assertTrue(qt_support.wait_until(lambda: (self.downloads / "plan.txt").exists()))
        self.assertTrue(self.until("document.getElementById('status').textContent.includes('plan.txt')"))
        self.assertEqual((self.downloads / "plan.txt").read_text(), "the plan\n")

    def test_pulled_out_it_disappears_and_the_screen_goes_home(self):
        self.stick()
        self.go("drive:/dev/sdb1")
        self.storage.pull_out()
        self.q("watchStorage().then(() => 0)")
        qt_support.settle(200)
        self.assertEqual(self.texts("#places button"), ["Home", "Bin"])
        self.assertEqual(self.texts("#crumbs button"), ["Home"])
        self.assertEqual(self.text("status"), "A drive was removed.")
        self.assertEqual(self.q("document.querySelectorAll('#storage .drive[data-kind=\"usb\"]').length"), 0)

    def test_the_screen_notices_a_drive_without_being_told(self):
        usb = Path(tempfile.mkdtemp())
        self.storage.plug_in(usb, label="CAMERA")
        self.assertTrue(qt_support.wait_until(lambda: "CAMERA" in self.texts("#places button"), 6000))

    # --- language ----------------------------------------------------------------------------------------

    def test_bangla(self):
        self.prefs.set_language("bn")
        self.assertTrue(self.until(f"document.getElementById('h-storage').textContent === {i18n.tr('files.storage', 'bn')!r}"))
        self.assertEqual(self.texts("#storage .drive .top b")[0], i18n.tr("files.drive", "bn").replace("{n}", "১"))
        self.assertEqual(self.texts("#places button")[0], i18n.tr("files.place.home", "bn"))


class DevelopmentCopyTests(ScreenTestCase):
    """On a machine where Blu AOS is not installed in its reserved area, that is said, not hidden."""
    SCREEN = "files"

    def make_bridge(self):
        from bluaos.filesystem import Volume
        storage = StubStorage(sample_home(), [Volume("/dev/sda1", "System", "ext4", 10 ** 11, 5 * 10 ** 10, "own", "/", role="system")])
        return "files", FilesBridge(FileService(storage, DownloadSink(tempfile.mkdtemp())), self.keeper, self.prefs)

    def test_the_reserved_space_is_named_with_why_it_is_not_there(self):
        card = self.q("document.querySelector('#storage .drive[data-kind=\"reserved-absent\"]').textContent")
        self.assertIn("Blu AOS system space", card)
        self.assertIn("64 GiB", card)
        self.assertIn("development copy", card)


class FilesTilesTests(ScreenTestCase):
    """The design's tiles and properties panel (the list view is the class above)."""

    SCREEN = "files"
    make_bridge = FilesScreenTests.make_bridge

    def setUp(self):
        super().setUp()
        self.q("setView('grid')")
        qt_support.settle(60)

    def tiles(self) -> list[str]:
        return self.texts("#list .tile .fname")

    def tile(self, name: str) -> str:
        return f'#list .tile[data-name="{name}"]'

    def test_the_folder_is_shown_as_tiles_with_what_each_one_is(self):
        self.assertEqual(self.tiles(), ["Documents", "Pictures", "setup.sh", "todo.md"])
        self.assertEqual(self.texts(f'{self.tile("Documents")} .sub'), ["Folder"])
        self.assertTrue(self.texts(f'{self.tile("todo.md")} .sub')[0].startswith("Document · "))

    def test_choosing_a_tile_shows_its_properties_and_what_can_be_done_with_it(self):
        self.assertEqual(self.texts("#chosen .name"), ["Home"])                         # nothing chosen: the folder
        self.click(self.tile("todo.md"))
        self.assertTrue(self.q(f"document.querySelector('{self.tile('todo.md')}').classList.contains('selected')"))
        facts = dict(zip(self.texts("#chosen .fact span"), self.texts("#chosen .fact b")))
        self.assertEqual((facts["Type"], facts["Location"]), ("Document", "Home"))
        actions = self.q("[...document.querySelectorAll('#chosen .moves button')].map(b => b.dataset.action)")
        self.assertEqual(actions, ["open", "rename", "delete"])

    def test_a_folder_opens_on_a_double_click_and_up_goes_back(self):
        self.q(f"document.querySelector('{self.tile('Documents')}').dispatchEvent(new MouseEvent('dblclick', {{bubbles: true}}))")
        self.assertTrue(self.until("document.querySelector('#crumbs button:last-of-type').textContent === 'Documents'"))
        self.assertFalse(self.q("document.getElementById('up').disabled"))
        self.click("#up")
        self.assertTrue(self.until("document.getElementById('up').disabled"))

    def test_search_narrows_what_is_shown(self):
        self.q("(() => { const f = document.getElementById('find'); f.value = 'set'; f.dispatchEvent(new Event('input')); })()")
        self.assertEqual(self.tiles(), ["setup.sh"])
        self.q("(() => { const f = document.getElementById('find'); f.value = 'zzz'; f.dispatchEvent(new Event('input')); })()")
        self.assertEqual(self.q("document.querySelector('#list .empty').textContent"), i18n.tr("files.empty.find", "en"))

    def test_the_view_button_goes_between_tiles_and_the_list(self):
        self.click("#view")
        self.assertTrue(self.until("document.querySelector('#list table') !== null"))
        self.click("#view")
        self.assertTrue(self.until("document.querySelector('#list .tiles') !== null"))


if __name__ == "__main__":
    unittest.main()

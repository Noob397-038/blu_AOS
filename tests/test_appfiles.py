"""An app's files (bluaos/appfiles.py): a path the app names is found only where the app can reach it (never through a
link out); a document's text is read for Blu (Blu never opens the app's folders); a file picked with `write: true`
gets what the app saved over its copy, and one picked to read never does."""

import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

from bluaos import appfiles
from bluaos.appfiles import FileRefused, Picks, host_path, text_of


def office(path: Path, members: dict) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name, body in members.items():
            archive.writestr(name, body)
    return path


W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
S = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'


class AppFilesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bluaos-appfiles-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "home"
        for place in ("Documents", "Pictures"):
            (self.home / place).mkdir(parents=True)
        self.data, self.picked = self.tmp / "data", self.tmp / "picked"
        self.data.mkdir()
        self.picked.mkdir()

    def test_a_path_is_found_only_where_the_app_can_reach_it(self):
        (self.home / "Documents" / "plan.txt").write_text("plan")
        (self.data / "notes.txt").write_text("notes")
        (self.home / "secret.txt").write_text("not the app's")
        os.symlink(self.home / "secret.txt", self.data / "out.txt")              # a link out of its own folder
        access = {"files.read:Documents"}
        find = lambda p: host_path(p, self.picked, self.data, self.home, access)  # noqa: E731
        self.assertEqual(find("/files/Documents/plan.txt"), (self.home / "Documents/plan.txt").resolve())
        self.assertEqual(find("/home/app/notes.txt"), (self.data / "notes.txt").resolve())
        for refused in ("/home/app/out.txt", "/files/Pictures/x.png", "/files/Documents/../secret.txt",
                        "relative.txt", "/etc/passwd", "/picked/1/none.txt"):
            with self.assertRaises(FileRefused, msg=refused):
                find(refused)

    def test_documents_are_read_as_text(self):
        docx = office(self.tmp / "a.docx", {"word/document.xml":
                      f'<w:document {W}><w:body><w:p><w:r><w:t>Sales rose </w:t></w:r><w:r><w:t>12%</w:t></w:r></w:p>'
                      '<w:p><w:r><w:t>বিক্রি বেড়েছে</w:t></w:r></w:p></w:body></w:document>'})
        self.assertEqual(text_of(docx), "Sales rose 12%\nবিক্রি বেড়েছে")
        xlsx = office(self.tmp / "b.xlsx", {
            "xl/sharedStrings.xml": f'<sst {S}><si><t>Month</t></si><si><t>Total</t></si><si><t>October</t></si></sst>',
            "xl/worksheets/sheet1.xml": f'<worksheet {S}><sheetData><row><c t="s"><v>0</v></c><c t="s"><v>1</v></c></row>'
                                        '<row><c t="s"><v>2</v></c><c><v>120</v></c></row></sheetData></worksheet>'})
        self.assertEqual(text_of(xlsx), "# Sheet 1\nMonth\tTotal\nOctober\t120")
        odt = office(self.tmp / "c.odt", {"content.xml":
                     '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
                     'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"><office:body><office:text>'
                     '<text:h>Plan</text:h><text:p>Ship on <text:span>Sunday</text:span></text:p>'
                     '</office:text></office:body></office:document-content>'})
        self.assertEqual(text_of(odt), "Plan\nShip on Sunday")
        (self.tmp / "d.csv").write_text("a,b\n1,2\n")
        self.assertEqual(text_of(self.tmp / "d.csv"), "a,b\n1,2\n")

    def test_what_is_not_read_says_so(self):
        (self.tmp / "e.bin").write_bytes(b"\x00\x01")
        with self.assertRaises(FileRefused) as refused:
            text_of(self.tmp / "e.bin")
        self.assertEqual(refused.exception.code, "unreadable")
        (self.tmp / "f.docx").write_bytes(b"not a zip")
        with self.assertRaises(FileRefused):
            text_of(self.tmp / "f.docx")
        bomb = office(self.tmp / "g.docx", {"word/document.xml": "x" * (appfiles.MEMBER_MOST + 1)})
        with self.assertRaises(FileRefused) as refused:
            text_of(bomb)
        self.assertEqual(refused.exception.code, "too-big")

    def test_a_file_picked_to_write_gets_what_the_app_saved_and_one_to_read_never_does(self):
        mine, other = self.home / "Documents" / "report.docx", self.home / "Documents" / "read.txt"
        mine.write_bytes(b"first")
        other.write_text("as it was")
        picks = Picks(self.picked)
        self.assertEqual(picks.add(mine, write=True), "/picked/1/report.docx")
        self.assertEqual(picks.add(other, write=False), "/picked/2/read.txt")
        self.assertEqual(picks.sync(), [])                                   # nothing saved yet
        saved = self.picked / "1" / "report.docx"
        saved.write_bytes(b"what the app saved")
        os.utime(saved, ns=(1, 1))
        self.assertEqual(picks.sync(), [mine])
        self.assertEqual(mine.read_bytes(), b"what the app saved")
        os.chmod(self.picked / "2" / "read.txt", 0o600)
        (self.picked / "2" / "read.txt").write_text("changed by the app")
        picks.end()
        self.assertEqual(other.read_text(), "as it was")
        self.assertFalse(self.picked.exists())
        self.assertEqual(sorted(p.name for p in (self.home / "Documents").iterdir()), ["read.txt", "report.docx"])



class PickerTests(unittest.TestCase):
    """The picker the person sees: in their Home, the kinds asked for; nothing outside Home is handed over."""

    def setUp(self):
        import qt_support  # noqa: F401
        self.tmp = Path(tempfile.mkdtemp(prefix="bluaos-picker-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        (self.tmp / "home/Documents").mkdir(parents=True)
        (self.tmp / "home/Documents/report.docx").write_bytes(b"x")
        (self.tmp / "outside.docx").write_bytes(b"x")

    def choose(self, path):
        from PyQt6.QtCore import QTimer
        from bluaos.shell.apppicker import AppFilePicker
        picker = AppFilePicker(lambda: "en", home=self.tmp / "home")
        seen = {}

        def answer():
            dialog = picker.dialog
            seen.update(title=dialog.windowTitle(), folder=dialog.directory().absolutePath(),
                        filters=dialog.nameFilters())
            from PyQt6.QtWidgets import QLineEdit
            dialog.findChild(QLineEdit, "fileNameEdit").setText(str(path))       # as the person would type it
            dialog.accept()
            if dialog.isVisible():
                dialog.reject()                                                # never left waiting
        QTimer.singleShot(100, answer)
        return picker.pick("Blu Docs", "The report to edit", ["docx"], True), seen

    def test_it_opens_in_documents_with_the_kinds_asked_and_gives_the_file_chosen(self):
        chosen, seen = self.choose(self.tmp / "home/Documents/report.docx")
        self.assertEqual(chosen, (self.tmp / "home/Documents/report.docx").resolve())
        self.assertEqual(seen["title"], "Blu Docs asks for a file: The report to edit")
        self.assertEqual(Path(seen["folder"]), self.tmp / "home/Documents")
        self.assertEqual(seen["filters"], ["Files it can open: docx (*.docx)"])

    def test_a_file_outside_home_is_never_handed_over(self):
        chosen, _ = self.choose(self.tmp / "outside.docx")
        self.assertIsNone(chosen)


if __name__ == "__main__":
    unittest.main()

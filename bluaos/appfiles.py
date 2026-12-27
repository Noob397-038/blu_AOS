"""An app's files, as Blu AOS handles them for it (docs/contract/APP-SDK.md, "pick" and "Asking Blu for work").

    Picks          what the person handed an app through the picker: a copy in its /picked/<n>/, and, when the app
                   asked with `write: true`, what the app saves there written back over the person's own file
    host_path()    a path the app names (/picked/…, /home/app/…, /files/<place>/…) as the file outside, only where
                   the app can reach it itself, and never through a link out of it
    text_of()      a file's text, for Blu: Blu never opens the app's folders; Blu AOS reads the file and hands Blu its
                   text (plain text, .docx, .xlsx, .pptx, OpenDocument; .pdf where pdftotext is there)
"""

import os
import re
import shutil
import subprocess
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

FILE_MOST = 100 << 20             # a file handed to Blu: at most 100 MiB (the contract)
TEXT_MOST = 200_000               # its text: at most this many characters
MEMBER_MOST = 64 << 20            # one part inside a .docx/.xlsx/...: at most this much once unpacked
PLAIN = {".txt", ".md", ".csv", ".tsv", ".json", ".xml", ".html", ".htm", ".log", ".yaml", ".yml", ".ini", ".srt"}


class FileRefused(Exception):
    """`code` is the contract's: not-granted, too-big, unreadable."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail


# --- where a path the app names is ----------------------------------------------------------------------------------

def _inside(path: Path, folder: Path) -> Path | None:
    """`path` resolved (links followed), when it is still in `folder`."""
    try:
        real, root = path.resolve(strict=True), folder.resolve(strict=True)
    except OSError:
        return None
    return real if real == root or root in real.parents else None


def host_path(inside: str, picked: Path | None, data: Path, home: Path, access: set) -> Path:
    """The file outside for a path the app named: one of its picks, its own data, or a place of the person's it was
    given (files.read:<place> / files.write:<place>)."""
    text = str(inside or "")
    if not text.startswith("/") or "\x00" in text:
        raise FileRefused("not-granted", "not a path in the sandbox")
    parts = Path(text).parts
    found = None
    if parts[1:2] == ("picked",) and picked is not None:
        found = _inside(picked.joinpath(*parts[2:]), picked)
    elif parts[1:3] == ("home", "app"):
        found = _inside(data.joinpath(*parts[3:]), data)
    elif parts[1:2] == ("files",) and len(parts) > 3:
        place = parts[2]
        if f"files.read:{place}" in access or f"files.write:{place}" in access:
            found = _inside(home.joinpath(place, *parts[3:]), home / place)
    if found is None or not found.is_file():
        raise FileRefused("not-granted", "not a file the app can reach")
    return found


# --- a file's text ------------------------------------------------------------------------------------------------

def _member(archive: zipfile.ZipFile, name: str) -> bytes:
    info = archive.getinfo(name)
    if info.file_size > MEMBER_MOST:
        raise FileRefused("too-big", f"{name} unpacks to {info.file_size} bytes")
    return archive.read(info)


def _local(node) -> str:
    return node.tag.rsplit("}", 1)[-1] if isinstance(node.tag, str) else ""


def _words(xml: bytes, paragraphs: set, runs: set | None = None) -> list[str]:
    """The text of every paragraph element (by local name): its `runs` elements' text joined, or all its text."""
    out = []
    for node in ElementTree.fromstring(xml).iter():
        if _local(node) not in paragraphs:
            continue
        if runs is None:
            line = "".join(node.itertext())
        else:
            line = "".join("\t" if _local(t) == "tab" else (t.text or "") for t in node.iter() if _local(t) in runs)
        if line.strip():
            out.append(line)
    return out


def _xlsx(archive: zipfile.ZipFile) -> str:
    shared = []
    if "xl/sharedStrings.xml" in archive.namelist():
        root = ElementTree.fromstring(_member(archive, "xl/sharedStrings.xml"))
        for item in root:
            shared.append("".join(t.text or "" for t in item.iter() if t.tag.rsplit("}", 1)[-1] == "t"))
    sheets = sorted((n for n in archive.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
                    key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)))
    out = []
    for number, name in enumerate(sheets, 1):
        out.append(f"# Sheet {number}")
        root = ElementTree.fromstring(_member(archive, name))
        for row in (n for n in root.iter() if n.tag.rsplit("}", 1)[-1] == "row"):
            cells = []
            for cell in (c for c in row if c.tag.rsplit("}", 1)[-1] == "c"):
                kind = cell.get("t")
                value = next((v.text or "" for v in cell if v.tag.rsplit("}", 1)[-1] == "v"), "")
                if kind == "s" and value.isdigit() and int(value) < len(shared):
                    value = shared[int(value)]
                elif kind == "inlineStr":
                    value = "".join(t.text or "" for t in cell.iter() if t.tag.rsplit("}", 1)[-1] == "t")
                cells.append(value)
            if any(c.strip() for c in cells):
                out.append("\t".join(cells))
    return "\n".join(out)


def _office(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            suffix = path.suffix.lower()
            if suffix == ".docx":
                return "\n".join(_words(_member(archive, "word/document.xml"), {"p"}, {"t", "tab"}))
            if suffix == ".xlsx":
                return _xlsx(archive)
            if suffix == ".pptx":
                slides = sorted((n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                                key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)))
                return "\n\n".join(f"# Slide {i}\n" + "\n".join(_words(_member(archive, n), {"p"}, {"t"}))
                                   for i, n in enumerate(slides, 1))
            return "\n".join(_words(_member(archive, "content.xml"), {"p", "h"}))      # OpenDocument
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as error:
        raise FileRefused("unreadable", str(error)[:120]) from None


def text_of(path: Path) -> str:
    """The file's text, at most TEXT_MOST characters. FileRefused("unreadable") for a kind Blu AOS cannot read."""
    path = Path(path)
    if path.stat().st_size > FILE_MOST:
        raise FileRefused("too-big", f"{path.stat().st_size} bytes")
    suffix = path.suffix.lower()
    if suffix in PLAIN:
        with open(path, "rb") as source:
            text = source.read(TEXT_MOST * 4).decode("utf-8", errors="replace")
    elif suffix in (".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp"):
        text = _office(path)
    elif suffix == ".pdf" and shutil.which("pdftotext"):
        done = subprocess.run(["pdftotext", "-q", "-enc", "UTF-8", str(path), "-"], capture_output=True, timeout=120)
        if done.returncode != 0:
            raise FileRefused("unreadable", "pdftotext could not read it")
        text = done.stdout.decode("utf-8", errors="replace")
    else:
        raise FileRefused("unreadable", f"Blu AOS does not read {suffix or 'files without an ending'} for Blu")
    return text[:TEXT_MOST]


# --- what the person picked for an app ------------------------------------------------------------------------------

@dataclass
class Pick:
    source: Path                  # the person's own file
    copy: Path                    # the app's copy, in its /picked/<n>/
    write: bool                   # the app may save over it
    seen: tuple[int, int]         # the copy's (mtime_ns, size) when last in step with the source


def _stamp(path: Path) -> tuple[int, int]:
    info = path.stat()
    return info.st_mtime_ns, info.st_size


class Picks:
    """One running app's picks. `folder` is what the sandbox has as /picked."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.picks: list[Pick] = []

    def add(self, source: Path, write: bool) -> str:
        """A copy of the person's file in /picked/<n>/<its name>; the path the app sees."""
        source = Path(source)
        number = len(self.picks) + 1
        place = self.folder / str(number)
        place.mkdir(parents=True, exist_ok=True)
        copy = place / source.name
        shutil.copyfile(source, copy)
        os.chmod(copy, 0o600 if write else 0o400)
        self.picks.append(Pick(source, copy, write, _stamp(copy)))
        return f"/picked/{number}/{source.name}"

    def sync(self) -> list[Path]:
        """What the app saved over a file it may write, written back over the person's file (as one step: a new file
        beside it, then renamed over it). The files written back."""
        done = []
        for pick in self.picks:
            if not pick.write:
                continue
            try:
                stamp = _stamp(pick.copy)
            except OSError:
                continue                          # the app took its copy away: the person's file stays as it was
            if stamp == pick.seen:
                continue
            temp = pick.source.with_name(f".{pick.source.name}.bluaos-{os.getpid()}")
            try:
                shutil.copyfile(pick.copy, temp)
                shutil.copymode(pick.source, temp)
                os.replace(temp, pick.source)
            except OSError:
                temp.unlink(missing_ok=True)
                continue
            pick.seen = stamp
            done.append(pick.source)
        return done

    def end(self) -> None:
        """The app has ended: the last of what it saved goes back, and its copies go."""
        self.sync()
        shutil.rmtree(self.folder, ignore_errors=True)
        self.picks = []

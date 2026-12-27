"""Files: the machine's real storage, what may be done in it, and the rules that decide.

There are three kinds of place:

    home        the user's own area (their home folder): browse, open, rename, delete
    drive       a drive's partition, by what it is (`Volume.kind`):
                  own       on the disk Blu AOS runs from (the portable SSD's BLU_VERSION and BLU_FILES): writable
                  usb       a drive plugged in: writable (an internal build's choice: the pre-release checklist)
                  computer  this computer's own drive (its Windows partitions, say): read-only, always
                browse and open; copy off it (download); rename and delete where it may be written
    bin         what was deleted: put it back, or delete it for good

and, above them, Local Storage: the drives and partitions that hold a person's files, with label, size, free space
and file system (bluaos/system/storage.py decides which: a computer's own system partitions are not listed), and the
area reserved for Blu AOS on a machine that has one, which is shown and can be neither opened nor changed.

Where things are is a `StorageSource` (bluaos/system/storage.py is the real one). All policy is here
in `FileService`, so replacing the storage cannot loosen it:

  * confinement: every id is a place and a path inside it. The path is resolved, links and all, and
    refused unless it ends up inside that place. Anything hidden (a name beginning with a dot:
    keys, settings, the bin's own folder; and a drive's own lost+found, its file system's repair
    folder) does not exist as far as Files is concerned, and neither does anything inside Blu AOS's
    reserved area, however it is reached.
  * writes: rename and delete, in the user's own area and on a drive that may be written. Never on this
    computer's own drives (the kernel holds them read-only anyway), never in the reserved area. There is no way
    to write file contents at all.
  * delete moves to the bin, and asks first; only from the bin is something deleted for good.
  * preview: only allowlisted formats, checked by extension *and* contents, and handed to the page
    as inert data to be shown in a sandbox. Nothing is opened by the system or executed.
  * download: a copy off a drive into the downloads folder (see DownloadSink).
  * there is no formatting, partitioning or mounting to be asked for here: none exists.
"""

import base64
import os
import re
import shutil
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol
from urllib.parse import quote, unquote

from bluaos import reserved

HOME = "home"
BIN = "bin"
PREVIEW_TEXT_LIMIT = 256 * 1024
PREVIEW_IMAGE_LIMIT = 4 * 1024 * 1024
DOWNLOAD_LIMIT = 512 * 1024 * 1024
NAME_LIMIT = 255                # bytes, as the file systems count

TEXT_FORMATS = frozenset({"txt", "md", "csv", "json", "log"})
# SVG, HTML and PDF are deliberately absent: they can carry script or need a full renderer.
IMAGE_FORMATS = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
}
# In the order Local Storage shows them: this computer's own first (Places lists Blu AOS's own and those plugged in).
VOLUME_KINDS = ("computer", "own", "reserved", "usb")
# Windows' own folders on a drive, which Windows does not show either.
WINDOWS_OWN = frozenset({"$recycle.bin", "system volume information"})


def hidden(name: str) -> bool:
    """Not the person's to see: a dot-name, the file system's own lost+found, Windows' own folders on a drive."""
    return name.startswith(".") or name == "lost+found" or name.casefold() in WINDOWS_OWN


@dataclass(frozen=True)
class Volume:
    """One drive or partition of the machine, as Local Storage shows it."""
    id: str                     # the device ("/dev/sda2"): what it is, not where it is mounted
    label: str                  # its own label, or what it is for ("System", "Home"); may be empty
    filesystem: str             # "ext4", "vfat", ...; empty if it has none
    size: int                   # bytes
    free: int | None            # bytes, when it is mounted; None when it cannot be told
    kind: str = "computer"      # one of VOLUME_KINDS
    mount: str = ""             # where it is mounted, if it is
    read_only: bool = False
    role: str = ""              # "home": the person's own area (Files' Home); "system": the system itself
    locked: bool = False        # encrypted with a key Blu AOS does not have (BitLocker): shown, never opened
    portable: bool = False      # on Blu AOS's own disk, plugged in (the portable SSD it runs from)


class StorageSource(Protocol):
    """What the machine implements: its drives, and where the user's own area is."""

    def volumes(self) -> list[Volume]: ...
    def home(self) -> Path: ...


# What Music plays (bluaos/sound.py's FORMATS: a test keeps the two the same).
SONGS = ("mp3", "m4a", "aac", "flac", "wav", "ogg", "oga", "opus")


class DownloadSink:
    """Where downloads are copied to. The sink picks the name and never overwrites.
    Files and the Browser both save through it, so a download lands in the same place: a song in Home's Music
    folder, where Music finds it (File Manager has no way to move a file there: the final test, 28 Oct 2026),
    everything else in Downloads."""

    def __init__(self, directory: str | os.PathLike | None = None, music: str | os.PathLike | None = None):
        self.directory = Path(directory) if directory else Path(
            os.environ.get("BLUAOS_DOWNLOADS_DIR") or Path.home() / "Downloads"
        )
        self.music = Path(music) if music else (None if directory else self.directory.parent / "Music")

    @staticmethod
    def safe_name(name: str) -> str:
        base = re.split(r"[\\/]", name)[-1]
        base = re.sub(r"[\x00-\x1f]", "", base).strip().lstrip(".")
        return base or "download"

    def reserve(self, name: str) -> Path:
        """Claim a free file name in the downloads folder (a song's in the Music folder) and return its path. The
        file exists (empty, mode 0600) from this moment, so no one else can be handed the same name."""
        stem, dot, ext = self.safe_name(name).rpartition(".")
        if not dot:
            stem, ext = ext, ""
        folder = self.music if self.music is not None and ext.lower() in SONGS else self.directory
        folder.mkdir(parents=True, exist_ok=True)
        for n in range(0, 1000):
            candidate = folder / ((f"{stem} ({n})" if n else stem) + (f".{ext}" if ext else ""))
            try:  # exclusive create: never overwrites, never follows a planted symlink
                fd = os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
            except FileExistsError:
                continue
            os.close(fd)
            return candidate
        raise OSError("no free file name")

    def save(self, name: str, data: bytes) -> Path:
        path = self.reserve(name)
        with open(path, "wb") as handle:
            handle.write(data)
        return path


def extension(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def previewable(name: str) -> bool:
    ext = extension(name)
    return ext in TEXT_FORMATS or ext in IMAGE_FORMATS


def _looks_like(ext: str, data: bytes) -> bool:
    """Does the content match what the extension claims? (An image that isn't one is refused.)"""
    if ext == "png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in ("jpg", "jpeg"):
        return data.startswith(b"\xff\xd8\xff")
    if ext == "gif":
        return data.startswith((b"GIF87a", b"GIF89a"))
    if ext == "webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


class FileService:
    def __init__(self, storage: StorageSource, sink: DownloadSink | None = None, trash: Path | None = None):
        self._storage = storage
        self._sink = sink or DownloadSink()
        self._trash = trash                # where the bin is; by default the usual place under the user's area

    # --- places ---------------------------------------------------------------------------------------

    def _bin(self) -> Path:
        return self._trash or self._storage.home() / ".local" / "share" / "Trash"

    @staticmethod
    def _opens(volume: Volume) -> bool:
        """A drive that can be looked in: mounted, not the system or Home (Home is a place of its own), not locked."""
        return volume.kind in ("own", "usb", "computer") and bool(volume.mount) and not volume.role and not volume.locked

    def _drives(self) -> list[Volume]:
        return [v for v in self._storage.volumes() if self._opens(v)]

    def _roots(self) -> dict[str, Path]:
        """Every place that can be looked in, and the folder it is."""
        roots = {HOME: self._storage.home(), BIN: self._bin() / "files"}
        for volume in self._drives():
            roots[f"drive:{volume.id}"] = Path(volume.mount)
        return roots

    def volumes(self) -> list[dict]:
        """Local Storage: every drive and partition shown, numbered as they are found."""
        rows = []
        shown = sorted(self._storage.volumes(), key=lambda v: (
            VOLUME_KINDS.index(v.kind) if v.kind in VOLUME_KINDS else len(VOLUME_KINDS), v.locked, v.role != "home"))
        for number, volume in enumerate(shown, start=1):
            row = asdict(volume)
            place = HOME if volume.role == "home" else f"drive:{volume.id}" if self._opens(volume) else ""
            row.update(number=number, place=place, read_only=volume.read_only or volume.kind in ("computer", "reserved"),
                       used=None if volume.free is None else max(volume.size - volume.free, 0))
            row.pop("mount")               # where it is mounted is the machine's business, not the page's
            rows.append(row)
        return rows

    def places(self) -> list[dict]:
        """Home, the drives of Blu AOS's own disk and those plugged in, and the bin. This computer's own drives are
        opened from Local Storage."""
        places = [{"id": HOME, "kind": "home", "drive": "", "name": "", "read_only": False}]
        for volume in self._drives():
            if volume.kind != "computer":
                places.append({"id": f"drive:{volume.id}", "kind": "drive", "drive": volume.kind, "name": volume.label,
                               "read_only": volume.read_only})
        places.append({"id": BIN, "kind": "bin", "drive": "", "name": "", "read_only": False})
        return places

    def _writable(self, place: str) -> bool:
        """The user's own area; and a drive that may be written: one plugged in, or the portable SSD's own parts. This
        computer's own drives never are, whatever the storage says."""
        if place == HOME:
            return True
        return place.startswith("drive:") and any(f"drive:{v.id}" == place and not v.read_only and v.kind != "computer"
                                                  for v in self._drives())

    def meta(self) -> dict:
        return {"volumes": self.volumes(), "places": self.places(), "reserved": reserved.state()}

    # --- finding things, and refusing to find them ----------------------------------------------------------

    @staticmethod
    def _id(place: str, relative: str) -> str:
        return f"{place}|{quote(relative)}"

    def _resolve(self, ident: str) -> tuple[str, str, Path] | None:
        """(place, path within it, the real file) for an id; None for anything that may not be reached:
        outside its place, hidden, in the reserved area, or simply not there."""
        place, bar, encoded = ident.partition("|")
        root = self._roots().get(place)
        if root is None or (not bar and encoded):
            return None
        relative = unquote(encoded)
        parts = [part for part in relative.split("/") if part]
        if any(part in (".", "..") or hidden(part) or "\x00" in part for part in parts):
            return None
        try:
            base = root.resolve()
            real = base.joinpath(*parts).resolve(strict=True)
        except (OSError, ValueError):
            return None
        if real != base and base not in real.parents:
            return None                    # a link out of its place leads nowhere
        if reserved.inside(real):
            return None
        return place, "/".join(parts), real

    def _is_place(self, ident: str) -> bool:
        """Whether the id names a whole place (the user's area, the bin, a drive) and not something in one."""
        place, _bar, encoded = ident.partition("|")
        return place in self._roots() and not unquote(encoded).strip("/")

    def _row(self, place: str, relative: str, real: Path, writable: bool | None = None) -> dict | None:
        try:
            info = real.stat()
        except OSError:
            return None
        folder = real.is_dir()
        writable = self._writable(place) if writable is None else writable
        return {
            "id": self._id(place, relative), "name": real.name if relative else "", "kind": "folder" if folder else "file",
            "size": None if folder else info.st_size,
            "modified": datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat(),
            "previewable": not folder and previewable(real.name),
            "can_rename": writable, "can_delete": writable or place == BIN,
            "can_download": not folder and place.startswith("drive:"),
            "can_restore": place == BIN and "/" not in relative,
            # the bin is in the user's area: what is deleted on a drive is deleted for good
            "for_good": place == BIN or (writable and place.startswith("drive:")),
        }

    def list(self, place: str = HOME, path: str = "") -> dict:
        """What is in a folder: folders first, then files, by name."""
        found = self._resolve(self._id(place, path))
        if found is None or not found[2].is_dir():
            if place in (HOME, BIN) and not path:      # the user's area, or the bin, not made yet: empty, not an error
                return {"ok": True, "place": place, "path": "", "crumbs": [], "entries": []}
            return _fail("not_found")
        place, relative, real = found
        writable = self._writable(place)
        entries = []
        try:
            names = sorted(os.listdir(real), key=str.casefold)
        except OSError:
            return _fail("unreadable")
        for name in names:
            if hidden(name):
                continue
            child = self._resolve(self._id(place, f"{relative}/{name}" if relative else name))
            if child is None:
                continue                   # a link that leads out, or something that went as we looked
            row = self._row(*child, writable=writable)
            if row is not None:
                row["name"] = name         # as it is called here (a link may point at another name)
                entries.append(row)
        entries.sort(key=lambda e: (e["kind"] != "folder", e["name"].casefold()))
        parts = [part for part in relative.split("/") if part]
        crumbs = [{"name": part, "path": "/".join(parts[:index + 1])} for index, part in enumerate(parts)]
        return {"ok": True, "place": place, "path": relative, "crumbs": crumbs, "entries": entries}

    # --- looking at a file ------------------------------------------------------------------------------------

    def preview(self, file_id: str) -> dict:
        found = self._resolve(file_id)
        if found is None or not found[2].is_file():
            return _fail("not_found")
        real = found[2]
        name = real.name
        ext = extension(name)
        if not previewable(name):
            return _fail("not_previewable")
        limit = PREVIEW_TEXT_LIMIT if ext in TEXT_FORMATS else PREVIEW_IMAGE_LIMIT
        try:
            if ext in IMAGE_FORMATS and real.stat().st_size > limit:
                return _fail("too_large")
            with open(real, "rb") as handle:
                data = handle.read(limit + 1)
        except (FileNotFoundError, PermissionError):
            return _fail("not_found")
        except OSError:
            return _fail("unreadable")
        if ext in TEXT_FORMATS:
            truncated = len(data) > limit
            data = data[:limit]
            if b"\x00" in data:
                return _fail("unreadable")  # binary content under a text name
            return {"ok": True, "kind": "text", "name": name,
                    "text": data.decode("utf-8", errors="replace"), "truncated": truncated}
        if len(data) > limit:
            return _fail("too_large")
        if not _looks_like(ext, data):
            return _fail("unreadable")
        return {"ok": True, "kind": "image", "name": name, "mime": IMAGE_FORMATS[ext],
                "data": base64.b64encode(data).decode("ascii"), "truncated": False}

    def download(self, file_id: str) -> dict:
        """Copy a file off a drive into the downloads folder."""
        found = self._resolve(file_id)
        if found is None or not found[2].is_file():
            return _fail("not_found")
        place, _relative, real = found
        if not place.startswith("drive:"):
            return _fail("not_external")           # it is already in the user's own area
        try:
            if real.stat().st_size > DOWNLOAD_LIMIT:
                return _fail("too_large")
            target = self._sink.reserve(real.name)
            with open(real, "rb") as source, open(target, "wb") as copy:
                shutil.copyfileobj(source, copy)
        except (FileNotFoundError, PermissionError):
            return _fail("not_found")
        except OSError:
            return _fail("download_failed")
        return {"ok": True, "saved_to": str(target), "name": target.name}

    # --- changing things: the user's own area, and a drive that may be written ----------------------------------

    @staticmethod
    def valid_name(name: object) -> bool:
        return (isinstance(name, str) and 0 < len(name.encode("utf-8", "replace")) <= NAME_LIMIT and name == name.strip()
                and name not in (".", "..") and not hidden(name)
                and not re.search(r"[/\\\x00-\x1f]", name))

    def _mine(self, file_id: str) -> tuple[str, str, Path] | dict:
        """Something in the user's own area (or on a drive that may be written) that may be changed, or why not."""
        if self._is_place(file_id):
            return _fail("not_allowed")            # a place itself is not a thing to rename or delete
        found = self._resolve(file_id)
        if found is None:
            return _fail("not_found")
        place, relative, _real = found
        if not relative:
            return _fail("not_allowed")            # a place itself is not a thing to rename or delete
        if not self._writable(place):
            return _fail("read_only" if place.startswith("drive:") else "not_allowed")
        return found

    def rename(self, file_id: str, new_name: str) -> dict:
        found = self._mine(file_id)
        if isinstance(found, dict):
            return found
        place, relative, _real = found
        if not self.valid_name(new_name):
            return _fail("invalid_name")
        # Renamed where it is called, not where a link points: the name is the entry's own.
        entry = self._roots()[place].resolve().joinpath(*relative.split("/"))
        target = entry.with_name(new_name)
        if new_name == entry.name:
            return {"ok": True, "id": file_id, "name": new_name}
        if os.path.lexists(target):
            return _fail("exists")
        try:
            os.rename(entry, target)
        except OSError:
            return _fail("failed")
        parent = relative.rpartition("/")[0]
        return {"ok": True, "id": self._id(place, f"{parent}/{new_name}" if parent else new_name), "name": new_name}

    def delete(self, file_id: str, confirm: bool = False) -> dict:
        """Move something from the user's area to the bin; or, for something already in the bin or on a drive that
        may be written (the bin is in the user's area, not on the drive), delete it for good."""
        if self._is_place(file_id):
            return _fail("not_allowed")
        found = self._resolve(file_id)
        if found is not None and found[0] == BIN:
            return self._purge(found, confirm)
        found = self._mine(file_id)
        if isinstance(found, dict):
            return found
        if not confirm:
            return _fail("confirmation_required")
        place, relative, _real = found
        entry = self._roots()[place].resolve().joinpath(*relative.split("/"))
        if place != HOME:
            try:
                if entry.is_dir() and not entry.is_symlink():
                    shutil.rmtree(entry)
                else:
                    entry.unlink()
            except OSError:
                return _fail("failed")
            return {"ok": True, "binned": False}
        files, notes = self._bin() / "files", self._bin() / "info"
        try:
            files.mkdir(parents=True, exist_ok=True)
            notes.mkdir(parents=True, exist_ok=True)
            name = self._free_name(files, entry.name)
            # The freedesktop.org bin: the thing itself, and a note of where it was and when it went.
            (notes / f"{name}.trashinfo").write_text(
                f"[Trash Info]\nPath={quote(str(entry))}\nDeletionDate={datetime.now().strftime('%Y-%m-%dT%H:%M:%S')}\n", "utf-8")
            os.rename(entry, files / name)
        except OSError:
            return _fail("failed")
        return {"ok": True, "binned": True}

    @staticmethod
    def _free_name(folder: Path, name: str) -> str:
        if not os.path.lexists(folder / name):
            return name
        stem, dot, ext = name.rpartition(".")
        if not dot or not stem:
            stem, ext = name, ""
        for n in range(2, 10000):
            candidate = f"{stem} ({n})" + (f".{ext}" if ext else "")
            if not os.path.lexists(folder / candidate):
                return candidate
        raise OSError("no free name in the bin")

    def _purge(self, found: tuple[str, str, Path], confirm: bool) -> dict:
        _place, relative, _real = found
        if not relative:
            return _fail("not_allowed")
        if not confirm:
            return _fail("confirmation_required")
        entry = (self._bin() / "files").resolve().joinpath(*relative.split("/"))
        try:
            if entry.is_dir() and not entry.is_symlink():
                shutil.rmtree(entry)
            else:
                entry.unlink()
            if "/" not in relative:
                (self._bin() / "info" / f"{relative}.trashinfo").unlink(missing_ok=True)
        except OSError:
            return _fail("failed")
        return {"ok": True, "binned": False}

    def restore(self, file_id: str) -> dict:
        """Put something from the bin back where it was."""
        found = self._resolve(file_id)
        if found is None or found[0] != BIN or not found[1] or "/" in found[1]:
            return _fail("not_found")
        name = found[1]
        note = self._bin() / "info" / f"{name}.trashinfo"
        try:
            line = next(row for row in note.read_text("utf-8").splitlines() if row.startswith("Path="))
            origin = Path(unquote(line[5:]))
        except (OSError, StopIteration):
            return _fail("no_origin")
        home = self._storage.home().resolve()
        try:
            parent = origin.parent.resolve()
        except OSError:
            return _fail("no_origin")
        if (parent != home and home not in parent.parents) or reserved.inside(parent) or not self.valid_name(origin.name):
            return _fail("no_origin")              # only ever back into the user's own area
        if os.path.lexists(origin):
            return _fail("exists")
        try:
            parent.mkdir(parents=True, exist_ok=True)
            os.rename((self._bin() / "files").resolve() / name, origin)
            note.unlink(missing_ok=True)
        except OSError:
            return _fail("failed")
        return {"ok": True, "name": origin.name}

    def empty_bin(self, confirm: bool = False) -> dict:
        if not confirm:
            return _fail("confirmation_required")
        listing = self.list(BIN)
        for entry in listing.get("entries", []):
            self.delete(entry["id"], confirm=True)
        return {"ok": True}


def _fail(code: str) -> dict:
    return {"ok": False, "error": code}

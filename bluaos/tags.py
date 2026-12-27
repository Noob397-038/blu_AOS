"""A song's own title, artist and album, from its tags; and the junk download sites leave in names and tags.

    read(path) -> Tags(title, artist, album)     each "" when the file does not say (or cannot be read)
    clean(text) -> str                           "Tum Hi Ho (www.SongsLover.com)" -> "Tum Hi Ho"
    describe(path, name) -> Tags                 what Music shows for a file: its tags, cleaned, and else its name

Read here, by hand, in Python: ID3 (v2.2, v2.3, v2.4 and v1; mp3, and aac and wav that carry one), the iTunes atoms of
m4a (moov/udta/meta/ilst), Vorbis comments (flac, ogg, opus) and RIFF INFO (wav). Nothing is decoded and nothing runs:
only the tag is read, every size it gives is checked against the file and against a bound, and a file that is damaged or
lies has no tags (its name is used). What was read is kept by the file's size and time, so a folder listed again is not
read again.
"""

import re
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

MAX_TAG = 8 << 20            # the most of a tag ever read into memory (a cover picture is skipped, not read)
MAX_TEXT = 4096              # the most of one value kept
_KEPT = 4096                 # files remembered


@dataclass(frozen=True)
class Tags:
    title: str = ""
    artist: str = ""
    album: str = ""


NONE = Tags()
_seen: dict[tuple, Tags] = {}


def read(path: Path) -> Tags:
    """The file's own tags; NONE when it has none, or cannot be read."""
    try:
        info = path.stat()
        key = (str(path), info.st_size, info.st_mtime_ns)
    except OSError:
        return NONE
    if key not in _seen:
        if len(_seen) >= _KEPT:
            _seen.clear()
        try:
            with open(path, "rb") as handle:
                _seen[key] = _read(handle, info.st_size, path.suffix.lower())
        except (OSError, ValueError, OverflowError, struct.error, zlib.error, IndexError, UnicodeError):
            _seen[key] = NONE
    return _seen[key]


def _read(f, size: int, suffix: str) -> Tags:
    head = f.read(12)
    f.seek(0)
    if head[:4] == b"fLaC" or (head[:3] == b"ID3" and suffix == ".flac"):
        found = _flac(f, size)
    elif head[:4] == b"OggS":
        found = _ogg(f, size)
    elif head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        found = _wav(f, size)
    elif head[4:8] == b"ftyp":
        found = _mp4(f, size)
    else:
        found = NONE
        if head[:3] == b"ID3":
            found = _id3v2(f, size)
    if not (found.title and found.artist and found.album) and suffix in (".mp3", ".aac", ".wav"):
        older = _id3v1(f, size)
        found = Tags(found.title or older.title, found.artist or older.artist, found.album or older.album)
    return found


# --- text ------------------------------------------------------------------------------------------------------------

def _text(data: bytes, encoding: str = "") -> str:
    """Bytes as words: in `encoding` if it is known; else UTF-8 if they are that, else Windows' Western code page."""
    if encoding:
        text = data.decode(encoding, errors="replace")
    else:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")
    text = text.split("\x00")[0] if "\x00" in text.strip("\x00") else text.strip("\x00")
    return " ".join(text.split())[:MAX_TEXT]


def _id3_text(data: bytes) -> str:
    """An ID3 text frame's value: its first byte says how it is written; v2.4 may hold several, the first is taken."""
    if not data:
        return ""
    kind, body = data[0], data[1:]
    if kind == 1:                       # UTF-16, with its byte order mark
        return _text(_cut16(body), "utf-16")
    if kind == 2:                       # UTF-16, big end first, no mark
        return _text(_cut16(body), "utf-16-be")
    if kind == 3:
        return _text(body.split(b"\x00")[0], "utf-8")
    return _text(body.split(b"\x00")[0])   # Latin-1 by the standard, but taggers often write UTF-8 or a local code page


def _cut16(body: bytes) -> bytes:
    """UTF-16 up to its first two-byte nought (on an even place), the first of several values."""
    for i in range(0, len(body) - 1, 2):
        if body[i] == 0 and body[i + 1] == 0:
            return body[:i]
    return body[:len(body) - len(body) % 2]


# --- ID3 ---------------------------------------------------------------------------------------------------------------

_ID3_FRAMES = {"TIT2": "title", "TT2": "title", "TPE1": "artist", "TP1": "artist", "TALB": "album", "TAL": "album",
               "TPE2": "band", "TP2": "band"}


def _syncsafe(b: bytes) -> int:
    return (b[0] & 0x7F) << 21 | (b[1] & 0x7F) << 14 | (b[2] & 0x7F) << 7 | (b[3] & 0x7F)


def _id3v2(f, size: int, start: int = 0) -> Tags:
    f.seek(start)
    header = f.read(10)
    if len(header) < 10 or header[:3] != b"ID3" or header[3] not in (2, 3, 4):
        return NONE
    return _id3v2_body(f, header, min(_syncsafe(header[6:10]), size - start - 10))


def _id3v2_bytes(data: bytes) -> Tags:
    """An ID3v2 tag held in memory (a wav's "id3 " chunk)."""
    import io
    return _id3v2(io.BytesIO(data), len(data))


def _id3v2_body(f, header: bytes, length: int) -> Tags:
    version, flags = header[3], header[5]
    if length <= 0:
        return NONE
    whole_unsync = bool(flags & 0x80)
    if whole_unsync and version < 4:
        # v2.2 and v2.3: the whole tag is unsynchronised; read it (bounded) and put it back.
        if length > MAX_TAG:
            return NONE
        import io
        data = f.read(length).replace(b"\xff\x00", b"\xff")
        f, length, base = io.BytesIO(data), len(data), 0
    else:
        base = f.tell()
    end = base + length
    at = base
    if flags & 0x40 and version >= 3:   # an extended header, before the frames
        f.seek(at)
        raw = f.read(4)
        if len(raw) < 4:
            return NONE
        at += (_syncsafe(raw) if version == 4 else struct.unpack(">I", raw)[0] + 4)
    found: dict[str, str] = {}
    head = 6 if version == 2 else 10
    while at + head <= end and len(found) < 4:
        f.seek(at)
        frame = f.read(head)
        if len(frame) < head or frame[0] == 0:
            break                       # padding: the frames are over
        if version == 2:
            ident, frame_size, frame_flags = frame[:3].decode("latin-1"), int.from_bytes(frame[3:6], "big"), 0
        else:
            ident = frame[:4].decode("latin-1")
            frame_size = _syncsafe(frame[4:8]) if version == 4 else struct.unpack(">I", frame[4:8])[0]
            frame_flags = struct.unpack(">H", frame[8:10])[0]
        if not re.fullmatch(r"[A-Z0-9]{3,4}", ident) or frame_size <= 0 or at + head + frame_size > end:
            break
        key = _ID3_FRAMES.get(ident)
        if key and key not in found and frame_size <= MAX_TEXT * 4 + 16:
            data = f.read(frame_size)
            data = _id3_frame_data(data, version, frame_flags, whole_unsync)
            if data is not None:
                value = _id3_text(data)
                if value:
                    found[key] = value
        at += head + frame_size         # a picture, or anything else: stepped over, never read
    return Tags(found.get("title", ""), found.get("artist") or found.get("band", ""), found.get("album", ""))


def _id3_frame_data(data: bytes, version: int, flags: int, whole_unsync: bool) -> bytes | None:
    """A frame's own bytes, as its flags have them: None if they are compressed past reading or encrypted."""
    if version == 3:
        if flags & 0x0040:              # encrypted
            return None
        if flags & 0x0020:              # a group byte
            data = data[1:]
        if flags & 0x0080:              # compressed, after the size it comes to
            return zlib.decompressobj().decompress(data[4:], MAX_TEXT * 4)
        return data
    if version == 4:
        if flags & 0x0004:
            return None
        if flags & 0x0040:
            data = data[1:]
        if flags & 0x0001:              # the length it comes to, before it
            data = data[4:]
        if flags & 0x0002 or whole_unsync:
            data = data.replace(b"\xff\x00", b"\xff")
        if flags & 0x0008:
            return zlib.decompressobj().decompress(data, MAX_TEXT * 4)
        return data
    return data


def _id3v1(f, size: int) -> Tags:
    if size < 128:
        return NONE
    f.seek(size - 128)
    tail = f.read(128)
    if tail[:3] != b"TAG":
        return NONE
    return Tags(_text(tail[3:33]), _text(tail[33:63]), _text(tail[63:93]))


# --- m4a: the iTunes atoms -----------------------------------------------------------------------------------------

_MP4_ITEMS = {b"\xa9nam": "title", b"\xa9ART": "artist", b"aART": "band", b"\xa9alb": "album"}


def _atoms(f, start: int, end: int):
    """The atoms between `start` and `end`: (type, where its body begins, where it ends). A size past `end` ends it."""
    at = start
    while at + 8 <= end:
        f.seek(at)
        head = f.read(8)
        if len(head) < 8:
            return
        length, kind = struct.unpack(">I", head[:4])[0], head[4:8]
        body = at + 8
        if length == 1:
            big = f.read(8)
            if len(big) < 8:
                return
            length, body = struct.unpack(">Q", big)[0], at + 16
        elif length == 0:
            length = end - at
        if length < body - at or at + length > end:
            return
        yield kind, body, at + length
        at += length


def _child(f, start: int, end: int, kind: bytes):
    return next(((b, e) for k, b, e in _atoms(f, start, end) if k == kind), None)


def _mp4(f, size: int) -> Tags:
    moov = _child(f, 0, size, b"moov")
    if moov is None:
        return NONE
    for path in ((b"udta", b"meta"), (b"meta",)):
        where = moov
        for kind in path:
            where = _child(f, where[0], where[1], kind) if where else None
        if where is None:
            continue
        ilst = _child(f, where[0] + 4, where[1], b"ilst")       # meta is a full atom: 4 bytes of version and flags
        if ilst is None:
            continue
        found: dict[str, str] = {}
        for kind, body, end in _atoms(f, ilst[0], ilst[1]):
            key = _MP4_ITEMS.get(kind)
            if key is None or key in found:
                continue
            data = _child(f, body, end, b"data")
            if data is None or data[1] - data[0] < 8 or data[1] - data[0] > MAX_TEXT * 4 + 8:
                continue
            f.seek(data[0])
            raw = f.read(data[1] - data[0])
            kind_flag = int.from_bytes(raw[1:4], "big")
            value = _text(raw[8:], "utf-16-be" if kind_flag == 2 else "utf-8") if kind_flag in (1, 2) else ""
            if value:
                found[key] = value
        return Tags(found.get("title", ""), found.get("artist") or found.get("band", ""), found.get("album", ""))
    return NONE


# --- Vorbis comments: flac, ogg, opus ----------------------------------------------------------------------------------

def _comments(data: bytes) -> Tags:
    """A Vorbis comment block: the maker's name, then KEY=value lines, each length first, little end first."""
    at = 0

    def number() -> int:
        nonlocal at
        if at + 4 > len(data):
            raise ValueError("short")
        value = struct.unpack("<I", data[at:at + 4])[0]
        at += 4
        return value

    vendor = number()                   # who wrote it: stepped over
    at += vendor
    found: dict[str, str] = {}
    for _ in range(min(number(), 10000)):
        length = number()
        if at + length > len(data):
            break
        line = data[at:at + length]
        at += length
        key, sep, value = line.partition(b"=")
        name = {"TITLE": "title", "ARTIST": "artist", "ALBUMARTIST": "band", "ALBUM": "album"}.get(
            key.decode("ascii", errors="replace").upper())
        if sep and name and name not in found:
            text = _text(value[:MAX_TEXT * 4], "utf-8")
            if text:
                found[name] = text
    return Tags(found.get("title", ""), found.get("artist") or found.get("band", ""), found.get("album", ""))


def _flac(f, size: int) -> Tags:
    start = 0
    head = f.read(10)
    if head[:3] == b"ID3":              # a tag before the stream, which some taggers write: stepped over
        start = 10 + _syncsafe(head[6:10])
    f.seek(start)
    if f.read(4) != b"fLaC":
        return NONE
    at = start + 4
    while at + 4 <= size:
        f.seek(at)
        block = f.read(4)
        last, kind, length = block[0] & 0x80, block[0] & 0x7F, int.from_bytes(block[1:4], "big")
        if at + 4 + length > size:
            return NONE
        if kind == 4:
            if length > MAX_TAG:
                return NONE
            return _comments(f.read(length))
        if last:
            return NONE
        at += 4 + length
    return NONE


def _ogg(f, size: int) -> Tags:
    """The second packet of the first stream: Vorbis's comment header, or Opus's tags."""
    packets, packet, serial, at = [], b"", None, 0
    while at + 27 <= size and len(packets) < 2 and at < MAX_TAG:
        f.seek(at)
        page = f.read(27)
        if page[:4] != b"OggS":
            return NONE
        count = page[26]
        lengths = f.read(count)
        page_serial = page[14:18]
        body = sum(lengths)
        if serial is None:
            serial = page_serial
        if page_serial == serial:
            data = f.read(body)
            offset = 0
            for length in lengths:
                packet += data[offset:offset + length]
                offset += length
                if length < 255:                # a packet ends here
                    packets.append(packet)
                    packet = b""
                    if len(packets) == 2:
                        break
                if len(packet) > MAX_TAG:
                    return NONE
        at += 27 + count + body
    if len(packets) < 2:
        return NONE
    second = packets[1]
    if second.startswith(b"\x03vorbis"):
        return _comments(second[7:])
    if second.startswith(b"OpusTags"):
        return _comments(second[8:])
    return NONE


# --- wav: RIFF INFO, or an ID3 chunk ------------------------------------------------------------------------------------

def _wav(f, size: int) -> Tags:
    found: dict[str, str] = {}
    at = 12
    while at + 8 <= size:
        f.seek(at)
        head = f.read(8)
        kind, length = head[:4], struct.unpack("<I", head[4:8])[0]
        if at + 8 + length > size:
            break
        if kind == b"LIST" and length >= 4 and length <= MAX_TAG:
            data = f.read(length)
            if data[:4] == b"INFO":
                inner = 4
                while inner + 8 <= len(data):
                    sub, sub_length = data[inner:inner + 4], struct.unpack("<I", data[inner + 4:inner + 8])[0]
                    value = data[inner + 8:inner + 8 + sub_length]
                    name = {b"INAM": "title", b"IART": "artist", b"IPRD": "album"}.get(sub)
                    if name and name not in found:
                        text = _text(value)
                        if text:
                            found[name] = text
                    inner += 8 + sub_length + (sub_length & 1)
        elif kind in (b"id3 ", b"ID3 ") and length <= MAX_TAG:
            tagged = _id3v2_bytes(f.read(length))
            for name in ("title", "artist", "album"):
                if getattr(tagged, name) and name not in found:
                    found[name] = getattr(tagged, name)
        at += 8 + length + (length & 1)
    return Tags(found.get("title", ""), found.get("artist", ""), found.get("album", ""))


# --- what download sites leave behind ----------------------------------------------------------------------------------

# A web address: with www. or http(s)://, or a whole word that is a site's name (letters, then a dot and an ending sites
# use). "in" is taken only as a whole word ("Webmusic.IN"), never inside one ("Fall.in.love"); "to", "me", "co" and "us"
# only after www. or http.
_SITE = (r"(?:(?:https?://)?www\.[\w-]+(?:\.[\w-]+)+|https?://[\w.-]+|"
         r"(?<![\w.])[\w-]{2,}(?:\.[\w-]+)*\.(?:com|net|org|info|in|pk|bd|biz|xyz|mobi|site|club|online|live|ru|tk|cc|"
         r"ws|fm|io|co\.in|co\.uk|com\.bd|com\.pk)(?![.\w]))(?:/[^\s)\]}]*)?")
_BRACKETED_SITE = re.compile(r"\s*[\(\[\{][^\(\)\[\]\{\}]*?" + _SITE + r"[^\(\)\[\]\{\}]*[\)\]\}]", re.IGNORECASE)
_BRACKETED_JUNK = re.compile(r"\s*[\(\[\{]\s*(?:\d{2,3}\s*kbps|mp3|hq|hd|download(?:ed)?|free\s+download)\s*[\)\]\}]",
                             re.IGNORECASE)
_SITE_PART = re.compile(r"\s*(?:[-|_~:@]+\s*)?" + _SITE + r"(?:\s*[-|_~:]+)?", re.IGNORECASE)


def clean(text: str) -> str:
    """A name or a tag without the web addresses and labels download sites put in it; what is left, tidied."""
    if not text:
        return ""
    cleaned = _BRACKETED_SITE.sub("", text)
    cleaned = _BRACKETED_JUNK.sub("", cleaned)
    cleaned = _SITE_PART.sub(" ", cleaned)
    cleaned = " ".join(re.sub(r"\(\s*\)|\[\s*\]|\{\s*\}", "", cleaned).split())
    if cleaned == " ".join(text.split()):
        return cleaned                  # nothing taken out: nothing to tidy ("Still D.R.E." keeps its dot)
    return cleaned.strip(" -_|~:.,;@")


def name_title(name: str) -> str:
    """A track's name until its own tags say better: the file's name, without its kind and the "01 - " before it."""
    stem = name.rsplit(".", 1)[0] if "." in name else name
    head, sep, rest = stem.partition(" - ")
    if sep and head.strip().isdigit() and rest.strip():
        stem = rest
    else:                               # "01 Song", "1. Song", "07_Song"; never "50 Cent"
        stem = re.sub(r"^(?:0\d|\d{1,3}(?=[._-]))[\s._-]+(?=\D)", "", stem)
    return stem.replace("_", " ").strip() or name


def describe(path: Path, name: str = "") -> Tags:
    """What Music shows for a file: its own title, artist and album, cleaned; its name where it has no title."""
    own = read(path)
    title = clean(own.title) or clean(name_title(name or path.name)) or name_title(name or path.name)
    return Tags(title, clean(own.artist), clean(own.album))

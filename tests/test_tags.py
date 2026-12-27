"""A song's own title, artist and album (bluaos/tags.py), from files built here byte by byte as each format has them: ID3
v2.2, v2.3, v2.4 and v1 (mp3), the iTunes atoms (m4a), Vorbis comments (flac, ogg, opus) and RIFF INFO (wav). And what
download sites leave in names and tags (Siam's ASUS: "(www.SongsLover.com)" in the titles), and damaged files."""

import struct
import unittest.mock
import tempfile
import unittest
import zlib
from pathlib import Path

from bluaos import tags
from bluaos.tags import Tags, clean, describe, name_title

TITLE, ARTIST, ALBUM = "আমার সোনার বাংলা", "Rabindranath Tagore", "Gitabitan"


def syncsafe(n: int) -> bytes:
    return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])


def id3_text(value: str, encoding: int) -> bytes:
    return bytes([encoding]) + value.encode(("latin-1", "utf-16", "utf-16-be", "utf-8")[encoding])


def id3v2(version: int, frames: list[tuple[str, bytes]], flags: int = 0, extended: bytes = b"",
          frame_flags: int = 0, padding: int = 64) -> bytes:
    body = extended
    for ident, data in frames:
        if version == 2:
            body += ident.encode() + len(data).to_bytes(3, "big") + data
        else:
            size = syncsafe(len(data)) if version == 4 else struct.pack(">I", len(data))
            body += ident.encode() + size + struct.pack(">H", frame_flags) + data
    body += b"\x00" * padding
    return b"ID3" + bytes([version, 0, flags]) + syncsafe(len(body)) + body


def id3v1(title: str, artist: str, album: str) -> bytes:
    def field(text: str) -> bytes:
        return text.encode("latin-1")[:30].ljust(30, b"\x00")
    return b"TAG" + field(title) + field(artist) + field(album) + b"2026" + b"\x00" * 30 + b"\x00"


def atom(kind: bytes, body: bytes, big: bool = False) -> bytes:
    if big:
        return struct.pack(">I", 1) + kind + struct.pack(">Q", len(body) + 16) + body
    return struct.pack(">I", len(body) + 8) + kind + body


def mp4(items: dict[bytes, str], moov_last: bool = False, under_udta: bool = True) -> bytes:
    ilst = b"".join(atom(kind, atom(b"data", b"\x00\x00\x00\x01" + b"\x00" * 4 + value.encode("utf-8")))
                    for kind, value in items.items())
    meta = atom(b"meta", b"\x00\x00\x00\x00" + atom(b"hdlr", b"\x00" * 25) + atom(b"ilst", ilst))
    moov = atom(b"moov", atom(b"mvhd", b"\x00" * 100) + (atom(b"udta", meta) if under_udta else meta))
    ftyp, mdat = atom(b"ftyp", b"M4A \x00\x00\x00\x00M4A mp42isom"), atom(b"mdat", b"\x55" * 5000, big=True)
    return ftyp + (mdat + moov if moov_last else moov + mdat)


def comments(fields: dict[str, str], vendor: str = "a test") -> bytes:
    lines = [f"{k}={v}".encode() for k, v in fields.items()]
    return (struct.pack("<I", len(vendor)) + vendor.encode() + struct.pack("<I", len(lines))
            + b"".join(struct.pack("<I", len(line)) + line for line in lines))


def flac(fields: dict[str, str], prefix: bytes = b"") -> bytes:
    streaminfo = b"\x00" + (34).to_bytes(3, "big") + b"\x00" * 34
    block = comments(fields)
    return prefix + b"fLaC" + streaminfo + bytes([0x84]) + len(block).to_bytes(3, "big") + block + b"\xff\xf8" * 50


def ogg(packets: list[bytes], page_size: int = 4000) -> bytes:
    """Ogg pages: each packet laced into segments of 255, a page holding at most `page_size` bytes (a long packet runs
    on into the next page)."""
    out, sequence = b"", 0
    segments: list[bytes] = []
    for packet in packets:
        pieces = [packet[i:i + 255] for i in range(0, len(packet), 255)] or [b""]
        if len(pieces[-1]) == 255:
            pieces.append(b"")
        segments += pieces
    while segments:
        page, lacing = b"", b""
        while segments and len(lacing) < 255 and len(page) + len(segments[0]) <= page_size:
            piece = segments.pop(0)
            page += piece
            lacing += bytes([len(piece)])
        out += (b"OggS\x00" + bytes([0x02 if sequence == 0 else 0]) + b"\x00" * 8 + b"\x01\x00\x00\x00"
                + struct.pack("<I", sequence) + b"\x00" * 4 + bytes([len(lacing)]) + lacing + page)
        sequence += 1
    return out


def wav(info: dict[bytes, str] | None = None, id3: bytes = b"") -> bytes:
    chunks = atom_le(b"fmt ", b"\x01\x00\x01\x00\x40\x1f\x00\x00\x80\x3e\x00\x00\x02\x00\x10\x00")
    chunks += atom_le(b"data", b"\x00" * 1001)
    if info:
        chunks += atom_le(b"LIST", b"INFO" + b"".join(atom_le(k, v.encode("utf-8") + b"\x00") for k, v in info.items()))
    if id3:
        chunks += atom_le(b"id3 ", id3)
    return b"RIFF" + struct.pack("<I", len(chunks) + 4) + b"WAVE" + chunks


def atom_le(kind: bytes, body: bytes) -> bytes:
    return kind + struct.pack("<I", len(body)) + body + (b"\x00" if len(body) % 2 else b"")


class TagCase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        tags._seen.clear()

    def file(self, name: str, data: bytes) -> Path:
        path = self.dir / name
        path.write_bytes(data)
        return path

    def read(self, name: str, data: bytes) -> Tags:
        return tags.read(self.file(name, data))


AUDIO = b"\xff\xfb\x90\x00" * 400       # what follows a tag: something that looks like mp3 frames


class Id3Tests(TagCase):
    def test_every_version_and_every_way_of_writing_text(self):
        for version in (2, 3, 4):
            names = ("TT2", "TP1", "TAL") if version == 2 else ("TIT2", "TPE1", "TALB")
            for encoding in ((1, 2, 3) if version == 4 else (1,)):
                data = id3v2(version, [(names[0], id3_text(TITLE, encoding)), (names[1], id3_text(ARTIST, encoding)),
                                       (names[2], id3_text(ALBUM, encoding))])
                self.assertEqual(self.read(f"v{version}-{encoding}.mp3", data + AUDIO), Tags(TITLE, ARTIST, ALBUM))

    def test_latin1_text_that_is_really_utf8_or_a_local_code_page(self):
        data = id3v2(3, [("TIT2", b"\x00" + "Ekla Cholo Re — ১".encode("utf-8")), ("TPE1", b"\x00Beyonc\xe9")])
        self.assertEqual(self.read("a.mp3", data + AUDIO), Tags("Ekla Cholo Re — ১", "Beyoncé", ""))

    def test_a_cover_picture_is_stepped_over(self):
        picture = ("APIC", b"\x00image/jpeg\x00\x03\x00" + b"\xff\xd8" + b"\x42" * (9 << 20))
        data = id3v2(3, [picture, ("TIT2", id3_text("After the picture", 1))])
        self.assertEqual(self.read("cover.mp3", data + AUDIO).title, "After the picture")

    def test_v23_unsynchronised_extended_header_and_compressed_frames(self):
        title = id3_text("Ÿÿ unsynced", 1)                      # UTF-16 of ÿ holds 0xFF bytes: they get a 0x00 after
        frames = [("TIT2", title), ("TPE1", id3_text(ARTIST, 1))]
        plain = id3v2(3, frames, extended=struct.pack(">I", 6) + b"\x00" * 6, flags=0x40)
        body = plain[10:].replace(b"\xff", b"\xff\x00")
        data = b"ID3\x03\x00" + bytes([0x40 | 0x80]) + syncsafe(len(body)) + body
        self.assertEqual(self.read("unsync.mp3", data + AUDIO), Tags("Ÿÿ unsynced", ARTIST, ""))
        packed = struct.pack(">I", len(id3_text(ALBUM, 3))) + zlib.compress(id3_text(ALBUM, 0))
        data = id3v2(3, [("TALB", packed)], frame_flags=0x0080)
        self.assertEqual(self.read("zipped.mp3", data + AUDIO).album, ALBUM)

    def test_v24_several_values_and_a_length_before_the_frame(self):
        data = id3v2(4, [("TIT2", id3_text("One\x00Two", 3)), ("TPE1", struct.pack(">I", 0) + id3_text(ARTIST, 3))],
                     frame_flags=0)
        self.assertEqual(self.read("many.mp3", data + AUDIO).title, "One")
        data = id3v2(4, [("TPE1", syncsafe(len(id3_text(ARTIST, 3))) + id3_text(ARTIST, 3))], frame_flags=0x0001)
        self.assertEqual(self.read("dli.mp3", data + AUDIO).artist, ARTIST)

    def test_the_album_artist_stands_in_for_a_missing_artist(self):
        data = id3v2(4, [("TIT2", id3_text(TITLE, 3)), ("TPE2", id3_text("The Band", 3))])
        self.assertEqual(self.read("band.mp3", data + AUDIO).artist, "The Band")

    def test_v1_alone_and_v1_filling_in_what_v2_lacks(self):
        self.assertEqual(self.read("v1.mp3", AUDIO + id3v1("Old tag", "Someone", "Album")), Tags("Old tag", "Someone", "Album"))
        data = id3v2(3, [("TIT2", id3_text(TITLE, 1))]) + AUDIO + id3v1("Old tag", "Someone", "")
        self.assertEqual(self.read("both.mp3", data), Tags(TITLE, "Someone", ""))


class OtherFormatTests(TagCase):
    def test_m4a_atoms_wherever_moov_is(self):
        items = {b"\xa9nam": TITLE, b"\xa9ART": ARTIST, b"\xa9alb": ALBUM}
        for moov_last in (False, True):
            for under_udta in (True, False):
                self.assertEqual(self.read("a.m4a", mp4(items, moov_last, under_udta)), Tags(TITLE, ARTIST, ALBUM))
        self.assertEqual(self.read("b.m4a", mp4({b"\xa9nam": TITLE, b"aART": "Album Artist"})).artist, "Album Artist")

    def test_flac_comments_and_a_tag_some_taggers_put_before_them(self):
        fields = {"TITLE": TITLE, "artist": ARTIST, "Album": ALBUM}
        self.assertEqual(self.read("a.flac", flac(fields)), Tags(TITLE, ARTIST, ALBUM))
        self.assertEqual(self.read("b.flac", flac(fields, prefix=id3v2(3, [("TIT2", id3_text("x", 1))]))),
                         Tags(TITLE, ARTIST, ALBUM))

    def test_ogg_vorbis_and_opus_even_when_the_comments_run_over_two_pages(self):
        fields = {"TITLE": TITLE, "ARTIST": ARTIST, "ALBUM": ALBUM, "COMMENT": "x" * 6000}
        vorbis = ogg([b"\x01vorbis" + b"\x00" * 23, b"\x03vorbis" + comments(fields) + b"\x01", b"\x05vorbis" + b"\x00" * 300])
        self.assertEqual(self.read("a.ogg", vorbis), Tags(TITLE, ARTIST, ALBUM))
        opus = ogg([b"OpusHead" + b"\x01\x02" + b"\x00" * 9, b"OpusTags" + comments(fields)])
        self.assertEqual(self.read("a.opus", opus), Tags(TITLE, ARTIST, ALBUM))

    def test_wav_info_and_an_id3_chunk(self):
        self.assertEqual(self.read("a.wav", wav({b"INAM": TITLE, b"IART": ARTIST, b"IPRD": ALBUM})), Tags(TITLE, ARTIST, ALBUM))
        self.assertEqual(self.read("b.wav", wav(id3=id3v2(3, [("TIT2", id3_text(TITLE, 1))]))).title, TITLE)

    def test_a_file_with_no_tags_at_all(self):
        for name, data in (("plain.mp3", AUDIO), ("plain.flac", flac({})), ("plain.wav", wav()), ("plain.m4a", mp4({}))):
            self.assertEqual(self.read(name, data), Tags(), name)


class DamagedFileTests(TagCase):
    def test_sizes_that_lie_or_files_cut_short_have_no_tags_and_never_raise(self):
        good = {
            "a.mp3": id3v2(3, [("TIT2", id3_text(TITLE, 1))]) + AUDIO,
            "a.m4a": mp4({b"\xa9nam": TITLE}),
            "a.flac": flac({"TITLE": TITLE}),
            "a.ogg": ogg([b"\x01vorbis" + b"\x00" * 23, b"\x03vorbis" + comments({"TITLE": TITLE}) + b"\x01"]),
            "a.wav": wav({b"INAM": TITLE}),
        }
        for name, data in good.items():
            for cut in (5, 11, 30, len(data) // 2, len(data) - 3):
                self.read(f"cut-{cut}-{name}", data[:cut])                       # no exception, whatever it says
            for at in range(4, min(len(data), 120)):
                broken = bytearray(data)
                broken[at] = 0xFF
                self.read(f"bent-{at}-{name}", bytes(broken))
        lying = b"ID3\x03\x00\x00" + syncsafe(200_000_000) + b"TIT2" + struct.pack(">I", 0xFFFFFFF0) + b"\x00\x00"
        self.assertEqual(self.read("lying.mp3", lying), Tags())
        self.assertEqual(self.read("empty.mp3", b""), Tags())
        self.assertEqual(tags.read(self.dir / "not-there.mp3"), Tags())

    def test_what_was_read_is_kept_until_the_file_changes(self):
        path = self.file("a.mp3", id3v2(3, [("TIT2", id3_text("First", 1))]) + AUDIO)
        self.assertEqual(tags.read(path).title, "First")
        with unittest.mock.patch.object(tags, "_read", side_effect=AssertionError("read again")):
            self.assertEqual(tags.read(path).title, "First")
        path.write_bytes(id3v2(3, [("TIT2", id3_text("Second one", 1))]) + AUDIO)
        self.assertEqual(tags.read(path).title, "Second one")


class CleanTests(unittest.TestCase):
    def test_what_download_sites_put_in_names_and_tags_goes(self):
        for text, wanted in (
            ("Tum Hi Ho (www.SongsLover.com)", "Tum Hi Ho"),
            ("Channa Mereya - Songs.PK", "Channa Mereya"),
            ("DjPunjab.Com - Lehanga", "Lehanga"),
            ("Song @ MyMp3Song.com", "Song"),
            ("Song [Webmusic.IN]", "Song"),
            ("Ami Banglay Gaan Gai [www.bdmusic23.com]", "Ami Banglay Gaan Gai"),
            ("Kesariya (128 kbps)", "Kesariya"),
            ("Hello (Mp3)", "Hello"),
            ("https://example.com/x Song", "Song"),
        ):
            self.assertEqual(clean(text), wanted, text)

    def test_what_belongs_to_the_name_stays(self):
        for text in ("Fall.in.love", "Come.to.me", "50 Cent", "Mr. Brightside", "Dr. Dre - Still D.R.E.",
                     "Song (Official Video)", "Will.i.am", "আমার সোনার বাংলা", "AC/DC"):
            self.assertEqual(clean(text), text)
        self.assertEqual(clean("www.songs.pk"), "")                 # nothing but an address: nothing

    def test_a_files_name_as_a_title(self):
        for name, wanted in (("01 Song.mp3", "Song"), ("1. Song.mp3", "Song"), ("07_Song.flac", "Song"),
                             ("03 - Blu.mp3", "Blu"), ("50 Cent - In Da Club.mp3", "50 Cent - In Da Club"),
                             ("1999.mp3", "1999"), ("Tum_Hi_Ho.mp3", "Tum Hi Ho")):
            self.assertEqual(name_title(name), wanted, name)


class DescribeTests(TagCase):
    def test_tags_first_cleaned_and_the_name_only_when_there_is_no_title(self):
        tagged = self.file("x.mp3", id3v2(3, [("TIT2", id3_text("Tum Hi Ho (www.SongsLover.com)", 1)),
                                               ("TPE1", id3_text("Arijit Singh - www.Songs.PK", 1))]) + AUDIO)
        self.assertEqual(describe(tagged), Tags("Tum Hi Ho", "Arijit Singh", ""))
        bare = self.file("02 - Kesariya (www.SongsLover.com).mp3", AUDIO)
        self.assertEqual(describe(bare), Tags("Kesariya", "", ""))
        only_site = self.file("03 Real Name.mp3", id3v2(3, [("TIT2", id3_text("www.songs.pk", 1))]) + AUDIO)
        self.assertEqual(describe(only_site).title, "Real Name")


if __name__ == "__main__":
    unittest.main()

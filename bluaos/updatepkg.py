"""Blu AOS's update packages: what one is, how it is signed, and how a Blu AOS checks one before it takes it.

    bluaos-A.B.C.D.update   one file, kept next to the version's .iso in the version store: a tar, uncompressed (the
                            system image is compressed already), always in this order:
      manifest.json         what the package is: product, format, version, channel, build, the new system copy's root
                            hash, and every file's size and SHA-256
      manifest.sig          the manifest's Ed25519 signature, made with OceanBlu's update key (on the build laptop only)
      vmlinuz, initrd       the new copy's kernel and start-up system
      system.verity         its hash tree
      system.erofs          the copy itself: read-only, every block checked against the root hash whenever it is read

A Blu AOS takes a package only when all of this holds, and refuses it (`Refused`, with what was wrong) otherwise:
  - the manifest's signature is good for the public key built into this Blu AOS (bluaos/data/update-key.pub, in its
    read-only system): a package that anyone else made or changed, even by a byte, is refused before anything of it
    is written;
  - it is Blu AOS, in this package format, of this generation (A of A.B.C.D: a new generation is installed afresh,
    docs/VERSIONING.md), and newer than what runs (no going back to an older version);
  - it has exactly the four files, each no larger than its place on the disk, and the root hash is one;
  - every file, as it arrives, has the size and SHA-256 the signed manifest says. The system copy is then read back from
    the disk and checked block by block against the signed root hash (veritysetup verify), before it is ever started.

Nothing here touches a disk: bluaos/update.py does that, as root. This module is also what the build laptop's tools use
to make and sign packages (image/update-package.py) and what its update server uses to check them
(image/update-server.py). The tar is only ever read member by member, by the names above: nothing is extracted to a
path the package chose.
"""

import base64
import hashlib
import io
import json
import re
import tarfile
from pathlib import Path
from typing import BinaryIO, Callable

FORMAT = 1
PRODUCT = "Blu AOS"
FILES = ("vmlinuz", "initrd", "system.verity", "system.erofs")
MIB = 1 << 20
LIMITS = {"vmlinuz": 64 * MIB, "initrd": 512 * MIB, "system.verity": 256 * MIB,     # each no larger than its place
          "system.erofs": 19 * 1024 * MIB + 768 * MIB}                               # (bluaos/installer/layout.py)
MANIFEST_MOST = 64 * 1024
SIGNATURE_SIZE = 64
PUBLIC_KEY = Path(__file__).resolve().parent / "data" / "update-key.pub"
CHUNK = 4 * MIB
_VERSION = re.compile(r"\d{1,4}\.\d{1,4}\.\d{1,6}\.\d{1,6}")
_HEX = re.compile(r"[0-9a-f]{64}")


class Refused(Exception):
    """A package that is not taken. `code` says why, in a word the screens have words for."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


def version_tuple(text: str) -> tuple[int, ...]:
    if not isinstance(text, str) or not _VERSION.fullmatch(text):
        raise Refused("format", f"not a version: {text!r}")
    return tuple(int(part) for part in text.split("."))


def newer(candidate: str, current: str) -> bool:
    """Compared part by part from the left, as docs/VERSIONING.md says."""
    return version_tuple(candidate) > version_tuple(current)


# --- the manifest ------------------------------------------------------------------------------------------------

def make_manifest(version: str, roothash: str, files: dict[str, tuple[int, str]], channel: str = "Internal",
                  commit: str = "", date: str = "", made: str = "") -> bytes:
    """The manifest's bytes, exactly as they are signed: JSON with sorted keys, so the same package always gives the
    same bytes. `files` is name -> (size, sha256)."""
    version_tuple(version)
    fields = {"product": PRODUCT, "format": FORMAT, "version": version, "channel": channel,
              "build": {"commit": commit, "date": date}, "roothash": roothash, "made": made,
              "files": [{"name": name, "size": files[name][0], "sha256": files[name][1]} for name in FILES]}
    return (json.dumps(fields, sort_keys=True, indent=1) + "\n").encode()


def sign(manifest: bytes, private_key_pem: bytes) -> bytes:
    """The build laptop's side: the manifest's signature (64 bytes)."""
    from cryptography.hazmat.primitives import serialization
    key = serialization.load_pem_private_key(private_key_pem, password=None)
    return key.sign(manifest)


def public_key(pem: bytes | None = None):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    key = serialization.load_pem_public_key(pem if pem is not None else PUBLIC_KEY.read_bytes())
    if not isinstance(key, Ed25519PublicKey):
        raise Refused("key", "the update key is not an Ed25519 key")
    return key


def verify(manifest: bytes, signature: bytes, public_key_pem: bytes | None = None) -> dict:
    """The manifest, if its signature is good; Refused("signature") if not, before anything in it is believed."""
    from cryptography.exceptions import InvalidSignature
    if not isinstance(manifest, bytes) or len(manifest) > MANIFEST_MOST or len(signature) != SIGNATURE_SIZE:
        raise Refused("signature", "no manifest and signature of the right size")
    try:
        public_key(public_key_pem).verify(signature, manifest)
    except InvalidSignature:
        raise Refused("signature", "not signed with OceanBlu's update key") from None
    try:
        fields = json.loads(manifest)
    except ValueError:
        raise Refused("format", "the manifest is not JSON") from None
    if not isinstance(fields, dict):
        raise Refused("format", "the manifest is not an object")
    return fields


def check_manifest(manifest: dict) -> None:
    """What every package must be, whoever takes it: Blu AOS, this format, a version, a root hash, the four files."""
    if manifest.get("product") != PRODUCT:
        raise Refused("product", str(manifest.get("product")))
    if manifest.get("format") != FORMAT:
        raise Refused("format", f"package format {manifest.get('format')!r}")
    version_tuple(manifest.get("version"))
    if not isinstance(manifest.get("roothash"), str) or not _HEX.fullmatch(manifest["roothash"]):
        raise Refused("format", "no root hash")
    files = manifest.get("files")
    if not isinstance(files, list) or [f.get("name") if isinstance(f, dict) else None for f in files] != list(FILES):
        raise Refused("files", "not the four files, in order")
    for entry in files:
        size, digest = entry.get("size"), entry.get("sha256")
        if not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= LIMITS[entry["name"]]:
            raise Refused("size", f"{entry['name']}: {size!r}")
        if not isinstance(digest, str) or not _HEX.fullmatch(digest):
            raise Refused("format", f"{entry['name']}: no SHA-256")


def check_offer(manifest: dict, current: str) -> None:
    """Whether this Blu AOS (version `current`) may take the package the (signed) manifest describes: a good package,
    of its own generation, newer than itself."""
    check_manifest(manifest)
    version = manifest["version"]
    if not current:
        raise Refused("development", "a development copy is not updated")
    if version_tuple(version)[0] != version_tuple(current)[0]:
        raise Refused("generation", f"{version} is another generation: it is installed afresh")
    if not newer(version, current):
        raise Refused("older" if version_tuple(version) < version_tuple(current) else "same", f"{version} after {current}")


def sizes(manifest: dict) -> int:
    return sum(entry["size"] for entry in manifest["files"])


# --- the package file ------------------------------------------------------------------------------------------------

def _member(name: str, size: int) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.size, info.mode, info.mtime, info.uid, info.gid, info.uname, info.gname = size, 0o444, 0, 0, 0, "", ""
    return info


def write_package(target: Path, manifest: bytes, signature: bytes, sources: dict[str, Path]) -> None:
    """The build laptop's side: the package file, members in their order (written to TARGET.part, then renamed)."""
    part = target.with_name(target.name + ".part")
    with tarfile.open(part, "w", format=tarfile.PAX_FORMAT) as tar:
        tar.addfile(_member("manifest.json", len(manifest)), io.BytesIO(manifest))
        tar.addfile(_member("manifest.sig", len(signature)), io.BytesIO(signature))
        for name in FILES:
            with open(sources[name], "rb") as handle:
                tar.addfile(_member(name, Path(sources[name]).stat().st_size), handle)
    part.rename(target)


def file_digest(path: Path) -> tuple[int, str]:
    h, size = hashlib.sha256(), 0
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(CHUNK), b""):
            h.update(block)
            size += len(block)
    return size, h.hexdigest()


def _read_small(tar: tarfile.TarFile, name: str, most: int) -> bytes:
    member = tar.next()
    if member is None or member.name != name or not member.isfile() or member.size > most:
        raise Refused("damaged", f"no {name} where it belongs")
    return tar.extractfile(member).read()


def read_head(stream: BinaryIO) -> tuple[bytes, bytes, tarfile.TarFile]:
    """The manifest and its signature: the package's first two members."""
    try:
        tar = tarfile.open(fileobj=stream, mode="r|")
        manifest = _read_small(tar, "manifest.json", MANIFEST_MOST)
        signature = _read_small(tar, "manifest.sig", SIGNATURE_SIZE)
    except (tarfile.TarError, EOFError, OSError) as error:
        raise Refused("damaged", str(error)) from None
    return manifest, signature, tar


def read_package(stream: BinaryIO, current: str | None, sink: Callable[[str, int], BinaryIO],
                 public_key_pem: bytes | None = None, expect: bytes | None = None,
                 progress: Callable[[int], None] | None = None) -> dict:
    """Read a package from `stream` (a download, or a file), checking as it goes: its signature and whether this Blu
    AOS may take it first, then each file's size and SHA-256 as it passes into `sink(name, size)` (a writable
    file-like, closed here; what was written of a file that turns out wrong is for the caller to throw away).
    `expect`: the manifest's bytes as already seen (the server's index), which the package's must be. `current`: the
    version of the Blu AOS taking it (None: checked as a package only, as the update server checks one). Returns the
    manifest."""
    manifest_bytes, signature, tar = read_head(stream)
    if expect is not None and manifest_bytes != expect:
        raise Refused("changed", "the package's manifest is not the one offered")
    manifest = verify(manifest_bytes, signature, public_key_pem)
    check_manifest(manifest) if current is None else check_offer(manifest, current)
    done = 0
    try:
        for entry in manifest["files"]:
            member = tar.next()
            if member is None or member.name != entry["name"] or not member.isfile() or member.size != entry["size"]:
                raise Refused("damaged", f"{entry['name']} is not where, or as large as, the manifest says")
            reader, h = tar.extractfile(member), hashlib.sha256()
            writer = sink(entry["name"], entry["size"])
            try:
                for block in iter(lambda: reader.read(CHUNK), b""):
                    h.update(block)
                    writer.write(block)
                    done += len(block)
                    if progress is not None:
                        progress(done)
            finally:
                writer.close()
            if h.hexdigest() != entry["sha256"]:
                raise Refused("hash", f"{entry['name']} is not the file that was signed")
        if tar.next() is not None:
            raise Refused("damaged", "more in the package than the manifest says")
    except (tarfile.TarError, EOFError) as error:
        # The stream ended before the package did: the download broke off (the server, the network), which is not a
        # package that was changed, and is said so (the final test, 28 Oct 2026: it was said to be "damaged").
        ended = isinstance(error, EOFError) or "unexpected end" in str(error)
        raise Refused("incomplete" if ended else "damaged", str(error)) from None
    return manifest


class Discard:
    def write(self, data: bytes) -> int:
        return len(data)

    def close(self) -> None:
        pass


def check_file(path: Path, public_key_pem: bytes | None = None) -> dict:
    """A whole package file, checked as a Blu AOS checks one on its way in, but for whether it is newer (the update
    server checks every package it offers so). Returns the manifest; Refused if anything is wrong."""
    with open(path, "rb") as handle:
        return read_package(handle, None, lambda name, size: Discard(), public_key_pem)


def head_of_file(path: Path, public_key_pem: bytes | None = None) -> tuple[bytes, bytes, dict]:
    """A package file's manifest (bytes and fields) and signature, the signature and the manifest checked."""
    with open(path, "rb") as handle:
        manifest, signature, _tar = read_head(handle)
    fields = verify(manifest, signature, public_key_pem)
    check_manifest(fields)
    return manifest, signature, fields


def encode_signature(signature: bytes) -> str:
    return base64.b64encode(signature).decode()


def decode_signature(text: str) -> bytes:
    try:
        return base64.b64decode(text, validate=True)
    except (ValueError, TypeError):
        raise Refused("signature", "not base64") from None

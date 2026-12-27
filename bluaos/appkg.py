"""App packages (docs/contract/APP-PACKAGE.md): what a `.bluapp` is, how it is made and signed, and how Blu AOS checks one
before anything of it is unpacked. The reference for Builder 1 (apps) and Builder 3 (the app server):

    python3 -m bluaos.appkg check FILE [--sha256 HEX] [--keys DIR]   the checks Blu AOS makes; exit 1 with the code
    python3 -m bluaos.appkg pack APP.json ICON.png TREE --key KEY.pem [--out DIR]   make and sign a package
    python3 -m bluaos.appkg keyid PUBLIC.pem                          an app key's id (its signer)

APP.json is the manifest without `files`, `installed_size`, `signer`, `made` and `format` (pack fills them in). The
trusted app keys are bluaos/data/app-keys/*.pub (release) and bluaos/data/app-keys/test/*.pub (test: trusted only by
a Blu AOS built with a TEST key), each named by its key id; --keys DIR uses DIR's instead (DIR/*.pub and DIR/test/).
"""

import hashlib
import io
import json
import re
import stat
import struct
import sys
import tarfile
import time
from datetime import datetime
from pathlib import Path

FORMAT = 1
KIND = "app"
MANIFEST_MOST = 64 * 1024
SIGNATURE_SIZE = 64
PACKAGE_MOST = 1 << 30
ICON_MOST = 256 * 1024
ICON_SIZE = (256, 256)
MEMBERS = ("manifest.json", "manifest.sig", "icon.png", "app.tar")
KEYS = Path(__file__).resolve().parent / "data" / "app-keys"
ID = re.compile(r"^[a-z][a-z0-9-]*(\.[a-z][a-z0-9-]*){2,}$")
VERSION = re.compile(r"^\d{1,5}\.\d{1,5}\.\d{1,5}$")
PUBLISHER = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
PLACES = ("Documents", "Downloads", "Pictures", "Music", "Videos", "Desktop")
ACCESS = {"files.pick", "network", "sound", "microphone", "camera", "notices", "blu.work", "cursor"} | \
    {f"files.{how}:{place}" for how in ("read", "write") for place in PLACES}
ASKED = {"microphone", "camera", "blu.work", "cursor"} | {f"files.write:{place}" for place in PLACES}
TEXT_MOST = {"name": 40, "summary": 120, "changes": 2000}
CATEGORIES = ("documents", "communication", "meetings", "finance", "operations", "tools")      # contract 1.1


def now() -> str:
    """This moment as the contract writes times: ISO 8601 with its offset, "2026-11-04T18:00:00+06:00"."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def inner_name(name: str) -> str:
    """A path inside app.tar without a leading "./" (only that: ".config" stays ".config")."""
    return name.removeprefix("./")


class Refused(Exception):
    """A package Blu AOS does not take; `code` is the contract's refusal code (library.error.<code>)."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail


# --- keys -----------------------------------------------------------------------------------------------------------

def _raw(public_pem: bytes) -> bytes:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    key = serialization.load_pem_public_key(public_pem)
    if not isinstance(key, Ed25519PublicKey):
        raise Refused("untrusted-signer", "not an Ed25519 key")
    return key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def key_id(public_pem: bytes) -> str:
    """The first 16 hex characters of the SHA-256 of the 32-byte raw Ed25519 public key (README.md, "Keys")."""
    return hashlib.sha256(_raw(public_pem)).hexdigest()[:16]


def trusted_keys(folder: Path = KEYS, test: bool = False) -> dict[str, tuple[bytes, bool]]:
    """key id -> (its PEM, is it a test key): the release keys, and the test keys too when `test`."""
    keys = {}
    for kind, where in ((False, folder), (True, folder / "test")):
        if kind and not test:
            continue
        for path in sorted(where.glob("*.pub")) if where.is_dir() else []:
            pem = path.read_bytes()
            try:
                keys[key_id(pem)] = (pem, kind)
            except (Refused, ValueError):
                continue
    return keys


# --- the parts ------------------------------------------------------------------------------------------------------

def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for block in iter(lambda: source.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def png_size(data: bytes) -> tuple[int, int] | None:
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", data[16:24])


def check_tree(data: bytes) -> int:
    """app.tar's rules: regular files and folders only, relative, no '..', no path over 255 bytes, modes 0644/0755
    (folders 0755), nothing setuid or setgid. Returns the total size of its files."""
    total = 0
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tree:
            for member in tree.getmembers():
                name = member.name
                if (name.startswith("/") or ".." in Path(name).parts or len(name.encode()) > 255 or "\\" in name
                        or not name or name in (".", "./")):
                    if name in (".", "./"):
                        continue
                    raise Refused("unsafe-files", name[:80])
                mode = stat.S_IMODE(member.mode)
                if member.isdir():
                    if mode != 0o755:
                        raise Refused("unsafe-files", f"{name}: mode {mode:o}")
                elif member.isfile():
                    if mode not in (0o644, 0o755):
                        raise Refused("unsafe-files", f"{name}: mode {mode:o}")
                    total += member.size
                else:
                    raise Refused("unsafe-files", f"{name}: not a file or a folder")
    except tarfile.TarError as error:
        raise Refused("bad-package", f"app.tar: {error}") from None
    return total


def _texts(manifest: dict, field: str, required: bool = True) -> None:
    value = manifest.get(field)
    if value is None and not required:
        return
    if not isinstance(value, dict) or set(value) != {"en", "bn"} or not all(
            isinstance(v, str) and 0 < len(v) <= TEXT_MOST[field] for v in value.values()):
        raise Refused("bad-package", f"{field}: en and bn, each 1-{TEXT_MOST[field]} characters")


def check_manifest(manifest: dict) -> None:
    """Everything the manifest itself must be (its signature and files are checked by check())."""
    if manifest.get("kind") != KIND or manifest.get("format") != FORMAT:
        raise Refused("bad-package", "not an app of format 1")
    if not isinstance(manifest.get("id"), str) or len(manifest["id"]) > 64 or not ID.match(manifest["id"]):
        raise Refused("bad-package", "id")
    if not isinstance(manifest.get("version"), str) or not VERSION.match(manifest["version"]):
        raise Refused("bad-package", "version")
    _texts(manifest, "name")
    _texts(manifest, "summary")
    _texts(manifest, "changes")
    if "category" in manifest and manifest["category"] not in CATEGORIES:
        raise Refused("bad-package", f"category: one of {', '.join(CATEGORIES)}")
    try:
        made = datetime.fromisoformat(str(manifest.get("made", "")))
    except ValueError:
        made = None
    if made is None or made.tzinfo is None:
        raise Refused("bad-package", "made: a time with its offset (2026-11-04T18:00:00+06:00)")
    publisher = manifest.get("publisher") or {}
    if not PUBLISHER.match(str(publisher.get("id", ""))) or not str(publisher.get("name", "")).strip():
        raise Refused("bad-package", "publisher")
    needs = manifest.get("bluaos") or {}
    if not isinstance(needs.get("generation"), int) or not isinstance(needs.get("min_build"), int) or \
            not isinstance(needs.get("needs_blu"), bool):
        raise Refused("bad-package", "bluaos")
    entry = manifest.get("entry") or {}
    run = entry.get("run")
    if not isinstance(run, str) or not run or run.startswith("/") or ".." in Path(run).parts or \
            not isinstance(entry.get("args", []), list):
        raise Refused("bad-package", "entry")
    access = manifest.get("access")
    if not isinstance(access, list) or not all(isinstance(a, str) for a in access):
        raise Refused("bad-package", "access")
    unknown = [a for a in access if a not in ACCESS]
    if unknown:
        raise Refused("access-unknown", ", ".join(unknown))
    files = manifest.get("files")
    if not isinstance(files, list) or [f.get("name") for f in files if isinstance(f, dict)] != ["icon.png", "app.tar"]:
        raise Refused("bad-package", "files: icon.png then app.tar")
    for f in files:
        if not isinstance(f.get("size"), int) or f["size"] < 0 or not re.fullmatch(r"[0-9a-f]{64}", str(f.get("sha256"))):
            raise Refused("bad-package", f"files: {f.get('name')}")
    if not isinstance(manifest.get("installed_size"), int) or not re.fullmatch(r"[0-9a-f]{16}", str(manifest.get("signer"))):
        raise Refused("bad-package", "installed_size or signer")
    if not isinstance(manifest.get("test"), bool):
        raise Refused("bad-package", "test")


def meets(manifest: dict, bluaos_version: str, blu_build: int | None) -> None:
    """Whether a Blu AOS (A.B.C.D, and the Blu build inside it, if any) can run this app."""
    needs = manifest["bluaos"]
    parts = [int(p) for p in bluaos_version.split(".")] if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", bluaos_version or "") else None
    if parts is None:
        return                                           # a development copy: nothing to compare with
    if parts[0] != needs["generation"] or parts[2] < needs["min_build"]:
        raise Refused("needs-newer-bluaos", f"needs generation {needs['generation']}, build {needs['min_build']}")
    if needs["needs_blu"] and (blu_build is None or blu_build < int(needs.get("min_blu", 0))):
        raise Refused("needs-blu", f"needs Blu build {needs.get('min_blu', 0)}")


def check(path: Path, sha256: str | None = None, keys: dict | None = None, release: bool = False,
          catalogue: dict | None = None, bluaos_version: str = "", blu_build: int | None = None) -> dict:
    """Every check Blu AOS makes, in the contract's order; the manifest, or Refused(code). `keys` as trusted_keys();
    `release`: a release Blu AOS (a test-signed package is `test-signed`); `catalogue`: what the app server listed for
    it (id, version, access), compared with the signed manifest."""
    path = Path(path)
    size = path.stat().st_size
    if size > PACKAGE_MOST:
        raise Refused("bad-package", "over 1 GiB")
    if sha256 is not None and sha256_file(path) != sha256:
        raise Refused("checksum-mismatch")
    keys = trusted_keys(test=True) if keys is None else keys
    try:
        tar = tarfile.open(path, mode="r:")
    except (tarfile.TarError, OSError) as error:
        raise Refused("bad-package", str(error)) from None
    with tar:
        members = tar.getmembers()
        names = [m.name for m in members]
        if names[:2] != ["manifest.json", "manifest.sig"] or not members[0].isfile() or not members[1].isfile():
            raise Refused("bad-package", "manifest.json and manifest.sig must come first")
        if members[0].size > MANIFEST_MOST or members[1].size != SIGNATURE_SIZE:
            raise Refused("bad-package", "manifest or signature of the wrong size")
        body = tar.extractfile(members[0]).read()
        signature = tar.extractfile(members[1]).read()
        try:
            manifest = json.loads(body)
        except ValueError:
            raise Refused("bad-package", "the manifest is not JSON") from None
        if not isinstance(manifest, dict):
            raise Refused("bad-package", "the manifest is not an object")
        signer = str(manifest.get("signer", ""))
        if signer not in keys:
            raise Refused("untrusted-signer", signer)
        pem, is_test = keys[signer]
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import serialization
        try:
            serialization.load_pem_public_key(pem).verify(signature, body)
        except InvalidSignature:
            raise Refused("signature-invalid") from None
        if release and (is_test or manifest.get("test")):
            raise Refused("test-signed")
        check_manifest(manifest)
        if catalogue is not None:
            if catalogue.get("id") != manifest["id"] or catalogue.get("version") != manifest["version"]:
                raise Refused("wrong-package")
            if sorted(catalogue.get("access", [])) != sorted(manifest["access"]):
                raise Refused("access-mismatch")
        meets(manifest, bluaos_version, blu_build)
        if names != list(MEMBERS) or not all(m.isfile() for m in members):
            raise Refused("bad-package", "the members must be exactly manifest.json, manifest.sig, icon.png, app.tar")
        datas = {}
        for member, listed in zip(members[2:], manifest["files"]):
            data = tar.extractfile(member).read()
            if len(data) != listed["size"] or hashlib.sha256(data).hexdigest() != listed["sha256"]:
                raise Refused("bad-package", f"{member.name}: not the size or SHA-256 the manifest says")
            datas[member.name] = data
    icon = datas["icon.png"]
    if len(icon) > ICON_MOST or png_size(icon) != ICON_SIZE:
        raise Refused("bad-package", "icon.png: a 256 x 256 PNG of 256 KiB at most")
    total = check_tree(datas["app.tar"])
    if total != manifest["installed_size"]:
        raise Refused("bad-package", f"installed_size {manifest['installed_size']} but app.tar holds {total}")
    run = inner_name(manifest["entry"]["run"])
    with tarfile.open(fileobj=io.BytesIO(datas["app.tar"]), mode="r:") as tree:
        entry = next((m for m in tree.getmembers() if inner_name(m.name) == run), None)
    if entry is None or not entry.isfile() or not stat.S_IMODE(entry.mode) & 0o100:
        raise Refused("bad-package", f"entry {run}: not an executable file in app.tar")
    return manifest


# --- making one (the app builders' side) ----------------------------------------------------------------------------

def tree_tar(folder: Path) -> bytes:
    """app.tar from a folder: its files and folders, sorted, owned by nobody in particular, modes made 0644/0755."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for path in sorted(folder.rglob("*")):
            name = str(path.relative_to(folder))
            if path.is_symlink():
                raise SystemExit(f"appkg: {name} is a link: links are not allowed in an app")
            info = tar.gettarinfo(str(path), arcname=name)
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mtime = 0
            if path.is_dir():
                info.mode = 0o755
                tar.addfile(info)
            elif path.is_file():
                info.mode = 0o755 if path.stat().st_mode & 0o100 else 0o644
                with open(path, "rb") as data:
                    tar.addfile(info, data)
    return out.getvalue()


def pack(meta: dict, icon: bytes, folder: Path, private_pem: bytes, out: Path, test: bool) -> Path:
    from cryptography.hazmat.primitives import serialization
    key = serialization.load_pem_private_key(private_pem, password=None)
    public = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    tree = tree_tar(folder)
    installed = check_tree(tree)
    manifest = {**meta, "format": FORMAT, "kind": KIND, "installed_size": installed, "signer": key_id(public),
                "test": bool(test), "made": now(),
                "files": [{"name": "icon.png", "size": len(icon), "sha256": hashlib.sha256(icon).hexdigest()},
                          {"name": "app.tar", "size": len(tree), "sha256": hashlib.sha256(tree).hexdigest()}]}
    check_manifest(manifest)
    body = json.dumps(manifest, sort_keys=True, ensure_ascii=False, indent=1).encode()
    target = Path(out) / f"{manifest['id']}-{manifest['version']}.bluapp"
    if target.exists():
        raise SystemExit(f"appkg: {target} exists already: a version is never made twice")
    with tarfile.open(target, "w", format=tarfile.PAX_FORMAT) as tar:
        for name, data in (("manifest.json", body), ("manifest.sig", key.sign(body)), ("icon.png", icon), ("app.tar", tree)):
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(data), 0o644, int(time.time())
            tar.addfile(info, io.BytesIO(data))
    return target


def main(argv: list[str]) -> int:
    args = argv[1:]
    option = lambda name: args[args.index(name) + 1] if name in args else None       # noqa: E731
    if args[:1] == ["keyid"] and len(args) == 2:
        print(key_id(Path(args[1]).read_bytes()))
        return 0
    if args[:1] == ["check"] and len(args) >= 2:
        keys = trusted_keys(Path(option("--keys")), test=True) if option("--keys") else None
        try:
            manifest = check(Path(args[1]), sha256=option("--sha256"), keys=keys, release="--release" in args)
        except Refused as refused:
            print(f"REFUSED {refused.code}" + (f": {refused.detail}" if refused.detail else ""))
            return 1
        print(f"OK {manifest['id']} {manifest['version']} ({manifest['name']['en']}), signer {manifest['signer']}"
              f"{' (test key)' if manifest['test'] else ''}, access: {', '.join(manifest['access']) or 'none'}")
        return 0
    if args[:1] == ["pack"] and len(args) >= 4 and option("--key"):
        meta = json.loads(Path(args[1]).read_text())
        target = pack(meta, Path(args[2]).read_bytes(), Path(args[3]), Path(option("--key")).read_bytes(),
                      Path(option("--out") or "."), test="--release" not in args)
        print(target)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))

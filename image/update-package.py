"""Make a version's update package, on the build laptop (bluaos/updatepkg.py says what one is):

    python3 image/update-package.py SOURCE VERSION [--record version.json] [--key KEY] [--out DIR] [--public PUB]

SOURCE is the version's .iso (its /bluaos/ folder holds what a system copy is: vmlinuz, initrd, system.verity,
system.erofs and roothash; xorriso takes them out), or a folder holding those five files. VERSION is A.B.C.D. The build's
record (out/version-A.B.C.D.json, or the stored docs/version.json) gives the channel, the commit and the day; without one
the manifest leaves them empty. KEY is the update signing key (default ~/bluaos-build/keys/update-signing.pem, the
build laptop's own: image/update-key.py made it). The package is DIR/bluaos-VERSION.update (DIR: beside SOURCE),
with DIR/bluaos-VERSION.update.sha256; neither is ever overwritten.

Before it says it is done, the package is read back and checked as a Blu AOS would check it (signature, sizes, every
SHA-256), with the public key in this repository (or PUB, for the tests): a package that key does not take is never
left.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bluaos import updatepkg  # noqa: E402

DEFAULT_KEY = Path.home() / "bluaos-build/keys/update-signing.pem"
PARTS = updatepkg.FILES + ("roothash",)


def fail(message: str) -> None:
    print(f"update-package: {message}", file=sys.stderr)
    sys.exit(1)


def take_out_of_iso(iso: Path, into: Path) -> None:
    """The five files out of the image's /bluaos/ (xorriso reads the ISO 9660 file system; nothing is mounted)."""
    xorriso = shutil.which("xorriso") or str(Path.home() / "bluaos-build/tools/root/usr/bin/xorriso")
    env = dict(os.environ)
    tools = Path.home() / "bluaos-build/tools/root/usr/lib/x86_64-linux-gnu"
    if tools.is_dir():
        env["LD_LIBRARY_PATH"] = f"{tools}:{env.get('LD_LIBRARY_PATH', '')}".rstrip(":")
    command = [xorriso, "-osirrox", "on", "-indev", str(iso)]
    for name in PARTS:
        command += ["-extract", f"/bluaos/{name}", str(into / name)]
    done = subprocess.run(command, capture_output=True, text=True, env=env)
    missing = [name for name in PARTS if not (into / name).is_file()]
    if done.returncode != 0 or missing:
        fail(f"{iso} has no system copy in /bluaos ({', '.join(missing) or done.stderr.strip()[-200:]})")


def main(argv: list[str]) -> int:
    args, options = [], {}
    rest = iter(argv[1:])
    for word in rest:
        if word in ("--record", "--key", "--out", "--public"):
            options[word] = next(rest, "")
        else:
            args.append(word)
    if len(args) != 2:
        fail("give the image (or a folder) and the version: update-package.py bluaos-1.1.12.0.iso 1.1.12.0")
    source, version = Path(args[0]), args[1]
    try:
        updatepkg.version_tuple(version)
    except updatepkg.Refused:
        fail(f"{version} is not a version (A.B.C.D)")
    key = Path(options.get("--key") or DEFAULT_KEY).expanduser()
    if not key.is_file():
        fail(f"no signing key at {key} (made once with image/update-key.py)")
    out = Path(options.get("--out") or (source if source.is_dir() else source.parent))
    target = out / f"bluaos-{version}.update"
    if target.exists() or Path(f"{target}.sha256").exists():
        fail(f"{target} is there already: not overwritten")
    channel, commit, date = "Internal", "", ""
    if options.get("--record"):
        import json
        record = json.loads(Path(options["--record"]).read_text())
        if record.get("version") != version:
            fail(f"{options['--record']} is the record of {record.get('version')}, not {version}")
        channel, commit, date = record.get("channel", channel), record.get("commit", ""), record.get("date", "")

    work = None
    if source.is_dir():
        folder = source
    else:
        work = Path(tempfile.mkdtemp(prefix="bluaos-update-", dir=out))
        folder = work
        take_out_of_iso(source, folder)
    try:
        roothash = (folder / "roothash").read_text().strip()
        files = {}
        for name in updatepkg.FILES:
            files[name] = updatepkg.file_digest(folder / name)
            print(f"  {name}: {files[name][0]} bytes, {files[name][1]}")
        manifest = updatepkg.make_manifest(version, roothash, files, channel=channel, commit=commit, date=date,
                                           made=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        try:
            updatepkg.check_manifest(__import__("json").loads(manifest))
        except updatepkg.Refused as refused:
            fail(f"this would not be a package a Blu AOS takes: {refused}")
        signature = updatepkg.sign(manifest, key.read_bytes())
        updatepkg.write_package(target, manifest, signature, {name: folder / name for name in updatepkg.FILES})
    finally:
        if work is not None:
            shutil.rmtree(work, ignore_errors=True)
    public = Path(options["--public"]).read_bytes() if options.get("--public") else None
    try:
        updatepkg.check_file(target, public)
    except updatepkg.Refused as refused:
        target.unlink()
        fail(f"the package did not check as a Blu AOS checks one ({refused}): nothing kept. Is {key} the key whose "
             f"public half is bluaos/data/update-key.pub?")
    size, digest = updatepkg.file_digest(target)
    Path(f"{target}.sha256").write_text(f"{digest}  {target.name}\n")
    os.chmod(target, 0o444)
    print(f"made {target} ({size} bytes, {digest}): signed, and checked as a Blu AOS checks it")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

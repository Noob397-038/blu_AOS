"""Blu AOS's update server, on the build laptop, for machines on the same local network:

    python3 image/update-server.py [--store /srv/bluaos/Versions] [--port 8470]
    python3 image/update-server.py --store /srv/bluaos/Test --port 8471 --public TEST.pub     the TEST channel: packages
                                               signed with a build machine's TEST key, for test-key Blu AOS; apart from
                                               the real store, which it never serves

It offers the update packages in the version store (Versions/BluAOS-A.B.C.D/bluaos-A.B.C.D.update, made by
image/update-package.py) to Blu AOS's Settings > Updates (bluaos/update.py), over plain HTTP:

    GET /v1/index.json                         every package it offers: version, channel, build, size, and its manifest
                                               and signature (base64), for the machine to check before it asks for more
    GET /v1/packages/bluaos-A.B.C.D.update     one package

and nothing else: no listing, no other file, never a link. It offers only signed packages: each one is checked, as a Blu
AOS checks one (bluaos/updatepkg.py: the signature with the public key in this repository, then every file's size and
SHA-256), before it is listed, and checked again whenever the file changes; a package in the wrong version's folder, one
that does not check, or one being written (.part) is never offered. The machines check everything again themselves:
this is the first line, not the only one. It answers only computers on the local network (private, link-local or this
machine's own addresses); any other gets 403. Checked packages are remembered between runs (CACHE) by their size, time
and inode, so a restart does not read every package again.
"""

import argparse
import http.server
import ipaddress
import json
import os
import re
import socket
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bluaos import updatepkg  # noqa: E402

STORE = Path("/srv/bluaos/Versions")
PORT = 8470
CACHE = Path.home() / "bluaos-build/update-server-cache.json"
RESCAN = 60
PACKAGE_PATH = re.compile(r"/v1/packages/bluaos-(\d{1,4}\.\d{1,4}\.\d{1,6}\.\d{1,6})\.update")
BLOCK = 1 << 20


def local_client(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return (ip.is_private or ip.is_link_local or ip.is_loopback) and not ip.is_multicast and not ip.is_unspecified


def identity(info: os.stat_result) -> list:
    return [info.st_size, info.st_mtime_ns, info.st_ino]


class Offers:
    """The packages offered: checked once each, again when they change."""

    def __init__(self, store: Path, cache: Path | None = None, public_key_pem: bytes | None = None, log=print):
        self.store, self.cache, self.public_key_pem, self.log = store, cache, public_key_pem, log
        self.lock = threading.Lock()
        self.offered: dict[str, dict] = {}          # version -> {path, identity, manifest, signature, size, ...}
        self.known: dict[str, dict] = self._load()  # path -> {identity, manifest, signature} or {identity, refused}

    def _load(self) -> dict:
        if self.cache is None:
            return {}
        try:
            return json.loads(self.cache.read_text())
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        if self.cache is not None:
            part = self.cache.with_name(self.cache.name + ".part")
            part.write_text(json.dumps(self.known, indent=1))
            os.replace(part, self.cache)

    def scan(self) -> None:
        found: dict[str, dict] = {}
        for folder in sorted(self.store.glob("BluAOS-*")):
            version = folder.name.removeprefix("BluAOS-")
            path = folder / f"bluaos-{version}.update"
            try:
                info = os.lstat(path)
            except OSError:
                continue
            if not stat.S_ISREG(info.st_mode):
                self.log(f"not offered: {path} is not a plain file")
                continue
            entry = self.known.get(str(path))
            if not entry or entry.get("identity") != identity(info):
                entry = self._check(path, version, info)
                self.known[str(path)] = entry
                self._save()
            if "refused" not in entry:
                found[version] = {**entry, "path": str(path), "size": info.st_size}
        with self.lock:
            gone = set(self.offered) - set(found)
            new = set(found) - set(self.offered)
            self.offered = found
        for version in sorted(new):
            self.log(f"offered: {version}")
        for version in sorted(gone):
            self.log(f"no longer offered: {version}")

    def _check(self, path: Path, version: str, info: os.stat_result) -> dict:
        self.log(f"checking {path} ...")
        try:
            manifest_bytes, signature, manifest = updatepkg.head_of_file(path, self.public_key_pem)
            if manifest["version"] != version:
                raise updatepkg.Refused("misplaced", f"{manifest['version']} in {version}'s folder")
            updatepkg.check_file(path, self.public_key_pem)
        except (updatepkg.Refused, OSError) as error:
            self.log(f"not offered: {path}: {error}")
            return {"identity": identity(info), "refused": str(error)}
        return {"identity": identity(info), "manifest": updatepkg.encode_signature(manifest_bytes),
                "signature": updatepkg.encode_signature(signature), "channel": manifest.get("channel", ""),
                "build": manifest.get("build", {})}

    def index(self) -> bytes:
        with self.lock:
            offered = dict(self.offered)
        updates = [{"version": version, "channel": entry["channel"], "build": entry["build"], "size": entry["size"],
                    "manifest": entry["manifest"], "signature": entry["signature"],
                    "package": f"/v1/packages/bluaos-{version}.update"}
                   for version, entry in sorted(offered.items(), key=lambda item: updatepkg.version_tuple(item[0]))]
        return (json.dumps({"format": updatepkg.FORMAT, "updates": updates}, indent=1) + "\n").encode()

    def package(self, version: str) -> tuple[Path, int] | None:
        """The package's path and size, if it is offered and has not changed since it was checked."""
        with self.lock:
            entry = self.offered.get(version)
        if entry is None:
            return None
        try:
            info = os.lstat(entry["path"])
        except OSError:
            return None
        if not stat.S_ISREG(info.st_mode) or identity(info) != entry["identity"]:
            return None                                  # changed since it was checked: the next scan checks it again
        return Path(entry["path"]), info.st_size


class Handler(http.server.BaseHTTPRequestHandler):
    offers: Offers
    server_version = "BluAOS-update"
    sys_version = ""

    def do_GET(self):
        if not local_client(self.client_address[0]):
            self.send_error(403, "the local network only")
            return
        if self.path == "/v1/index.json":
            body = self.offers.index()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        match = PACKAGE_PATH.fullmatch(self.path)
        found = self.offers.package(match.group(1)) if match else None
        if found is None:
            self.send_error(404)
            return
        path, size = found
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(size))
        self.end_headers()
        with open(path, "rb") as handle:
            for block in iter(lambda: handle.read(BLOCK), b""):
                try:
                    self.wfile.write(block)
                except (BrokenPipeError, ConnectionResetError):
                    return                                   # the machine stopped: it refused it, or was cancelled

    def do_HEAD(self):
        self.send_error(405)

    do_POST = do_PUT = do_DELETE = do_HEAD

    def log_message(self, form, *args):
        print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {self.client_address[0]} {form % args}", flush=True)


class Quiet(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


def lan_addresses() -> list[str]:
    """This laptop's own addresses on its networks now (IPv4, not loopback): what a machine types in Settings › Updates.
    They change with the network (the router gives them), so they are looked up at every start."""
    try:
        done = subprocess.run(["ip", "-4", "-o", "addr", "show", "scope", "global"], capture_output=True, text=True,
                              timeout=5)
        found = [line.split()[3].split("/")[0] for line in done.stdout.splitlines() if len(line.split()) > 3]
    except (OSError, subprocess.TimeoutExpired):
        found = []
    if not found:                     # no `ip`: the address a packet out would leave from (nothing is sent)
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.connect(("192.168.0.1", 9))
                found = [probe.getsockname()[0]]
        except OSError:
            found = []
    return [a for a in found if local_client(a) and not ipaddress.ip_address(a).is_loopback]


def type_this(address: str, port: int) -> list[str]:
    """What the server says as it starts: the address to type on a machine, as it is to be typed."""
    shown = (lambda a: a if port == PORT else f"{a}:{port}")
    if address in ("127.0.0.1", "::1", "localhost"):
        return [f"update server: this laptop only ({address}); a VM on it types {shown('10.0.2.2')} in Settings › Updates"]
    if address:
        return [f"Type this in Settings › Updates: {shown(address)}"]
    addresses = lan_addresses()
    if not addresses:
        return ["update server: this laptop is on no network now: connect it, and start the server again"]
    lines = [f"Type this in Settings › Updates: {shown(addresses[0])}"]
    lines += [f"  (or, on its other network: {shown(a)})" for a in addresses[1:]]
    return lines + ["  The computer has to be on the same network (Wi-Fi) as this laptop."]


def serve(store: Path, port: int, address: str = "", cache: Path | None = CACHE, public_key_pem: bytes | None = None,
          ready=None) -> None:
    offers = Offers(store, cache, public_key_pem, log=lambda line: print(line, flush=True))
    offers.scan()

    def again():
        while True:
            time.sleep(RESCAN)
            offers.scan()
    threading.Thread(target=again, daemon=True).start()
    handler = type("Bound", (Handler,), {"offers": offers})
    server = Quiet((address, port), handler)
    print(f"update server: {len(offers.offered)} package(s) offered on port {server.server_address[1]}", flush=True)
    for line in type_this(address, server.server_address[1]):
        print(line, flush=True)
    if ready is not None:
        ready(server)
    server.serve_forever()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Blu AOS's update server (the local network only)")
    parser.add_argument("--store", type=Path, default=STORE)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--address", default="", help="the address to listen on (default: every one of this laptop's)")
    parser.add_argument("--public", type=Path, help="check packages with this public key instead of the release key: "
                        "the TEST channel (a build machine's TEST key), never on the real store's port")
    parser.add_argument("--cache", type=Path, default=None, help=f"where checked packages are remembered (default {CACHE})")
    options = parser.parse_args(argv[1:])
    if not options.store.is_dir():
        print(f"update server: no version store at {options.store}", file=sys.stderr)
        return 1
    public = None
    if options.public is not None:
        if options.port == PORT:
            print(f"update server: a TEST key is never served on {PORT}, the real store's port (the test channel is "
                  "8471)", file=sys.stderr)
            return 2
        public = options.public.read_bytes()
        updatepkg.public_key(public)                    # a key that is not one stops it here, not at the first package
    cache = options.cache or (CACHE if public is None else CACHE.with_name(f"update-server-cache-{options.port}.json"))
    serve(options.store, options.port, options.address, cache=cache, public_key_pem=public)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

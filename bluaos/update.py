"""Blu AOS's updates on the machine: the root side (bluaos-update.service and bluaos-update-commit.service).

    python3 -m bluaos.update request    do what the shell asked (bluaos-update.path starts it): check, install, cancel
    python3 -m bluaos.update commit     at every start: keep a new copy that came up, or say that it did not

A machine has two system copies, A and B (bluaos/installer/layout.py): it runs one, and the other takes the next
version. An update goes so:
  1. check: the update server's offer (GET /v1/index.json) is read, and each manifest in it checked (bluaos/updatepkg.py:
     signed with OceanBlu's key, this generation, newer than what runs). The newest is offered.
  2. install: the package is streamed from the server into the copy that is not running, every file checked against the
     signed manifest as it arrives; the copy is then read back from the disk and checked block by block against the
     signed root hash (veritysetup verify).
  3. its kernel, start-up system and root hash go on the boot partition (bluaos/<slot>/), and GRUB's environment says to
     try that copy once (bluaos_try); the copy that runs now stays the one GRUB starts (bluaos_slot).
  4. at the next start GRUB starts the new copy, clearing the try first (bluaos/installer/bootcfg.py): whatever goes
     wrong from there, the start after is the old copy.
  5. the new copy, once its shell is up (the shell marks READY), makes itself the copy GRUB starts, and writes GRUB's
     config from its own code. If it is not up within COMMIT_WAIT, it starts the computer again, into the old copy.
  6. the old copy, started after a try that never committed, says that the update did not start.
Home (the Data volume), State (/etc's and /var's own changes) and everything else of the person's are never touched:
both copies use them. Nothing is half-done: until step 3 has finished, GRUB is never asked to start the other copy, and
before anything is written there its boot files are taken away.

The shell's side (bluaos/updates.py) writes REQUEST (blu may write it; nothing in it is trusted: only "check",
"install" of a version the server offers, and "cancel", from an update server on the local network) and reads STATUS.
"""

import http.client
import ipaddress
import json
import os
import socket
import stat
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from bluaos import updatepkg, version
from bluaos.installer import bootcfg

COMMIT_WAIT = 600            # seconds a new copy has to bring its shell up before the old one is started again
PORT = 8470                  # the update server's (image/update-server.py)
INDEX_MOST = 1 << 20
REQUEST_MOST = 4096
TIMEOUT = 30
JOBS = ("check", "install", "cancel")


@dataclass
class Places:
    """Where everything is (moved for the tests)."""
    request: Path = Path("/var/lib/bluaos/update/request.json")      # the shell's (blu writes it)
    status: Path = Path("/run/bluaos/update/status.json")            # ours, for the shell to read
    state: Path = Path("/var/lib/bluaos/update-state/state.json")    # ours, kept on State across starts
    staging: Path = Path("/var/lib/bluaos/update-state/staging")     # the new kernel and initrd, until they go to boot
    ready: Path = Path("/run/bluaos/session/ready")                  # the shell, once it is up
    devices: Path = Path("/dev/disk/bluaos")                         # this installation's own parts
    boot_mount: Path = Path("/run/bluaos/update/boot")
    cmdline: Path = Path("/proc/cmdline")
    boot: Path | None = None             # the tests: a folder standing for the boot partition, nothing mounted


class Failed(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


class Cancelled(Exception):
    pass


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _write_json(path: Path, data: dict, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(data, indent=1) + "\n")
    os.chmod(part, mode)
    os.replace(part, path)


def _read_json(path: Path, most: int = 1 << 20) -> dict:
    """A JSON object from a plain file of at most `most` bytes, or {}. The request lies in a folder blu may write:
    a link is not followed, and a FIFO or a device is not waited on."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return {}
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_size > most:
            return {}
        data = json.loads(os.read(descriptor, most + 1)[:most])
    except (OSError, ValueError):
        return {}
    finally:
        os.close(descriptor)
    return data if isinstance(data, dict) else {}


# --- the update server: on the local network only ---------------------------------------------------------------------

def server_address(text: str) -> tuple[str, int]:
    """host and port of an update server written as http://host[:port] (no path, no user): Failed("server") if not."""
    try:
        parts = urlsplit((text or "").strip())
        port = parts.port or PORT
    except ValueError:
        raise Failed("server", "not an address") from None
    if parts.scheme != "http" or not parts.hostname or parts.username or parts.password or parts.query \
            or parts.fragment or parts.path not in ("", "/"):
        raise Failed("server", "an update server is http://name-or-address[:port]")
    return parts.hostname, port


def local_addresses(host: str, port: int) -> list[str]:
    """The server's addresses, every one of them on the local network (private, link-local or this machine): updates
    come from OceanBlu's own server on the same network, never from the internet (the pre-release checklist)."""
    try:
        found = {info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except OSError:
        from bluaos.testchannel import FALLBACK          # an office name that does not resolve: its last address
        if host not in FALLBACK:
            raise Failed("unreachable", f"{host} cannot be found") from None
        found = {FALLBACK[host]}
    for address in found:
        ip = ipaddress.ip_address(address.split("%")[0])
        if not (ip.is_private or ip.is_link_local or ip.is_loopback) or ip.is_multicast or ip.is_unspecified:
            raise Failed("not-local", f"{host} is {address}, not on the local network")
    return sorted(found)


class Server:
    """One update server, reached at the address it was found at (not looked up again: what was checked is used)."""

    def __init__(self, text: str):
        self.host, self.port = server_address(text)
        self.address = local_addresses(self.host, self.port)[0]

    def get(self, path: str) -> http.client.HTTPResponse:
        connection = http.client.HTTPConnection(self.address, self.port, timeout=TIMEOUT)
        try:
            connection.request("GET", path, headers={"Host": f"{self.host}:{self.port}", "User-Agent": "Blu AOS"})
            response = connection.getresponse()
        except OSError as error:
            raise Failed("unreachable", str(error)) from None
        if response.status != 200:
            raise Failed("unreachable", f"{path}: HTTP {response.status}")
        return response

    def index(self) -> dict:
        body = self.get("/v1/index.json").read(INDEX_MOST + 1)
        if len(body) > INDEX_MOST:
            raise Failed("server", "the index is too large")
        try:
            index = json.loads(body)
        except ValueError:
            raise Failed("server", "the index is not JSON") from None
        if not isinstance(index, dict) or not isinstance(index.get("updates"), list):
            raise Failed("server", "not an update server's index")
        return index


def best_offer(index: dict, current: str, public_key_pem: bytes | None = None) -> tuple[dict | None, bytes, str]:
    """The newest update in the server's index that this Blu AOS may take: (manifest, its bytes, ""); or (None, b"", why)
    when there is none ("up-to-date", or the refusal of the best that was offered)."""
    best, best_bytes, why = None, b"", "up-to-date"
    for entry in index["updates"][:256]:
        if not isinstance(entry, dict):
            continue
        try:
            manifest_bytes = updatepkg.decode_signature(entry.get("manifest", ""))
            manifest = updatepkg.verify(manifest_bytes, updatepkg.decode_signature(entry.get("signature", "")),
                                        public_key_pem)
            updatepkg.check_offer(manifest, current)
        except updatepkg.Refused as refused:
            if refused.code not in ("older", "same", "generation") and why == "up-to-date":
                why = refused.code                       # something offered that is not ours: said, never taken
            continue
        if best is None or updatepkg.newer(manifest["version"], best["version"]):
            best, best_bytes = manifest, manifest_bytes
    return best, best_bytes, ("" if best else why)


# --- the machine: its two copies, its boot partition ------------------------------------------------------------------

def running_slot(places: Places) -> str:
    for word in places.cmdline.read_text().split():
        if word in ("bluaos.slot=a", "bluaos.slot=b"):
            return word[-1]
    raise Failed("not-installed", "not started from an installed disk (no bluaos.slot)")


def other(slot: str) -> str:
    return "b" if slot == "a" else "a"


class Boot:
    """The boot partition, mounted while it is worked on (or the tests' folder)."""

    def __init__(self, places: Places):
        self.places = places
        self.mounted = False

    def __enter__(self) -> Path:
        if self.places.boot is not None:
            return self.places.boot
        where = self.places.boot_mount
        where.mkdir(parents=True, exist_ok=True)
        done = subprocess.run(["mount", "-t", "vfat", "-o", "nosuid,nodev,noexec,umask=0077",
                               str(self.places.devices / "boot"), str(where)], capture_output=True, text=True)
        if done.returncode != 0:
            raise Failed("boot", f"the boot partition cannot be mounted: {done.stderr.strip()}")
        self.mounted = True
        return where

    def __exit__(self, *_exc) -> None:
        if self.mounted:
            subprocess.run(["sync"], check=False)
            subprocess.run(["umount", str(self.places.boot_mount)], check=False)


def read_env(boot: Path) -> dict[str, str]:
    try:
        return bootcfg.read_grubenv((boot / "boot/grub/grubenv").read_bytes())
    except OSError:
        return {}


def write_env(boot: Path, slot: str, try_slot: str = "") -> None:
    """GRUB's environment, rewritten where it is (GRUB writes it in place, so it must stay one 1024-byte block)."""
    path = boot / "boot/grub/grubenv"
    block = bootcfg.grubenv(slot, try_slot)
    with open(path, "r+b" if path.exists() else "wb") as handle:
        handle.write(block)
        handle.truncate(len(block))
        handle.flush()
        os.fsync(handle.fileno())


def _write_file(path: Path, data: bytes) -> None:
    part = path.with_name(path.name + ".new")
    with open(part, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(part, path)


def _copy_file(source: Path, path: Path) -> None:
    part = path.with_name(path.name + ".new")
    with open(source, "rb") as reader, open(part, "wb") as writer:
        for block in iter(lambda: reader.read(updatepkg.CHUNK), b""):
            writer.write(block)
        writer.flush()
        os.fsync(writer.fileno())
    os.replace(part, path)


class Device:
    """A partition to write a file into, from its start, never past its end."""

    def __init__(self, path: Path, size: int):
        self.handle = open(path, "r+b", buffering=0)
        room = self.handle.seek(0, os.SEEK_END)
        self.handle.seek(0)
        if size > room:
            self.handle.close()
            raise Failed("too-large", f"{size} bytes do not fit in {path} ({room})")

    def write(self, data: bytes) -> int:
        view, done = memoryview(data), 0
        while done < len(view):
            done += self.handle.write(view[done:])
        return done

    def close(self) -> None:
        os.fsync(self.handle.fileno())
        self.handle.close()


class StagedFile:
    def __init__(self, path: Path):
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.handle = open(path, "wb")

    def write(self, data: bytes) -> int:
        return self.handle.write(data)

    def close(self) -> None:
        self.handle.flush()
        os.fsync(self.handle.fileno())
        self.handle.close()


# --- the updater ------------------------------------------------------------------------------------------------------

class Updater:
    def __init__(self, places: Places | None = None, current: str | None = None, public_key_pem: bytes | None = None,
                 verify_copy=None, reboot=None, sleep=time.sleep, clock=time.monotonic):
        self.places = places or Places()
        self.current = version.current().number if current is None else current
        self.public_key_pem = public_key_pem
        self.verify_copy = verify_copy or self._veritysetup
        self.reboot = reboot or (lambda: subprocess.run(["systemctl", "reboot"], check=False))
        self.sleep, self.clock = sleep, clock
        self.status = _read_json(self.places.status)
        self.state = _read_json(self.places.state)

    # what is said, and kept
    def _say(self, **changes) -> None:
        self.status.update(changes)
        self.status["updated"] = now()
        _write_json(self.places.status, self.status, 0o644)

    def _keep(self) -> None:
        _write_json(self.places.state, self.state, 0o600)

    def _job(self, job_id: int, what: str, phase: str, **fields) -> None:
        self._say(job={"id": job_id, "do": what, "phase": phase, **fields})

    def _overview(self, boot: Path | None = None) -> None:
        """What the shell shows when nothing is going on: which copy runs, which version each has, what is waiting."""
        slot = running_slot(self.places)
        env = read_env(boot) if boot is not None else {}
        slots = self.state.setdefault("slots", {})
        if slots.get(slot, {}).get("version") != self.current:
            slots[slot] = {"version": self.current}          # what runs is known for sure: kept
            self._keep()
        pending = self.state.get("pending")
        ready = pending if pending and env.get("bluaos_try") == pending.get("slot") else None
        self._say(slot=slot, committed=env.get("bluaos_slot", self.status.get("committed", slot)), version=self.current,
                  ready={"version": ready["version"]} if ready else None, last=self.state.get("last"))

    # the shell's requests
    def handle_requests(self) -> None:
        try:
            self._requests()
        finally:
            try:
                with Boot(self.places) as boot:
                    self._overview(boot)                 # whatever happened, what the shell shows is up to date
            except (Failed, OSError):
                pass

    def _requests(self) -> None:
        handled = self.status.get("job", {}).get("id")
        for _round in range(16):                     # a request that came while one was being done is done next
            request = _read_json(self.places.request, REQUEST_MOST)
            job_id = request.get("id")
            if not isinstance(job_id, int) or job_id == handled or request.get("do") not in JOBS:
                return
            handled = job_id
            what = request["do"]
            if what == "cancel":
                continue                             # nothing was running (a running install looks for it itself)
            try:
                server = Server(str(request.get("server", "")))
                self._job(job_id, what, "checking", server=f"{server.host}:{server.port}")
                offer, offer_bytes, why = best_offer(server.index(), self.current, self.public_key_pem)
                if what == "check":
                    self._job(job_id, what, "done", result="available" if offer else why,
                              offer=self._offer(offer) if offer else None)
                    continue
                if not offer or offer["version"] != request.get("version"):
                    raise Failed("gone", f"{request.get('version')} is not offered now")
                self.install(job_id, server, offer, offer_bytes)
            except Cancelled:
                self._job(job_id, what, "done", result="cancelled")
            except (Failed, updatepkg.Refused) as error:
                self._job(job_id, what, "failed", error=error.code, detail=str(error)[:300])
            except OSError as error:
                self._job(job_id, what, "failed", error="io", detail=str(error)[:300])

    @staticmethod
    def _offer(manifest: dict) -> dict:
        return {"version": manifest["version"], "channel": manifest.get("channel", ""),
                "build": manifest.get("build", {}), "size": updatepkg.sizes(manifest)}

    def _cancelled(self, job_id: int) -> bool:
        request = _read_json(self.places.request, REQUEST_MOST)
        return request.get("do") == "cancel" and isinstance(request.get("id"), int) and request["id"] > job_id

    # step 2 and 3: the new version into the other copy, then onto the boot partition
    def install(self, job_id: int, server: Server, manifest: dict, manifest_bytes: bytes) -> None:
        slot = running_slot(self.places)
        target = other(slot)
        with Boot(self.places) as boot:
            env = read_env(boot)
            if env.get("bluaos_slot", "a") != slot:
                raise Failed("busy", "this copy is on trial: restart first")
            # Before a byte of it is written, the other copy can no longer be started: its boot files go, and no try.
            self._unstage(boot, target, slot)
        self.state["pending"] = None
        self.state.setdefault("slots", {})[target] = {"version": None}
        self._keep()
        total = updatepkg.sizes(manifest)
        self._job(job_id, "install", "downloading", version=manifest["version"], progress=0.0, size=total)
        said = [0.0]

        def progress(done: int) -> None:
            share = done / total
            if share - said[0] >= 0.01 or done == total:
                said[0] = share
                self._job(job_id, "install", "downloading", version=manifest["version"], progress=round(share, 3),
                          size=total)
                if self._cancelled(job_id):
                    raise Cancelled()

        devices = self.places.devices
        staging = self.places.staging

        def sink(name: str, size: int):
            if name == "system.erofs":
                return Device(devices / f"system-{target}", size)
            if name == "system.verity":
                return Device(devices / f"hash-{target}", size)
            return StagedFile(staging / name)

        response = server.get(f"/v1/packages/bluaos-{manifest['version']}.update")
        updatepkg.read_package(response, self.current, sink, self.public_key_pem, expect=manifest_bytes,
                               progress=progress)
        # Read back from the disk: what will start is checked, not what was sent.
        self._job(job_id, "install", "verifying", version=manifest["version"])
        for entry in manifest["files"]:
            if entry["name"] in ("vmlinuz", "initrd") and updatepkg.file_digest(staging / entry["name"]) != \
                    (entry["size"], entry["sha256"]):
                raise Failed("write", f"{entry['name']} did not read back as written")
        self.verify_copy(devices / f"system-{target}", devices / f"hash-{target}", manifest["roothash"])
        self._job(job_id, "install", "staging", version=manifest["version"])
        with Boot(self.places) as boot:
            folder = boot / "bluaos" / target
            folder.mkdir(parents=True, exist_ok=True)
            _copy_file(staging / "vmlinuz", folder / "vmlinuz")
            _copy_file(staging / "initrd", folder / "initrd")
            _write_file(folder / "version", (manifest["version"] + "\n").encode())
            _write_file(folder / "boot.cfg", bootcfg.slot_cfg(manifest["roothash"]).encode())   # last: now it starts
            write_env(boot, slot, target)
            self.state["pending"] = {"slot": target, "version": manifest["version"], "from": self.current,
                                     "staged": now()}
            self.state["slots"][target] = {"version": manifest["version"]}
            self._keep()
            self._overview(boot)
        for name in ("vmlinuz", "initrd"):
            (staging / name).unlink(missing_ok=True)
        self._job(job_id, "install", "done", result="ready", version=manifest["version"])

    @staticmethod
    def _unstage(boot: Path, target: str, slot: str) -> None:
        folder = boot / "bluaos" / target
        for name in ("boot.cfg", "version", "vmlinuz", "initrd"):
            (folder / name).unlink(missing_ok=True)
        write_env(boot, slot, "")

    @staticmethod
    def _veritysetup(data: Path, tree: Path, roothash: str) -> None:
        done = subprocess.run(["veritysetup", "verify", str(data), str(tree), roothash], capture_output=True, text=True,
                              timeout=3600)
        if done.returncode != 0:
            raise Failed("verify", f"the new copy does not match its root hash ({done.stderr.strip()[:200]})")

    # steps 5 and 6: at every start
    def commit(self) -> None:
        slot = running_slot(self.places)
        pending = self.state.get("pending")
        with Boot(self.places) as boot:
            env = read_env(boot)
            on_trial = bool(pending) and pending.get("slot") == slot and env.get("bluaos_slot", "a") != slot
            if pending and pending.get("slot") == slot and env.get("bluaos_slot", "a") == slot:
                # Kept already (GRUB's environment says so) though the record was not finished: finish it.
                self.state["last"] = {"result": "installed", "version": self.current, "from": pending.get("from"),
                                      "at": now()}
                self.state["pending"] = None
                self._keep()
            elif pending and not on_trial and pending.get("slot") != slot and \
                    env.get("bluaos_try") != pending.get("slot"):
                # The other copy was tried and never made itself the one to start: it did not come up.
                self.state["last"] = {"result": "fell-back", "version": pending["version"], "back_on": self.current,
                                      "at": now()}
                self.state["pending"] = None
                self.state.setdefault("slots", {})[pending["slot"]] = {"version": None, "failed": pending["version"]}
                self._keep()
            self._overview(boot)
        if not on_trial:
            return
        started = self.clock()
        while not self.places.ready.exists():
            if self.clock() - started > COMMIT_WAIT:
                print(f"bluaos update: {self.current} did not come up in {COMMIT_WAIT} s: starting the old copy again",
                      file=sys.stderr, flush=True)
                self.reboot()
                return
            self.sleep(2)
        with Boot(self.places) as boot:
            write_env(boot, slot, "")
            config = boot / "boot/grub/grub.cfg"
            wanted = bootcfg.main_cfg().encode()
            if config.exists() and config.read_bytes() != wanted:
                _write_file(config, wanted)              # the boot config, as this (now kept) version writes it
            self.state["last"] = {"result": "installed", "version": self.current, "from": pending.get("from"),
                                  "at": now()}
            self.state["pending"] = None
            self.state.setdefault("slots", {})[slot] = {"version": self.current}
            self._keep()
            self._overview(boot)
        print(f"bluaos update: {self.current} is kept (copy {slot.upper()})", file=sys.stderr, flush=True)


def main(argv: list[str]) -> int:
    what = argv[1] if len(argv) > 1 else ""
    updater = Updater()
    try:
        if what == "request":
            updater.handle_requests()
        elif what == "commit":
            updater.commit()
        elif what == "status":
            with Boot(updater.places) as boot:
                updater._overview(boot)
        else:
            print("python3 -m bluaos.update request|commit|status", file=sys.stderr)
            return 2
    except Failed as failed:
        print(f"bluaos update: {failed}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

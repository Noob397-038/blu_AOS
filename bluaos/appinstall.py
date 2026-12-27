"""Apps, the system's side (docs/contract/APP-PACKAGE.md, "How Blu AOS installs an app"): run as root by
bluaos-apps.service whenever the shell asks (bluaos-apps.path), the way bluaos/update.py takes updates.

    python3 -m bluaos.appinstall run        do what REQUESTS holds, one request at a time, and say how each went

The shell downloads a package into INCOMING (its own account may write there, nothing else) and writes one request:
{"op": "install" | "update" | "remove" | "rollback", "id": app id, "file": the package's name in INCOMING (install,
update), "sha256": the catalogue's, "access": the catalogue's list}. The shell is trusted with nothing else: every
package is checked here again, in full (bluaos/appkg.py), before anything of it is unpacked, against the app keys this
Blu AOS carries (test keys only when it is a TEST-key build). Then:

    APPS/<id>/<version>/        the app's files, owned by root, read-only to everyone
    APPS/installed.json         {id: {"version", "previous", "name", "access", "signer", "test", "installed"}}
    STATUS/<request>.json       {"op", "id", "ok", "code", "version"}: what the shell reads back

An update keeps the version it replaced (one), so it can be rolled back; a removal takes every version away (the app's
own data, in the person's Home, is the shell's to keep or delete). No script of the app ever runs here.
"""

import json
import os
import shutil
import sys
import tarfile
import time
from pathlib import Path

from bluaos import appkg, version

APPS = Path("/var/lib/bluaos/apps")
INCOMING = APPS / "incoming"
REQUESTS = APPS / "requests"
STATUS = Path("/run/bluaos/apps")
RECORD = "installed.json"
FREE_AFTER = 512 << 20                 # an install leaves at least this much room


def read_record(apps: Path = APPS) -> dict:
    try:
        data = json.loads((apps / RECORD).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(path: Path, data: dict) -> None:
    temp = path.with_suffix(".part")
    temp.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    os.chmod(temp, 0o644)
    temp.replace(path)


def _unpack(manifest: dict, package: Path, target: Path) -> None:
    """app.tar into target, member by member, by the rules app.tar was checked against; root's, read-only."""
    with tarfile.open(package, mode="r:") as outer:
        tree = outer.extractfile("app.tar")
        with tarfile.open(fileobj=tree, mode="r:") as inner:
            for member in inner.getmembers():
                name = appkg.inner_name(member.name)
                if not name:
                    continue
                path = target / name
                if member.isdir():
                    path.mkdir(parents=True, exist_ok=True)
                    os.chmod(path, 0o755)
                elif member.isfile():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with inner.extractfile(member) as source, open(path, "wb") as out:
                        shutil.copyfileobj(source, out)
                    os.chmod(path, 0o755 if member.mode & 0o100 else 0o644)
    for path in [target, *target.rglob("*")]:
        try:
            os.chown(path, 0, 0)
        except PermissionError:
            pass                           # a test, not root: the files are its own


class Installer:
    def __init__(self, apps: Path = APPS, status: Path = STATUS, keys: dict | None = None, release: bool | None = None,
                 bluaos_version: str | None = None, blu_build: int | None = None):
        self.apps, self.status = Path(apps), Path(status)
        current = version.current()
        self.release = (current.key != "test") if release is None else release
        self.keys = appkg.trusted_keys(test=not self.release) if keys is None else keys
        self.bluaos_version = current.number if bluaos_version is None else bluaos_version
        parts = self.bluaos_version.split(".") if self.bluaos_version else []
        # Blu inside (B = 2): its build is D (docs/VERSIONING.md).
        self.blu_build = blu_build if blu_build is not None else (int(parts[3]) if len(parts) == 4 and parts[1] == "2" else None)

    def run(self) -> int:
        """Every waiting request, oldest first; each answered in STATUS and then taken away."""
        done = 0
        folder = self.apps / "requests"
        for request_path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
            try:
                request = json.loads(request_path.read_text())
                result = self.do(request if isinstance(request, dict) else {})
            except ValueError:
                result = {"ok": False, "code": "bad-request"}
            self.status.mkdir(parents=True, exist_ok=True)
            _write(self.status / request_path.name, {"op": request.get("op") if isinstance(request, dict) else None,
                                                    "id": request.get("id") if isinstance(request, dict) else None,
                                                    **result, "when": appkg.now()})
            request_path.unlink(missing_ok=True)
            done += 1
        return done

    def do(self, request: dict) -> dict:
        op, app_id = request.get("op"), str(request.get("id", ""))
        if not appkg.ID.match(app_id):
            return {"ok": False, "code": "bad-request"}
        record = read_record(self.apps)
        if op in ("install", "update"):
            return self._install(request, record, update=op == "update")
        if op == "remove":
            if app_id not in record:
                return {"ok": False, "code": "not-installed"}
            shutil.rmtree(self.apps / app_id, ignore_errors=True)
            record.pop(app_id)
            _write(self.apps / RECORD, record)
            return {"ok": True}
        if op == "rollback":
            entry = record.get(app_id)
            if not entry or not entry.get("previous") or not (self.apps / app_id / entry["previous"]).is_dir():
                return {"ok": False, "code": "nothing-to-roll-back"}
            shutil.rmtree(self.apps / app_id / entry["version"], ignore_errors=True)
            entry["version"], entry["previous"] = entry["previous"], None
            entry["access"] = entry.get("previous_access") or entry["access"]
            _write(self.apps / RECORD, record)
            return {"ok": True, "version": entry["version"]}
        return {"ok": False, "code": "bad-request"}

    def _install(self, request: dict, record: dict, update: bool) -> dict:
        app_id = str(request["id"])
        name = Path(str(request.get("file", ""))).name
        package = self.apps / "incoming" / name
        try:
            if not name.endswith(".bluapp") or not package.is_file():
                return {"ok": False, "code": "bad-request"}
            catalogue = {"id": app_id, "version": request.get("version"), "access": request.get("access", [])}
            manifest = appkg.check(package, sha256=request.get("sha256"), keys=self.keys, release=self.release,
                                   catalogue=catalogue, bluaos_version=self.bluaos_version, blu_build=self.blu_build)
            old = record.get(app_id)
            if update and old is None:
                return {"ok": False, "code": "not-installed"}
            if not update and old is not None:
                return {"ok": False, "code": "installed-already"}
            if update and tuple(int(p) for p in manifest["version"].split(".")) <= \
                    tuple(int(p) for p in old["version"].split(".")):
                return {"ok": False, "code": "not-newer"}
            if shutil.disk_usage(self.apps).free < manifest["installed_size"] + FREE_AFTER:
                return {"ok": False, "code": "no-space"}
            target = self.apps / app_id / manifest["version"]
            work = target.with_name(target.name + ".part")
            shutil.rmtree(work, ignore_errors=True)
            work.mkdir(parents=True)
            _unpack(manifest, package, work)
            shutil.rmtree(target, ignore_errors=True)
            work.rename(target)
            os.chmod(target.parent, 0o755)
            entry = {"version": manifest["version"], "name": manifest["name"], "summary": manifest["summary"],
                     "access": manifest["access"], "entry": manifest["entry"], "signer": manifest["signer"],
                     "test": manifest["test"], "installed": appkg.now(),
                     "previous": old["version"] if old else None, "previous_access": old["access"] if old else None}
            if old and old.get("previous"):                     # only one version is kept to go back to
                shutil.rmtree(self.apps / app_id / old["previous"], ignore_errors=True)
            record[app_id] = entry
            _write(self.apps / RECORD, record)
            return {"ok": True, "version": manifest["version"]}
        except appkg.Refused as refused:
            return {"ok": False, "code": refused.code, "detail": refused.detail[:200]}
        finally:
            package.unlink(missing_ok=True)


def main(argv: list[str]) -> int:
    if argv[1:] == ["run"]:
        Installer().run()
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))

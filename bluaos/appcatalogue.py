"""The App Library's client for an app server (docs/contract/CATALOGUE-API.md), and its probe:

    python3 -m bluaos.appcatalogue probe ADDRESS [--no-download] [--keys DIR]

ADDRESS is what the person types in Settings › Apps: an IP address or name.local, with :port or not (8480), or the
whole http://HOST:PORT. The probe asks /server, lists /apps, fetches every icon and package and checks each the way Blu
AOS does (bluaos/appkg.py), and prints what it found; exit 1 if anything is wrong. Builder 3 tests the app server with
it; the App Library uses the same class.
"""

import hashlib
import ipaddress
import json
import socket
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from bluaos import appkg

PORT = 8480
API = 1
PRODUCT = "Blu App Server"
CONNECT_S = 5
READ_S = 30
ANSWER_MOST = 1 << 20
CHUNK = 1 << 20
# 100.64.0.0/10 (contract 1.1): Tailscale's addresses (the office's builders reach each other that way). It is also the
# range ISPs use for carrier-grade NAT: the pre-release checklist, "Apps".
LOCAL_NETS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16",
                                                 "100.64.0.0/10", "127.0.0.0/8", "fc00::/7", "fe80::/10", "::1/128")]


class CatalogueError(Exception):
    """`code` is the contract's (library.error.<code>)."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail


def base_url(address: str) -> str:
    """http://HOST:PORT/catalogue/v1 for what the person typed."""
    text = (address or "").strip()
    if not text:
        raise CatalogueError("not-local", "no address")
    if "://" not in text:
        text = "http://" + text
    parts = urllib.parse.urlsplit(text)
    if parts.scheme != "http" or not parts.hostname:
        raise CatalogueError("not-local", "plain http:// on the local network only (phase 1)")
    host = parts.hostname
    port = parts.port or PORT
    if not is_local(host):
        raise CatalogueError("not-local", host)
    shown = f"[{host}]" if ":" in host else host
    return f"http://{shown}:{port}/catalogue/v1"


def is_local(host: str) -> bool:
    if host.endswith(".local"):
        return True
    try:
        return any(ipaddress.ip_address(host) in net for net in LOCAL_NETS)
    except ValueError:
        pass
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except OSError:
        return False
    return bool(addresses) and all(any(ipaddress.ip_address(a.split("%")[0]) in net for net in LOCAL_NETS)
                                   for a in addresses)


class Catalogue:
    def __init__(self, address: str, bluaos_version: str = "", language: str = "en", opener=None):
        self.base = base_url(address)
        self.bluaos_version = bluaos_version
        self.language = language
        self._open = opener or urllib.request.urlopen
        self.headers = {"User-Agent": f"BluAOS/{bluaos_version or 'dev'}", "Accept-Language": language}

    def _reach(self) -> str:
        """The base as it can be reached now: an office name that does not resolve here is asked at its last address
        (bluaos/testchannel.py)."""
        from bluaos.testchannel import reachable_host
        host = urllib.parse.urlsplit(self.base).hostname or ""
        there = reachable_host(host)
        return self.base if there == host else self.base.replace(f"//{host}:", f"//{there}:", 1)

    def _request(self, path: str, headers: dict | None = None):
        request = urllib.request.Request(self._reach() + path, headers={**self.headers, **(headers or {})})
        try:
            return self._open(request, timeout=CONNECT_S)
        except urllib.error.HTTPError as error:
            code = {404: "not-found", 410: "withdrawn", 503: "busy"}.get(error.code, "bad-answer")
            try:
                code = json.loads(error.read(ANSWER_MOST))["error"]["code"]
            except (ValueError, KeyError, TypeError, OSError):
                pass
            finally:
                error.close()
            raise CatalogueError(code if code in ("bad-request", "not-local", "not-found", "withdrawn", "busy")
                                 else "bad-answer", f"HTTP {error.code}") from None
        except (urllib.error.URLError, OSError) as error:
            raise CatalogueError("server-unreachable", str(error)) from None

    def _json(self, path: str) -> dict:
        with self._request(path) as reply:
            try:
                reply.fp.raw._sock.settimeout(READ_S)              # nothing for 30 s mid-answer: given up
            except AttributeError:
                pass
            data = reply.read(ANSWER_MOST + 1)
        if len(data) > ANSWER_MOST:
            raise CatalogueError("bad-answer", "over 1 MiB")
        try:
            answer = json.loads(data)
        except ValueError:
            raise CatalogueError("bad-answer", "not JSON") from None
        if not isinstance(answer, dict):
            raise CatalogueError("bad-answer", "not an object")
        return answer

    def server(self) -> dict:
        answer = self._json("/server")
        if answer.get("product") != PRODUCT:
            raise CatalogueError("not-a-server", str(answer.get("product"))[:60])
        if answer.get("api") != API:
            raise CatalogueError("api-unsupported", str(answer.get("api")))
        return answer

    def apps(self) -> list[dict]:
        query = f"?bluaos={urllib.parse.quote(self.bluaos_version)}" if self.bluaos_version else ""
        answer = self._json("/apps" + query)
        apps = answer.get("apps")
        if answer.get("api") != API or not isinstance(apps, list):
            raise CatalogueError("bad-answer", "no list of apps")
        return [a for a in apps if isinstance(a, dict) and isinstance(a.get("id"), str)]

    def versions(self, app_id: str) -> list[dict]:
        """Every version of one app, newest first, withdrawn ones too (each with "withdrawn": true; contract 1.1)."""
        answer = self._json(f"/apps/{urllib.parse.quote(app_id)}")
        return [v for v in answer.get("versions", []) if isinstance(v, dict)]

    def withdrawn(self, app_id: str) -> set[str]:
        """The versions of one app its publisher took back."""
        return {str(v.get("version")) for v in self.versions(app_id) if v.get("withdrawn") is True}

    def icon(self, entry: dict) -> bytes:
        icon = entry.get("icon") or {}
        with self._request(icon.get("path", "")) as reply:
            data = reply.read(appkg.ICON_MOST + 1)
        if len(data) > appkg.ICON_MOST or hashlib.sha256(data).hexdigest() != icon.get("sha256"):
            raise CatalogueError("bad-answer", "the icon is not the one listed")
        return data

    def download(self, entry: dict, folder: Path, progress=None) -> Path:
        """The package into FOLDER (resumed where a broken download stopped), its whole SHA-256 checked."""
        target = Path(folder) / f"{entry['id']}-{entry['version']}.bluapp"
        size = int(entry.get("size") or 0)
        if size > appkg.PACKAGE_MOST:
            raise CatalogueError("too-big")
        have = target.stat().st_size if target.exists() else 0
        if have > size:
            target.unlink()
            have = 0
        if have < size:
            headers = {"Range": f"bytes={have}-"} if have else {}
            try:
                with self._request(entry["package"], headers) as reply, open(target, "ab" if have else "wb") as out:
                    if have and getattr(reply, "status", 200) != 206:
                        out.seek(0)
                        out.truncate()
                        have = 0
                    while True:
                        block = reply.read(CHUNK)
                        if not block:
                            break
                        out.write(block)
                        have += len(block)
                        if have > size:
                            raise CatalogueError("bad-answer", "longer than listed")
                        if progress is not None:
                            progress(have, size)
            except OSError as error:
                raise CatalogueError("interrupted", str(error)) from None
        if target.stat().st_size != size:
            raise CatalogueError("interrupted", f"{target.stat().st_size} of {size} bytes")
        if appkg.sha256_file(target) != entry.get("sha256"):
            target.unlink()
            raise CatalogueError("checksum-mismatch")
        return target


def probe(address: str, download: bool = True, keys=None, say=print) -> int:
    problems = 0
    try:
        catalogue = Catalogue(address)
        server = catalogue.server()
        say(f"server: {server.get('name')} ({server.get('product')} {server.get('version')}, api {server.get('api')}) "
            f"at {catalogue.base}")
        apps = catalogue.apps()
    except CatalogueError as error:
        say(f"FAIL {error.code}: {error.detail}")
        return 1
    say(f"{len(apps)} app(s)")
    folder = Path(tempfile.mkdtemp(prefix="bluaos-probe-"))
    for entry in apps:
        label = f"{entry.get('id')} {entry.get('version')}"
        try:
            for field in ("name", "summary", "changes", "access", "bluaos", "size", "sha256", "signer", "icon", "package"):
                if field not in entry:
                    raise CatalogueError("bad-answer", f"no {field}")
            if entry.get("withdrawn"):
                raise CatalogueError("bad-answer", "/apps lists a withdrawn version")
            versions = catalogue.versions(entry["id"])
            listed = next((v for v in versions if v.get("version") == entry.get("version")), None)
            if listed is None or listed.get("withdrawn"):
                raise CatalogueError("bad-answer", f"/apps/{entry['id']} does not have the version /apps lists")
            for gone in (v for v in versions if v.get("withdrawn") is True):
                for what, fetch in (("icon", lambda v=gone: catalogue.icon(v)),
                                    ("package", lambda v=gone: catalogue._request(v["package"]).close())):
                    try:
                        fetch()
                    except CatalogueError as error:
                        if error.code != "withdrawn":
                            raise CatalogueError("bad-answer", f"withdrawn {gone.get('version')}: its {what} "
                                                 f"answers {error.code}, not 410") from None
                    else:
                        raise CatalogueError("bad-answer", f"withdrawn {gone.get('version')}: its {what} is still given")
                say(f"OK   {entry['id']} {gone.get('version')}: withdrawn (left out of /apps; icon and package 410)")
            catalogue.icon(entry)
            if download:
                path = catalogue.download(entry, folder)
                manifest = appkg.check(path, sha256=entry["sha256"], keys=keys, catalogue=entry)
                say(f"OK   {label}: icon and package checked, signer {manifest['signer']}"
                    f"{' (test)' if manifest['test'] else ''}")
            else:
                say(f"OK   {label}: listed, icon checked")
        except (CatalogueError, appkg.Refused) as error:
            problems += 1
            say(f"FAIL {label}: {error.code}{': ' + error.detail if error.detail else ''}")
    return 1 if problems else 0


def main(argv: list[str]) -> int:
    args = argv[1:]
    if args[:1] == ["probe"] and len(args) >= 2:
        keys = None
        if "--keys" in args:
            keys = appkg.trusted_keys(Path(args[args.index("--keys") + 1]), test=True)
        return probe(args[1], download="--no-download" not in args, keys=keys)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))

"""Where a TEST-key build of Blu AOS takes its updates and apps from (Siam, 7 Nov 2026, BRIEF section 8).

On 6 Nov the ASUS's 1.2.33.7 had no update server and no app server set, and Siam had to type both. A build signed
with a build machine's TEST key (bluaos/version.py: key "test") is OceanBlu's own, for the office: it comes set to
OceanBlu's own test servers, never anywhere else:
  - updates: the TEST channel on the build laptop, blu.local:8471 (image/update-server.py --public: it offers only
    TEST-key packages);
  - apps: the app server, appserver.local:8480 (Builder 3's blu-appserver).
Names first (mDNS: whatever address DHCP gave them); where a name does not resolve on this network, the address the
office last gave it (Siam: "if blu.local or appserver.local don't resolve, use the IPs"). A server the admin typed is
never changed. A customer's build (no test key) gets nothing set here.
"""

import socket
import threading

from bluaos import settings, version

UPDATES = ("updates.server", "http://blu.local:8471")
APPS = ("apps.server", "appserver.local:8480")
# The office's last addresses for those names (8 Nov 2026: the build laptop 192.168.1.31, the app server 192.168.1.30).
FALLBACK = {"blu.local": "192.168.1.31", "appserver.local": "192.168.1.30"}
RESOLVE_S = 3.0


def resolves(host: str, timeout: float = RESOLVE_S) -> bool:
    """Whether the name has an address now (mDNS can take seconds to say no: never longer than `timeout`)."""
    found = []

    def look() -> None:
        try:
            found.append(bool(socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)))
        except OSError:
            found.append(False)
    worker = threading.Thread(target=look, daemon=True)
    worker.start()
    worker.join(timeout)
    return bool(found and found[0])


def reachable_host(host: str, resolver=resolves) -> str:
    """The name, or the office's last address for it where the name does not resolve (only the names above)."""
    if host in FALLBACK and not resolver(host):
        return FALLBACK[host]
    return host


def apply_defaults(store=settings, build=None) -> list[str]:
    """For a TEST-key build: the update and app servers set where nothing is set yet. Returns what was set."""
    current = build if build is not None else version.current()
    if getattr(current, "key", "") != "test":
        return []
    done = []
    for key, value in (UPDATES, APPS):
        if not store.get(key, ""):
            store.put(key, value)
            done.append(key)
    return done

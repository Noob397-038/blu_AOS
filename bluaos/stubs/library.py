"""A stand-in for the Blu AOS catalogue and installer: an invented catalogue, and installed state
held in memory (it starts empty apart from two agents, one a little out of date).

This is the thing to replace: anything implementing `bluaos.library.LibrarySource`.
"""

from dataclasses import replace

from bluaos.library import Installed, LibraryError, LibraryOffline, Package


def _agent(id, name, category, description, access, version, price=None, period="", signature="valid",
           signer="Blu AOS Release Key"):
    return Package(id, name, "agent", category, description, tuple(access), price, "USD" if price else "",
                   period, version, signature, signer if signature != "unsigned" else "")


CATALOGUE = [
    _agent("mail", "Mail", "communication", "Reads, sorts and drafts replies to your mail.",
           ["mail.read", "mail.send"], "2.1.0"),
    _agent("slack", "Slack", "communication", "Keeps up with your channels and posts on your behalf.",
           ["slack.read", "slack.post"], "1.4.2"),
    _agent("whatsapp", "WhatsApp", "communication", "Answers customer messages and hands over the hard ones.",
           ["whatsapp.read", "whatsapp.send"], "1.0.3", price=900, period="month"),
    _agent("meta", "Meta Ads", "marketing", "Watches campaign spend and results; proposes changes.",
           ["meta.read", "meta.write", "network"], "0.9.1", price=1500, period="month"),
    _agent("copy", "Copywriter", "marketing", "Writes posts and campaign copy in your voice.",
           ["files.read"], "1.2.0"),
    _agent("books", "Bookkeeper", "finance", "Categorises transactions and prepares your monthly books.",
           ["files.read", "files.write", "network"], "3.0.0", price=1900, period="month"),
    _agent("invoices", "Invoices", "finance", "Raises invoices and chases the late ones.",
           ["files.read", "mail.send"], "1.1.0"),
    _agent("scraper", "Web Scraper", "operations", "Collects public pages on a schedule.",
           ["network"], "0.3.0", signature="unsigned"),
    _agent("tidy", "File Tidy", "operations", "Sorts the download folder.",
           ["files.read", "files.write"], "0.5.0", signature="invalid", signer="Unknown publisher"),
    Package("comms", "Communications", "department", "communication",
            "Mail, Slack and WhatsApp, working together on your inbox.",
            ("mail.read", "mail.send", "slack.read", "slack.post", "whatsapp.read", "whatsapp.send"),
            None, "", "", "1.0.0", "valid", "Blu AOS Release Key", includes=("mail", "slack", "whatsapp")),
    Package("marketing", "Marketing", "department", "marketing",
            "Campaigns and copy.", ("meta.read", "meta.write", "files.read", "network"),
            2500, "USD", "month", "1.0.0", "valid", "Blu AOS Release Key", includes=("meta", "copy")),
]


class StubLibrarySource:
    def __init__(self, online: bool = True):
        self._online = online
        self._catalogue = {p.id: p for p in CATALOGUE}
        self._installed: dict[str, Installed] = {
            "mail": Installed("mail", "Mail", "agent", "2.0.4"),   # one release behind
            "slack": Installed("slack", "Slack", "agent", "1.4.2"),
        }
        self.fail: dict[str, str] = {}      # a test hook: package id -> the error its install/update raises
        self.broken: set[str] = set()       # a test hook: package ids whose install blows up unexpectedly

    # --- hooks for tests and demos -------------------------------------------

    def set_online(self, online: bool) -> None:
        self._online = online

    def publish(self, package: Package) -> None:
        self._catalogue[package.id] = package

    def withdraw(self, package_id: str) -> None:
        self._catalogue.pop(package_id, None)

    # --- LibrarySource -------------------------------------------------------

    def online(self) -> bool:
        return self._online

    def catalogue(self) -> list[Package]:
        if not self._online:
            raise LibraryOffline()
        return list(self._catalogue.values())

    def installed(self) -> list[Installed]:
        return list(self._installed.values())

    def _need_network(self, package_id: str) -> None:
        if not self._online:
            raise LibraryOffline()
        if package_id in self.broken:
            raise RuntimeError("installer crashed")
        if package_id in self.fail:
            raise LibraryError(self.fail[package_id])

    def install(self, package_id: str, via: str | None = None) -> None:
        self._need_network(package_id)
        package = self._catalogue[package_id]
        self._installed[package_id] = Installed(package_id, package.name, package.kind, package.version, via=via)

    def update(self, package_id: str, batch: int | None = None) -> None:
        self._need_network(package_id)
        record = self._installed[package_id]
        package = self._catalogue[package_id]
        self._installed[package_id] = replace(record, version=package.version, previous=record.version, batch=batch)

    def remove(self, package_id: str) -> None:
        del self._installed[package_id]

    def rollback(self, package_id: str) -> None:
        record = self._installed[package_id]
        if record.previous is None:
            raise LibraryError("nothing_to_roll_back")
        self._installed[package_id] = replace(record, version=record.previous, previous=None, batch=None)

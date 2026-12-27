"""App Library: agents and departments Blu can install.

`LibraryService` holds the rules over a `LibrarySource` the real catalogue and installer will
implement. The rules worth stating:

  * the library needs a connection to browse, install or update; when there is none it says
    so, and only what is already installed (and removal and rollback, which are local) remains;
  * only a package whose signature verifies can be installed or updated; an unsigned or
    badly signed one is shown with its state and refused here, not just greyed out in the page;
  * a priced package needs an explicit confirmation of the price;
  * a department brings its agents; removing it removes the ones it brought, never one the
    user installed on its own;
  * every update keeps the version it replaced, so it can be rolled back, singly or as the
    whole "update all" batch.
"""

import logging
from dataclasses import dataclass
from typing import Protocol

log = logging.getLogger(__name__)

KINDS = ("agent", "department")
SIGNATURES = ("valid", "invalid", "unsigned")


class LibraryOffline(Exception):
    """The catalogue or installer could not be reached."""


class LibraryError(Exception):
    """A known failure; `code` is what the screen words (library.error.<code>)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Package:
    id: str
    name: str
    kind: str                       # "agent" or "department"
    category: str
    description: str
    access: tuple[str, ...]         # what it asks to reach: "mail.read", "files.write", ...
    price_cents: int | None         # None means included with the licence
    currency: str
    period: str                     # "month", "year" or "once"; "" when included
    version: str
    signature: str                  # one of SIGNATURES
    signer: str                     # who signed it; "" when unsigned
    includes: tuple[str, ...] = ()  # for a department: the agent ids it brings


@dataclass(frozen=True)
class Installed:
    id: str
    name: str
    kind: str
    version: str
    previous: str | None = None     # the version a rollback returns to
    via: str | None = None          # the department that brought it, if one did
    batch: int | None = None        # the "update all" run that last updated it
    withdrawn: bool = False         # its publisher took this version back (the app server says so)


class LibrarySource(Protocol):
    """What the real catalogue and installer implement. Methods raise LibraryOffline when the
    network is down and LibraryError(code) for a refusal; KeyError for an unknown id."""

    def online(self) -> bool: ...
    def catalogue(self) -> list[Package]: ...
    def installed(self) -> list[Installed]: ...
    def install(self, package_id: str, via: str | None = None) -> None: ...
    def update(self, package_id: str, batch: int | None = None) -> None: ...
    def remove(self, package_id: str) -> None: ...
    def rollback(self, package_id: str) -> None: ...


def _fail(code: str) -> dict:
    return {"ok": False, "error": code}


class NoCatalogue:
    """A machine with no catalogue service set up: there is nothing to list and nothing to install,
    and the shell does not offer the App Library at all (`available`)."""

    available = False

    def online(self) -> bool:
        return False

    def catalogue(self) -> list[Package]:
        raise LibraryOffline()

    def installed(self) -> list[Installed]:
        return []

    def install(self, package_id: str, via: str | None = None) -> None:
        raise LibraryOffline()

    def update(self, package_id: str, batch: int | None = None) -> None:
        raise LibraryOffline()

    def remove(self, package_id: str) -> None:
        raise KeyError(package_id)

    def rollback(self, package_id: str) -> None:
        raise KeyError(package_id)


class LibraryService:
    def __init__(self, source: LibrarySource):
        self._source = source

    def available(self) -> bool:
        """Whether there is a catalogue service behind the library at all (reachable just now or not)."""
        return bool(getattr(self._source, "available", True))

    # --- reading -------------------------------------------------------------

    def _catalogue(self) -> list[Package] | None:
        """None when the library can't be reached."""
        if not self._source.online():
            return None
        try:
            return list(self._source.catalogue())
        except LibraryOffline:
            return None

    @staticmethod
    def _block(package: Package) -> str | None:
        """Why a package can't be installed or updated, as an error code."""
        if package.signature == "invalid":
            return "signature_invalid"
        if package.signature != "valid":
            return "unsigned"
        return None

    @staticmethod
    def _newer(offered: str, installed: str) -> bool:
        """Whether the catalogue's version is an update: newer, part by part (an older one, offered because the
        installed version was withdrawn, is not)."""
        try:
            return tuple(int(x) for x in offered.split(".")) > tuple(int(x) for x in installed.split("."))
        except ValueError:
            return offered != installed

    def _row(self, package: Package, record: Installed | None, names: dict[str, str]) -> dict:
        block = self._block(package)
        update = record is not None and self._newer(package.version, record.version)
        return {
            "id": package.id, "name": package.name, "kind": package.kind, "category": package.category,
            "description": package.description, "access": list(package.access),
            "price_cents": package.price_cents, "currency": package.currency, "period": package.period,
            "included": package.price_cents is None,
            "version": package.version, "signature": package.signature, "signer": package.signer,
            "includes": [{"id": i, "name": names.get(i, i)} for i in package.includes],
            "installed": record is not None,
            "installed_version": record.version if record else None,
            "previous_version": record.previous if record else None,
            "via": record.via if record else None,
            "withdrawn": bool(record and record.withdrawn),
            "update_available": update,
            "blocked": block,
            "can_install": record is None and block is None,
            "can_update": update and block is None,
            "can_remove": record is not None,
            "can_rollback": record is not None and record.previous is not None,
        }

    @staticmethod
    def _offline_row(record: Installed) -> dict:
        return {
            "id": record.id, "name": record.name, "kind": record.kind, "category": "", "description": "",
            "access": [], "price_cents": None, "currency": "", "period": "", "included": True,
            "version": record.version, "signature": "unknown", "signer": "", "includes": [],
            "installed": True, "installed_version": record.version, "previous_version": record.previous,
            "via": record.via, "withdrawn": record.withdrawn, "update_available": False, "blocked": "offline",
            "can_install": False, "can_update": False, "can_remove": True,
            "can_rollback": record.previous is not None,
        }

    def snapshot(self) -> dict:
        records = {r.id: r for r in self._source.installed()}
        catalogue = self._catalogue()
        last_batch = self._last_batch(records)
        common = {
            "ok": True,
            "can_rollback_all": last_batch is not None,
            "last_batch_size": sum(1 for r in records.values() if last_batch is not None and r.batch == last_batch
                                   and r.previous is not None),
        }
        if catalogue is None:
            return {**common, "online": False, "categories": [],
                    "items": [self._offline_row(r) for r in records.values()],
                    "updates_available": 0}
        names = {p.id: p.name for p in catalogue}
        items = [self._row(p, records.get(p.id), names) for p in catalogue]
        # Installed but no longer in the catalogue (withdrawn): still shown, so it can be removed.
        listed = {p.id for p in catalogue}
        items += [self._offline_row(r) | {"blocked": "withdrawn"} for r in records.values() if r.id not in listed]
        return {
            **common, "online": True,
            "categories": sorted({i["category"] for i in items if i["category"]}),
            "items": items,
            "updates_available": sum(i["can_update"] for i in items),
        }

    @staticmethod
    def _last_batch(records: dict[str, Installed]) -> int | None:
        batches = [r.batch for r in records.values() if r.batch is not None and r.previous is not None]
        return max(batches) if batches else None

    # --- doing ---------------------------------------------------------------

    def _guard(self, action, *args, **kwargs) -> dict | None:
        """Run a source action; None on success, else the failure to return."""
        try:
            action(*args, **kwargs)
        except LibraryOffline:
            return _fail("offline")
        except LibraryError as error:
            return _fail(error.code)
        except KeyError:
            return _fail("not_found")
        except Exception:  # noqa: BLE001 - reported to the user, and kept in the log
            log.exception("library action failed")
            return _fail("failed")
        return None

    def _package(self, package_id: str) -> tuple[Package | None, dict | None]:
        catalogue = self._catalogue()
        if catalogue is None:
            return None, _fail("offline")
        package = next((p for p in catalogue if p.id == package_id), None)
        return package, (None if package else _fail("not_found"))

    def install(self, package_id: str, confirm_price: bool = False) -> dict:
        package, error = self._package(package_id)
        if error:
            return error
        if any(r.id == package_id for r in self._source.installed()):
            return _fail("already_installed")
        block = self._block(package)  # checked here, against the catalogue's own record
        if block:
            return _fail(block)
        if package.price_cents is not None and confirm_price is not True:
            return _fail("confirmation_required")
        if package.kind == "department":
            return self._install_department(package)
        error = self._guard(self._source.install, package_id)
        return error or {"ok": True}

    def _install_department(self, department: Package) -> dict:
        catalogue = {p.id: p for p in self._catalogue() or []}
        have = {r.id for r in self._source.installed()}
        wanted = [catalogue[i] for i in department.includes if i in catalogue and i not in have]
        for agent in wanted:  # nothing is installed if any of its agents can't be
            block = self._block(agent)
            if block:
                return _fail(block)
        error = self._guard(self._source.install, department.id)
        if error:
            return error
        for agent in wanted:
            error = self._guard(self._source.install, agent.id, via=department.id)
            if error:
                self._guard(self._source.remove, department.id)  # don't leave half a department
                for done in wanted:
                    if done.id != agent.id:
                        self._guard(self._source.remove, done.id)
                return error
        return {"ok": True}

    def update(self, package_id: str) -> dict:
        package, error = self._package(package_id)
        if error:
            return error
        record = next((r for r in self._source.installed() if r.id == package_id), None)
        if record is None:
            return _fail("not_installed")
        if record.version == package.version:
            return _fail("up_to_date")
        block = self._block(package)
        if block:
            return _fail(block)
        error = self._guard(self._source.update, package_id, batch=None)
        return error or {"ok": True}

    def update_all(self) -> dict:
        """Update everything that can be. One that can't doesn't stop the rest; each is reported.
        The run is a batch, so it can be rolled back as a whole."""
        catalogue = self._catalogue()
        if catalogue is None:
            return _fail("offline")
        records = {r.id: r for r in self._source.installed()}
        due = [p for p in catalogue if p.id in records and records[p.id].version != p.version]
        if not due:
            return _fail("up_to_date")
        batch = 1 + max((r.batch or 0 for r in records.values()), default=0)
        updated, skipped, failed = [], [], []
        for package in due:
            block = self._block(package)
            if block:
                skipped.append({"id": package.id, "name": package.name, "error": block})
                continue
            error = self._guard(self._source.update, package.id, batch=batch)
            if error and error["error"] == "offline":
                failed.append({"id": package.id, "name": package.name, "error": "offline"})
                break  # the connection went; the rest would fail the same way
            if error:
                failed.append({"id": package.id, "name": package.name, "error": error["error"]})
            else:
                updated.append({"id": package.id, "name": package.name})
        return {"ok": True, "updated": updated, "skipped": skipped, "failed": failed, "batch": batch}

    def remove(self, package_id: str) -> dict:
        records = {r.id: r for r in self._source.installed()}
        if package_id not in records:
            return _fail("not_installed")
        brought = [r.id for r in records.values() if r.via == package_id]
        error = self._guard(self._source.remove, package_id)
        if error:
            return error
        for agent_id in brought:  # an agent the user installed on its own has via=None and stays
            self._guard(self._source.remove, agent_id)
        return {"ok": True, "removed": [package_id, *brought]}

    def rollback(self, package_id: str) -> dict:
        record = next((r for r in self._source.installed() if r.id == package_id), None)
        if record is None:
            return _fail("not_installed")
        if record.previous is None:
            return _fail("nothing_to_roll_back")
        error = self._guard(self._source.rollback, package_id)
        return error or {"ok": True}

    def rollback_all(self) -> dict:
        """Undo the last "update all": every package it updated goes back to the version before."""
        records = self._source.installed()
        batch = self._last_batch({r.id: r for r in records})
        if batch is None:
            return _fail("nothing_to_roll_back")
        rolled, failed = [], []
        for record in records:
            if record.batch == batch and record.previous is not None:
                error = self._guard(self._source.rollback, record.id)
                (failed if error else rolled).append(
                    {"id": record.id, "name": record.name, **({"error": error["error"]} if error else {})})
        return {"ok": not failed, "rolled_back": rolled, "failed": failed,
                **({"error": "failed"} if failed else {})}

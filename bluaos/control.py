"""Control Panel: what the machine is doing.

Settings is what the user prefers; this is the state of the device and of Blu on it:
device health, the licence, Blu's agents and jobs, connections to other services, security,
backups, updates, and an audit of what happened.

`ControlService` holds the rules over a `MachineSource` the real system will implement. The
rules worth stating:

  * every change is audited: who, what, when;
  * a change that can be undone records how, and can be restored for 7 days;
  * a connection that is revoked is not restorable (it needs authorising again), and a backup
    restore needs an explicit confirmation, because it replaces what is on the machine.
"""

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Protocol

from bluaos.tasks import TaskService

RESTORE_WINDOW = timedelta(days=7)
SECTIONS = ("device", "parts", "licence", "operations", "connections", "security", "backup", "updates", "audit")


@dataclass(frozen=True)
class DeviceInfo:
    disk_total: int
    disk_used: int
    memory_total: int
    memory_used: int
    uptime_seconds: int
    temperature_c: float | None   # None when the machine has no sensor we can read
    version: str
    product_number: str


@dataclass(frozen=True)
class Entitlement:
    name: str
    included: bool


@dataclass(frozen=True)
class Licence:
    status: str                   # "active", "expired" or "unactivated"
    plan: str
    activated_on: datetime | None
    renews_on: datetime | None
    entitlements: tuple[Entitlement, ...]


@dataclass(frozen=True)
class OpsDepartment:
    name: str
    enabled: bool


@dataclass(frozen=True)
class Agent:
    id: str
    name: str
    department: str
    enabled: bool
    description: str


@dataclass(frozen=True)
class Connection:
    id: str
    name: str
    status: str                   # "connected", "disconnected" or "error"
    account: str | None
    since: datetime | None


@dataclass(frozen=True)
class TamperEvent:
    id: str
    when: datetime
    kind: str
    detail: str


@dataclass(frozen=True)
class SecurityStatus:
    device_lock: str              # "locked", "unlocked" or "unknown"
    tamper_events: tuple[TamperEvent, ...]


@dataclass(frozen=True)
class BackupRecord:
    id: str
    when: datetime
    size_bytes: int
    result: str                   # "ok" or "failed"
    note: str = ""


@dataclass(frozen=True)
class BackupStatus:
    destination: str
    running: bool
    next_run: datetime | None
    records: tuple[BackupRecord, ...]


@dataclass(frozen=True)
class UpdateItem:
    id: str
    kind: str                     # "system" or "agent"
    name: str
    installed: str
    available: str | None         # None when up to date
    previous: str | None          # the version a rollback returns to; None when there is none


@dataclass(frozen=True)
class AuditEntry:
    id: str
    when: datetime
    actor: str                    # the user, an agent, or "System"
    kind: str                     # "agent.enable", "connection.revoke", ...
    subject: str
    detail: str
    undo: dict | None             # how to reverse it; None when it can't be reversed
    restored: bool = False


class MachineSource(Protocol):
    """What the real system implements. Actions raise KeyError for an unknown id."""

    def device(self) -> DeviceInfo: ...
    def licence(self) -> Licence: ...
    def departments(self) -> list[OpsDepartment]: ...
    def agents(self) -> list[Agent]: ...
    def set_department_enabled(self, name: str, enabled: bool) -> None: ...
    def set_agent_enabled(self, agent_id: str, enabled: bool) -> None: ...
    def connections(self) -> list[Connection]: ...
    def connect(self, connection_id: str) -> None: ...
    def revoke(self, connection_id: str) -> None: ...
    def security(self) -> SecurityStatus: ...
    def backup(self) -> BackupStatus: ...
    def run_backup(self) -> None: ...
    def restore_backup(self, backup_id: str) -> None: ...
    def updates(self) -> list[UpdateItem]: ...
    def apply_update(self, update_id: str) -> None: ...
    def rollback_update(self, update_id: str) -> None: ...
    def audit(self) -> list[AuditEntry]: ...
    def add_audit(self, entry: AuditEntry) -> None: ...
    def mark_restored(self, entry_id: str) -> None: ...


def _fail(code: str) -> dict:
    return {"ok": False, "error": code}


def _iso(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment else None


class ControlService:
    def __init__(
        self,
        source: MachineSource,
        tasks: TaskService,
        actor: str,
        now: Callable[[], datetime] | None = None,
    ):
        self._source = source
        self._tasks = tasks   # scheduled jobs live with the Task Manager; one list, two views
        self.actor = actor
        self._now = now or (lambda: datetime.now(timezone.utc))

    # --- reading -----------------------------------------------------------

    def sections(self) -> list[str]:
        """The tabs to show: every one, unless the source says which of them it really has."""
        have = getattr(self._source, "sections", None)
        return [s for s in SECTIONS if s in have()] if have is not None else list(SECTIONS)

    def snapshot(self) -> dict:
        now = self._now()
        sections = self.sections()
        agents = self._source.agents()
        departments = []
        for d in self._source.departments():
            members = [a for a in agents if a.department == d.name]
            departments.append({
                "name": d.name, "enabled": d.enabled,
                "agents": [{**asdict(a), "active": a.enabled and d.enabled} for a in members],
            })
        licence = self._source.licence()
        security = self._source.security()
        backup = self._source.backup()
        audit = sorted(self._source.audit(), key=lambda e: e.when, reverse=True)
        tasks = self._tasks.snapshot()
        return {
            "ok": True,
            "sections": sections,
            "device": asdict(self._source.device()),
            "licence": {
                "status": licence.status, "plan": licence.plan,
                "activated_on": _iso(licence.activated_on), "renews_on": _iso(licence.renews_on),
                "entitlements": [asdict(e) for e in licence.entitlements],
            },
            "operations": {"departments": departments, "jobs": tasks["scheduled"]},
            "connections": [{**asdict(c), "since": _iso(c.since)} for c in self._source.connections()],
            "security": {
                "device_lock": security.device_lock,
                "tamper_events": [{**asdict(t), "when": _iso(t.when)}
                                  for t in sorted(security.tamper_events, key=lambda t: t.when, reverse=True)],
            },
            "backup": {
                "destination": backup.destination, "running": backup.running, "next_run": _iso(backup.next_run),
                "records": [{**asdict(r), "when": _iso(r.when), "restorable": r.result == "ok" and not backup.running}
                            for r in sorted(backup.records, key=lambda r: r.when, reverse=True)],
            },
            "updates": [{**asdict(u), "can_apply": u.available is not None, "can_rollback": u.previous is not None}
                        for u in self._source.updates()],
            "audit": [self._audit_row(e, now) for e in audit],
            "restore_days": RESTORE_WINDOW.days,
            "attention": self._attention(security, backup, licence, sections),
        }

    @staticmethod
    def _attention(security: SecurityStatus, backup: BackupStatus, licence: Licence, sections: list[str]) -> int:
        """How many things on the machine need a look: shown as a count in the header. Only what
        is shown counts: a tab that is not there has nothing in it to look at."""
        failed_backup = bool(backup.records) and max(backup.records, key=lambda r: r.when).result == "failed"
        return (len(security.tamper_events) * ("security" in sections) + int(failed_backup and "backup" in sections)
                + int(licence.status != "active" and "licence" in sections))

    def _audit_row(self, e: AuditEntry, now: datetime) -> dict:
        within = now - e.when <= RESTORE_WINDOW
        can_undo = e.undo is not None and not e.restored
        return {
            "id": e.id, "when": _iso(e.when), "actor": e.actor, "kind": e.kind, "subject": e.subject,
            "detail": e.detail, "restored": e.restored,
            "restorable": within and can_undo,
            "expired": not within and can_undo,
            "irreversible": e.undo is None,
        }

    # --- changing things (each one is audited) -------------------------------

    def _record(self, kind: str, subject: str, detail: str, undo: dict | None, actor: str | None = None) -> None:
        self._source.add_audit(AuditEntry(
            id=f"a{len(self._source.audit()) + 1}-{int(self._now().timestamp())}", when=self._now(),
            actor=actor or self.actor, kind=kind, subject=subject, detail=detail, undo=undo,
        ))

    def _call(self, action, *args) -> dict | None:
        try:
            action(*args)
        except KeyError:
            return _fail("not_found")
        return None

    def set_agent_enabled(self, agent_id: str, enabled: bool, detail: str = "") -> dict:
        agent = next((a for a in self._source.agents() if a.id == agent_id), None)
        if agent is None:
            return _fail("not_found")
        if agent.enabled == enabled:
            return _fail("invalid_state")
        error = self._call(self._source.set_agent_enabled, agent_id, enabled)
        if error:
            return error
        self._record("agent.enable" if enabled else "agent.disable", agent.name, detail,
                     {"op": "agent", "id": agent_id, "enabled": agent.enabled})
        return {"ok": True}

    def set_department_enabled(self, name: str, enabled: bool, detail: str = "") -> dict:
        dept = next((d for d in self._source.departments() if d.name == name), None)
        if dept is None:
            return _fail("not_found")
        if dept.enabled == enabled:
            return _fail("invalid_state")
        error = self._call(self._source.set_department_enabled, name, enabled)
        if error:
            return error
        self._record("department.enable" if enabled else "department.disable", name, detail,
                     {"op": "department", "id": name, "enabled": dept.enabled})
        return {"ok": True}

    def set_job_enabled(self, job_id: str, enabled: bool, detail: str = "") -> dict:
        job = next((j for j in self._tasks.snapshot()["scheduled"] if j["id"] == job_id), None)
        if job is None:
            return _fail("not_found")
        result = (self._tasks.enable if enabled else self._tasks.disable)(job_id)
        if not result["ok"]:
            return result
        self._record("job.enable" if enabled else "job.disable", job["name"], detail,
                     {"op": "job", "id": job_id, "enabled": job["enabled"]})
        return {"ok": True}

    def connect(self, connection_id: str) -> dict:
        conn = next((c for c in self._source.connections() if c.id == connection_id), None)
        if conn is None:
            return _fail("not_found")
        if conn.status == "connected":
            return _fail("invalid_state")
        error = self._call(self._source.connect, connection_id)
        if error:
            return error
        self._record("connection.connect", conn.name, "", None)
        return {"ok": True}

    def revoke(self, connection_id: str) -> dict:
        conn = next((c for c in self._source.connections() if c.id == connection_id), None)
        if conn is None:
            return _fail("not_found")
        if conn.status == "disconnected":
            return _fail("invalid_state")
        error = self._call(self._source.revoke, connection_id)
        if error:
            return error
        # Not restorable: access that was revoked has to be authorised again by the user.
        self._record("connection.revoke", conn.name, "", None)
        return {"ok": True}

    def run_backup(self) -> dict:
        if self._source.backup().running:
            return _fail("busy")
        self._source.run_backup()
        self._record("backup.run", self._source.backup().destination, "", None)
        return {"ok": True}

    def restore_backup(self, backup_id: str, confirm: bool = False) -> dict:
        """Replace what is on the machine with a backup. Needs `confirm=True`: it is the one
        action here that can't be taken back."""
        status = self._source.backup()
        record = next((r for r in status.records if r.id == backup_id), None)
        if record is None:
            return _fail("not_found")
        if status.running:
            return _fail("busy")
        if record.result != "ok":
            return _fail("invalid_state")
        if confirm is not True:
            return _fail("confirmation_required")
        error = self._call(self._source.restore_backup, backup_id)
        if error:
            return error
        self._record("backup.restore", record.id, record.when.isoformat(), None)
        return {"ok": True}

    def apply_update(self, update_id: str, detail: str = "") -> dict:
        item = next((u for u in self._source.updates() if u.id == update_id), None)
        if item is None:
            return _fail("not_found")
        if item.available is None:
            return _fail("invalid_state")
        error = self._call(self._source.apply_update, update_id)
        if error:
            return error
        self._record("update.apply", item.name, f"{item.installed} -> {item.available}{detail}",
                     {"op": "rollback", "id": update_id})
        return {"ok": True}

    def rollback_update(self, update_id: str, detail: str = "") -> dict:
        item = next((u for u in self._source.updates() if u.id == update_id), None)
        if item is None:
            return _fail("not_found")
        if item.previous is None:
            return _fail("invalid_state")
        error = self._call(self._source.rollback_update, update_id)
        if error:
            return error
        self._record("update.rollback", item.name, f"{item.installed} -> {item.previous}{detail}",
                     {"op": "apply", "id": update_id})
        return {"ok": True}

    # --- restoring from the audit trail --------------------------------------

    def restore(self, audit_id: str) -> dict:
        """Reverse a recorded change, if it is under 7 days old and can be reversed."""
        entry = next((e for e in self._source.audit() if e.id == audit_id), None)
        if entry is None:
            return _fail("not_found")
        if entry.restored:
            return _fail("already_restored")
        if entry.undo is None:
            return _fail("irreversible")
        if self._now() - entry.when > RESTORE_WINDOW:
            return _fail("expired")
        undo, note = entry.undo, f" (restoring {entry.kind})"
        ops = {
            "agent": lambda: self.set_agent_enabled(undo["id"], undo["enabled"], note),
            "department": lambda: self.set_department_enabled(undo["id"], undo["enabled"], note),
            "job": lambda: self.set_job_enabled(undo["id"], undo["enabled"], note),
            "rollback": lambda: self.rollback_update(undo["id"], note),
            "apply": lambda: self.apply_update(undo["id"], note),
        }
        result = ops.get(undo.get("op"), lambda: _fail("irreversible"))()
        if result["ok"]:
            self._source.mark_restored(entry.id)
        return result

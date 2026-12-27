"""A stand-in for the machine: device figures are real where they are cheap to read (disk,
memory, uptime, temperature, version); the licence, agents, connections, backups, updates
and history are invented and held in memory.

This is the thing to replace: anything implementing `bluaos.control.MachineSource`.
"""

import shutil
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import bluaos
from bluaos import sysinfo
from bluaos.control import (
    Agent, AuditEntry, BackupRecord, BackupStatus, Connection, DeviceInfo, Entitlement, Licence,
    OpsDepartment, SecurityStatus, TamperEvent, UpdateItem,
)

GiB = 1024 ** 3


from bluaos.system.machine import memory_used as _memory_used, read_temperature, read_uptime  # noqa: E402,F401


class StubMachineSource:
    def __init__(self, now: datetime | None = None):
        now = now or datetime.now(timezone.utc)
        self._now = now
        ago = lambda **kw: now - timedelta(**kw)  # noqa: E731
        ahead = lambda **kw: now + timedelta(**kw)  # noqa: E731
        disk = shutil.disk_usage("/")
        self._device = DeviceInfo(
            disk_total=disk.total, disk_used=disk.used,
            memory_total=sysinfo.memory_bytes() or 0, memory_used=_memory_used(),
            uptime_seconds=read_uptime(), temperature_c=read_temperature(),
            version=bluaos.__version__, product_number="BLU-0000-STUB",
        )
        self._licence = Licence("active", "Blu AOS Solo", ago(days=120), ahead(days=245), (
            Entitlement("Blu core", True), Entitlement("Voice", True), Entitlement("Mail agent", True),
            Entitlement("Slack agent", True), Entitlement("Meta agent", True),
            Entitlement("WhatsApp agent", False), Entitlement("Backup, 50 GiB", True),
        ))
        self._departments = {d.name: d for d in [
            OpsDepartment("Communications", True), OpsDepartment("Marketing", True), OpsDepartment("Finance", False),
        ]}
        self._agents = {a.id: a for a in [
            Agent("mail", "Mail agent", "Communications", True, "Reads, sorts and drafts replies"),
            Agent("slack", "Slack agent", "Communications", True, "Watches channels and posts updates"),
            Agent("meta", "Meta ads agent", "Marketing", True, "Monitors campaigns and spend"),
            Agent("whatsapp", "WhatsApp agent", "Communications", False, "Answers customer messages"),
            Agent("books", "Bookkeeping agent", "Finance", True, "Categorises invoices and receipts"),
        ]}
        self._connections = {c.id: c for c in [
            Connection("slack", "Slack", "connected", "workspace: blu-team", ago(days=90)),
            Connection("mail", "Mail", "connected", "me@example.com", ago(days=120)),
            Connection("meta", "Meta", "error", "ads account 4821", ago(days=60)),
            Connection("whatsapp", "WhatsApp", "disconnected", None, None),
        ]}
        self._security = SecurityStatus("locked", (
            TamperEvent("t1", ago(days=12), "case_open", "Chassis intrusion switch triggered"),
        ))
        self._backup = BackupStatus("External storage", False, ahead(hours=9), (
            BackupRecord("b3", ago(hours=15), 4 * GiB, "failed", "Destination full"),
            BackupRecord("b2", ago(days=1, hours=15), 4 * GiB, "ok"),
            BackupRecord("b1", ago(days=2, hours=15), 3 * GiB, "ok"),
        ))
        self._updates = {u.id: u for u in [
            UpdateItem("system", "system", "Blu AOS", "0.1.0", "0.2.0", None),
            UpdateItem("mail", "agent", "Mail agent", "1.4.0", "1.5.0", "1.3.2"),
            UpdateItem("slack", "agent", "Slack agent", "2.0.1", None, None),
        ]}
        self._audit: dict[str, AuditEntry] = {e.id: e for e in [
            AuditEntry("a1", ago(days=30), "Me", "connection.connect", "Meta", "", None),
            AuditEntry("a2", ago(days=9), "Me", "agent.disable", "WhatsApp agent", "", {"op": "agent", "id": "whatsapp", "enabled": True}),
            AuditEntry("a3", ago(days=3), "Me", "update.apply", "Mail agent", "1.3.2 -> 1.4.0", {"op": "rollback", "id": "mail"}),
            AuditEntry("a4", ago(days=2), "Mail agent", "mail.sent", "12 replies", "drafted and sent while you were away", None),
            AuditEntry("a5", ago(days=1), "Me", "department.disable", "Finance", "", {"op": "department", "id": "Finance", "enabled": True}),
            AuditEntry("a6", ago(hours=15), "System", "backup.run", "External storage", "failed: Destination full", None),
        ]}

    # --- MachineSource -----------------------------------------------------

    def device(self) -> DeviceInfo:
        return self._device

    def licence(self) -> Licence:
        return self._licence

    def departments(self) -> list[OpsDepartment]:
        return list(self._departments.values())

    def agents(self) -> list[Agent]:
        return list(self._agents.values())

    def set_department_enabled(self, name: str, enabled: bool) -> None:
        self._departments[name] = replace(self._departments[name], enabled=enabled)

    def set_agent_enabled(self, agent_id: str, enabled: bool) -> None:
        self._agents[agent_id] = replace(self._agents[agent_id], enabled=enabled)

    def connections(self) -> list[Connection]:
        return list(self._connections.values())

    def connect(self, connection_id: str) -> None:
        c = self._connections[connection_id]
        # A real connection goes through the service's own sign-in; the stub just pretends it did.
        self._connections[connection_id] = replace(c, status="connected", account=f"{c.name} account", since=self._now)

    def revoke(self, connection_id: str) -> None:
        self._connections[connection_id] = replace(self._connections[connection_id],
                                                   status="disconnected", account=None, since=None)

    def security(self) -> SecurityStatus:
        return self._security

    def backup(self) -> BackupStatus:
        return self._backup

    def run_backup(self) -> None:
        record = BackupRecord(f"b{len(self._backup.records) + 1}", self._now, 4 * GiB, "ok")
        self._backup = replace(self._backup, records=(*self._backup.records, record))

    def restore_backup(self, backup_id: str) -> None:
        if not any(r.id == backup_id for r in self._backup.records):
            raise KeyError(backup_id)

    def updates(self) -> list[UpdateItem]:
        return list(self._updates.values())

    def apply_update(self, update_id: str) -> None:
        u = self._updates[update_id]
        self._updates[update_id] = replace(u, previous=u.installed, installed=u.available, available=None)

    def rollback_update(self, update_id: str) -> None:
        u = self._updates[update_id]
        self._updates[update_id] = replace(u, available=u.installed, installed=u.previous, previous=None)

    def audit(self) -> list[AuditEntry]:
        return list(self._audit.values())

    def add_audit(self, entry: AuditEntry) -> None:
        self._audit[entry.id] = entry

    def mark_restored(self, entry_id: str) -> None:
        self._audit[entry_id] = replace(self._audit[entry_id], restored=True)

    # --- simulation hooks (not part of MachineSource) --------------------------

    def set_backup_running(self, running: bool) -> None:
        self._backup = replace(self._backup, running=running)

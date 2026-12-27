"""A stand-in for the machine's processes and services: a few invented ones, with a small state machine
so stop / restart / enable / disable do what they say. For tests; the real one is bluaos/system/processes.py.
"""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Callable

from bluaos.tasks import ScheduledJob, Task, TaskError

MiB = 1024 * 1024


class StubTaskSource:
    def __init__(self, now: Callable[[], datetime] | None = None):
        self._now = now or (lambda: datetime.now(timezone.utc))
        now = self._now()
        ago = lambda **kw: now - timedelta(**kw)  # noqa: E731
        ahead = lambda **kw: now + timedelta(**kw)  # noqa: E731
        self._tasks: dict[str, Task] = {t.id: t for t in [
            Task("pid:100:1", "process", "bluaos", "python3 -m bluaos", "running", 0.06, 212 * MiB, "bluaos", "blu", protected=True),
            Task("pid:101:1", "process", "QtWebEngineProcess", "QtWebEngineProcess --type=renderer", "sleeping", 0.01, 96 * MiB, "bluaos", "blu", protected=True),
            Task("pid:200:1", "process", "indexer", "indexer --watch /home", "running", 0.41, 388 * MiB, "user", "blu"),
            Task("pid:201:1", "process", "notes", "notes --sync", "sleeping", 0.0, 64 * MiB, "user", "blu"),
            Task("pid:1:1", "process", "systemd", "/sbin/init", "sleeping", 0.0, 12 * MiB, "system", "root", protected=True),
            Task("pid:300:1", "process", "cron", "/usr/sbin/cron -f", "sleeping", 0.0, 2 * MiB, "system", "root"),
            Task("unit:bluaos.service", "service", "bluaos", "Blu AOS", "running", 0.07, 420 * MiB, "bluaos", protected=True),
            Task("unit:cron.service", "service", "cron", "Regular background program processing daemon", "running", 0.0, 2 * MiB, "system"),
            Task("unit:backup.service", "service", "backup", "Backup upload", "failed", None, None, "system"),
            Task("unit:dbus.service", "service", "dbus", "D-Bus System Message Bus", "running", 0.0, 3 * MiB, "system", protected=True),
        ]}
        self._jobs: dict[str, ScheduledJob] = {j.id: j for j in [
            ScheduledJob("nightly", "Nightly backup", "daily at 02:00", True, ahead(hours=9), ago(hours=15),
                         "failed", "Destination full: 0 bytes free"),
            ScheduledJob("refresh", "Index refresh", "every hour", True, ahead(minutes=48), ago(minutes=12), "ok"),
            ScheduledJob("cache", "Cache cleanup", "weekly on Sunday", False, None, ago(days=6), "ok"),
            ScheduledJob("report", "Usage report", "monthly on the 1st", True, ahead(days=21), None, None),
        ]}
        self.refuse = ""                 # set to a code ("not_permitted") to have the machine say no
        self.calls: list[tuple] = []

    # --- TaskSource --------------------------------------------------------

    def tasks(self) -> list[Task]:
        return list(self._tasks.values())

    def jobs(self) -> list[ScheduledJob]:
        return list(self._jobs.values())

    def stop(self, task_id: str) -> None:
        self.calls.append(("stop", task_id))
        task = self._tasks[task_id]
        if self.refuse:
            raise TaskError(self.refuse)
        if task.kind == "process":
            del self._tasks[task_id]     # a process that is stopped is gone
        else:
            self._tasks[task_id] = replace(task, state="exited", cpu=None, memory_bytes=None)

    def restart(self, task_id: str) -> None:
        self.calls.append(("restart", task_id))
        task = self._tasks[task_id]
        if self.refuse:
            raise TaskError(self.refuse)
        self._tasks[task_id] = replace(task, state="running", cpu=0.0, memory_bytes=48 * MiB)

    def enable(self, job_id: str) -> None:
        job = self._jobs[job_id]
        self._jobs[job_id] = replace(job, enabled=True, next_run=self._now() + timedelta(hours=1))

    def disable(self, job_id: str) -> None:
        job = self._jobs[job_id]
        self._jobs[job_id] = replace(job, enabled=False, next_run=None)

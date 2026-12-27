"""Task Manager: what is running on the machine, as processes and as services, and what may be done to it.

The machine itself is a `TaskSource` (bluaos/system/processes.py is the real one). `TaskService`
sits in front of it with the rules that must hold whatever the source does:

  * Blu AOS's own processes and services are marked as Blu AOS's and cannot be stopped or restarted
    from here. Neither can what the machine cannot run without. Stopping the thing you are looking
    at through is not something to do by accident, so it is not offered at all.
  * A process can be stopped; only a service can be restarted (the machine knows how to start a
    service again; it does not know how a bare process was started).
  * What the machine will not allow (someone else's process, a service this account may not
    manage) is reported as that, not as a failure of the shell.
  * A failed service is counted and stays marked until it runs again.
"""

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Protocol

KINDS = ("process", "service")
OWNERS = ("bluaos", "user", "system")
RUNNING_STATES = ("running", "sleeping", "waiting", "starting")      # alive: can be stopped
STATES = ("running", "sleeping", "waiting", "stopped", "zombie", "starting", "stopping", "exited", "failed")


@dataclass(frozen=True)
class Task:
    id: str                        # "pid:<pid>:<when it started>" or "unit:<name>"
    kind: str                      # one of KINDS
    name: str
    detail: str                    # the command it was started with, or what the service is for
    state: str                     # one of STATES
    cpu: float | None              # processors' worth of work just now: 0.5 is half of one
    memory_bytes: int | None
    owner: str                     # one of OWNERS
    user: str = ""                 # the account it runs as
    protected: bool = False        # the machine, or Blu AOS, cannot do without it


@dataclass(frozen=True)
class ScheduledJob:
    id: str
    name: str
    schedule: str                  # human readable: "every hour", "daily at 02:00"
    enabled: bool
    next_run: datetime | None      # None while disabled
    last_run: datetime | None
    last_result: str | None        # "ok", "failed" or None if it has never run
    last_error: str = ""


class TaskError(Exception):
    """The machine would not do it. The message is a short code ("not_permitted")."""


class TaskSource(Protocol):
    """What the machine implements. Each action raises KeyError for an id it does not know, and
    TaskError("not_permitted") when this account may not do that to it."""

    def tasks(self) -> list[Task]: ...
    def jobs(self) -> list[ScheduledJob]: ...
    def stop(self, task_id: str) -> None: ...
    def restart(self, task_id: str) -> None: ...
    def enable(self, job_id: str) -> None: ...
    def disable(self, job_id: str) -> None: ...


def can_stop(task: Task) -> bool:
    if task.protected or task.owner == "bluaos" or task.state not in RUNNING_STATES:
        return False
    return task.kind == "service" or task.owner == "user"      # someone else's process is not this account's to end


def can_restart(task: Task) -> bool:
    return task.kind == "service" and not task.protected and task.owner != "bluaos"


class TaskService:
    def __init__(self, source: TaskSource):
        self._source = source

    def snapshot(self) -> dict:
        tasks = self._source.tasks()
        jobs = self._source.jobs()
        # Blu AOS's own first, then whatever is working hardest.
        order = lambda t: (t.owner != "bluaos", -(t.cpu or 0.0), -(t.memory_bytes or 0), t.name.lower())   # noqa: E731
        processes = sorted((t for t in tasks if t.kind == "process"), key=order)
        services = sorted((t for t in tasks if t.kind == "service"),
                          key=lambda t: (t.state != "failed", t.owner != "bluaos", t.name.lower()))
        ready = getattr(self._source, "ready", None)
        return {
            "ready": ready() if callable(ready) else True,      # False: the machine has not answered yet
            "processes": [_task_dict(t) for t in processes],
            "services": [_task_dict(t) for t in services],
            "scheduled": [_job_dict(j) for j in jobs],
            "failed": sum(t.state == "failed" for t in tasks) + sum(j.last_result == "failed" for j in jobs),
        }

    # --- actions -----------------------------------------------------------

    def _task(self, task_id: str) -> Task | None:
        return next((t for t in self._source.tasks() if t.id == task_id), None)

    def _job(self, job_id: str) -> ScheduledJob | None:
        return next((j for j in self._source.jobs() if j.id == job_id), None)

    @staticmethod
    def _call(action, ident: str) -> dict:
        try:
            action(ident)
        except KeyError:
            return _fail("not_found")
        except TaskError as error:
            return _fail(str(error) or "failed")
        return {"ok": True}

    def stop(self, task_id: str) -> dict:
        task = self._task(task_id)
        if task is None:
            return _fail("not_found")
        if task.protected or task.owner == "bluaos":
            return _fail("protected")
        if task.state not in RUNNING_STATES:
            return _fail("invalid_state")
        if not can_stop(task):
            return _fail("not_permitted")
        return self._call(self._source.stop, task_id)

    def restart(self, task_id: str) -> dict:
        task = self._task(task_id)
        if task is None:
            return _fail("not_found")
        if task.protected or task.owner == "bluaos":
            return _fail("protected")
        if task.kind != "service":
            return _fail("not_a_service")
        return self._call(self._source.restart, task_id)

    def enable(self, job_id: str) -> dict:
        job = self._job(job_id)
        if job is None:
            return _fail("not_found")
        if job.enabled:
            return _fail("invalid_state")
        return self._call(self._source.enable, job_id)

    def disable(self, job_id: str) -> dict:
        job = self._job(job_id)
        if job is None:
            return _fail("not_found")
        if not job.enabled:
            return _fail("invalid_state")
        return self._call(self._source.disable, job_id)


def _iso(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment else None


def _task_dict(t: Task) -> dict:
    return {**asdict(t), "can_stop": can_stop(t), "can_restart": can_restart(t)}


def _job_dict(j: ScheduledJob) -> dict:
    return {"id": j.id, "name": j.name, "schedule": j.schedule, "enabled": j.enabled,
            "next_run": _iso(j.next_run), "last_run": _iso(j.last_run), "last_result": j.last_result,
            "last_error": j.last_error}


def _fail(code: str) -> dict:
    return {"ok": False, "error": code}

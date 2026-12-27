"""What is really running on the machine (bluaos.tasks.TaskSource): its processes, from /proc, and its
services, from systemd.

A process is every program in user space (the kernel's own threads are not listed: they are the
kernel, not something running on it). Its CPU share is measured between two readings; its memory is
what it holds in RAM. A service is a systemd unit that is running, starting, stopping or failed; its
CPU and memory are its whole group's, from the kernel's accounting.

Blu AOS's own are marked: this process, everything it started (the pages' processes), and everything
it was started by, up to the session (the display server). So are the services the machine cannot do
without. The rule that those are left alone is bluaos.tasks.TaskService's; this only says which they are.

Reading takes a moment, so it is done on a thread of its own (`Watch`). Stopping a process is a
signal; stopping or restarting a service is asked of systemd, which decides whether this account may.
"""

import fnmatch
import json
import os
import pwd
import signal
import time
from pathlib import Path

from bluaos.system.run import have, run
from bluaos.system.watch import Watch
from bluaos.tasks import ScheduledJob, Task, TaskError

PROCESS_STATES = {"R": "running", "S": "sleeping", "I": "sleeping", "D": "waiting", "T": "stopped", "t": "stopped",
                  "Z": "zombie", "X": "zombie"}
# Units nothing here may stop or restart: without them the machine, the session or the way back in is gone.
ESSENTIAL_UNITS = ("bluaos*.service", "systemd-*.service", "dbus*.service", "polkit.service", "user@*.service",
                   "getty@*.service", "ssh.service", "sshd.service", "udisks2.service", "NetworkManager.service",
                   "wpa_supplicant.service", "plymouth*.service", "snapd.service", "init.scope")
# The only services Task Manager may stop or restart: the ones a person has a reason to (a Bluetooth or modem that has
# stuck, the time service, printing, power and sensor helpers). Every other is shown as protected: the firewall, the
# kernel's module loader (modprobe@), the disks' and the security services. The same list as BLUAOS_STOPPABLE in
# install/polkit.rules, which is what holds it (a test keeps them the same).
STOPPABLE_UNITS = ("bluetooth.service", "ModemManager.service", "cups.service", "cups-browsed.service", "chrony.service",
                   "thermald.service", "tlp.service", "usbmuxd.service", "fwupd.service", "upower.service",
                   "colord.service", "power-profiles-daemon.service", "switcheroo-control.service")
SESSION_NAMES = ("Xorg", "X", "xinit", "startx", "bluaos-session", "Xvnc", "Xtigervnc")     # what Blu AOS's screen runs on
# A user's own processes that their whole session stands on: not Blu AOS's, but not to be ended from here either.
ESSENTIAL_PROCESSES = ("systemd", "(sd-pam)", "dbus-daemon", "dbus-broker", "dbus-broker-launch", "pipewire",
                       "pipewire-pulse", "wireplumber", "sshd", "sshd-session")
REST_AFTER = 8.0          # seconds with nobody looking, after which the machine is no longer asked


def _read(path: Path) -> str:
    try:
        return path.read_text(errors="replace")
    except OSError:
        return ""


class SystemTaskSource:
    def __init__(self, proc: Path = Path("/proc"), cgroups: Path = Path("/sys/fs/cgroup"), runner=run, tools=have,
                 own_pid: int | None = None, uid: int | None = None, background: bool = True, interval: float = 2.0,
                 clock=time.monotonic, kill=os.kill):
        self._proc, self._cgroups, self._run, self._have = proc, cgroups, runner, tools
        self._own = os.getpid() if own_pid is None else own_pid
        self._uid = os.getuid() if uid is None else uid
        self._clock, self._kill = clock, kill
        self._ticks = os.sysconf("SC_CLK_TCK")
        self._page = os.sysconf("SC_PAGE_SIZE")
        self._before: dict[str, tuple[float, float]] = {}     # id -> (seconds of CPU used, when that was read)
        self._names: dict[int, str] = {}
        # Only read while someone is looking: the first answer is not waited for, and the reading stops
        # a few seconds after the Task Manager was last asked.
        self._watch = Watch(self._read_all, interval, None, background, "blu-tasks", eager=False, rest_after=REST_AFTER)

    def close(self) -> None:
        self._watch.close()

    # --- bluaos.tasks.TaskSource ----------------------------------------------------------------------

    def tasks(self) -> list[Task]:
        return list(self._watch.get() or [])

    def ready(self) -> bool:
        """Whether the machine has been read yet (until then there is nothing to list, which is not the same as nothing running)."""
        return self._watch.ready()

    def jobs(self) -> list[ScheduledJob]:
        return []                       # Blu's own scheduled jobs arrive with its agent runtime; there are none to show

    def enable(self, job_id: str) -> None:
        raise KeyError(job_id)

    def disable(self, job_id: str) -> None:
        raise KeyError(job_id)

    def stop(self, task_id: str) -> None:
        kind, _, rest = task_id.partition(":")
        if kind == "unit":
            self._systemctl("stop", rest)
        elif kind == "pid":
            pid, _, started = rest.partition(":")
            fields = self._stat(int(pid)) if pid.isdigit() else None
            if fields is None or str(fields["started"]) != started:
                raise KeyError(task_id)             # it has gone (and its number may belong to something else now)
            try:
                self._kill(int(pid), signal.SIGTERM)
            except ProcessLookupError:
                raise KeyError(task_id) from None
            except PermissionError:
                raise TaskError("not_permitted") from None
        else:
            raise KeyError(task_id)
        self._watch.poke()

    def restart(self, task_id: str) -> None:
        kind, _, unit = task_id.partition(":")
        if kind != "unit":
            raise TaskError("not_a_service")
        self._systemctl("restart", unit)
        self._watch.poke()

    def _systemctl(self, verb: str, unit: str) -> None:
        if not any(t.id == f"unit:{unit}" for t in self.tasks()):
            raise KeyError(unit)
        done = self._run("systemctl", "--no-block", "--no-ask-password", verb, unit, timeout=10)
        if not done.ok:
            said = done.err.lower()
            denied = any(word in said for word in ("authentication", "access denied", "not authorized", "permission", "polkit"))
            raise TaskError("not_permitted" if denied else "failed")

    # --- reading -----------------------------------------------------------------------------------------

    def _read_all(self) -> list[Task]:
        now = self._clock()
        seen: dict[str, tuple[float, float]] = {}
        tasks = self._processes(now, seen) + self._services(now, seen)
        self._before = seen
        return tasks

    def _share(self, ident: str, used: float, now: float, seen: dict) -> float:
        """How much processor this has used since it was last read, as processors' worth."""
        seen[ident] = (used, now)
        before = self._before.get(ident)
        if before is None or now <= before[1]:
            return 0.0
        return max((used - before[0]) / (now - before[1]), 0.0)

    def _stat(self, pid: int) -> dict | None:
        text = _read(self._proc / str(pid) / "stat")
        if ")" not in text:
            return None
        name = text[text.index("(") + 1:text.rindex(")")]         # the name may itself have spaces and brackets in it
        fields = text[text.rindex(")") + 2:].split()
        try:
            return {"name": name, "state": fields[0], "parent": int(fields[1]), "cpu": (int(fields[11]) + int(fields[12])) / self._ticks,
                    "started": int(fields[19]), "memory": int(fields[21]) * self._page}
        except (IndexError, ValueError):
            return None

    def _user(self, uid: int) -> str:
        if uid not in self._names:
            try:
                self._names[uid] = pwd.getpwuid(uid).pw_name
            except KeyError:
                self._names[uid] = str(uid)
        return self._names[uid]

    def _processes(self, now: float, seen: dict) -> list[Task]:
        found: dict[int, tuple[dict, str, int]] = {}
        try:
            entries = [e for e in os.listdir(self._proc) if e.isdigit()]
        except OSError:
            return []
        for entry in entries:
            pid = int(entry)
            command = _read(self._proc / entry / "cmdline").replace("\0", " ").strip()
            if not command:
                continue                        # one of the kernel's own threads
            stat = self._stat(pid)
            if stat is None:
                continue                        # it ended while we were looking
            try:
                uid = (self._proc / entry).stat().st_uid
            except OSError:
                continue
            found[pid] = (stat, command, uid)
        ours = self._family({pid: stat["parent"] for pid, (stat, _, _) in found.items()},
                            {pid: stat["name"] for pid, (stat, _, _) in found.items()})
        tasks = []
        for pid, (stat, command, uid) in found.items():
            ident = f"pid:{pid}:{stat['started']}"
            owner = "bluaos" if pid in ours else "user" if uid == self._uid else "system"
            tasks.append(Task(ident, "process", stat["name"], command[:240], PROCESS_STATES.get(stat["state"], "sleeping"),
                              self._share(ident, stat["cpu"], now, seen), stat["memory"], owner, self._user(uid),
                              protected=pid == 1 or pid in ours or stat["name"] in ESSENTIAL_PROCESSES))
        return tasks

    def _family(self, parents: dict[int, int], names: dict[int, str]) -> set[int]:
        """Blu AOS's own processes: this one, all it started, and what started it, as far up as the session."""
        ours = {self._own}
        grew = True
        while grew:                             # everything descended from it
            grew = False
            for pid, parent in parents.items():
                if parent in ours and pid not in ours:
                    ours.add(pid)
                    grew = True
        pid = parents.get(self._own, 0)
        chain = []
        while pid > 1 and pid in parents and len(chain) < 12:
            chain.append(pid)
            pid = parents[pid]
        for index, ancestor in enumerate(chain[:4]):    # the session it runs in: its display server, and anything between
            servers = {p for p, parent in parents.items() if parent == ancestor and names.get(p) in SESSION_NAMES}
            if servers or names.get(ancestor) in SESSION_NAMES:
                ours.update(chain[:index + 1])
                ours.update(servers)
        return ours

    def _own_unit(self) -> str:
        """The system service this process runs as ("bluaos.service"), if it runs as one."""
        for line in _read(self._proc / str(self._own) / "cgroup").splitlines():
            parts = line.split("/")
            if len(parts) > 2 and parts[1] == "system.slice" and parts[-1].endswith(".service"):
                return parts[-1]
        return ""

    def _services(self, now: float, seen: dict) -> list[Task]:
        if not self._have("systemctl"):
            return []
        listing = self._run("systemctl", "list-units", "--type=service", "--all", "--no-pager", "--output=json", timeout=8)
        if not listing.ok:
            return []
        try:
            units = json.loads(listing.out or "[]")
        except ValueError:
            return []
        groups = self._groups()
        own = self._own_unit()
        tasks = []
        for unit in units if isinstance(units, list) else []:
            name, active, sub = str(unit.get("unit", "")), unit.get("active"), unit.get("sub")
            state = ("failed" if active == "failed" else "starting" if active == "activating" else
                     "stopping" if active == "deactivating" else "running" if sub == "running" else "")
            if not name or not state:
                continue                        # loaded but not running: nothing is running
            ident = f"unit:{name}"
            group = groups.get(name)
            cpu = memory = None
            if group is not None and state != "failed":
                usage = next((line.split()[1] for line in _read(group / "cpu.stat").splitlines() if line.startswith("usage_usec")), "")
                if usage.isdigit():
                    cpu = self._share(ident, int(usage) / 1e6, now, seen)
                held = _read(group / "memory.current").strip()
                memory = int(held) if held.isdigit() else None
            mine = name == own or name.startswith("bluaos")
            tasks.append(Task(ident, "service", name.removesuffix(".service"), str(unit.get("description", "")), state, cpu, memory,
                              "bluaos" if mine else "system", "",
                              protected=mine or any(fnmatch.fnmatch(name, pattern) for pattern in ESSENTIAL_UNITS)
                              or not any(fnmatch.fnmatch(name, pattern) for pattern in STOPPABLE_UNITS)))
        return tasks

    def _groups(self) -> dict[str, Path]:
        """Where the kernel keeps each service's accounts: {"ssh.service": /sys/fs/cgroup/system.slice/ssh.service}."""
        found: dict[str, Path] = {}

        def look(folder: Path, depth: int) -> None:
            try:
                entries = list(os.scandir(folder))
            except OSError:
                return
            for entry in entries:
                if not entry.is_dir(follow_symlinks=False):
                    continue
                if entry.name.endswith(".service"):
                    found.setdefault(entry.name, Path(entry.path))
                elif depth < 3 and entry.name.endswith((".slice", ".scope")):
                    look(Path(entry.path), depth + 1)
        look(self._cgroups, 0)
        return found

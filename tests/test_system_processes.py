"""The real process and service list (bluaos/system/processes.py), against a /proc made of files and a
scripted systemd; and against this very machine."""

import json
import os
import signal
import tempfile
import unittest
from pathlib import Path

import qt_support  # noqa: F401
from machine import Tools, tree
from bluaos.system.processes import SystemTaskSource
from bluaos.system.run import Result
from bluaos.tasks import TaskError, TaskService

PAGE = os.sysconf("SC_PAGE_SIZE")
TICKS = os.sysconf("SC_CLK_TCK")


def stat(pid, name, parent, state="S", ticks=0, started=100, pages=1000):
    return f"{pid} ({name}) {state} {parent} " + " ".join(["0"] * 9) + f" {ticks} 0 " + " ".join(["0"] * 6) + f" {started} 0 {pages} 0\n"


UNITS = json.dumps([
    {"unit": "bluaos.service", "load": "loaded", "active": "active", "sub": "running", "description": "Blu AOS"},
    {"unit": "cron.service", "load": "loaded", "active": "active", "sub": "running", "description": "Regular background program processing daemon"},
    {"unit": "ssh.service", "load": "loaded", "active": "active", "sub": "running", "description": "OpenBSD Secure Shell server"},
    {"unit": "apparmor.service", "load": "loaded", "active": "active", "sub": "exited", "description": "Load AppArmor profiles"},
    {"unit": "backup.service", "load": "loaded", "active": "failed", "sub": "failed", "description": "Backup upload"},
    {"unit": "old.service", "load": "loaded", "active": "inactive", "sub": "dead", "description": "Long gone"},
])


class Machine(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="bluaos-proc-"))
        self.now = [0.0]
        self.killed = []
        self.tools = Tools({"systemctl list-units": UNITS, "systemctl --no-block": ""})
        tree(self.root, {
            # init; the session (xinit, its X server, the shell and a page of it); the user's own; root's; a kernel thread
            "proc/1/stat": stat(1, "systemd", 0), "proc/1/cmdline": "/sbin/init\0",
            "proc/50/stat": stat(50, "xinit", 1), "proc/50/cmdline": "xinit\0/usr/local/bin/bluaos-session\0",
            "proc/51/stat": stat(51, "Xorg", 50, pages=9000), "proc/51/cmdline": "/usr/lib/xorg/Xorg\0:0\0vt1\0",
            "proc/60/stat": stat(60, "bluaos", 50, "R", ticks=200, pages=50000), "proc/60/cmdline": "python3\0-m\0bluaos\0",
            "proc/60/cgroup": "0::/system.slice/bluaos.service\n",
            "proc/61/stat": stat(61, "QtWebEngineProc", 60), "proc/61/cmdline": "QtWebEngineProcess\0--type=renderer\0",
            "proc/70/stat": stat(70, "my (odd) name", 1, ticks=100), "proc/70/cmdline": "notes\0--sync\0",
            "proc/71/stat": stat(71, "pipewire", 1), "proc/71/cmdline": "/usr/bin/pipewire\0",
            "proc/80/stat": stat(80, "cron", 1), "proc/80/cmdline": "/usr/sbin/cron\0-f\0",
            "proc/2/stat": stat(2, "kthreadd", 0), "proc/2/cmdline": "",
            "cgroup/system.slice/cron.service/memory.current": "417792", "cgroup/system.slice/cron.service/cpu.stat": "usage_usec 1000000\n",
            "cgroup/system.slice/bluaos.service/memory.current": "440000000", "cgroup/system.slice/bluaos.service/cpu.stat": "usage_usec 5000000\n",
            "cgroup/system.slice/system-getty.slice/getty@tty1.service/memory.current": "1000",
        })
        os.chown(self.root / "proc/80", os.getuid(), os.getgid())
        self.source = self.make()

    def make(self, **overrides) -> SystemTaskSource:
        settings = dict(proc=self.root / "proc", cgroups=self.root / "cgroup", runner=self.tools, tools=self.tools.have, own_pid=60,
                        uid=os.getuid(), background=False, clock=lambda: self.now[0], kill=lambda pid, sig: self.killed.append((pid, sig)))
        settings.update(overrides)
        return SystemTaskSource(**settings)

    def task(self, name, source=None):
        return next(t for t in (source or self.source).tasks() if t.name == name)


class ProcessTests(Machine):
    def test_every_program_is_listed_and_the_kernels_own_threads_are_not(self):
        names = sorted(t.name for t in self.source.tasks() if t.kind == "process")
        self.assertEqual(names, ["QtWebEngineProc", "Xorg", "bluaos", "cron", "my (odd) name", "pipewire", "systemd", "xinit"])

    def test_a_name_with_spaces_and_brackets_in_it_is_read_whole(self):
        self.assertEqual(self.task("my (odd) name").detail, "notes --sync")

    def test_state_and_memory_are_the_kernels(self):
        shell = self.task("bluaos")
        self.assertEqual((shell.state, shell.memory_bytes), ("running", 50000 * PAGE))
        self.assertEqual(self.task("cron").state, "sleeping")

    def test_processor_share_is_measured_between_two_readings(self):
        self.assertEqual(self.task("bluaos").cpu, 0.0)                       # nothing to compare with yet
        (self.root / "proc/60/stat").write_text(stat(60, "bluaos", 50, "R", ticks=200 + TICKS, pages=50000))
        self.now[0] = 2.0
        self.assertAlmostEqual(self.task("bluaos").cpu, 0.5)                 # one second of processor in two seconds
        self.assertEqual(self.task("cron").cpu, 0.0)

    def test_bluaos_own_are_this_process_what_it_started_and_the_session_it_runs_in(self):
        ours = {t.name for t in self.source.tasks() if t.kind == "process" and t.owner == "bluaos"}
        self.assertEqual(ours, {"bluaos", "QtWebEngineProc", "xinit", "Xorg"})
        self.assertTrue(all(t.protected for t in self.source.tasks() if t.owner == "bluaos"))

    def test_the_rest_are_yours_or_the_systems(self):
        self.assertEqual(self.task("my (odd) name").owner, "user")
        self.assertEqual(self.task("systemd").protected, True)              # the first process of all
        self.assertTrue(self.task("pipewire").protected)                    # yours, but your session stands on it

    def test_a_process_owned_by_another_account_is_the_systems(self):
        other = self.make(uid=os.getuid() + 1)
        self.assertEqual(self.task("my (odd) name", other).owner, "system")

    def test_stopping_your_process_signals_it(self):
        self.source.stop(self.task("my (odd) name").id)
        self.assertEqual(self.killed, [(70, signal.SIGTERM)])

    def test_a_process_that_has_gone_is_not_found_and_nothing_else_is_signalled(self):
        ident = self.task("my (odd) name").id
        (self.root / "proc/70/stat").write_text(stat(70, "someone-else", 1, started=999))      # the number was given to another
        with self.assertRaises(KeyError):
            self.source.stop(ident)
        self.assertEqual(self.killed, [])

    def test_the_machine_refusing_is_reported_as_not_permitted(self):
        def refuse(pid, sig):
            raise PermissionError
        source = self.make(kill=refuse)
        with self.assertRaises(TaskError) as refused:
            source.stop(self.task("my (odd) name", source).id)
        self.assertEqual(str(refused.exception), "not_permitted")

    def test_a_process_that_ends_while_being_read_is_skipped(self):
        (self.root / "proc/90").mkdir()
        (self.root / "proc/90/cmdline").write_text("gone\0")               # it has a command line but its stat is already gone
        self.assertNotIn("gone", [t.name for t in self.source.tasks()])


class ServiceTests(Machine):
    def units(self):
        return {t.name: t for t in self.source.tasks() if t.kind == "service"}

    def test_what_is_running_or_failed_is_listed_and_what_merely_ran_once_is_not(self):
        self.assertEqual(sorted(self.units()), ["backup", "bluaos", "cron", "ssh"])

    def test_state_description_and_the_whole_groups_memory(self):
        cron = self.units()["cron"]
        self.assertEqual((cron.state, cron.detail, cron.memory_bytes), ("running", "Regular background program processing daemon", 417792))
        self.assertEqual(self.units()["backup"].state, "failed")
        self.assertIsNone(self.units()["backup"].memory_bytes)

    def test_processor_share_from_the_kernels_accounts(self):
        self.source.tasks()
        (self.root / "cgroup/system.slice/cron.service/cpu.stat").write_text("usage_usec 1500000\n")
        self.now[0] = 2.0
        self.assertAlmostEqual(self.units()["cron"].cpu, 0.25)

    def test_bluaos_own_service_is_marked_and_the_machines_essentials_are_protected(self):
        units = self.units()
        self.assertEqual((units["bluaos"].owner, units["bluaos"].protected), ("bluaos", True))
        self.assertTrue(units["ssh"].protected)                             # the way back in
        self.assertTrue(units["cron"].protected)            # not one of the few a person may stop (STOPPABLE_UNITS)

    def test_stop_and_restart_ask_systemd_without_waiting_or_prompting(self):
        self.source.stop("unit:cron.service")
        self.source.restart("unit:cron.service")
        self.assertEqual(self.tools.asked("systemctl --no-block"),
                         [("systemctl", "--no-block", "--no-ask-password", "stop", "cron.service"),
                          ("systemctl", "--no-block", "--no-ask-password", "restart", "cron.service")])

    def test_systemd_saying_this_account_may_not_is_reported_as_that(self):
        self.tools.answers["systemctl --no-block"] = Result(False, err="Failed to stop cron.service: Interactive authentication required.", code=1)
        with self.assertRaises(TaskError) as refused:
            self.source.stop("unit:cron.service")
        self.assertEqual(str(refused.exception), "not_permitted")

    def test_a_unit_nobody_listed_is_never_passed_to_systemd(self):
        with self.assertRaises(KeyError):
            self.source.stop("unit:--now; rm -rf /")
        self.assertEqual(self.tools.asked("systemctl --no-block"), [])

    def test_a_process_cannot_be_restarted(self):
        with self.assertRaises(TaskError):
            self.source.restart(self.task("my (odd) name").id)

    def test_through_the_service_bluaos_and_the_essentials_are_never_touched(self):
        service = TaskService(self.source)
        self.assertEqual(service.stop("unit:bluaos.service")["error"], "protected")
        self.assertEqual(service.restart("unit:ssh.service")["error"], "protected")
        self.assertEqual(service.stop(self.task("bluaos").id)["error"], "protected")
        self.assertEqual(service.stop(self.task("Xorg").id)["error"], "protected")
        self.assertEqual(self.tools.asked("systemctl --no-block"), [])
        self.assertEqual(self.killed, [])


class NothingThereTests(Machine):
    def test_no_systemd_means_no_services_and_no_error(self):
        source = self.make(runner=Tools(), tools=Tools().have)
        self.assertEqual([t for t in source.tasks() if t.kind == "service"], [])
        self.assertTrue([t for t in source.tasks() if t.kind == "process"])

    def test_systemd_answering_nonsense_is_no_services(self):
        self.tools.answers["systemctl list-units"] = "not json at all"
        self.assertEqual([t for t in self.source.tasks() if t.kind == "service"], [])

    def test_no_proc_at_all_is_an_empty_list(self):
        source = self.make(proc=self.root / "nowhere")
        self.assertEqual([t for t in source.tasks() if t.kind == "process"], [])

    def test_blus_scheduled_jobs_do_not_exist_yet(self):
        self.assertEqual(self.source.jobs(), [])
        self.assertEqual(TaskService(self.source).enable("nightly"), {"ok": False, "error": "not_found"})


class ThisMachineTests(unittest.TestCase):
    """Read the machine the tests are running on: real processes, real services."""

    def test_this_process_is_listed_as_bluaos_own_with_real_figures(self):
        source = SystemTaskSource(background=False)
        me = next(t for t in source.tasks() if t.id.startswith(f"pid:{os.getpid()}:"))
        self.assertEqual((me.owner, me.protected), ("bluaos", True))
        self.assertGreater(me.memory_bytes, 10 * 1024 * 1024)
        sum(i * i for i in range(400000))
        me = next(t for t in source.tasks() if t.id.startswith(f"pid:{os.getpid()}:"))
        self.assertGreater(me.cpu, 0.0)

    def test_the_first_process_of_all_is_there_and_protected(self):
        source = SystemTaskSource(background=False)
        first = next(t for t in source.tasks() if t.id.startswith("pid:1:"))
        self.assertTrue(first.protected)
        snapshot = TaskService(source).snapshot()
        self.assertFalse(next(t for t in snapshot["processes"] if t["id"] == first.id)["can_stop"])

    def test_in_the_background_it_reads_only_while_watched(self):
        source = SystemTaskSource(interval=0.05)
        self.addCleanup(source.close)
        self.assertEqual(source.tasks(), [])                                # not waited for: nothing yet
        self.assertFalse(TaskService(source).snapshot()["ready"])
        self.assertTrue(qt_support.wait_until(lambda: source.ready() and len(source.tasks()) > 5, 8000))
        self.assertTrue(TaskService(source).snapshot()["ready"])


if __name__ == "__main__":
    unittest.main()

"""The Processes web screen (the Task Manager that was), end to end."""

import unittest

import qt_support
from app_screen import ScreenTestCase
from bluaos import i18n
from bluaos.bridge import TasksBridge
from bluaos.stubs.tasks import StubTaskSource
from bluaos.tasks import TaskService


class TasksScreenTests(ScreenTestCase):
    SCREEN = "task_manager"

    def make_bridge(self):
        self.source = StubTaskSource()
        self.service = TaskService(self.source)
        return "tasks", TasksBridge(self.service, self.keeper, self.prefs)

    def refresh(self):
        self.q("refresh().then(() => 0)")
        qt_support.settle(100)

    def row(self, ident: str) -> str:
        return f'tr[data-id="{ident}"]'

    def row_text(self, ident: str) -> str:
        return self.q(f"document.querySelector('{self.row(ident)}').textContent")

    def confirm(self, ident: str) -> None:
        self.click(f'{self.row(ident)} button[data-action="stop"]')
        self.assertTrue(self.until("document.getElementById('confirm').classList.contains('on')"))

    # --- listing -----------------------------------------------------------

    def test_processes_and_services_each_have_their_own_table(self):
        self.assertEqual(self.texts("#processes tbody tr td.name > div:first-child"),
                         ["bluaos", "QtWebEngineProcess", "indexer", "notes", "systemd", "cron"])
        self.assertEqual(self.texts("#services tbody tr td.name > div:first-child"), ["backup", "bluaos", "cron", "dbus"])
        self.assertEqual((self.text("n-processes"), self.text("n-services")), ("6", "4"))

    def test_columns_are_name_pid_owner_processor_memory_and_state(self):
        wanted = [i18n.tr(f"tasks.col.{c}", "en") for c in ("name", "pid", "owner", "cpu", "memory", "state")]
        self.assertEqual(self.texts("#processes thead th")[:6], wanted)
        self.assertEqual(self.texts("#services thead th")[:6], wanted)
        self.assertEqual(self.texts(f"{self.row('pid:200:1')} td.num")[0], "200")          # the process's own number
        self.assertEqual(self.texts(f"{self.row('unit:cron.service')} td.num")[0], "—")    # a service has none of its own

    # --- the design's parts: the counts, the kinds, the one chosen -------------------

    def test_the_four_counts_come_from_the_lists(self):
        self.assertEqual(self.q("[...document.querySelectorAll('.stat')].map(e => e.dataset.key)"),
                         ["processes", "cpu", "memory", "services"])
        self.assertEqual(self.texts(".stat[data-key=processes] strong"), ["6"])
        self.assertEqual(self.texts(".stat[data-key=services] strong"), ["3"])          # backup has failed
        self.assertNotIn("Sample", self.q("document.body.innerText"))

    def test_the_kinds_narrow_what_is_listed(self):
        self.assertEqual(self.q("[...document.querySelectorAll('#kinds button')].map(b => b.dataset.kind)"),
                         ["all", "apps", "background", "services", "scheduled"])
        self.click('#kinds button[data-kind="apps"]')
        self.assertEqual(self.texts("#processes tbody tr td.name > div:first-child"), ["indexer", "notes"])
        self.assertTrue(self.q("document.getElementById('services-section').hidden"))
        self.click('#kinds button[data-kind="services"]')
        self.assertTrue(self.q("document.getElementById('processes-section').hidden"))
        self.assertFalse(self.q("document.getElementById('services-section').hidden"))
        self.click('#kinds button[data-kind="all"]')
        self.assertFalse(self.q("document.getElementById('processes-section').hidden"))

    def test_the_first_is_shown_in_detail_until_another_is_chosen(self):
        self.assertEqual(self.q("document.querySelector('#details .who').dataset.id"), "pid:100:1")
        self.q(f"document.querySelector('{self.row('pid:200:1')} td.name').click()")
        self.assertTrue(self.until("document.querySelector('#details .who').dataset.id === 'pid:200:1'"))
        self.assertTrue(self.q(f"document.querySelector('{self.row('pid:200:1')}').classList.contains('selected')"))
        facts = dict(zip(self.texts("#details .fact span"), self.texts("#details .fact b")))
        self.assertEqual((facts["PID"], facts["CPU"], facts["Memory"]), ("200", "41%", "388 MiB"))
        self.assertEqual(self.q("[...document.querySelectorAll('#details .moves button')].map(b => b.dataset.action)"), ["stop"])

    def test_stopping_from_the_details_asks_first_too(self):
        self.q(f"document.querySelector('{self.row('pid:201:1')} td.name').click()")
        self.assertTrue(self.until("document.querySelector('#details .who').dataset.id === 'pid:201:1'"))
        self.click('#details button[data-action="stop"]')
        self.assertTrue(self.until("document.getElementById('confirm').classList.contains('on')"))
        self.assertEqual(self.text("confirm-title"), "Stop notes?")
        self.click("#confirm-no")

    def test_a_row_says_what_it_is_how_hard_it_works_and_what_it_holds(self):
        indexer = self.row_text("pid:200:1")
        for part in ("indexer", "You", "Running", "41%", "388 MiB"):
            self.assertIn(part, indexer)
        # One line a row, as the design: what it was started as is the row's tooltip, and in the details.
        self.assertEqual(self.q(f"document.querySelector('{self.row('pid:200:1')} td.name').title"), "indexer --watch /home")
        self.assertEqual(self.q(f"document.querySelector('{self.row('unit:cron.service')} td.name').title"),
                         "Regular background program processing daemon")
        self.q(f"document.querySelector('{self.row('pid:200:1')} td.name').click()")
        self.assertTrue(self.until("document.querySelector('#details .who .muted').textContent === 'indexer --watch /home'"))

    def test_bluaos_own_are_marked_and_cannot_be_stopped(self):
        for ident in ("pid:100:1", "pid:101:1", "unit:bluaos.service"):
            self.assertEqual(self.q(f"document.querySelector('{self.row(ident)}').dataset.owner"), "bluaos")
            self.assertTrue(self.q(f"document.querySelector('{self.row(ident)}').classList.contains('ours')"))
            self.assertIn("Blu AOS", self.row_text(ident))
            self.assertIn("Protected", self.row_text(ident))
            self.assertEqual(self.q(f"document.querySelectorAll('{self.row(ident)} button').length"), 0, ident)

    def test_what_the_machine_needs_is_protected_too(self):
        self.assertIn("Protected", self.row_text("pid:1:1"))
        self.assertEqual(self.q(f"document.querySelectorAll('{self.row('unit:dbus.service')} button').length"), 0)

    def test_a_process_offers_stop_and_a_service_offers_restart_as_well(self):
        buttons = lambda ident: self.q(f"[...document.querySelectorAll('{self.row(ident)} button')].map(b => b.dataset.action)")   # noqa: E731
        self.assertEqual(buttons("pid:201:1"), ["stop"])
        self.assertEqual(buttons("unit:cron.service"), ["restart", "stop"])
        self.assertEqual(buttons("pid:300:1"), [])                 # someone else's: nothing to offer, and not "protected" either
        self.assertNotIn("Protected", self.row_text("pid:300:1"))

    def test_a_failed_service_is_marked_and_counted(self):
        self.assertTrue(self.q(f"document.querySelector('{self.row('unit:backup.service')}').classList.contains('bad')"))
        self.assertIn("Failed", self.row_text("unit:backup.service"))
        self.assertTrue(self.q("document.getElementById('attention').classList.contains('on')"))
        self.assertIn("2", self.text("attention"))

    # --- acting ------------------------------------------------------------

    def test_stopping_asks_first_and_does_nothing_until_the_answer_is_yes(self):
        self.confirm("pid:201:1")
        self.assertEqual(self.text("confirm-title"), "Stop notes?")
        self.assertEqual(self.source.calls, [])
        self.click("#confirm-no")
        self.assertFalse(self.q("document.getElementById('confirm').classList.contains('on')"))
        self.assertEqual(self.source.calls, [])

    def test_saying_yes_stops_it_and_it_leaves_the_list(self):
        self.confirm("pid:201:1")
        self.click("#confirm-yes")
        self.assertTrue(qt_support.wait_until(lambda: self.source.calls == [("stop", "pid:201:1")]))
        self.assertTrue(self.until(f"!document.querySelector('{self.row('pid:201:1')}')"))

    def test_escape_is_no(self):
        self.confirm("unit:cron.service")
        self.q("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}))")
        self.assertFalse(self.q("document.getElementById('confirm').classList.contains('on')"))
        self.assertEqual(self.source.calls, [])

    def test_restarting_a_failed_service_clears_the_mark(self):
        self.click(f'{self.row("unit:backup.service")} button[data-action="restart"]')
        self.assertTrue(self.until(f"!document.querySelector('{self.row('unit:backup.service')}').classList.contains('bad')"))
        self.assertIn("Running", self.row_text("unit:backup.service"))

    def test_the_machine_saying_no_is_said_in_words(self):
        self.source.refuse = "not_permitted"
        self.click(f'{self.row("unit:cron.service")} button[data-action="restart"]')
        self.assertTrue(self.until("document.getElementById('status').textContent !== ''"))
        self.assertEqual(self.text("status"), i18n.tr("tasks.error.not_permitted", "en"))
        self.assertTrue(self.q("document.getElementById('status').classList.contains('err')"))

    # --- finding, waiting, refreshing -----------------------------------------

    def test_the_filter_narrows_both_tables_by_name_or_command(self):
        self.q("(() => { const f = document.getElementById('filter'); f.value = 'cron'; f.dispatchEvent(new Event('input')); })()")
        self.assertEqual(self.texts("#processes tbody tr td.name > div:first-child"), ["cron"])
        self.assertEqual(self.texts("#services tbody tr td.name > div:first-child"), ["cron"])
        self.q("(() => { const f = document.getElementById('filter'); f.value = 'zzz'; f.dispatchEvent(new Event('input')); })()")
        self.assertEqual(self.q("document.querySelector('#processes .empty').textContent"), i18n.tr("tasks.empty.filter", "en"))

    def test_before_the_machine_has_answered_it_says_it_is_reading_not_that_nothing_runs(self):
        self.source.ready = lambda: False
        self.source._tasks.clear()
        self.refresh()
        self.assertEqual(self.q("document.querySelector('#processes .empty').textContent"), i18n.tr("tasks.reading", "en"))
        self.assertEqual(self.text("n-processes"), "")

    def test_scheduled_jobs_are_shown_only_when_there_are_some(self):
        self.assertFalse(self.q("document.getElementById('scheduled-section').hidden"))
        self.assertTrue(self.texts("#scheduled tbody tr td.name > div:first-child")[0].startswith("Nightly backup"))
        self.source._jobs.clear()
        self.refresh()
        self.assertTrue(self.q("document.getElementById('scheduled-section').hidden"))

    def test_disable_then_enable_a_scheduled_job(self):
        self.click('#scheduled tr[data-id="refresh"] button[data-action="disable"]')
        self.assertTrue(self.until("document.querySelector('#scheduled tr[data-id=\"refresh\"]').dataset.enabled === 'false'"))
        self.click('#scheduled tr[data-id="refresh"] button[data-action="enable"]')
        self.assertTrue(self.until("document.querySelector('#scheduled tr[data-id=\"refresh\"]').dataset.enabled === 'true'"))

    def test_the_page_refreshes_itself(self):
        from dataclasses import replace
        self.source._tasks["pid:200:1"] = replace(self.source._tasks["pid:200:1"], cpu=0.93)
        self.assertTrue(self.until(f"document.querySelector('{self.row('pid:200:1')}').textContent.includes('93%')", ))

    def test_bangla(self):
        self.prefs.set_language("bn")
        self.assertTrue(self.until(f"document.getElementById('h-processes').textContent === {i18n.tr('tasks.processes', 'bn')!r}"))
        self.assertIn(i18n.tr("tasks.owner.user", "bn"), self.row_text("pid:201:1"))


if __name__ == "__main__":
    unittest.main()

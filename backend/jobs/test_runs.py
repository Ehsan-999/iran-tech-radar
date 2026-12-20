from datetime import timedelta
from io import StringIO
from unittest.mock import MagicMock, patch

from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from collectors.base import BaseCollector
from collectors.jobvision import FetchReport
from jobs.models import CollectionRun, Job
from jobs.management.commands.run_scheduler import seconds_until_next_run
from jobs.services.runs import CollectionAlreadyRunning, run_collection, start_run
from jobs.tests import sample_job


class FakeCollector(BaseCollector):
    source = "jobvision"

    def __init__(self, jobs=None, error=None, report=None):
        self.jobs, self.error, self.report = jobs or [], error, report

    def fetch(self, **kwargs):  # pragma: no cover - collect() is overridden
        raise NotImplementedError

    def collect(self, **kwargs):
        if self.error:
            raise self.error
        return self.jobs


class RunCollectionTests(TestCase):
    def test_successful_run_is_recorded(self):
        run = run_collection(
            FakeCollector([sample_job(source_id="1"), sample_job(source_id="2")]),
            scope="all-categories",
        )

        run.refresh_from_db()
        self.assertEqual(run.status, CollectionRun.Status.SUCCESS)
        self.assertEqual((run.created_count, run.updated_count, run.skipped_count), (2, 0, 0))
        self.assertIsNotNone(run.finished_at)
        self.assertEqual(run.scope, "all-categories")
        self.assertEqual(run.error_message, "")

    def test_rerun_is_idempotent_and_counts_updates(self):
        collector = FakeCollector([sample_job(source_id="1")])
        run_collection(collector)
        second = run_collection(collector)

        self.assertEqual(Job.objects.count(), 1)
        self.assertEqual((second.created_count, second.updated_count), (0, 1))
        self.assertEqual(CollectionRun.objects.count(), 2)

    def test_collector_failure_is_recorded_and_reraised(self):
        with self.assertRaises(RuntimeError):
            with self.assertLogs("jobs.services.runs", level="ERROR"):
                run_collection(FakeCollector(error=RuntimeError("site is down")))

        run = CollectionRun.objects.get()
        self.assertEqual(run.status, CollectionRun.Status.FAILED)
        self.assertIn("site is down", run.error_message)
        self.assertIsNotNone(run.finished_at)

    def test_failed_run_releases_the_lock(self):
        with self.assertRaises(RuntimeError):
            with self.assertLogs("jobs.services.runs", level="ERROR"):
                run_collection(FakeCollector(error=RuntimeError("x")))

        run = run_collection(FakeCollector([sample_job()]))
        self.assertEqual(run.status, CollectionRun.Status.SUCCESS)

    def test_fetch_problems_make_the_run_partial(self):
        report = FetchReport(failed_pages=["developer:2"])

        run = run_collection(FakeCollector([sample_job()], report=report))

        self.assertEqual(run.status, CollectionRun.Status.PARTIAL)
        self.assertIn("failed_pages=1", run.error_message)
        self.assertEqual(Job.objects.count(), 1)  # what was fetched is still saved

    def test_skipped_rows_make_the_run_partial_and_are_listed(self):
        run = run_collection(
            FakeCollector([sample_job(), sample_job(source_id="2", company={"name": ""})])
        )

        self.assertEqual(run.status, CollectionRun.Status.PARTIAL)
        self.assertEqual(run.skipped_count, 1)
        self.assertIn("jobvision:2", run.error_message)


class LockTests(TestCase):
    def test_second_run_is_refused_while_one_is_running(self):
        start_run("jobvision")
        collector = FakeCollector([sample_job()])

        with self.assertRaises(CollectionAlreadyRunning):
            run_collection(collector)

        self.assertEqual(Job.objects.count(), 0)
        self.assertEqual(CollectionRun.objects.count(), 1)

    def test_lock_is_per_source(self):
        start_run("jobvision")
        self.assertEqual(start_run("other").source, "other")

    @override_settings(COLLECTION_LOCK_TIMEOUT_MINUTES=30)
    def test_stale_lock_is_released(self):
        stuck = start_run("jobvision")
        CollectionRun.objects.filter(pk=stuck.pk).update(
            started_at=timezone.now() - timedelta(minutes=31)
        )

        new = start_run("jobvision")

        stuck.refresh_from_db()
        self.assertEqual(stuck.status, CollectionRun.Status.FAILED)
        self.assertIn("stale", stuck.error_message)
        self.assertEqual(new.status, CollectionRun.Status.RUNNING)

    @override_settings(COLLECTION_LOCK_TIMEOUT_MINUTES=30)
    def test_recent_lock_is_respected(self):
        start_run("jobvision")
        with self.assertRaises(CollectionAlreadyRunning):
            start_run("jobvision")


class CollectCommandTests(TestCase):
    @patch("jobs.management.commands.collect_jobs.get_collector")
    def test_command_records_a_run(self, mock_get_collector):
        mock_get_collector.return_value = FakeCollector([sample_job()])
        out = StringIO()

        call_command("collect_jobs", "--all-categories", "--limit", "5", stdout=out)

        run = CollectionRun.objects.get()
        self.assertEqual(run.status, CollectionRun.Status.SUCCESS)
        self.assertEqual(run.scope, "all-categories limit=5")
        self.assertIn("created=1", out.getvalue())

    @patch("jobs.management.commands.collect_jobs.get_collector")
    def test_dry_run_records_nothing(self, mock_get_collector):
        mock_get_collector.return_value = FakeCollector([sample_job()])

        call_command("collect_jobs", "--dry-run", stdout=StringIO())

        self.assertEqual(CollectionRun.objects.count(), 0)
        self.assertEqual(Job.objects.count(), 0)

    @patch("jobs.management.commands.collect_jobs.get_collector")
    def test_command_refuses_to_run_concurrently(self, mock_get_collector):
        mock_get_collector.return_value = FakeCollector([sample_job()])
        start_run("jobvision")

        with self.assertRaisesMessage(CommandError, "already running"):
            call_command("collect_jobs", stdout=StringIO())

        self.assertEqual(Job.objects.count(), 0)

    @patch("jobs.management.commands.collect_jobs.get_collector")
    def test_command_failure_becomes_command_error(self, mock_get_collector):
        mock_get_collector.return_value = FakeCollector(error=RuntimeError("down"))

        with self.assertLogs("jobs.services.runs", level="ERROR"):
            with self.assertRaisesMessage(CommandError, "down"):
                call_command("collect_jobs", stdout=StringIO())

        self.assertEqual(CollectionRun.objects.get().status, CollectionRun.Status.FAILED)

    def test_unknown_category_and_bad_limit_are_rejected(self):
        with self.assertRaisesMessage(CommandError, "Unknown jobvision category"):
            call_command("collect_jobs", "--category", "cooking", stdout=StringIO())
        with self.assertRaisesMessage(CommandError, "--limit"):
            call_command("collect_jobs", "--limit", "0", stdout=StringIO())

    def test_jobinja_is_still_not_implemented(self):
        with self.assertRaisesMessage(CommandError, "not implemented"):
            call_command("collect_jobs", "--source", "jobinja", stdout=StringIO())


class RefreshMissingDescriptionsTests(TestCase):
    def setUp(self):
        from jobs.factories import make_job

        self.empty = make_job(1, "Empty", "Acme", [], None, description="", category_slug="developer")
        self.unavailable = make_job(2, "Unavailable", "Beta", [], None, description="")
        self.filled = make_job(3, "Filled", "Gamma", ["Go"], None, description="keep me")

    @patch("jobs.management.commands.collect_jobs.fetch_job_detail")
    def test_fills_missing_descriptions_and_keeps_everything_else(self, mock_detail):
        mock_detail.side_effect = [
            {"description": "Now with Python and Docker", "title": "Empty"},
            {},  # detail API has nothing for the second job
        ]
        out = StringIO()

        call_command("collect_jobs", "--refresh-missing-descriptions", stdout=out, stderr=StringIO())

        self.empty.refresh_from_db()
        self.unavailable.refresh_from_db()
        self.filled.refresh_from_db()
        self.assertEqual(self.empty.description, "Now with Python and Docker")
        self.assertEqual(self.empty.category_slug, "developer")  # not blanked
        self.assertEqual(self.empty.company.name, "Acme")
        self.assertEqual(
            set(self.empty.technologies.values_list("name", flat=True)), {"Docker", "Python"}
        )
        self.assertEqual(self.unavailable.description, "")
        self.assertEqual(self.filled.description, "keep me")
        self.assertEqual(Job.objects.count(), 3)
        self.assertIn("updated=1, failed=1", out.getvalue())

    @patch("jobs.management.commands.collect_jobs.fetch_job_detail", side_effect=RuntimeError("down"))
    def test_errors_for_one_job_do_not_stop_the_rest(self, _mock_detail):
        out, err = StringIO(), StringIO()
        with self.assertLogs("jobs.management.commands.collect_jobs", level="WARNING"):
            call_command("collect_jobs", "--refresh-missing-descriptions", stdout=out, stderr=err)

        self.assertIn("updated=0, failed=2", out.getvalue())


class SchedulerCommandTests(TestCase):
    @patch("jobs.management.commands.run_scheduler.get_collector")
    def test_once_runs_a_single_collection(self, mock_get_collector):
        mock_get_collector.return_value = FakeCollector([sample_job()])
        out = StringIO()

        call_command("run_scheduler", "--source", "jobvision", "--once", stdout=out)

        self.assertEqual(CollectionRun.objects.get().scope, "all-categories")
        self.assertIn("success", out.getvalue())

    @patch("jobs.management.commands.run_scheduler.time.sleep")
    @patch("jobs.management.commands.run_scheduler.get_collector")
    def test_scheduler_keeps_running_after_a_failed_run(self, mock_get_collector, mock_sleep):
        mock_get_collector.side_effect = [
            FakeCollector(error=RuntimeError("temporary outage")),
            FakeCollector([sample_job()]),
        ]
        mock_sleep.side_effect = [None, KeyboardInterrupt]  # waits twice, then Ctrl+C
        out, err = StringIO(), StringIO()

        with self.assertLogs("jobs", level="ERROR"):
            call_command("run_scheduler", "--source", "jobvision", "--interval-minutes", "5", stdout=out, stderr=err)

        statuses = list(CollectionRun.objects.order_by("id").values_list("status", flat=True))
        self.assertEqual(statuses, ["failed", "success"])
        self.assertIn("temporary outage", err.getvalue())
        # after the failure it waits for the (short) retry window, not for nothing
        first_wait = mock_sleep.call_args_list[0].args[0]
        self.assertTrue(0 < first_wait <= 5 * 60, first_wait)
        self.assertIn("Scheduler stopped", out.getvalue())

    @patch("jobs.management.commands.run_scheduler.get_collector")
    def test_scheduler_skips_when_a_run_is_in_progress(self, mock_get_collector):
        mock_get_collector.return_value = FakeCollector([sample_job()])
        start_run("jobvision")
        err = StringIO()

        with self.assertLogs("jobs", level="WARNING"):
            call_command("run_scheduler", "--source", "jobvision", "--once", stdout=StringIO(), stderr=err)

        self.assertEqual(Job.objects.count(), 0)
        self.assertIn("already running", err.getvalue())

    def test_invalid_arguments(self):
        with self.assertRaises(CommandError):
            call_command("run_scheduler", "--source", "jobvision", "--interval-minutes", "0", stdout=StringIO())
        with self.assertRaises(CommandError):
            call_command("run_scheduler", "--source", "jobvision", "--category", "nope", stdout=StringIO())


class SchedulerTimingTests(TestCase):
    """The scheduler must not re-collect right after a restart."""

    def make_run(self, status, finished_minutes_ago):
        now = timezone.now()
        run = CollectionRun.objects.create(source="jobvision", status=status, finished_at=now - timedelta(minutes=finished_minutes_ago))
        CollectionRun.objects.filter(pk=run.pk).update(started_at=now - timedelta(minutes=finished_minutes_ago + 20))
        return run

    def test_first_ever_run_starts_immediately(self):
        self.assertEqual(seconds_until_next_run(360), 0)

    def test_recent_success_waits_for_the_remaining_interval(self):
        self.make_run("success", finished_minutes_ago=100)
        self.assertAlmostEqual(seconds_until_next_run(360) / 60, 260, delta=1)

    def test_partial_run_counts_like_a_success(self):
        self.make_run("partial", finished_minutes_ago=100)
        self.assertAlmostEqual(seconds_until_next_run(360) / 60, 260, delta=1)

    def test_overdue_run_starts_immediately(self):
        self.make_run("success", finished_minutes_ago=400)
        self.assertEqual(seconds_until_next_run(360), 0)

    def test_failed_run_is_retried_after_the_short_window(self):
        self.make_run("failed", finished_minutes_ago=10)
        self.assertAlmostEqual(seconds_until_next_run(360) / 60, 20, delta=1)  # 30 min window - 10 elapsed

    def test_short_interval_caps_the_retry_window(self):
        self.make_run("failed", finished_minutes_ago=1)
        self.assertAlmostEqual(seconds_until_next_run(5) / 60, 4, delta=1)

    def test_running_rows_are_ignored(self):
        self.make_run("success", finished_minutes_ago=100)
        start_run("jobvision")
        self.assertAlmostEqual(seconds_until_next_run(360) / 60, 260, delta=1)

    def test_other_sources_do_not_matter(self):
        CollectionRun.objects.create(source="other", status="success", finished_at=timezone.now())
        self.assertEqual(seconds_until_next_run(360), 0)

    @patch("jobs.management.commands.run_scheduler.time.sleep", side_effect=KeyboardInterrupt)
    @patch("jobs.management.commands.run_scheduler.get_collector")
    def test_restart_with_fresh_data_waits_instead_of_collecting(self, mock_get_collector, mock_sleep):
        self.make_run("success", finished_minutes_ago=30)
        out = StringIO()

        call_command("run_scheduler", "--source", "jobvision", "--interval-minutes", "360", stdout=out, stderr=StringIO())

        mock_get_collector.assert_not_called()
        self.assertEqual(CollectionRun.objects.count(), 1)
        self.assertAlmostEqual(mock_sleep.call_args.args[0] / 60, 330, delta=1)
        self.assertIn("Next collection in", out.getvalue())

    @patch("jobs.management.commands.run_scheduler.time.sleep", side_effect=KeyboardInterrupt)
    @patch("jobs.management.commands.run_scheduler.get_collector")
    def test_run_now_ignores_the_wait(self, mock_get_collector, mock_sleep):
        mock_get_collector.return_value = FakeCollector([sample_job()])
        self.make_run("success", finished_minutes_ago=30)

        call_command("run_scheduler", "--source", "jobvision", "--run-now", stdout=StringIO(), stderr=StringIO())

        self.assertEqual(CollectionRun.objects.count(), 2)  # collected right away, then waited (Ctrl+C)

    @patch("jobs.management.commands.run_scheduler.time.sleep", side_effect=KeyboardInterrupt)
    @patch("jobs.management.commands.run_scheduler.get_collector")
    def test_locked_run_backs_off_instead_of_spinning(self, mock_get_collector, mock_sleep):
        mock_get_collector.return_value = FakeCollector([sample_job()])
        start_run("jobvision")  # e.g. a manual collect_jobs is running
        self.make_run("success", finished_minutes_ago=400)

        with self.assertLogs("jobs", level="WARNING"):
            call_command("run_scheduler", "--source", "jobvision", stdout=StringIO(), stderr=StringIO())

        self.assertAlmostEqual(mock_sleep.call_args.args[0], 30 * 60, delta=2)

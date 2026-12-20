"""collect_jobs / run_scheduler with several sources, and the whole flow from two mocked sites to the API."""

from datetime import timedelta
from io import StringIO
from unittest.mock import MagicMock, patch

import requests
from django.core.management import CommandError, call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from collectors.irantalent import IRANTALENT_CATEGORIES
from collectors.jobvision import JOBVISION_CATEGORIES
from jobs.models import CollectionRun, Job
from jobs.test_runs import FakeCollector
from jobs.tests import sample_job


def collector_for(source, jobs=None, raw=None, error=None):
    collector = FakeCollector(jobs, error=error)
    collector.source = source
    if raw is not None:
        collector.fetch = lambda **kwargs: raw
    return collector


class CollectJobsForIranTalentTests(TestCase):
    @patch("jobs.management.commands.collect_jobs.get_collector")
    def test_collects_and_records_the_run_under_its_own_source(self, get_collector):
        get_collector.return_value = collector_for("irantalent", [sample_job(source="irantalent", source_id="5")])

        call_command("collect_jobs", "--source", "irantalent", stdout=StringIO())

        run = CollectionRun.objects.get()
        self.assertEqual((run.source, run.status, run.scope), ("irantalent", "success", f"category={IRANTALENT_CATEGORIES[0]}"))
        self.assertEqual(Job.objects.get().source, "irantalent")

    @patch("jobs.management.commands.collect_jobs.get_collector")
    def test_default_category_is_the_first_one_of_each_source(self, get_collector):
        collector = collector_for("jobvision", [])
        get_collector.return_value = collector
        with patch.object(collector, "collect", wraps=collector.collect) as collect:
            call_command("collect_jobs", "--source", "jobvision", stdout=StringIO())
        self.assertEqual(collect.call_args.kwargs, {"category": JOBVISION_CATEGORIES[0]})
        self.assertEqual(JOBVISION_CATEGORIES[0], "developer")  # unchanged default for JobVision

    @patch("jobs.management.commands.collect_jobs.get_collector")
    def test_all_categories_and_unknown_category(self, get_collector):
        get_collector.return_value = collector_for("irantalent", [sample_job(source="irantalent")])
        call_command("collect_jobs", "--source", "irantalent", "--all-categories", stdout=StringIO())
        self.assertEqual(CollectionRun.objects.get().scope, "all-categories")

        with self.assertRaisesMessage(CommandError, "Unknown irantalent category 'developer'"):
            call_command("collect_jobs", "--source", "irantalent", "--category", "developer", stdout=StringIO())
        with self.assertRaisesMessage(CommandError, "Unknown jobvision category 'software-development"):
            call_command("collect_jobs", "--source", "jobvision", "--category", IRANTALENT_CATEGORIES[0], stdout=StringIO())

    def test_show_raw_requires_dry_run(self):
        with self.assertRaisesMessage(CommandError, "--dry-run"):
            call_command("collect_jobs", "--source", "irantalent", "--show-raw", stdout=StringIO())

    @patch("jobs.management.commands.collect_jobs.get_collector")
    def test_show_raw_prints_the_raw_item_and_the_fields_that_came_out_empty(self, get_collector):
        raw = [{"id": 5, "title": "Python Dev", "company": {"name": "Acme"}, "weird_key_for_city": "تهران"}]
        get_collector.return_value = collector_for("irantalent", raw=raw)
        out = StringIO()

        call_command("collect_jobs", "--source", "irantalent", "--dry-run", "--show-raw", stdout=out)

        text = out.getvalue()
        self.assertIn("Top-level keys: ['company', 'id', 'title', 'weird_key_for_city']", text)
        self.assertIn("Empty in the first normalized job:", text)
        self.assertIn("location", text.split("Empty in the first normalized job:")[1])
        self.assertIn("Dry run - nothing saved.", text)
        self.assertEqual(Job.objects.count(), 0)
        self.assertEqual(CollectionRun.objects.count(), 0)

    @patch("jobs.management.commands.collect_jobs.get_collector")
    def test_show_raw_with_nothing_fetched(self, get_collector):
        get_collector.return_value = collector_for("irantalent", raw=[])
        out = StringIO()
        call_command("collect_jobs", "--source", "irantalent", "--dry-run", "--show-raw", stdout=out)
        self.assertIn("No raw items were returned.", out.getvalue())

    def test_jobinja_placeholder_is_still_not_implemented(self):
        with self.assertRaisesMessage(CommandError, "not implemented"):
            call_command("collect_jobs", "--source", "jobinja", stdout=StringIO())


class MultiSourceSchedulerTests(TestCase):
    def finished(self, source, status, minutes_ago):
        now = timezone.now()
        run = CollectionRun.objects.create(source=source, status=status, finished_at=now - timedelta(minutes=minutes_ago))
        CollectionRun.objects.filter(pk=run.pk).update(started_at=now - timedelta(minutes=minutes_ago + 10))

    def run_scheduler(self, *args):
        called = []

        def fake_get_collector(source):
            called.append(source)
            return collector_for(source, [sample_job(source=source, source_id=f"{source}-1")])

        with patch("jobs.management.commands.run_scheduler.get_collector", side_effect=fake_get_collector):
            call_command("run_scheduler", *args, stdout=StringIO(), stderr=StringIO())
        return called

    def test_every_active_source_is_collected_by_default(self):
        self.assertEqual(self.run_scheduler("--once"), ["jobvision", "irantalent"])
        self.assertEqual(set(CollectionRun.objects.values_list("source", flat=True)), {"jobvision", "irantalent"})

    def test_a_single_source_can_be_chosen(self):
        self.assertEqual(self.run_scheduler("--once", "--source", "irantalent"), ["irantalent"])

    def test_category_needs_a_single_source_and_a_known_name(self):
        with self.assertRaisesMessage(CommandError, "--category needs a single --source"):
            call_command("run_scheduler", "--once", "--category", "developer", stdout=StringIO())
        with self.assertRaisesMessage(CommandError, "Unknown irantalent category"):
            call_command("run_scheduler", "--once", "--source", "irantalent", "--category", "developer", stdout=StringIO())

    @patch("jobs.management.commands.run_scheduler.time.sleep", side_effect=KeyboardInterrupt)
    def test_each_source_keeps_its_own_schedule(self, sleep):
        self.finished("jobvision", "success", minutes_ago=30)     # fresh: not due
        self.finished("irantalent", "success", minutes_ago=400)   # overdue: due now
        called = self.run_scheduler("--interval-minutes", "360")
        self.assertEqual(called, ["irantalent"])  # JobVision was not collected again

    @patch("jobs.management.commands.run_scheduler.time.sleep", side_effect=KeyboardInterrupt)
    def test_both_fresh_means_it_waits_for_the_earliest(self, sleep):
        self.finished("jobvision", "success", minutes_ago=30)    # due in 330 min
        self.finished("irantalent", "success", minutes_ago=200)  # due in 160 min
        called = self.run_scheduler("--interval-minutes", "360")
        self.assertEqual(called, [])
        self.assertAlmostEqual(sleep.call_args.args[0] / 60, 160, delta=1)

    @patch("jobs.management.commands.run_scheduler.time.sleep", side_effect=KeyboardInterrupt)
    def test_one_failing_source_does_not_stop_the_other(self, sleep):
        def fake_get_collector(source):
            return collector_for(source, [sample_job(source=source, source_id="1")], error=RuntimeError("down") if source == "jobvision" else None)

        with patch("jobs.management.commands.run_scheduler.get_collector", side_effect=fake_get_collector):
            with self.assertLogs("jobs", level="ERROR"):
                call_command("run_scheduler", "--once", stdout=StringIO(), stderr=StringIO())
        statuses = dict(CollectionRun.objects.values_list("source", "status"))
        self.assertEqual(statuses, {"jobvision": "failed", "irantalent": "success"})


def http_response(body):
    response = MagicMock()
    response.raise_for_status.return_value = None
    response.json.return_value = body
    return response


JOBVISION_LIST = {"data": {"jobPosts": [{"id": 101, "title": "Python Backend Developer", "company": {"id": 1, "name": {"titleFa": "دیجی‌کالا"}}}], "jobPostCount": 1}}
JOBVISION_DETAIL = {"data": {
    "description": "Build APIs with Django, PostgreSQL and Docker for a large online shop. " * 4,
    "softwareRequirements": [{"software": {"titleEn": "Python"}}, {"software": {"titleEn": "Django"}}],
    "location": {"city": {"titleFa": "تهران"}, "province": {"titleFa": "تهران"}},
    "activationTime": {"date": "2026-11-20T09:00:00"},
    "jobCategories": [{"titleFa": "برنامه‌نویسی"}],
}}
IRANTALENT_LIST = {"data": {"data": [{"id": 9001, "title": "استخدام Python Backend Developer (فوری)"}], "last_page": 1, "total": 1}, "boosted_positions": []}
IRANTALENT_DETAIL = {"data": {
    "id": 9001, "title": "استخدام Python Backend Developer (فوری)", "description": "Django developer wanted.",
    "company": {"id": 7, "name": "شرکت دیجی کالا (سهامی خاص)"}, "city": "تهران",
    "created_at": "2026-11-21T10:00:00", "skills": [{"name": "Python"}, {"name": "Redis"}],
}}


@patch("collectors.jobvision.REQUEST_DELAY", 0)
@patch("collectors.irantalent.REQUEST_DELAY", 0)
class TwoSitesToApiTests(TestCase):
    """The same job on JobVision and IranTalent (company typed differently) shows up ONCE in the API."""

    def collect(self):
        with patch("collectors.jobvision.requests.post", return_value=http_response(JOBVISION_LIST)), \
             patch("collectors.jobvision.requests.get", return_value=http_response(JOBVISION_DETAIL)):
            call_command("collect_jobs", "--source", "jobvision", stdout=StringIO())
        with patch("collectors.irantalent.requests.post", return_value=http_response(IRANTALENT_LIST)), \
             patch("collectors.irantalent.requests.get", return_value=http_response(IRANTALENT_DETAIL)):
            call_command("collect_jobs", "--source", "irantalent", stdout=StringIO())

    def test_one_visible_job_with_a_link_to_the_other_site(self):
        self.collect()

        self.assertEqual(Job.objects.count(), 2)
        listing = self.client.get(reverse("job-list")).json()
        self.assertEqual(listing["count"], 1)
        visible = listing["results"][0]
        self.assertEqual(visible["source"], "jobvision")  # the fuller text wins
        detail = self.client.get(reverse("job-detail", kwargs={"pk": visible["id"]})).json()
        self.assertEqual([x["source"] for x in detail["also_listed_on"]], ["irantalent"])
        both = self.client.get(reverse("job-list"), {"include_duplicates": "true"}).json()
        self.assertEqual(both["count"], 2)

        stats = self.client.get(reverse("dashboard-stats")).json()
        self.assertEqual((stats["total_jobs"], stats["total_companies"]), (1, 1))
        demand = {r["technology"]: r["job_count"] for r in self.client.get(reverse("technology-demand")).json()["results"]}
        self.assertEqual(demand["Python"], 1)  # not 2
        self.assertNotIn("Redis", demand)  # it was only on the hidden copy

    def test_collecting_again_changes_nothing(self):
        self.collect()
        self.collect()
        self.assertEqual(Job.objects.count(), 2)
        self.assertEqual(Job.objects.filter(duplicate_of__isnull=True).count(), 1)
        self.assertEqual(self.client.get(reverse("job-list")).json()["count"], 1)
        self.assertEqual(CollectionRun.objects.count(), 4)

    def test_a_site_being_down_leaves_the_other_sites_data_intact(self):
        self.collect()
        with patch("collectors.irantalent.requests.post", side_effect=requests.ConnectionError("down")), \
             patch("collectors.irantalent.time.sleep"):
            with self.assertRaises(CommandError):
                call_command("collect_jobs", "--source", "irantalent", stdout=StringIO())
        self.assertEqual(Job.objects.count(), 2)
        self.assertEqual(self.client.get(reverse("job-list")).json()["count"], 1)
        self.assertEqual(CollectionRun.objects.filter(status="failed").count(), 1)

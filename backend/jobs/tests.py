from django.test import TestCase
from django.core.management import call_command
from io import StringIO
from unittest.mock import patch

from companies.models import Company
from jobs.models import Job
from jobs.services.ingest import ingest_jobs, ingest_normalized_job
from technologies.models import Technology


def sample_job(**overrides):
    data = {
        "source": "jobvision",
        "source_id": "1001",
        "source_url": "https://jobvision.ir/jobs/1001",
        "title": "Python Developer",
        "description": "",
        "company": {"name": "Acme", "source_id": "7"},
        "category": "Software",
        "location": "Tehran",
        "experience_level": "Mid",
        "employment_type": "Full-time",
        "technologies": ["Python", "Django"],
        "published_at": "2026-03-01T12:00:00+00:00",
    }
    data.update(overrides)
    return data


class IngestTests(TestCase):
    def test_create_job_with_company_and_technologies(self):
        job, created = ingest_normalized_job(sample_job())

        self.assertTrue(created)
        self.assertEqual(job.title, "Python Developer")
        self.assertEqual(job.source, "jobvision")
        self.assertEqual(job.source_id, "1001")
        self.assertEqual(job.company.name, "Acme")
        self.assertEqual(Company.objects.count(), 1)
        self.assertEqual(
            set(job.technologies.values_list("name", flat=True)),
            {"Python", "Django"},
        )

    def test_update_existing_job_by_source_id(self):
        ingest_normalized_job(sample_job())
        job, created = ingest_normalized_job(
            sample_job(title="Senior Python Developer", technologies=["PostgreSQL"])
        )

        self.assertFalse(created)
        self.assertEqual(Job.objects.count(), 1)
        self.assertEqual(job.title, "Senior Python Developer")
        self.assertEqual(
            list(job.technologies.values_list("name", flat=True)),
            ["PostgreSQL"],
        )

    def test_repeated_ingestion_is_idempotent(self):
        first = ingest_jobs([sample_job(), sample_job(source_id="1002", title="Other")])
        second = ingest_jobs([sample_job(), sample_job(source_id="1002", title="Other")])

        self.assertEqual(first["created"], 2)
        self.assertEqual(second["created"], 0)
        self.assertEqual(second["updated"], 2)
        self.assertEqual(Job.objects.count(), 2)
        self.assertEqual(Company.objects.count(), 1)

    def test_duplicate_source_ids_in_same_batch(self):
        result = ingest_jobs(
            [
                sample_job(title="First"),
                sample_job(title="Second"),
            ]
        )

        self.assertEqual(result["created"] + result["updated"], 2)
        self.assertEqual(Job.objects.count(), 1)
        self.assertEqual(Job.objects.get().title, "Second")

    def test_reingestion_clears_removed_technologies(self):
        ingest_normalized_job(sample_job(technologies=["Python", "Django"]))
        job, _ = ingest_normalized_job(sample_job(technologies=[]))

        self.assertEqual(job.technologies.count(), 0)

    def test_same_company_reused_across_jobs(self):
        ingest_normalized_job(sample_job(source_id="1"))
        ingest_normalized_job(sample_job(source_id="2", title="Second"))

        self.assertEqual(Company.objects.count(), 1)
        self.assertEqual(Job.objects.filter(company__name="Acme").count(), 2)

    def test_ingest_jobs_skips_invalid_rows(self):
        result = ingest_jobs(
            [
                sample_job(),
                sample_job(source_id="1002", company={"name": ""}),
                sample_job(source_id="", title="No id"),
            ]
        )

        self.assertEqual(result["created"], 1)
        self.assertEqual(result["skipped"], 2)
        self.assertEqual(Job.objects.count(), 1)
        self.assertEqual(Technology.objects.count(), 2)

    def test_invalid_published_at_does_not_crash(self):
        job, created = ingest_normalized_job(
            sample_job(published_at="not-a-date")
        )
        self.assertTrue(created)
        self.assertIsNone(job.published_at)


class IngestProtectsExistingDataTests(TestCase):
    """A later, incomplete response must not wipe data collected earlier."""

    def setUp(self):
        ingest_normalized_job(
            sample_job(description="Full description", category_slug="developer")
        )

    def test_empty_description_does_not_overwrite_and_keeps_technologies(self):
        job, created = ingest_normalized_job(
            sample_job(description="", technologies=[], category_slug="")
        )

        self.assertFalse(created)
        self.assertEqual(job.description, "Full description")
        self.assertEqual(
            set(job.technologies.values_list("name", flat=True)), {"Python", "Django"}
        )
        self.assertEqual(job.category_slug, "developer")

    def test_new_description_replaces_old_and_resyncs_technologies(self):
        job, _ = ingest_normalized_job(
            sample_job(description="Updated", technologies=["Go"])
        )

        self.assertEqual(job.description, "Updated")
        self.assertEqual(list(job.technologies.values_list("name", flat=True)), ["Go"])

    def test_invalid_published_at_keeps_stored_date(self):
        job, _ = ingest_normalized_job(sample_job(description="x", published_at="garbage"))

        self.assertIsNotNone(job.published_at)
        self.assertEqual(job.published_at.year, 2026)

    def test_changed_fields_are_updated(self):
        job, _ = ingest_normalized_job(
            sample_job(description="x", title="New title", location="Shiraz")
        )

        self.assertEqual(job.title, "New title")
        self.assertEqual(job.location, "Shiraz")

    def test_ingest_jobs_reports_bad_items_without_crashing(self):
        result = ingest_jobs([sample_job(source_id="2"), "not-a-dict", None])

        self.assertEqual(result["created"], 1)
        self.assertEqual(result["skipped"], 2)
        self.assertEqual(len(result["errors"]), 2)

    def test_category_slug_is_stored(self):
        self.assertEqual(Job.objects.get().category_slug, "developer")


class CollectJobsCommandTests(TestCase):
    @patch("jobs.management.commands.collect_jobs.get_collector")
    def test_command_ingests_normalized_jobs(self, mock_get_collector):
        collector = mock_get_collector.return_value
        collector.collect.return_value = [
            sample_job(source_id="501", title="From command"),
        ]

        out = StringIO()
        call_command(
            "collect_jobs",
            "--source",
            "jobvision",
            "--category",
            "developer",
            stdout=out,
        )

        self.assertEqual(Job.objects.count(), 1)
        job = Job.objects.get()
        self.assertEqual(job.source_id, "501")
        self.assertEqual(job.title, "From command")
        self.assertIn("created=1", out.getvalue())

    @patch("jobs.management.commands.collect_jobs.get_collector")
    def test_dry_run_does_not_write(self, mock_get_collector):
        collector = mock_get_collector.return_value
        collector.collect.return_value = [sample_job(source_id="777")]

        call_command(
            "collect_jobs",
            "--dry-run",
            "--source",
            "jobvision",
        )

        self.assertEqual(Job.objects.count(), 0)

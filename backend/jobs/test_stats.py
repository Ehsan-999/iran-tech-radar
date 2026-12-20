from django.test import TestCase
from django.urls import reverse

from jobs.factories import make_job, utc
from jobs.models import CollectionRun
from django.utils import timezone


class StatsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        make_job(1, "A", "Acme", ["Python", "Django"], utc(2026, 9, 3))
        make_job(2, "B", "Acme", ["Python"], utc(2026, 9, 20), employment_type="پاره وقت")
        make_job(3, "C", "Beta", ["Docker"], utc(2026, 10, 2), experience_level="ارشد")
        make_job(4, "D", "Gamma", [], None, location="", experience_level="")

    def get(self, name, params=None):
        return self.client.get(reverse(name), params or {})

    def test_dashboard_stats_are_computed_from_the_database(self):
        body = self.get("dashboard-stats").json()

        self.assertEqual(body["total_jobs"], 4)
        self.assertEqual(body["total_companies"], 3)
        self.assertEqual(body["total_technologies"], 3)
        self.assertEqual(body["jobs_with_technologies"], 3)
        self.assertEqual(body["jobs_with_published_date"], 3)
        self.assertIsNone(body["last_successful_collection"])

    def test_dashboard_reports_last_successful_collection(self):
        CollectionRun.objects.create(
            source="jobvision", scope="all-categories",
            status=CollectionRun.Status.SUCCESS, finished_at=timezone.now(),
            created_count=2, updated_count=5,
        )
        CollectionRun.objects.create(
            source="jobvision", status=CollectionRun.Status.FAILED, finished_at=timezone.now(),
        )

        last = self.get("dashboard-stats").json()["last_successful_collection"]

        self.assertEqual(last["created"], 2)
        self.assertEqual(last["updated"], 5)

    def test_technology_demand(self):
        body = self.get("technology-demand").json()

        self.assertEqual(body["count"], 3)
        self.assertEqual(body["results"][0], {"technology": "Python", "job_count": 2})

    def test_limit_parameter(self):
        self.assertEqual(self.get("technology-demand", {"limit": 1}).json()["count"], 1)
        self.assertEqual(self.get("technology-demand", {"limit": 0}).json()["count"], 3)

    def test_invalid_limit_is_a_400(self):
        for value in ("abc", "-1", "101"):
            response = self.get("technology-demand", {"limit": value})
            self.assertEqual(response.status_code, 400, value)
            self.assertIn("limit", response.json()["error"]["details"])

    def test_top_companies(self):
        results = self.get("top-companies").json()["results"]

        self.assertEqual(results[0]["company"], "Acme")
        self.assertEqual(results[0]["job_count"], 2)
        self.assertEqual(len(results), 3)

    def test_jobs_by_employment_type_experience_and_location(self):
        employment = {r["employment_type"]: r["job_count"]
                      for r in self.get("jobs-by-employment-type").json()["results"]}
        self.assertEqual(employment, {"تمام وقت": 3, "پاره وقت": 1})

        experience = {r["experience_level"]: r["job_count"]
                      for r in self.get("jobs-by-experience").json()["results"]}
        # the job with an empty value is not counted as a level
        self.assertEqual(experience, {"میان‌سطح": 2, "ارشد": 1})

        locations = self.get("jobs-by-location").json()["results"]
        self.assertEqual(sum(r["job_count"] for r in locations), 3)

    def test_jobs_over_time_by_month_ignores_undated_jobs(self):
        results = self.get("jobs-over-time").json()["results"]

        self.assertEqual(
            results,
            [{"period": "2026-09-01", "job_count": 2}, {"period": "2026-10-01", "job_count": 1}],
        )

    def test_jobs_over_time_by_day_and_invalid_interval(self):
        days = self.get("jobs-over-time", {"interval": "day"}).json()["results"]
        self.assertEqual([d["period"] for d in days], ["2026-09-03", "2026-09-20", "2026-10-02"])
        self.assertEqual(self.get("jobs-over-time", {"interval": "year"}).status_code, 400)

    def test_empty_database_gives_zeroes_not_errors(self):
        from jobs.models import Job

        Job.objects.all().delete()
        self.assertEqual(self.get("dashboard-stats").json()["total_jobs"], 0)
        self.assertEqual(self.get("technology-demand").json(), {"count": 0, "results": []})
        self.assertEqual(self.get("jobs-over-time").json(), {"count": 0, "results": []})

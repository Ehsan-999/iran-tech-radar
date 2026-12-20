"""Date ranges, technology categories and trends, company summaries, filter options, run history."""

from datetime import timedelta

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from jobs.factories import make_job
from jobs.models import CollectionRun
from technologies.models import Technology


def days_ago(n, hour=12):
    return (timezone.now() - timedelta(days=n)).replace(hour=hour, minute=0, second=0, microsecond=0)


class DataMixin:
    @classmethod
    def build(cls):
        cls.a = make_job(1, "Recent A", "Acme", ["Python", "Django", "PostgreSQL"], days_ago(2), location="تهران", experience_level="ارشد", employment_type="تمام وقت")
        cls.b = make_job(2, "Recent B", "Acme", ["Python", "Docker"], days_ago(6), location="اصفهان", experience_level="میان‌سطح", employment_type="دورکاری")
        cls.c = make_job(3, "Monthly", "Beta", ["Python", "FooBarTech"], days_ago(20), location="تهران", category="شبکه", category_slug="network")
        cls.d = make_job(4, "Old", "Beta", ["Java"], days_ago(60), location="شیراز")
        cls.e = make_job(5, "Undated", "Gamma", ["Docker"], None, source="other")

    def get(self, name, params=None, **kwargs):
        return self.client.get(reverse(name, kwargs=kwargs or None), params or {})


class JobFilterTests(DataMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.build()

    def test_source_filter(self):
        body = self.get("job-list", {"source": "OTHER"}).json()
        self.assertEqual([j["id"] for j in body["results"]], [self.e.id])
        self.assertEqual(self.get("job-list", {"source": "jobvision"}).json()["count"], 4)

    def test_unknown_source_is_empty_not_an_error(self):
        self.assertEqual(self.get("job-list", {"source": "nope"}).json()["count"], 0)


class FilterOptionsTests(DataMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.build()

    def test_options_with_counts(self):
        body = self.get("job-filter-options").json()

        self.assertEqual(set(body), {"technologies", "locations", "experience_levels", "employment_types", "categories", "sources"})
        locations = {row["value"]: row["job_count"] for row in body["locations"]}
        self.assertEqual(locations, {"تهران": 2, "اصفهان": 1, "شیراز": 1, "تهران، تهران": 1})
        technologies = {row["value"]: row["job_count"] for row in body["technologies"]}
        self.assertEqual(technologies["Python"], 3)
        self.assertEqual(technologies["Docker"], 2)
        self.assertEqual({row["value"]: row["job_count"] for row in body["sources"]}, {"jobvision": 4, "other": 1})
        slugs = {row["slug"] for row in body["categories"]}
        self.assertEqual(slugs, {"developer", "network"})

    def test_options_respect_the_date_range(self):
        body = self.get("job-filter-options", {"days": 7}).json()
        self.assertEqual({row["value"] for row in body["locations"]}, {"تهران", "اصفهان"})
        self.assertNotIn("Java", {row["value"] for row in body["technologies"]})

    def test_options_are_not_mistaken_for_a_job_id(self):
        self.assertEqual(self.get("job-filter-options").status_code, 200)
        self.assertEqual(self.client.get("/api/jobs/filter-options/").status_code, 200)


class DateRangeTests(DataMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.build()

    def test_dashboard_without_range_is_unchanged(self):
        body = self.get("dashboard-stats").json()
        self.assertEqual((body["total_jobs"], body["total_companies"], body["total_technologies"]), (5, 3, 6))
        self.assertIsNone(body["range"])

    def test_dashboard_for_last_7_days(self):
        body = self.get("dashboard-stats", {"days": 7}).json()
        self.assertEqual(body["total_jobs"], 2)
        self.assertEqual(body["total_companies"], 1)
        self.assertEqual(body["total_technologies"], 4)  # Python, Django, PostgreSQL, Docker
        self.assertEqual(body["jobs_with_technologies"], 2)
        self.assertEqual(body["range"], {"days": 7, "published_after": None, "published_before": None})

    def test_dashboard_for_last_30_days_excludes_old_and_undated(self):
        self.assertEqual(self.get("dashboard-stats", {"days": 30}).json()["total_jobs"], 3)

    def test_explicit_dates(self):
        after = (timezone.now() - timedelta(days=25)).date().isoformat()
        before = (timezone.now() - timedelta(days=10)).date().isoformat()
        body = self.get("dashboard-stats", {"published_after": after, "published_before": before}).json()
        self.assertEqual(body["total_jobs"], 1)  # only the 20-day-old job
        self.assertEqual(body["range"]["published_after"], after)

    def test_technology_demand_is_scoped(self):
        rows = {r["technology"]: r["job_count"] for r in self.get("technology-demand", {"days": 7}).json()["results"]}
        self.assertEqual(rows, {"Python": 2, "Django": 1, "PostgreSQL": 1, "Docker": 1})

    def test_other_ranked_statistics_are_scoped(self):
        locations = self.get("jobs-by-location", {"days": 7}).json()["results"]
        self.assertEqual({r["location"]: r["job_count"] for r in locations}, {"تهران": 1, "اصفهان": 1})
        experience = self.get("jobs-by-experience", {"days": 7}).json()["results"]
        self.assertEqual({r["experience_level"] for r in experience}, {"ارشد", "میان‌سطح"})
        types = self.get("jobs-by-employment-type", {"days": 7}).json()["results"]
        self.assertEqual({r["employment_type"]: r["job_count"] for r in types}, {"تمام وقت": 1, "دورکاری": 1})
        companies = self.get("top-companies", {"days": 7}).json()["results"]
        self.assertEqual([(r["company"], r["job_count"]) for r in companies], [("Acme", 2)])

    def test_jobs_over_time_and_categories_are_scoped(self):
        points = self.get("jobs-over-time", {"interval": "day", "days": 7}).json()["results"]
        self.assertEqual(sum(p["job_count"] for p in points), 2)
        categories = self.get("category-list", {"days": 30}).json()["results"]
        self.assertEqual({c["slug"]: c["job_count"] for c in categories}, {"developer": 2, "network": 1})

    def test_range_that_matches_nothing_returns_zeroes(self):
        body = self.get("dashboard-stats", {"published_after": "2000-01-01", "published_before": "2000-01-02"}).json()
        self.assertEqual((body["total_jobs"], body["total_companies"], body["total_technologies"]), (0, 0, 0))
        self.assertEqual(self.get("technology-demand", {"days": 1}).json(), {"count": 0, "results": []})

    def test_invalid_ranges_are_400(self):
        bad = [
            {"days": 7, "published_after": "2026-01-01"},
            {"published_after": "2026-02-01", "published_before": "2026-01-01"},
            {"days": 0}, {"days": "abc"}, {"days": 99999}, {"published_after": "yesterday"},
        ]
        for params in bad:
            for name in ("dashboard-stats", "technology-demand", "jobs-over-time", "technology-categories", "job-filter-options"):
                response = self.get(name, params)
                self.assertEqual(response.status_code, 400, f"{name} {params}")
                self.assertEqual(response.json()["error"]["status_code"], 400)


class TechnologyCategoryTests(DataMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.build()

    def test_category_statistics(self):
        body = self.get("technology-categories").json()
        rows = {r["key"]: r for r in body["results"]}

        # Python + Java are languages: jobs a, b, c (Python) and d (Java) -> 4 distinct jobs
        self.assertEqual(rows["language"]["job_count"], 4)
        self.assertEqual(rows["language"]["technologies"], 2)
        self.assertEqual(rows["language"]["title"], "زبان برنامه‌نویسی")
        self.assertEqual(rows["framework"]["job_count"], 1)  # Django
        self.assertEqual(rows["database"]["job_count"], 1)  # PostgreSQL
        self.assertEqual(rows["devops"]["job_count"], 2)  # Docker in b and e
        # FooBarTech is not in the map: reported, never guessed
        self.assertEqual(rows["uncategorized"]["technologies"], 1)
        self.assertEqual(rows["uncategorized"]["title"], "دسته‌بندی‌نشده")
        self.assertEqual(body["results"][0]["key"], "language")  # most jobs first

    def test_a_job_counts_once_per_category(self):
        make_job(10, "Polyglot", "Delta", ["Python", "Go", "Rust"], days_ago(1))
        rows = {r["key"]: r for r in self.get("technology-categories").json()["results"]}
        self.assertEqual(rows["language"]["job_count"], 5)  # a, b, c, d + the polyglot, once

    def test_category_statistics_with_range(self):
        rows = {r["key"]: r["job_count"] for r in self.get("technology-categories", {"days": 7}).json()["results"]}
        self.assertEqual(rows, {"language": 2, "framework": 1, "database": 1, "devops": 1})

    def test_technology_list_exposes_category(self):
        body = self.get("technology-list", {"page_size": 100}).json()
        by_name = {t["name"]: t for t in body["results"]}
        self.assertEqual(by_name["Python"]["category_key"], "language")
        self.assertEqual(by_name["Django"]["category"], "فریم‌ورک و کتابخانه")
        self.assertIsNone(by_name["FooBarTech"]["category"])
        self.assertIsNone(by_name["FooBarTech"]["category_key"])

    def test_category_matching_is_case_insensitive(self):
        Technology.objects.create(name="postgresql ")  # stray case / spacing variant
        names = {t["name"].strip().lower(): t for t in self.get("technology-list", {"page_size": 100}).json()["results"]}
        self.assertEqual(names["postgresql"]["category_key"], "database")

    def test_filter_technologies_by_category(self):
        body = self.get("technology-list", {"category": "language"}).json()
        self.assertEqual({t["name"] for t in body["results"]}, {"Python", "Java"})
        uncategorized = self.get("technology-list", {"category": "uncategorized"}).json()
        self.assertEqual({t["name"] for t in uncategorized["results"]}, {"FooBarTech"})

    def test_unknown_category_is_400(self):
        response = self.get("technology-list", {"category": "nonsense"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("category", response.json()["error"]["details"])


class TechnologyTrendTests(DataMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.build()

    def test_multi_technology_trend_on_one_axis(self):
        body = self.get("technology-trend", {"technologies": "python,DOCKER", "interval": "month"}).json()

        self.assertEqual(body["interval"], "month")
        self.assertEqual(body["count"], 2)
        series = {s["technology"]: s for s in body["results"]}
        self.assertEqual(set(series), {"Python", "Docker"})  # canonical names
        for s in series.values():
            self.assertEqual(len(s["counts"]), len(body["periods"]))
        self.assertEqual(series["Python"]["total"], 3)
        self.assertEqual(series["Docker"]["total"], 1)  # the undated Docker job is not on a time axis
        self.assertEqual(body["periods"], sorted(body["periods"]))

    def test_default_is_the_most_requested(self):
        body = self.get("technology-trend", {"limit": 2}).json()
        self.assertEqual([s["technology"] for s in body["results"]], ["Python", "Docker"])

    def test_zero_filled_counts(self):
        body = self.get("technology-trend", {"technologies": "Java,Python", "interval": "month"}).json()
        java = [s for s in body["results"] if s["technology"] == "Java"][0]
        self.assertEqual(java["total"], 1)
        self.assertEqual(len(java["counts"]), len(body["periods"]))
        self.assertEqual(sum(java["counts"]), 1)

    def test_unknown_technologies_are_dropped_and_empty_is_fine(self):
        body = self.get("technology-trend", {"technologies": "Nope"}).json()
        self.assertEqual(body, {"interval": "month", "periods": [], "count": 0, "results": []})

    def test_range_and_interval(self):
        body = self.get("technology-trend", {"technologies": "Python", "interval": "day", "days": 7}).json()
        self.assertEqual(body["results"][0]["total"], 2)
        self.assertEqual(len(body["periods"]), 2)

    def test_validation(self):
        self.assertEqual(self.get("technology-trend", {"interval": "year"}).status_code, 400)
        self.assertEqual(self.get("technology-trend", {"limit": 50}).status_code, 400)
        self.assertEqual(self.get("technology-trend", {"technologies": ",".join(f"t{i}" for i in range(11))}).status_code, 400)

    def test_single_technology_trend(self):
        python = Technology.objects.get(name="Python")
        body = self.client.get(f"/api/technologies/{python.pk}/trend/", {"interval": "month"}).json()
        self.assertEqual(body["technology"], "Python")
        self.assertEqual(body["interval"], "month")
        self.assertEqual(sum(p["job_count"] for p in body["results"]), 3)
        self.assertEqual(body["count"], len(body["results"]))

    def test_single_technology_trend_with_range_and_errors(self):
        python = Technology.objects.get(name="Python")
        url = f"/api/technologies/{python.pk}/trend/"
        scoped = self.client.get(url, {"days": 7, "interval": "day"}).json()
        self.assertEqual(sum(p["job_count"] for p in scoped["results"]), 2)
        self.assertEqual(self.client.get(url, {"interval": "year"}).status_code, 400)
        self.assertEqual(self.client.get("/api/technologies/99999/trend/").status_code, 404)

    def test_trend_of_a_technology_without_dated_jobs_is_empty(self):
        undated_only = Technology.objects.create(name="OnlyUndated")
        job = make_job(20, "U", "Zed", [], None)
        job.technologies.add(undated_only)
        body = self.client.get(f"/api/technologies/{undated_only.pk}/trend/").json()
        self.assertEqual(body["results"], [])


class CompanySummaryTests(DataMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.build()

    def test_latest_job_and_top_technologies(self):
        body = self.get("company-list").json()
        acme = [c for c in body["results"] if c["name"] == "Acme"][0]

        self.assertEqual(acme["job_count"], 2)
        # Acme's two jobs: Python in both, Django/PostgreSQL/Docker once each (ties sorted by name)
        self.assertEqual(acme["top_technologies"], [
            {"name": "Python", "job_count": 2}, {"name": "Django", "job_count": 1}, {"name": "Docker", "job_count": 1},
        ])
        self.assertEqual(acme["latest_job_at"][:10], self.a.published_at.date().isoformat())

    def test_company_without_dated_or_tagged_jobs(self):
        make_job(30, "Plain", "Plain Co", [], None)
        plain = [c for c in self.get("company-list", {"search": "Plain"}).json()["results"]][0]
        self.assertIsNone(plain["latest_job_at"])
        self.assertEqual(plain["top_technologies"], [])

    def test_detail_has_the_same_fields(self):
        body = self.get("company-detail", pk=self.a.company_id).json()
        self.assertEqual(body["top_technologies"][0], {"name": "Python", "job_count": 2})
        self.assertIn("latest_job_at", body)

    def test_filters(self):
        from companies.models import Company

        Company.objects.filter(name="Beta").update(category="فروشگاهی")
        self.assertEqual([c["name"] for c in self.get("company-list", {"category": "فروشگاهی"}).json()["results"]], ["Beta"])
        names = {c["name"] for c in self.get("company-list", {"min_jobs": 2}).json()["results"]}
        self.assertEqual(names, {"Acme", "Beta"})
        self.assertEqual(self.get("company-list", {"min_jobs": "x"}).status_code, 400)

    def test_query_count_is_constant(self):
        def count(page_size):
            with CaptureQueriesContext(connection) as ctx:
                self.get("company-list", {"page_size": page_size})
            return len(ctx)

        small = count(1)
        for i in range(40, 52):
            make_job(i, f"J{i}", f"Co {i}", ["Python"], days_ago(1))
        self.assertEqual(count(15), small + 0)  # no per-company queries


class CollectionRunApiTests(TestCase):
    def setUp(self):
        now = timezone.now()
        self.old = CollectionRun.objects.create(source="jobvision", scope="all-categories", status="success",
                                                finished_at=now - timedelta(hours=7), created_count=5, updated_count=2)
        CollectionRun.objects.filter(pk=self.old.pk).update(started_at=now - timedelta(hours=8))
        self.bad = CollectionRun.objects.create(source="jobvision", status="failed", finished_at=now - timedelta(hours=1),
                                                error_message="secret stack trace /srv/app/secrets")
        CollectionRun.objects.filter(pk=self.bad.pk).update(started_at=now - timedelta(hours=2))

    def test_history_newest_first_without_error_text(self):
        body = self.get_json("collection-run-list")
        self.assertEqual([r["status"] for r in body["results"]], ["failed", "success"])
        for row in body["results"]:
            self.assertNotIn("error_message", row)
        self.assertNotIn("secret", str(body))
        self.assertEqual(body["results"][1]["duration_seconds"], 3600)
        self.assertEqual((body["results"][1]["created_count"], body["results"][1]["updated_count"]), (5, 2))

    def get_json(self, name, params=None):
        return self.client.get(reverse(name), params or {}).json()

    def test_filters_and_detail(self):
        self.assertEqual(self.get_json("collection-run-list", {"status": "success"})["count"], 1)
        self.assertEqual(self.get_json("collection-run-list", {"source": "other"})["count"], 0)
        self.assertEqual(self.client.get(f"/api/collection-runs/{self.old.pk}/").status_code, 200)
        self.assertEqual(self.client.get("/api/collection-runs/9999/").status_code, 404)

    def test_read_only(self):
        self.assertEqual(self.client.post(reverse("collection-run-list"), {"source": "x"}).status_code, 405)

    def test_running_run_has_no_duration(self):
        CollectionRun.objects.all().delete()
        CollectionRun.objects.create(source="jobvision", status="running")
        self.assertIsNone(self.get_json("collection-run-list")["results"][0]["duration_seconds"])

    def test_dashboard_shows_failure_and_last_success_separately(self):
        body = self.get_json("dashboard-stats")
        self.assertEqual(body["last_collection"]["status"], "failed")
        self.assertEqual(body["last_successful_collection"]["created"], 5)

    @override_settings(COLLECT_INTERVAL_MINUTES=90)
    def test_dashboard_reports_configured_interval(self):
        self.assertEqual(self.get_json("dashboard-stats")["collection_interval_minutes"], 90)

    def test_dashboard_without_any_run(self):
        CollectionRun.objects.all().delete()
        body = self.get_json("dashboard-stats")
        self.assertIsNone(body["last_collection"])
        self.assertIsNone(body["last_successful_collection"])


class AnalyticsIndexTests(TestCase):
    def test_index_lists_working_endpoints(self):
        body = self.client.get(reverse("analytics-index")).json()
        self.assertEqual(body["count"], len(body["results"]))
        names = {row["name"] for row in body["results"]}
        self.assertTrue({"dashboard-stats", "technology-demand", "technology-categories", "technology-trend", "jobs-over-time"} <= names)
        for row in body["results"]:
            self.assertTrue(row["url"].startswith("http"))
            self.assertEqual(self.client.get(row["url"]).status_code, 200, row["url"])
            self.assertTrue(row["description"])

    def test_old_analytics_urls_still_work(self):
        for path in ("dashboard-stats", "technology-demand", "top-companies", "jobs-by-location", "jobs-by-experience", "jobs-by-employment-type", "jobs-over-time"):
            self.assertEqual(self.client.get(f"/api/analytics/{path}/").status_code, 200, path)

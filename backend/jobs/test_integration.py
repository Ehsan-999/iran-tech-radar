"""End to end: mocked JobVision HTTP -> collect_jobs -> database -> REST API."""

import os
import subprocess
import sys
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from jobs.models import CollectionRun, Job

LIST_ITEMS = {
    "developer": [
        {"id": 101, "title": "Python Backend Developer",
         "company": {"id": 1, "name": {"titleFa": "شرکت آلفا"}}},
        {"id": 102, "title": "Frontend Developer",
         "company": {"id": 2, "name": {"titleFa": "شرکت بتا"}}},
    ],
    "network": [
        {"id": 201, "title": "DevOps Engineer",
         "company": {"id": 1, "name": {"titleFa": "شرکت آلفا"}}},
    ],
}

DETAILS = {
    "101": {
        "description": "Build APIs with Django and PostgreSQL.",
        "softwareRequirements": [
            {"software": {"titleEn": "Python"}}, {"software": {"titleEn": "Django"}},
        ],
        "location": {"city": {"titleFa": "تهران"}, "province": {"titleFa": "تهران"}},
        "workType": {"titleFa": "تمام وقت"},
        "seniorityLevel": {"titleFa": "ارشد"},
        "activationTime": {"date": "2026-10-30T09:00:00"},
        "jobCategories": [{"titleFa": "برنامه‌نویسی"}],
    },
    "102": {
        "description": "Build UIs with React.",
        "workType": {"titleFa": "پاره وقت"},
        "activationTime": {"date": "2026-10-10T09:00:00"},
        "jobCategories": [{"titleFa": "برنامه‌نویسی"}],
    },
    "201": {
        "description": "Run Docker and Linux servers.",
        "activationTime": {"date": "2026-10-20T09:00:00"},
        "jobCategories": [{"titleFa": "شبکه و پشتیبانی"}],
    },
}


def _response(body):
    response = MagicMock()
    response.raise_for_status.return_value = None
    response.json.return_value = body
    return response


def fake_post(url, json=None, **kwargs):
    items = LIST_ITEMS.get(json["jobCategoryUrlTitle"], [])
    start = (json["requestedPage"] - 1) * json["pageSize"]
    page = items[start:start + json["pageSize"]]
    return _response({"data": {"jobPosts": page, "jobPostCount": len(items)}})


def fake_get(url, params=None, **kwargs):
    return _response({"data": DETAILS[params["jobPostId"]]})


@patch("collectors.jobvision.REQUEST_DELAY", 0)
@patch("collectors.jobvision.requests.get", side_effect=fake_get)
@patch("collectors.jobvision.requests.post", side_effect=fake_post)
class CollectToApiTests(TestCase):
    def collect(self, *args):
        call_command("collect_jobs", *args, stdout=StringIO())

    def test_collected_jobs_are_visible_through_the_api(self, mock_post, mock_get):
        self.collect("--all-categories")

        # database
        self.assertEqual(Job.objects.count(), 3)
        self.assertEqual(CollectionRun.objects.get().status, CollectionRun.Status.SUCCESS)

        # list + category filter
        listing = self.client.get(reverse("job-list"), {"category": "network"}).json()
        self.assertEqual([j["title"] for j in listing["results"]], ["DevOps Engineer"])
        self.assertEqual(listing["results"][0]["category_slug"], "network")

        # search + technology filter
        by_tech = self.client.get(reverse("job-list"), {"technology": "Django"}).json()
        self.assertEqual([j["title"] for j in by_tech["results"]], ["Python Backend Developer"])
        by_text = self.client.get(reverse("job-list"), {"search": "docker"}).json()
        self.assertEqual(by_text["count"], 1)  # technology found in the description

        # detail
        job = Job.objects.get(source_id="101")
        detail = self.client.get(reverse("job-detail", kwargs={"pk": job.pk})).json()
        self.assertEqual(detail["company"]["name"], "شرکت آلفا")
        self.assertEqual(detail["technologies"], ["Django", "Python"])
        self.assertEqual(detail["experience_level"], "ارشد")
        self.assertEqual(detail["location"], "تهران، تهران")

        # companies / categories / stats agree with the data
        companies = self.client.get(reverse("company-list")).json()["results"]
        self.assertEqual((companies[0]["name"], companies[0]["job_count"]), ("شرکت آلفا", 2))
        categories = {c["slug"]: c["job_count"]
                      for c in self.client.get(reverse("category-list")).json()["results"]}
        self.assertEqual(categories, {"developer": 2, "network": 1})
        stats = self.client.get(reverse("dashboard-stats")).json()
        self.assertEqual((stats["total_jobs"], stats["total_companies"]), (3, 2))
        self.assertIsNotNone(stats["last_successful_collection"])
        trend = self.client.get(reverse("jobs-over-time")).json()["results"]
        self.assertEqual(trend, [{"period": "2026-10-01", "job_count": 3}])

    def test_running_twice_creates_no_duplicates(self, mock_post, mock_get):
        self.collect("--all-categories")
        self.collect("--all-categories")

        self.assertEqual(Job.objects.count(), 3)
        first, second = CollectionRun.objects.order_by("id")
        self.assertEqual(first.created_count, 3)
        self.assertEqual((second.created_count, second.updated_count), (0, 3))

    def test_failed_detail_requests_do_not_wipe_stored_descriptions(self, mock_post, mock_get):
        self.collect("--all-categories")

        mock_get.side_effect = requests.ConnectionError("detail API down")
        with patch("collectors.jobvision.time.sleep"):
            self.collect("--all-categories")

        job = Job.objects.get(source_id="101")
        self.assertEqual(job.description, "Build APIs with Django and PostgreSQL.")
        self.assertEqual(
            set(job.technologies.values_list("name", flat=True)), {"Python", "Django"}
        )
        self.assertEqual(CollectionRun.objects.order_by("-id").first().status, "partial")

    def test_one_failing_category_does_not_stop_the_others(self, mock_post, mock_get):
        def flaky_post(url, json=None, **kwargs):
            if json["jobCategoryUrlTitle"] == "developer":
                raise requests.ConnectionError("down")
            return fake_post(url, json=json, **kwargs)

        mock_post.side_effect = flaky_post
        with patch("collectors.jobvision.time.sleep"):
            self.collect("--all-categories")

        self.assertEqual(list(Job.objects.values_list("source_id", flat=True)), ["201"])
        self.assertEqual(CollectionRun.objects.get().status, CollectionRun.Status.PARTIAL)

    def test_pagination_is_followed_across_pages(self, mock_post, mock_get):
        from collectors.jobvision import fetch_all_jobs

        jobs = fetch_all_jobs("developer", page_size=1)

        self.assertEqual([j["id"] for j in jobs], [101, 102])
        self.assertEqual(
            [call.kwargs["json"]["requestedPage"] for call in mock_post.call_args_list],
            [1, 2],
        )

    def test_limit_restricts_the_number_of_jobs(self, mock_post, mock_get):
        self.collect("--category", "developer", "--limit", "1")
        self.assertEqual(Job.objects.count(), 1)


class SchemaAndSettingsTests(TestCase):
    def test_openapi_schema_is_valid_and_documents_every_endpoint(self):
        out = StringIO()
        call_command("spectacular", "--validate", "--fail-on-warn", stdout=out)

        schema = out.getvalue()
        for path in (
            "/api/jobs/", "/api/jobs/{id}/", "/api/companies/", "/api/companies/{id}/jobs/",
            "/api/technologies/", "/api/technologies/{id}/jobs/", "/api/categories/",
            "/api/analytics/dashboard-stats/", "/api/analytics/jobs-over-time/",
        ):
            self.assertIn(path, schema)
        # filter parameters are documented
        for parameter in ("technology", "employment_type", "experience_level", "published_after"):
            self.assertIn(f"name: {parameter}", schema)

    def test_swagger_and_schema_pages_are_served(self):
        self.assertEqual(self.client.get("/api/docs/").status_code, 200)
        self.assertEqual(self.client.get("/api/schema/").status_code, 200)

    def test_production_refuses_to_start_without_a_secret_key(self):
        env = {k: v for k, v in os.environ.items() if k != "DJANGO_SECRET_KEY"}
        env.update(DJANGO_DEBUG="0", DB_ENGINE="sqlite", DJANGO_SETTINGS_MODULE="config.settings")
        result = subprocess.run(
            [sys.executable, "-c", "import config.settings"],
            cwd=Path(__file__).resolve().parent.parent,
            env=env, capture_output=True, text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DJANGO_SECRET_KEY", result.stderr)

    def test_no_credentials_are_hard_coded_in_settings(self):
        settings_text = (Path(__file__).resolve().parent.parent / "config" / "settings.py").read_text(encoding="utf-8")
        self.assertNotIn("django-insecure-", settings_text)
        self.assertNotIn("qazwsx", settings_text)

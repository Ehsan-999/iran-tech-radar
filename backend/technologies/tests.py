from django.test import TestCase
from django.urls import reverse

from jobs.factories import make_job, utc
from technologies.models import Technology


class TechnologyApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.j1 = make_job(1, "A", "Acme", ["Python", "Django"], utc(2026, 10, 1))
        cls.j2 = make_job(2, "B", "Beta", ["Python"], utc(2026, 10, 2))
        Technology.objects.create(name="Unused")

    def test_list_counts_jobs_per_technology(self):
        body = self.client.get(reverse("technology-list")).json()

        counts = {t["name"]: t["job_count"] for t in body["results"]}
        self.assertEqual(counts, {"Python": 2, "Django": 1, "Unused": 0})
        self.assertEqual(body["results"][0]["name"], "Python")

    def test_search_and_ordering(self):
        body = self.client.get(reverse("technology-list"), {"search": "djan"}).json()
        self.assertEqual([t["name"] for t in body["results"]], ["Django"])

        body = self.client.get(reverse("technology-list"), {"ordering": "name"}).json()
        self.assertEqual([t["name"] for t in body["results"]], ["Django", "Python", "Unused"])

    def test_detail(self):
        python = Technology.objects.get(name="Python")
        body = self.client.get(reverse("technology-detail", kwargs={"pk": python.pk})).json()

        self.assertEqual(
            body,
            {"id": python.pk, "name": "Python", "job_count": 2, "category_key": "language", "category": "زبان برنامه‌نویسی"},
        )

    def test_detail_not_found(self):
        self.assertEqual(self.client.get(reverse("technology-detail", kwargs={"pk": 9999})).status_code, 404)

    def test_technology_jobs(self):
        python = Technology.objects.get(name="Python")
        body = self.client.get(reverse("technology-jobs", kwargs={"pk": python.pk})).json()

        self.assertEqual(body["count"], 2)
        self.assertEqual([j["id"] for j in body["results"]], [self.j2.id, self.j1.id])

    def test_technology_jobs_can_be_filtered_further(self):
        python = Technology.objects.get(name="Python")
        body = self.client.get(
            reverse("technology-jobs", kwargs={"pk": python.pk}), {"company_name": "Acme"}
        ).json()

        self.assertEqual([j["id"] for j in body["results"]], [self.j1.id])

    def test_read_only(self):
        self.assertEqual(self.client.post(reverse("technology-list"), {"name": "X"}).status_code, 405)

from django.test import TestCase
from django.urls import reverse

from jobs.factories import make_job, utc


class CompanyApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.a1 = make_job(1, "Python Dev", "Acme", ["Python"], utc(2026, 10, 1))
        cls.a2 = make_job(2, "Go Dev", "Acme", ["Go"], utc(2026, 10, 2))
        cls.b1 = make_job(3, "Designer", "Beta", [], utc(2026, 10, 3), category_slug="ui-ux")

    def test_list_has_job_counts_ordered_by_most_jobs(self):
        body = self.client.get(reverse("company-list")).json()

        self.assertEqual(body["count"], 2)
        self.assertEqual([c["name"] for c in body["results"]], ["Acme", "Beta"])
        self.assertEqual([c["job_count"] for c in body["results"]], [2, 1])

    def test_search_and_ordering(self):
        body = self.client.get(reverse("company-list"), {"search": "bet"}).json()
        self.assertEqual([c["name"] for c in body["results"]], ["Beta"])

        body = self.client.get(reverse("company-list"), {"ordering": "name"}).json()
        self.assertEqual([c["name"] for c in body["results"]], ["Acme", "Beta"])

    def test_detail(self):
        body = self.client.get(reverse("company-detail", kwargs={"pk": self.a1.company_id})).json()

        self.assertEqual(body["name"], "Acme")
        self.assertEqual(body["job_count"], 2)

    def test_detail_not_found(self):
        self.assertEqual(self.client.get(reverse("company-detail", kwargs={"pk": 9999})).status_code, 404)

    def test_company_jobs(self):
        url = reverse("company-jobs", kwargs={"pk": self.a1.company_id})
        body = self.client.get(url).json()

        self.assertEqual(body["count"], 2)
        self.assertEqual({j["id"] for j in body["results"]}, {self.a1.id, self.a2.id})

    def test_company_jobs_accept_job_filters(self):
        url = reverse("company-jobs", kwargs={"pk": self.a1.company_id})
        body = self.client.get(url, {"technology": "Go"}).json()

        self.assertEqual([j["id"] for j in body["results"]], [self.a2.id])

    def test_company_jobs_of_unknown_company_is_404(self):
        self.assertEqual(self.client.get(reverse("company-jobs", kwargs={"pk": 9999})).status_code, 404)

    def test_read_only(self):
        self.assertEqual(self.client.post(reverse("company-list"), {"name": "X"}).status_code, 405)

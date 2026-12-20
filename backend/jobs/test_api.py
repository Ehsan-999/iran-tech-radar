from django.test import TestCase
from django.urls import reverse

from jobs.factories import make_job, utc
from jobs.models import Job


class ApiTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.j1 = make_job(
            1, "Python Developer", "Acme", ["Python", "Django"], utc(2026, 10, 1),
            category_slug="developer", experience_level="میان‌سطح",
            employment_type="تمام وقت",
        )
        cls.j2 = make_job(
            2, "Senior Django Engineer", "Acme", ["Python", "Django", "Docker"],
            utc(2026, 10, 20), category_slug="developer", experience_level="ارشد",
            employment_type="تمام وقت",
        )
        cls.j3 = make_job(
            3, "UI Designer", "Beta", ["Figma"], utc(2026, 9, 5),
            category="طراحی", category_slug="ui-ux", experience_level="مبتدی",
            employment_type="پاره وقت", location="اصفهان، اصفهان",
            description="Design interfaces",
        )
        cls.j4 = make_job(4, "Network Admin", "Gamma", [], None,
                          category="شبکه", category_slug="network")

    def get(self, name, params=None, **kwargs):
        return self.client.get(reverse(name, kwargs=kwargs or None), params or {})

    def ids(self, response):
        return [item["id"] for item in response.json()["results"]]


class JobListTests(ApiTestCase):
    def test_list_shape_and_default_ordering(self):
        response = self.get("job-list")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["count"], 4)
        self.assertEqual(body["page"], 1)
        self.assertEqual(body["page_size"], 10)
        self.assertEqual(body["total_pages"], 1)
        # newest first; the job without a publish date goes last
        self.assertEqual(self.ids(response), [self.j2.id, self.j1.id, self.j3.id, self.j4.id])
        first = body["results"][0]
        self.assertEqual(first["company"], {"id": self.j2.company_id, "name": "Acme"})
        self.assertEqual(first["technologies"], ["Django", "Docker", "Python"])
        self.assertNotIn("description", first)

    def test_query_count_does_not_grow_with_rows(self):
        with self.assertNumQueries(3):  # count + jobs + technologies prefetch
            self.get("job-list")
        for i in range(10, 20):
            make_job(i, f"Extra {i}", f"Co {i}", ["Python"], utc(2026, 8, 1))
        with self.assertNumQueries(3):
            self.get("job-list", {"page_size": 50})

    def test_search_matches_title_and_description_and_company(self):
        self.assertEqual(self.ids(self.get("job-list", {"search": "python developer"})), [self.j1.id])
        self.assertEqual(self.ids(self.get("job-list", {"search": "interfaces"})), [self.j3.id])
        self.assertEqual(self.ids(self.get("job-list", {"search": "gamma"})), [self.j4.id])

    def test_search_words_can_appear_in_any_order(self):
        self.assertEqual(self.ids(self.get("job-list", {"search": "Developer Python"})), [self.j1.id])

    def test_search_without_match_returns_empty_page(self):
        body = self.get("job-list", {"search": "cobol"}).json()
        self.assertEqual(body["count"], 0)
        self.assertEqual(body["results"], [])

    def test_filter_by_category_slug_or_title(self):
        self.assertEqual(
            set(self.ids(self.get("job-list", {"category": "developer"}))),
            {self.j1.id, self.j2.id},
        )
        self.assertEqual(self.ids(self.get("job-list", {"category": "طراحی"})), [self.j3.id])

    def test_filter_by_company_id_and_name(self):
        by_id = self.get("job-list", {"company": self.j3.company_id})
        self.assertEqual(self.ids(by_id), [self.j3.id])
        by_name = self.get("job-list", {"company_name": "acm"})
        self.assertEqual(set(self.ids(by_name)), {self.j1.id, self.j2.id})

    def test_filter_by_technology(self):
        self.assertEqual(
            set(self.ids(self.get("job-list", {"technology": "django"}))),
            {self.j1.id, self.j2.id},
        )

    def test_multiple_technologies_require_all(self):
        response = self.get("job-list", {"technology": "Django,Docker"})
        self.assertEqual(self.ids(response), [self.j2.id])
        self.assertEqual(response.json()["count"], 1)  # no duplicate rows

    def test_filter_by_employment_type_and_experience(self):
        self.assertEqual(self.ids(self.get("job-list", {"employment_type": "پاره وقت"})), [self.j3.id])
        self.assertEqual(self.ids(self.get("job-list", {"experience_level": "ارشد"})), [self.j2.id])

    def test_filter_by_location_and_dates(self):
        self.assertEqual(self.ids(self.get("job-list", {"location": "اصفهان"})), [self.j3.id])
        after = self.get("job-list", {"published_after": "2026-10-10"})
        self.assertEqual(self.ids(after), [self.j2.id])
        before = self.get("job-list", {"published_before": "2026-09-30"})
        self.assertEqual(self.ids(before), [self.j3.id])

    def test_filters_combine(self):
        response = self.get(
            "job-list",
            {"search": "django", "category": "developer", "technology": "Docker",
             "employment_type": "تمام وقت", "experience_level": "ارشد", "company": self.j2.company_id},
        )
        self.assertEqual(self.ids(response), [self.j2.id])

        response = self.get("job-list", {"category": "developer", "technology": "Figma"})
        self.assertEqual(response.json()["count"], 0)

    def test_ordering_oldest_keeps_missing_dates_last(self):
        response = self.get("job-list", {"ordering": "oldest"})
        self.assertEqual(self.ids(response), [self.j3.id, self.j1.id, self.j2.id, self.j4.id])

    def test_invalid_ordering_is_a_400_with_uniform_error(self):
        response = self.get("job-list", {"ordering": "sideways"})
        self.assertEqual(response.status_code, 400)
        error = response.json()["error"]
        self.assertEqual(error["status_code"], 400)
        self.assertIn("ordering", error["details"])

    def test_invalid_filter_values_are_400(self):
        self.assertEqual(self.get("job-list", {"company": "abc"}).status_code, 400)
        self.assertEqual(self.get("job-list", {"published_after": "yesterday"}).status_code, 400)

    def test_pagination(self):
        for i in range(10, 35):
            make_job(i, f"Extra {i}", "Bulk", [], utc(2026, 1, 1))

        page1 = self.get("job-list", {"page_size": 10}).json()
        page3 = self.get("job-list", {"page_size": 10, "page": 3}).json()

        self.assertEqual(page1["count"], 29)
        self.assertEqual(page1["total_pages"], 3)
        self.assertEqual(len(page1["results"]), 10)
        self.assertIsNotNone(page1["next"])
        self.assertIsNone(page1["previous"])
        self.assertEqual(len(page3["results"]), 9)
        self.assertIsNone(page3["next"])

    def test_page_size_is_capped_and_out_of_range_page_is_404(self):
        self.assertEqual(self.get("job-list", {"page_size": 1000}).json()["page_size"], 100)
        response = self.get("job-list", {"page": 99})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["status_code"], 404)

    def test_api_is_read_only(self):
        url = reverse("job-list")
        self.assertEqual(self.client.post(url, {"title": "x"}).status_code, 405)
        detail = reverse("job-detail", kwargs={"pk": self.j1.id})
        self.assertEqual(self.client.delete(detail).status_code, 405)
        self.assertEqual(self.client.put(detail, {}).status_code, 405)
        self.assertEqual(Job.objects.count(), 4)


class JobDetailTests(ApiTestCase):
    def test_detail(self):
        response = self.get("job-detail", pk=self.j1.id)

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["title"], "Python Developer")
        self.assertEqual(body["description"], "Description of Python Developer")
        self.assertEqual(body["technologies"], ["Django", "Python"])
        self.assertEqual(body["source_id"], "1")
        self.assertEqual(body["company"]["name"], "Acme")
        self.assertIn("created_at", body)

    def test_detail_not_found(self):
        response = self.get("job-detail", pk=999999)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["status_code"], 404)

    def test_detail_with_non_numeric_id_is_404(self):
        self.assertEqual(self.client.get("/api/jobs/abc/").status_code, 404)


class CategoryTests(ApiTestCase):
    def test_categories_with_counts(self):
        body = self.get("category-list").json()

        self.assertEqual(body["count"], 3)
        rows = {row["slug"]: row for row in body["results"]}
        self.assertEqual(rows["developer"]["job_count"], 2)
        self.assertEqual(rows["ui-ux"]["title"], "طراحی")
        self.assertEqual(rows["network"]["job_count"], 1)
        self.assertEqual(body["results"][0]["slug"], "developer")  # most jobs first

    def test_jobs_without_any_category_are_not_listed(self):
        make_job(9, "No category", "Zed", [], None, category="", category_slug="")
        self.assertEqual(self.get("category-list").json()["count"], 3)

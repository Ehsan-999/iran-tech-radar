"""Cross-source duplicates: text keys, company matching, detection rules, API and statistics."""

from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from companies.models import Company
from config.textnorm import city_key, company_key, normalize_text, title_key, title_similarity
from jobs.factories import make_job
from jobs.models import CollectionRun, Job
from jobs.services.dedupe import decide, refresh_duplicates
from jobs.services.ingest import ingest_normalized_job
from jobs.tests import sample_job
from technologies.models import Technology


def ago(days):
    return timezone.now() - timedelta(days=days)


class TextNormalizationTests(TestCase):
    def test_persian_variants_become_equal(self):
        self.assertEqual(normalize_text("ديجي  كالا"), normalize_text("دیجی‌کالا".replace("‌", " ")))
        self.assertEqual(normalize_text("پایتون ۳ / Python٣"), "پایتون 3 python3")
        self.assertEqual(normalize_text("مُهَندِس"), "مهندس")  # diacritics
        self.assertEqual(normalize_text(None), "")

    def test_company_spelling_variants_share_a_key(self):
        variants = ["دیجی‌کالا", "دیجی کالا", "شرکت دیجی‌کالا (سهامی خاص)", "ديجي كالا", "دیجی‌کالا ", "شرکت دیجی کالا"]
        self.assertEqual({company_key(v) for v in variants}, {"دیجیکالا"})
        self.assertEqual(company_key("Digikala Co."), company_key("DIGIKALA LTD"))

    def test_different_companies_keep_different_keys(self):
        self.assertNotEqual(company_key("اسنپ"), company_key("اسنپ فود"))
        self.assertNotEqual(company_key("تپسی"), company_key("اسنپ"))

    def test_a_name_with_only_noise_has_no_key(self):
        self.assertEqual(company_key("شرکت سهامی خاص"), "")
        self.assertEqual(company_key(""), "")

    def test_title_key_ignores_decorations(self):
        self.assertEqual(title_key("برنامه‌نویس پایتون"), title_key("استخدام برنامه نویس پایتون (تهران) - فوری"))
        self.assertEqual(title_key("Python Developer (Remote)"), title_key("python developer"))
        self.assertNotEqual(title_key("برنامه‌نویس پایتون"), title_key("برنامه‌نویس جاوا"))

    def test_city_key_takes_the_city_part(self):
        self.assertEqual(city_key("تهران، تهران"), "تهران")
        self.assertEqual(city_key("تهران"), "تهران")
        self.assertEqual(city_key("Tehran, Tehran"), "tehran")
        self.assertEqual(city_key("اصفهان ، اصفهان"), "اصفهان")
        self.assertEqual(city_key(None), "")

    def test_similarity(self):
        self.assertEqual(title_similarity("a b", "a b"), 1.0)
        self.assertEqual(title_similarity("", "a"), 0.0)
        self.assertGreater(title_similarity("python backend developer", "python backend developers"), 0.9)
        self.assertLess(title_similarity("python developer", "graphic designer"), 0.6)


class CompanyMatchingTests(TestCase):
    def ingest(self, source, source_id, company):
        data = sample_job(source=source, source_id=source_id, company={"name": company})
        return ingest_normalized_job(data)[0]

    def test_same_company_on_two_sites_is_one_company(self):
        a = self.ingest("jobvision", "1", "دیجی‌کالا")
        b = self.ingest("irantalent", "9", "شرکت دیجی کالا (سهامی خاص)")
        c = self.ingest("irantalent", "10", "ديجي كالا")

        self.assertEqual(Company.objects.count(), 1)
        self.assertEqual({a.company_id, b.company_id, c.company_id}, {a.company_id})
        self.assertEqual(Company.objects.get().name, "دیجی‌کالا")  # the first stored spelling is kept
        self.assertEqual(Company.objects.get().normalized_name, "دیجیکالا")

    def test_different_companies_stay_separate(self):
        self.ingest("jobvision", "1", "اسنپ")
        self.ingest("irantalent", "2", "اسنپ فود")
        self.assertEqual(Company.objects.count(), 2)

    def test_legacy_company_without_a_key_is_filled_on_exact_match(self):
        legacy = Company.objects.create(name="کافه‌بازار")  # created before normalized_name existed
        self.assertEqual(legacy.normalized_name, "")
        self.ingest("jobvision", "1", "کافه‌بازار")
        legacy.refresh_from_db()
        self.assertEqual(legacy.normalized_name, "کافهبازار")
        self.assertEqual(Company.objects.count(), 1)

    def test_matching_keys_are_stored_and_refreshed_on_update(self):
        job = ingest_normalized_job(sample_job(title="استخدام Python Developer (تهران)", location="تهران، تهران"))[0]
        self.assertEqual((job.title_key, job.city_key), ("python developer", "تهران"))
        job = ingest_normalized_job(sample_job(title="Senior Django Engineer", location="شیراز، فارس"))[0]
        self.assertEqual((job.title_key, job.city_key), ("senior django engineer", "شیراز"))


class DetectionRuleTests(TestCase):
    def pair(self, **b_fields):
        a = make_job(1, "Python Developer", "Acme", [], ago(5), source="jobvision", location="تهران، تهران")
        b = make_job(2, **{"title": "Python Developer", "company": "Acme", "technologies": [], "published_at": ago(4),
                           "source": "irantalent", "location": "تهران", **b_fields})
        return a, b

    def flags(self):
        return {j.source_id: (j.duplicate_of_id, j.possible_duplicate_of_id) for j in Job.objects.all()}

    def test_same_job_on_two_sites_is_one_duplicate(self):
        a, b = self.pair()
        result = refresh_duplicates()

        self.assertEqual(result["duplicates"], 1)
        flags = {j.pk: j for j in Job.objects.all()}
        hidden = [j for j in flags.values() if j.duplicate_of_id]
        self.assertEqual(len(hidden), 1)
        self.assertEqual(hidden[0].duplicate_of_id, ({a.pk, b.pk} - {hidden[0].pk}).pop())

    def test_nothing_is_deleted(self):
        self.pair()
        refresh_duplicates()
        self.assertEqual(Job.objects.count(), 2)

    def test_same_site_repeats_are_never_duplicates(self):
        make_job(1, "Python Developer", "Acme", [], ago(5), source="jobvision")
        make_job(2, "Python Developer", "Acme", [], ago(4), source="jobvision")
        self.assertEqual(refresh_duplicates()["duplicates"], 0)

    def test_different_company_is_never_a_duplicate(self):
        make_job(1, "Python Developer", "Acme", [], ago(5), source="jobvision")
        make_job(2, "Python Developer", "Other Co", [], ago(4), source="irantalent")
        self.assertEqual(refresh_duplicates()["duplicates"], 0)

    def test_different_cities_are_two_openings(self):
        self.pair(location="شیراز، فارس")
        result = refresh_duplicates()
        self.assertEqual((result["duplicates"], result["possible"]), (0, 0))

    def test_a_missing_city_does_not_block_a_match(self):
        self.pair(location="")
        self.assertEqual(refresh_duplicates()["duplicates"], 1)

    def test_a_missing_date_does_not_block_a_match(self):
        self.pair(published_at=None)
        self.assertEqual(refresh_duplicates()["duplicates"], 1)

    def test_a_much_later_repost_is_a_new_opening(self):
        self.pair(published_at=ago(5 + 90))
        result = refresh_duplicates()
        self.assertEqual((result["duplicates"], result["possible"]), (0, 0))

    def test_title_decorations_do_not_prevent_a_match(self):
        self.pair(title="استخدام Python Developer (فوری)")
        self.assertEqual(refresh_duplicates()["duplicates"], 1)

    def test_a_similar_title_is_only_a_hint(self):
        a, b = self.pair(title="Python Developers")
        result = refresh_duplicates()

        self.assertEqual((result["duplicates"], result["possible"]), (0, 1))
        self.assertEqual(Job.objects.filter(duplicate_of__isnull=False).count(), 0)  # nothing hidden
        hinted = Job.objects.get(possible_duplicate_of__isnull=False)
        self.assertNotEqual(hinted.possible_duplicate_of_id, hinted.pk)

    def test_unrelated_titles_are_not_even_hinted(self):
        self.pair(title="Graphic Designer")
        result = refresh_duplicates()
        self.assertEqual((result["duplicates"], result["possible"]), (0, 0))

    def test_the_fuller_posting_stays_visible(self):
        a, b = self.pair(description="long " * 200)
        refresh_duplicates()
        self.assertIsNone(Job.objects.get(pk=b.pk).duplicate_of_id)
        self.assertEqual(Job.objects.get(pk=a.pk).duplicate_of_id, b.pk)

    def test_source_priority_breaks_ties(self):
        a, b = self.pair(description="same text")
        Job.objects.update(description="same text")
        with override_settings(JOB_SOURCE_PRIORITY=["irantalent", "jobvision"]):
            refresh_duplicates()
            self.assertIsNone(Job.objects.get(pk=b.pk).duplicate_of_id)
            self.assertEqual(Job.objects.get(pk=a.pk).duplicate_of_id, b.pk)
        with override_settings(JOB_SOURCE_PRIORITY=["jobvision", "irantalent"]):
            refresh_duplicates()
            self.assertIsNone(Job.objects.get(pk=a.pk).duplicate_of_id)
            self.assertEqual(Job.objects.get(pk=b.pk).duplicate_of_id, a.pk)

    def test_more_skills_win_when_the_text_is_equal(self):
        a, b = self.pair()
        Job.objects.update(description="same text")
        b.technologies.set([Technology.objects.create(name="Python")])
        refresh_duplicates()
        self.assertIsNone(Job.objects.get(pk=b.pk).duplicate_of_id)

    def test_running_twice_changes_nothing(self):
        self.pair()
        first = refresh_duplicates()
        before = self.flags()
        second = refresh_duplicates()
        self.assertEqual(first["duplicates"], second["duplicates"])
        self.assertEqual(second["changed"], 0)
        self.assertEqual(self.flags(), before)

    def test_flags_are_removed_when_the_data_no_longer_matches(self):
        a, b = self.pair()
        refresh_duplicates()
        self.assertEqual(Job.objects.filter(duplicate_of__isnull=False).count(), 1)

        Job.objects.filter(pk=b.pk).update(title_key="something else entirely")
        result = refresh_duplicates()

        self.assertEqual(Job.objects.filter(duplicate_of__isnull=False).count(), 0)
        self.assertEqual(result["changed"], 1)

    def test_stale_flags_on_single_source_companies_are_cleared(self):
        a, b = self.pair()
        refresh_duplicates()
        Job.objects.filter(source="irantalent").delete()
        refresh_duplicates()
        self.assertEqual(Job.objects.filter(duplicate_of__isnull=False).count(), 0)

    def test_dry_run_changes_nothing(self):
        self.pair()
        result = refresh_duplicates(dry_run=True)
        self.assertEqual(result["duplicates"], 1)
        self.assertEqual(Job.objects.filter(duplicate_of__isnull=False).count(), 0)

    def test_only_the_given_companies_are_examined(self):
        self.pair()
        make_job(10, "Go Developer", "Zed", [], ago(2), source="jobvision")
        make_job(11, "Go Developer", "Zed", [], ago(2), source="irantalent")
        zed = Company.objects.get(name="Zed")
        refresh_duplicates(company_ids=[zed.pk])
        self.assertEqual(Job.objects.filter(duplicate_of__isnull=False, company=zed).count(), 1)
        self.assertEqual(Job.objects.filter(duplicate_of__isnull=False).exclude(company=zed).count(), 0)

    def test_three_postings_chain_into_one_visible_job(self):
        a = make_job(1, "Python Developer", "Acme", [], ago(5), source="jobvision", description="x" * 50)
        b = make_job(2, "Python Developer", "Acme", [], ago(4), source="irantalent", description="x" * 10)
        c = make_job(3, "Python Developer", "Acme", [], ago(3), source="jobvision", description="x" * 5)
        refresh_duplicates()
        visible = Job.objects.filter(duplicate_of__isnull=True)
        self.assertIn(a, visible)
        self.assertEqual(Job.objects.get(pk=b.pk).duplicate_of_id, a.pk)
        self.assertIn(c, visible)  # a same-site repeat is left alone

    def test_same_site_repeats_survive_next_to_an_unrelated_posting_elsewhere(self):
        make_job(1, "Python Developer", "Acme", [], ago(5), source="jobvision")
        make_job(2, "Python Developer", "Acme", [], ago(4), source="jobvision")
        make_job(3, "Go Developer", "Acme", [], ago(4), source="irantalent")  # unrelated title on the other site
        result = refresh_duplicates()
        self.assertEqual((result["duplicates"], result["possible"]), (0, 0))

    def test_two_real_openings_listed_on_both_sites_never_lose_a_whole_site(self):
        # identical titles on both sites: it cannot be told which copy belongs to which opening,
        # so the result must stay conservative: at least one posting per site remains visible
        for source_id, source in ((1, "jobvision"), (2, "jobvision"), (3, "irantalent"), (4, "irantalent")):
            make_job(source_id, "Python Developer", "Acme", [], ago(3), source=source)
        refresh_duplicates()
        visible = Job.objects.filter(duplicate_of__isnull=True)
        self.assertGreaterEqual(visible.filter(source="jobvision").count(), 1)
        self.assertGreaterEqual(visible.filter(source="irantalent").count(), 1)
        self.assertGreaterEqual(visible.count(), 2)
        self.assertEqual(Job.objects.count(), 4)

    def test_decide_is_pure(self):
        a, b = self.pair()
        jobs = list(Job.objects.all())
        self.assertEqual(decide(jobs)[a.pk].duplicate_of, decide(jobs)[a.pk].duplicate_of)


class ApiVisibilityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.keep = make_job(1, "Python Developer", "Acme", ["Python", "Django"], ago(3), source="jobvision",
                            description="long " * 50, source_url="https://jobvision.ir/jobs/1")
        cls.copy = make_job(2, "Python Developer", "Acme", ["Python"], ago(3), source="irantalent",
                            description="short", source_url="https://irantalent.com/jobs/2")
        cls.other = make_job(3, "Go Developer", "Beta", ["Go"], ago(2), source="jobvision")
        cls.hint_a = make_job(4, "Data Analyst", "Gamma", [], ago(2), source="jobvision")
        cls.hint_b = make_job(5, "Data Analysts", "Gamma", [], ago(2), source="irantalent")
        refresh_duplicates()

    def get(self, name, params=None, **kwargs):
        return self.client.get(reverse(name, kwargs=kwargs or None), params or {})

    def test_setup_flagged_exactly_one_duplicate(self):
        self.assertEqual(Job.objects.filter(duplicate_of=self.keep).count(), 1)
        self.assertEqual(Job.objects.get(pk=self.copy.pk).duplicate_of_id, self.keep.pk)

    def test_list_shows_each_job_once(self):
        body = self.get("job-list").json()
        ids = {j["id"] for j in body["results"]}
        self.assertNotIn(self.copy.pk, ids)
        self.assertEqual(body["count"], 4)

    def test_include_duplicates_shows_every_posting(self):
        body = self.get("job-list", {"include_duplicates": "true"}).json()
        self.assertEqual(body["count"], 5)
        copy = [j for j in body["results"] if j["id"] == self.copy.pk][0]
        self.assertEqual(copy["duplicate_of"], self.keep.pk)

    def test_source_filter_still_works(self):
        body = self.get("job-list", {"source": "irantalent"}).json()
        self.assertEqual([j["id"] for j in body["results"]], [self.hint_b.pk])  # the duplicate stays hidden

    def test_detail_of_the_visible_job_links_to_the_other_site(self):
        body = self.get("job-detail", pk=self.keep.pk).json()
        self.assertEqual(body["also_listed_on"], [{"id": self.copy.pk, "source": "irantalent", "source_url": "https://irantalent.com/jobs/2"}])
        self.assertIsNone(body["duplicate_of"])

    def test_a_hidden_duplicate_is_still_reachable_by_id(self):
        response = self.get("job-detail", pk=self.copy.pk)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["duplicate_of"], self.keep.pk)
        self.assertEqual(body["also_listed_on"][0]["id"], self.keep.pk)

    def test_possible_duplicates_are_only_a_hint(self):
        hinted = Job.objects.get(possible_duplicate_of__isnull=False)
        body = self.get("job-detail", pk=hinted.pk).json()
        self.assertIn(body["possible_duplicate_of"], {self.hint_a.pk, self.hint_b.pk})
        self.assertIsNone(body["duplicate_of"])
        self.assertEqual(self.get("job-list").json()["count"], 4)  # still both visible

    def test_unknown_and_invalid_ids_are_404(self):
        self.assertEqual(self.client.get("/api/jobs/99999/").status_code, 404)
        self.assertEqual(self.client.get("/api/jobs/abc/").status_code, 404)

    def test_list_query_count_is_unchanged(self):
        with CaptureQueriesContext(connection) as ctx:
            self.get("job-list")
        self.assertEqual(len(ctx), 3)

    def test_company_and_technology_job_lists_hide_duplicates(self):
        acme = self.get("company-jobs", pk=self.keep.company_id).json()
        self.assertEqual([j["id"] for j in acme["results"]], [self.keep.pk])
        python = Technology.objects.get(name="Python")
        by_tech = self.get("technology-jobs", pk=python.pk).json()
        self.assertEqual([j["id"] for j in by_tech["results"]], [self.keep.pk])
        everything = self.get("technology-jobs", {"include_duplicates": "true"}, pk=python.pk).json()
        self.assertEqual(everything["count"], 2)


class StatisticsCountEachJobOnceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        make_job(1, "Python Developer", "Acme", ["Python", "Django"], ago(3), source="jobvision", description="long " * 50)
        make_job(2, "Python Developer", "Acme", ["Python", "Docker"], ago(3), source="irantalent", description="short")
        make_job(3, "Go Developer", "Beta", ["Go"], ago(2), source="jobvision", category="شبکه", category_slug="network")
        refresh_duplicates()

    def get(self, name, params=None):
        return self.client.get(reverse(name), params or {}).json()

    def test_dashboard_totals(self):
        body = self.get("dashboard-stats")
        self.assertEqual(body["total_jobs"], 2)
        self.assertEqual(body["jobs_with_technologies"], 2)
        ranged = self.get("dashboard-stats", {"days": 30})
        self.assertEqual(ranged["total_jobs"], 2)

    def test_technology_demand_ignores_the_copy(self):
        demand = {r["technology"]: r["job_count"] for r in self.get("technology-demand")["results"]}
        self.assertEqual(demand, {"Python": 1, "Django": 1, "Go": 1})  # Docker only existed on the hidden copy

    def test_company_and_technology_counts(self):
        companies = {c["name"]: c["job_count"] for c in self.get("company-list")["results"]}
        self.assertEqual(companies, {"Acme": 1, "Beta": 1})
        techs = {t["name"]: t["job_count"] for t in self.get("technology-list", {"page_size": 50})["results"]}
        self.assertEqual((techs["Python"], techs["Docker"], techs["Go"]), (1, 0, 1))

    def test_company_top_technologies_ignore_the_copy(self):
        acme = [c for c in self.get("company-list")["results"] if c["name"] == "Acme"][0]
        self.assertEqual({t["name"] for t in acme["top_technologies"]}, {"Python", "Django"})

    def test_other_statistics(self):
        self.assertEqual(sum(r["job_count"] for r in self.get("top-companies")["results"]), 2)
        self.assertEqual(sum(r["job_count"] for r in self.get("jobs-over-time", {"interval": "day"})["results"]), 2)
        self.assertEqual(sum(c["job_count"] for c in self.get("category-list")["results"]), 2)
        options = self.get("job-filter-options")
        self.assertEqual(sum(s["job_count"] for s in options["sources"]), 2)
        self.assertEqual({t["value"] for t in options["technologies"]}, {"Python", "Django", "Go"})

    def test_technology_trend_and_categories_ignore_the_copy(self):
        trend = self.get("technology-trend", {"technologies": "Python,Docker"})
        # Docker exists but its only job is a hidden copy: it is listed with no visible jobs
        self.assertEqual({s["technology"]: s["total"] for s in trend["results"]}, {"Python": 1, "Docker": 0})
        rows = {r["key"]: r["job_count"] for r in self.get("technology-categories")["results"]}
        self.assertNotIn("devops", rows)  # Docker was only on the hidden copy


class CollectionRunIntegrationTests(TestCase):
    def collect(self, source, jobs):
        from jobs.test_runs import FakeCollector

        collector = FakeCollector(jobs)
        collector.source = source
        with patch("jobs.management.commands.collect_jobs.get_collector", return_value=collector):
            call_command("collect_jobs", "--source", source, stdout=StringIO())

    def test_different_companies_on_two_sources_are_not_flagged(self):
        self.collect("jobvision", [sample_job(source="jobvision", source_id="1", company={"name": "Acme"})])
        self.collect("irantalent", [sample_job(source="irantalent", source_id="7", company={"name": "شرکت نمونه"})])

        self.assertEqual(Company.objects.count(), 2)
        self.assertEqual(Job.objects.filter(duplicate_of__isnull=False).count(), 0)
        self.assertEqual(self.client.get(reverse("job-list")).json()["count"], 2)

    def test_same_company_different_spelling_is_merged_then_flagged(self):
        sample = dict(title="Python Developer", location="تهران، تهران")
        self.collect("jobvision", [sample_job(source="jobvision", source_id="1", company={"name": "دیجی‌کالا"}, description="long " * 40, **sample)])
        self.collect("irantalent", [sample_job(source="irantalent", source_id="7", company={"name": "شرکت دیجی کالا (سهامی خاص)"}, description="s", **sample)])

        self.assertEqual(Company.objects.count(), 1)
        hidden = Job.objects.get(duplicate_of__isnull=False)
        self.assertEqual(hidden.source, "irantalent")
        self.assertEqual(self.client.get(reverse("job-list")).json()["count"], 1)
        # re-running either source keeps one visible job
        self.collect("irantalent", [sample_job(source="irantalent", source_id="7", company={"name": "شرکت دیجی کالا (سهامی خاص)"}, description="s", **sample)])
        self.assertEqual(Job.objects.filter(duplicate_of__isnull=True).count(), 1)
        self.assertEqual(Job.objects.count(), 2)

    def test_a_failing_duplicate_detection_does_not_fail_the_run(self):
        with patch("jobs.services.runs.refresh_duplicates", side_effect=RuntimeError("boom")):
            with self.assertLogs("jobs.services.runs", level="ERROR"):
                self.collect("jobvision", [sample_job()])
        self.assertEqual(CollectionRun.objects.get().status, CollectionRun.Status.SUCCESS)
        self.assertEqual(Job.objects.count(), 1)


class DedupeCommandsTests(TestCase):
    def setUp(self):
        make_job(1, "Python Developer", "Acme", [], ago(5), source="jobvision", description="long " * 30)
        make_job(2, "Python Developer", "Acme", [], ago(4), source="irantalent", description="s")

    def test_dedupe_jobs_dry_run_then_real(self):
        out = StringIO()
        call_command("dedupe_jobs", "--dry-run", stdout=out)
        self.assertIn("1 duplicate", out.getvalue())
        self.assertEqual(Job.objects.filter(duplicate_of__isnull=False).count(), 0)

        out = StringIO()
        call_command("dedupe_jobs", stdout=out)
        self.assertEqual(Job.objects.filter(duplicate_of__isnull=False).count(), 1)
        self.assertIn("irantalent#2", out.getvalue())

    def test_merge_companies_shows_a_plan_by_default(self):
        make_job(3, "Go Developer", "دیجی کالا", [], ago(2), source="jobvision")
        # a company that the old (exact-name) ingestion would have split
        other = Company.objects.create(name="شرکت دیجی‌کالا (سهامی خاص)")
        out = StringIO()
        call_command("merge_duplicate_companies", stdout=out)

        self.assertIn("would merge", out.getvalue())
        self.assertIn("Nothing changed", out.getvalue())
        self.assertTrue(Company.objects.filter(pk=other.pk).exists())

    def test_merge_companies_apply_keeps_every_job(self):
        a = make_job(3, "Go Developer", "دیجی کالا", [], ago(2), source="jobvision", description="long " * 30)
        big = Company.objects.get(name="دیجی کالا")
        small = Company.objects.create(name="شرکت دیجی‌کالا (سهامی خاص)", site="https://digikala.com", description="about us")
        b = make_job(4, "Go Developer", "tmp", [], ago(1), source="irantalent", description="s")
        Job.objects.filter(pk=b.pk).update(company=small)
        Company.objects.filter(name="tmp").delete()
        jobs_before = Job.objects.count()

        out = StringIO()
        call_command("merge_duplicate_companies", "--apply", stdout=out)

        self.assertEqual(Job.objects.count(), jobs_before)  # nothing deleted
        self.assertEqual(Company.objects.filter(normalized_name="دیجیکالا").count(), 1)
        merged = Company.objects.get(normalized_name="دیجیکالا")
        self.assertEqual(merged.pk, big.pk)  # the company with more jobs wins
        self.assertEqual((merged.site, merged.description), ("https://digikala.com", "about us"))  # blanks are filled
        self.assertEqual(Job.objects.filter(company=merged).count(), 2)
        # the two Go postings (one per site) are now recognised as the same job
        self.assertEqual(Job.objects.filter(duplicate_of__isnull=False, company=merged).count(), 1)
        self.assertIn("Merged 1 group", out.getvalue())

        again = StringIO()
        call_command("merge_duplicate_companies", "--apply", stdout=again)
        self.assertIn("No duplicate companies found", again.getvalue())

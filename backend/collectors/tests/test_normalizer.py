import unittest

from collectors.normalizer import normalize_job, normalize_jobs


SAMPLE_JOBVISION = {
    "id": 12345,
    "_collected_category": "developer",
    "title": "Backend Developer",
    "company": {"id": 99, "nameFa": "شرکت نمونه"},
    "location": {
        "city": {"titleFa": "تهران"},
        "province": {"titleFa": "تهران"},
    },
    "workType": {"titleFa": "تمام وقت"},
    "seniorityLevel": {"titleFa": "میان‌سطح"},
    "activationTime": {"date": "2026-01-15T10:00:00"},
    "jobCategories": [{"titleFa": "نرم‌افزار"}],
    "skills": [{"titleFa": "Python"}, {"titleFa": "Django"}],
}


class NormalizeJobVisionTests(unittest.TestCase):
    def test_normalize_jobvision_shape(self):
        result = normalize_job(SAMPLE_JOBVISION, source="jobvision")

        self.assertEqual(result["source"], "jobvision")
        self.assertEqual(result["source_id"], "12345")
        self.assertEqual(result["source_url"], "https://jobvision.ir/jobs/12345")
        self.assertEqual(result["title"], "Backend Developer")
        self.assertEqual(result["company"]["name"], "شرکت نمونه")
        self.assertEqual(result["company"]["source_id"], "99")
        self.assertEqual(result["location"], "تهران، تهران")
        self.assertEqual(result["category"], "نرم‌افزار")
        self.assertEqual(result["experience_level"], "میان‌سطح")
        self.assertEqual(result["employment_type"], "تمام وقت")
        # Technologies are returned sorted so results are deterministic.
        self.assertEqual(result["technologies"], ["Django", "Python"])
        self.assertEqual(result["category_slug"], "developer")
        self.assertEqual(result["published_at"], "2026-01-15T10:00:00")

    def test_normalize_jobvision_missing_fields(self):
        result = normalize_job({"id": 1}, source="jobvision")

        self.assertEqual(result["source_id"], "1")
        self.assertEqual(result["title"], "")
        self.assertEqual(result["company"]["name"], "")
        self.assertEqual(result["location"], "")
        self.assertEqual(result["technologies"], [])
        self.assertIsNone(result["published_at"])

    def test_normalize_unexpected_field_types(self):
        result = normalize_job(
            {
                "id": 7,
                "company": "Acme Inc",
                "location": "Tehran",
                "workType": "full-time",
                "seniorityLevel": None,
                "activationTime": [],
                "jobCategories": "software",
                "skills": "Python",
            },
            source="jobvision",
        )

        self.assertEqual(result["source_id"], "7")
        self.assertEqual(result["company"]["name"], "")
        self.assertEqual(result["location"], "")
        self.assertEqual(result["employment_type"], "")
        self.assertEqual(result["experience_level"], "")
        self.assertEqual(result["category"], "")
        self.assertEqual(result["technologies"], [])

    def test_normalize_empty_and_null_job(self):
        empty = normalize_job({}, source="jobvision")
        self.assertEqual(empty["source_id"], "")
        self.assertEqual(empty["source_url"], "")

        # Non-dict input is treated as empty
        result = normalize_job(None, source="jobvision")  # type: ignore[arg-type]
        self.assertEqual(result["source"], "jobvision")
        self.assertEqual(result["source_id"], "")

    def test_normalize_jobs_batch_and_filters_none(self):
        results = normalize_jobs(
            [SAMPLE_JOBVISION, None, {"id": 2}],
            source="jobvision",
        )
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["source_id"], "12345")
        self.assertEqual(results[1]["source_id"], "2")

    def test_normalize_jobs_non_list(self):
        self.assertEqual(normalize_jobs(None, source="jobvision"), [])  # type: ignore[arg-type]


class TechnologyExtractionTests(unittest.TestCase):
    def _techs(self, job):
        return normalize_job({"id": 1, **job}, source="jobvision")["technologies"]

    def test_structured_software_requirements_are_the_source_of_truth(self):
        techs = self._techs(
            {
                "softwareRequirements": [
                    {"software": {"titleEn": "python"}},
                    {"software": {"titleFa": "داکر"}},
                ],
                "description": "We use Redis and Linux",
            }
        )
        self.assertEqual(techs, ["Python", "داکر"])

    def test_aliases_are_canonicalized_from_description(self):
        techs = self._techs({"description": "تسلط به پایتون، جنگو و postgres"})
        self.assertEqual(techs, ["Django", "PostgreSQL", "Python"])

    def test_word_boundaries(self):
        # "java" must not match inside "javascript"; "git" not inside "github".
        techs = self._techs({"description": "javascript and github experience"})
        self.assertEqual(techs, ["JavaScript"])

    def test_technology_followed_by_sentence_dot(self):
        techs = self._techs({"description": "Strong knowledge of Python. Docker is a plus."})
        self.assertEqual(techs, ["Docker", "Python"])

    def test_no_duplicates_across_aliases(self):
        techs = self._techs({"description": "Python python پایتون"})
        self.assertEqual(techs, ["Python"])


if __name__ == "__main__":
    unittest.main()


class IranTalentNormalizerTests(unittest.TestCase):
    """The field names are assumptions (no real sample was available): see normalize_irantalent."""

    def normalize(self, raw):
        from collectors.normalizer import normalize_job

        return normalize_job(raw, source="irantalent")

    def test_full_item_with_object_fields(self):
        result = self.normalize({
            "id": 77,
            "title": "Python Developer",
            "description": "<p>We use Django and Docker.</p>",
            "company": {"id": 5, "name": "شرکت نمونه"},
            "city": {"name": "تهران"}, "province": {"title": "تهران"},
            "employment_type": {"title": "تمام وقت"},
            "experience_level": "میان‌سطح",
            "category": {"name": "نرم‌افزار"},
            "skills": [{"name": "Python"}, {"name": "Django"}],
            "published_at": "2026-11-01T08:30:00",
            "url": "https://irantalent.com/job/77",
            "_collected_category": "software-development",
        })
        self.assertEqual(result["source"], "irantalent")
        self.assertEqual(result["source_id"], "77")
        self.assertEqual(result["title"], "Python Developer")
        self.assertEqual(result["company"], {"source_id": "5", "name": "شرکت نمونه"})
        self.assertEqual(result["location"], "تهران، تهران")
        self.assertEqual(result["employment_type"], "تمام وقت")
        self.assertEqual(result["experience_level"], "میان‌سطح")
        self.assertEqual(result["category"], "نرم‌افزار")
        self.assertEqual(result["category_slug"], "software-development")
        # structured skills (Python, Django) and the technologies named in the text (Docker) are combined
        self.assertEqual(result["technologies"], ["Django", "Docker", "Python"])
        self.assertEqual(result["published_at"], "2026-11-01T08:30:00")
        self.assertEqual(result["source_url"], "https://irantalent.com/job/77")

    def test_plain_string_fields_and_alternative_names(self):
        result = self.normalize({
            "id": "x1", "name": "Backend Engineer", "body": "Postgres and Redis experience",
            "company_name": "Beta", "location": "اصفهان، اصفهان", "job_type": "دورکاری",
        })
        self.assertEqual((result["title"], result["company"]["name"]), ("Backend Engineer", "Beta"))
        self.assertEqual(result["location"], "اصفهان، اصفهان")
        self.assertEqual(result["employment_type"], "دورکاری")
        self.assertIn("PostgreSQL", result["technologies"])  # extracted from the description text

    def test_nothing_is_invented_when_fields_are_missing(self):
        result = self.normalize({"id": 1})
        self.assertEqual(result["source_url"], "")  # no URL is made up
        self.assertEqual((result["title"], result["description"], result["location"]), ("", "", ""))
        self.assertEqual(result["company"]["name"], "")
        self.assertIsNone(result["published_at"])
        self.assertEqual(result["technologies"], [])

    def test_unix_timestamps_are_converted(self):
        seconds = self.normalize({"id": 1, "created_at": 1767225600})["published_at"]
        millis = self.normalize({"id": 1, "created_at": 1767225600000})["published_at"]
        self.assertTrue(seconds.startswith("2026-01-01"))
        self.assertEqual(seconds, millis)
        self.assertIsNone(self.normalize({"id": 1, "created_at": True})["published_at"])

    def test_non_dict_input_does_not_crash(self):
        self.assertEqual(self.normalize("garbage")["source_id"], "")

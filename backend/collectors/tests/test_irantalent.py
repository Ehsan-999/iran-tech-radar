"""IranTalent collector, with all HTTP mocked (no real site is contacted)."""

import unittest
from unittest.mock import MagicMock, patch

import requests

from collectors.irantalent import (
    FetchReport,
    IranTalentAPIError,
    IranTalentCollector,
    enrich_jobs_with_details,
    fetch_all_jobs,
    fetch_job_detail,
    fetch_jobs,
)


def response(body, status=200, headers=None):
    r = MagicMock()
    r.status_code = status
    r.headers = headers or {}
    r.json.return_value = body
    if status >= 400:
        r.raise_for_status.side_effect = requests.HTTPError(response=r)
    else:
        r.raise_for_status.return_value = None
    return r


def page(jobs, last_page=1, total=None, boosted=None):
    body = {"data": {"data": jobs, "last_page": last_page, "total": total if total is not None else len(jobs)}}
    if boosted is not None:
        body["boosted_positions"] = boosted
    return body


class FastTests(unittest.TestCase):
    def setUp(self):
        for target in ("collectors.irantalent.REQUEST_DELAY",):
            patcher = patch(target, 0)
            patcher.start()
            self.addCleanup(patcher.stop)
        sleeper = patch("collectors.irantalent.time.sleep")
        self.sleep = sleeper.start()
        self.addCleanup(sleeper.stop)


class FetchJobsTests(FastTests):
    @patch("collectors.irantalent.requests.post")
    def test_parses_a_page(self, post):
        post.return_value = response(page([{"id": 1}, {"id": 2}], last_page=3, total=55, boosted=[{"id": 9}]))

        result = fetch_jobs("software", page=1)

        self.assertEqual([j["id"] for j in result["jobs"]], [1, 2])
        self.assertEqual([j["id"] for j in result["boosted"]], [9])  # promoted ads come with page 1
        self.assertEqual((result["last_page"], result["total"]), (3, 55))
        self.assertEqual(post.call_args.kwargs["params"], {"page": 1})
        self.assertEqual(post.call_args.kwargs["json"]["category_slugs"], ["software"])

    @patch("collectors.irantalent.requests.post")
    def test_boosted_ads_only_on_the_first_page(self, post):
        post.return_value = response(page([{"id": 1}], boosted=[{"id": 9}]))
        self.assertEqual(fetch_jobs("c", page=2)["boosted"], [])

    @patch("collectors.irantalent.requests.post")
    def test_missing_or_odd_data_is_an_empty_page(self, post):
        post.return_value = response({"data": None})
        self.assertEqual(fetch_jobs("c", 1), {"jobs": [], "boosted": [], "last_page": 0, "total": 0})
        post.return_value = response({"data": {"data": "not-a-list", "last_page": "x"}})
        result = fetch_jobs("c", 1)
        self.assertEqual((result["jobs"], result["last_page"]), ([], 1))

    @patch("collectors.irantalent.requests.post")
    def test_bad_shapes_raise(self, post):
        for body in (["list"], {"data": "text"}):
            post.return_value = response(body)
            with self.assertRaises(IranTalentAPIError):
                fetch_jobs("c", 1)

    @patch("collectors.irantalent.requests.post")
    def test_server_errors_are_retried_then_raised(self, post):
        post.return_value = response({}, status=503)
        with self.assertRaises(IranTalentAPIError):
            fetch_jobs("c", 1)
        self.assertEqual(post.call_count, 3)
        self.assertEqual(self.sleep.call_count, 2)

    @patch("collectors.irantalent.requests.post")
    def test_client_errors_are_not_retried(self, post):
        post.return_value = response({}, status=404)
        with self.assertRaises(IranTalentAPIError):
            fetch_jobs("c", 1)
        self.assertEqual(post.call_count, 1)

    @patch("collectors.irantalent.requests.post")
    def test_rate_limit_honours_retry_after(self, post):
        post.side_effect = [response({}, status=429, headers={"Retry-After": "7"}), response(page([{"id": 1}]))]
        self.assertEqual(len(fetch_jobs("c", 1)["jobs"]), 1)
        self.sleep.assert_called_once_with(7.0)

    @patch("collectors.irantalent.requests.post")
    def test_timeouts_and_connection_errors_are_retried(self, post):
        post.side_effect = [requests.Timeout("slow"), requests.ConnectionError("down"), response(page([{"id": 1}]))]
        self.assertEqual(len(fetch_jobs("c", 1)["jobs"]), 1)
        self.assertEqual(post.call_count, 3)

    @patch("collectors.irantalent.requests.post")
    def test_invalid_json_fails_without_retry(self, post):
        bad = response({})
        bad.json.side_effect = ValueError("no json")
        post.return_value = bad
        with self.assertRaises(IranTalentAPIError):
            fetch_jobs("c", 1)
        self.assertEqual(post.call_count, 1)


class FetchAllJobsTests(FastTests):
    @patch("collectors.irantalent.fetch_job_detail", return_value={})
    @patch("collectors.irantalent.fetch_jobs")
    def test_follows_pages_and_adds_boosted_without_duplicates(self, fetch, _detail):
        fetch.side_effect = [
            {"jobs": [{"id": 1}, {"id": 2}], "boosted": [{"id": 2}, {"id": 9}], "last_page": 2, "total": 3},
            {"jobs": [{"id": 3}, {"id": 1}], "boosted": [], "last_page": 2, "total": 3},
        ]
        jobs = fetch_all_jobs("c")
        self.assertEqual([j["id"] for j in jobs], [1, 2, 9, 3])

    @patch("collectors.irantalent.fetch_job_detail", return_value={})
    @patch("collectors.irantalent.fetch_jobs")
    def test_limit_and_max_pages(self, fetch, _detail):
        fetch.return_value = {"jobs": [{"id": 1}, {"id": 2}, {"id": 3}], "boosted": [], "last_page": 5, "total": 15}
        self.assertEqual(len(fetch_all_jobs("c", limit=2)), 2)
        fetch.reset_mock()
        fetch_all_jobs("c", max_pages=2)
        self.assertEqual(fetch.call_count, 2)

    @patch("collectors.irantalent.fetch_job_detail", return_value={})
    @patch("collectors.irantalent.fetch_jobs")
    def test_a_failing_later_page_keeps_what_was_collected(self, fetch, _detail):
        fetch.side_effect = [
            {"jobs": [{"id": 1}], "boosted": [], "last_page": 3, "total": 3},
            IranTalentAPIError("boom"),
        ]
        report = FetchReport()
        jobs = fetch_all_jobs("c", report=report)
        self.assertEqual([j["id"] for j in jobs], [1])
        self.assertEqual(report.failed_pages, ["c:2"])
        self.assertTrue(report.partial)

    @patch("collectors.irantalent.fetch_jobs", side_effect=IranTalentAPIError("down"))
    def test_a_failing_first_page_raises(self, _fetch):
        with self.assertRaises(IranTalentAPIError):
            fetch_all_jobs("c")

    @patch("collectors.irantalent.fetch_job_detail", return_value={})
    @patch("collectors.irantalent.fetch_jobs")
    def test_an_empty_later_page_stops_early(self, fetch, _detail):
        fetch.side_effect = [
            {"jobs": [{"id": 1}], "boosted": [], "last_page": 4, "total": 4},
            {"jobs": [], "boosted": [], "last_page": 4, "total": 4},
        ]
        report = FetchReport()
        fetch_all_jobs("c", report=report)
        self.assertEqual(report.stopped_early, ["c:2"])


class DetailTests(FastTests):
    @patch("collectors.irantalent.requests.get")
    def test_detail_may_be_wrapped_or_plain(self, get):
        get.return_value = response({"data": {"description": "wrapped"}})
        self.assertEqual(fetch_job_detail("1"), {"description": "wrapped"})
        get.return_value = response({"description": "plain", "id": 1})
        self.assertEqual(fetch_job_detail("1")["description"], "plain")
        get.return_value = response(["odd"])
        self.assertEqual(fetch_job_detail("1"), {})
        self.assertTrue(get.call_args.args[0].endswith("/position/1"))

    @patch("collectors.irantalent.fetch_job_detail")
    def test_one_failing_detail_never_stops_the_rest(self, detail):
        detail.side_effect = [IranTalentAPIError("x"), RuntimeError("y"), {"description": "ok"}]
        report = FetchReport()
        with self.assertLogs("collectors.irantalent", level="WARNING"):
            jobs = enrich_jobs_with_details([{"id": 1}, {"id": 2}, {"id": 3}], report=report)
        self.assertEqual(len(jobs), 3)
        self.assertEqual(jobs[2]["description"], "ok")
        self.assertEqual(report.failed_details, ["1", "2"])


class CollectorTests(FastTests):
    @patch("collectors.irantalent.fetch_all_jobs")
    def test_tags_each_job_with_its_category_and_dedupes(self, fetch_all):
        fetch_all.side_effect = [[{"id": 1}, {"id": 2}], [{"id": 2}, {"id": 3}]]
        jobs = IranTalentCollector().fetch(categories=["a", "b"])
        self.assertEqual([(j["id"], j["_collected_category"]) for j in jobs], [(1, "a"), (2, "a"), (3, "b")])

    @patch("collectors.irantalent.fetch_all_jobs")
    def test_one_failing_category_is_recorded_and_skipped(self, fetch_all):
        fetch_all.side_effect = [IranTalentAPIError("down"), [{"id": 5}]]
        collector = IranTalentCollector()
        jobs = collector.fetch(categories=["a", "b"])
        self.assertEqual([j["id"] for j in jobs], [5])
        self.assertEqual(collector.report.failed_categories, ["a"])
        self.assertTrue(collector.report.partial)

    @patch("collectors.irantalent.fetch_all_jobs", side_effect=IranTalentAPIError("down"))
    def test_all_categories_failing_raises(self, _fetch):
        with self.assertRaises(IranTalentAPIError):
            IranTalentCollector().fetch(categories=["a", "b"])

    def test_source_name(self):
        self.assertEqual(IranTalentCollector.source, "irantalent")


if __name__ == "__main__":
    unittest.main()

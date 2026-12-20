import unittest
from unittest.mock import MagicMock, patch

import requests

from collectors.jobvision import (
    FetchReport,
    JobVisionAPIError,
    JobVisionCollector,
    enrich_jobs_with_details,
    fetch_all_jobs,
    fetch_job_detail,
    fetch_jobs,
)


def _api_payload(job_posts, count=None):
    return {
        "data": {
            "jobPosts": job_posts,
            "jobPostCount": count if count is not None else len(job_posts),
        }
    }


def _mock_response(json_data, status_code=200):
    response = MagicMock()
    response.status_code = status_code
    response.json.return_value = json_data
    if status_code >= 400:
        response.raise_for_status.side_effect = requests.HTTPError(
            f"{status_code} error",
            response=response,
        )
    else:
        response.raise_for_status.return_value = None
    return response


class FetchJobsTests(unittest.TestCase):
    @patch("collectors.jobvision.requests.post")
    def test_fetch_jobs_success(self, mock_post):
        mock_post.return_value = _mock_response(
            _api_payload([{"id": 1, "title": "A"}], count=1)
        )

        result = fetch_jobs(category="software", page=1)

        self.assertEqual(len(result["jobs"]), 1)
        self.assertEqual(result["count"], 1)
        mock_post.assert_called_once()
        kwargs = mock_post.call_args.kwargs
        self.assertEqual(kwargs["json"]["requestedPage"], 1)
        self.assertEqual(kwargs["json"]["jobCategoryUrlTitle"], "software")

    @patch("collectors.jobvision.requests.post")
    def test_fetch_jobs_empty_data(self, mock_post):
        mock_post.return_value = _mock_response({"data": None})

        result = fetch_jobs(category="software", page=1)

        self.assertEqual(result["jobs"], [])
        self.assertEqual(result["count"], 0)

    @patch("collectors.jobvision.requests.post")
    def test_fetch_jobs_malformed_job_posts(self, mock_post):
        mock_post.return_value = _mock_response(
            {"data": {"jobPosts": "oops", "jobPostCount": 3}}
        )

        result = fetch_jobs(category="software", page=1)

        self.assertEqual(result["jobs"], [])
        self.assertEqual(result["count"], 3)

    @patch("collectors.jobvision.requests.post")
    def test_fetch_jobs_timeout(self, mock_post):
        mock_post.side_effect = requests.Timeout("timed out")

        with self.assertRaises(JobVisionAPIError):
            fetch_jobs(category="software", page=1)

    @patch("collectors.jobvision.time.sleep")
    @patch("collectors.jobvision.requests.post")
    def test_fetch_jobs_http_error(self, mock_post, mock_sleep):
        mock_post.return_value = _mock_response({"error": "nope"}, status_code=500)

        with self.assertRaises(JobVisionAPIError):
            fetch_jobs(category="software", page=1)

        # 5xx is retried (3 attempts in total) with backoff in between.
        self.assertEqual(mock_post.call_count, 3)
        self.assertEqual(mock_sleep.call_count, 2)

    @patch("collectors.jobvision.time.sleep")
    @patch("collectors.jobvision.requests.post")
    def test_fetch_jobs_client_error_is_not_retried(self, mock_post, mock_sleep):
        mock_post.return_value = _mock_response({}, status_code=404)

        with self.assertRaises(JobVisionAPIError):
            fetch_jobs(category="software", page=1)

        self.assertEqual(mock_post.call_count, 1)
        mock_sleep.assert_not_called()

    @patch("collectors.jobvision.time.sleep")
    @patch("collectors.jobvision.requests.post")
    def test_fetch_jobs_rate_limit_then_success(self, mock_post, mock_sleep):
        limited = _mock_response({}, status_code=429)
        limited.headers = {"Retry-After": "7"}
        mock_post.side_effect = [
            limited,
            _mock_response(_api_payload([{"id": 1}], count=1)),
        ]

        result = fetch_jobs(category="developer", page=1)

        self.assertEqual(len(result["jobs"]), 1)
        self.assertEqual(mock_post.call_count, 2)
        mock_sleep.assert_called_once_with(7.0)

    @patch("collectors.jobvision.time.sleep")
    @patch("collectors.jobvision.requests.post")
    def test_fetch_jobs_timeout_is_retried(self, mock_post, mock_sleep):
        mock_post.side_effect = [
            requests.Timeout("slow"),
            _mock_response(_api_payload([{"id": 1}], count=1)),
        ]

        result = fetch_jobs(category="developer", page=1)

        self.assertEqual(result["count"], 1)
        self.assertEqual(mock_post.call_count, 2)

    @patch("collectors.jobvision.requests.post")
    def test_fetch_jobs_root_not_an_object(self, mock_post):
        mock_post.return_value = _mock_response(["unexpected"])

        with self.assertRaises(JobVisionAPIError):
            fetch_jobs(category="developer", page=1)

    @patch("collectors.jobvision.requests.post")
    def test_fetch_jobs_invalid_json(self, mock_post):
        response = MagicMock()
        response.raise_for_status.return_value = None
        response.json.side_effect = ValueError("no json")
        mock_post.return_value = response

        with self.assertRaises(JobVisionAPIError):
            fetch_jobs(category="software", page=1)
class FetchAllJobsTests(unittest.TestCase):
    def setUp(self):
        patcher = patch("collectors.jobvision.REQUEST_DELAY", 0)
        patcher.start()
        self.addCleanup(patcher.stop)

    @patch("collectors.jobvision.fetch_job_detail", return_value={})
    @patch("collectors.jobvision.fetch_jobs")
    def test_paginates_all_pages(self, mock_fetch, mock_detail):
        mock_fetch.side_effect = [
            {"jobs": [{"id": 1}, {"id": 2}], "count": 5},
            {"jobs": [{"id": 3}, {"id": 4}], "count": 5},
            {"jobs": [{"id": 5}], "count": 5},
        ]

        jobs = fetch_all_jobs(category="software", page_size=2)

        self.assertEqual([j["id"] for j in jobs], [1, 2, 3, 4, 5])
        self.assertEqual(mock_fetch.call_count, 3)

    @patch("collectors.jobvision.fetch_jobs")
    def test_empty_first_page(self, mock_fetch):
        mock_fetch.return_value = {"jobs": [], "count": 0}

        jobs = fetch_all_jobs(category="software")

        self.assertEqual(jobs, [])
        mock_fetch.assert_called_once()

    @patch("collectors.jobvision.fetch_job_detail", return_value={})
    @patch("collectors.jobvision.fetch_jobs")
    def test_stops_on_empty_later_page(self, mock_fetch, mock_detail):
        mock_fetch.side_effect = [
            {"jobs": [{"id": 1}], "count": 60},
            {"jobs": [], "count": 60},
        ]

        jobs = fetch_all_jobs(category="software", page_size=30)

        self.assertEqual([j["id"] for j in jobs], [1])
        self.assertEqual(mock_fetch.call_count, 2)

    @patch("collectors.jobvision.fetch_job_detail", return_value={})
    @patch("collectors.jobvision.fetch_jobs")
    def test_deduplicates_across_pages(self, mock_fetch, mock_detail):
        mock_fetch.side_effect = [
            {"jobs": [{"id": 1}, {"id": 2}], "count": 4},
            {"jobs": [{"id": 2}, {"id": 3}], "count": 4},
        ]

        jobs = fetch_all_jobs(category="software", page_size=2)

        self.assertEqual([j["id"] for j in jobs], [1, 2, 3])

    @patch("collectors.jobvision.fetch_job_detail", return_value={})
    @patch("collectors.jobvision.fetch_jobs")
    def test_skips_jobs_without_id(self, mock_fetch, mock_detail):
        mock_fetch.return_value = {
            "jobs": [{"title": "no-id"}, {"id": 9}, "bad"],
            "count": 3,
        }

        jobs = fetch_all_jobs(category="software")

        self.assertEqual([j["id"] for j in jobs], [9])

    @patch("collectors.jobvision.fetch_job_detail", return_value={})
    @patch("collectors.jobvision.fetch_jobs")
    def test_limit_stops_early(self, mock_fetch, mock_detail):
        mock_fetch.side_effect = [
            {"jobs": [{"id": 1}, {"id": 2}, {"id": 3}], "count": 100},
            {"jobs": [{"id": 4}], "count": 100},
        ]

        jobs = fetch_all_jobs(category="software", page_size=3, limit=2)

        self.assertEqual([j["id"] for j in jobs], [1, 2])
        self.assertEqual(mock_fetch.call_count, 1)

    @patch("collectors.jobvision.fetch_job_detail", return_value={})
    @patch("collectors.jobvision.fetch_jobs")
    def test_max_pages(self, mock_fetch, mock_detail):
        mock_fetch.side_effect = [
            {"jobs": [{"id": 1}], "count": 90},
            {"jobs": [{"id": 2}], "count": 90},
            {"jobs": [{"id": 3}], "count": 90},
        ]

        jobs = fetch_all_jobs(category="software", page_size=30, max_pages=2)

        self.assertEqual([j["id"] for j in jobs], [1, 2])
        self.assertEqual(mock_fetch.call_count, 2)

    @patch("collectors.jobvision.fetch_all_jobs")
    def test_collector_delegates(self, mock_fetch_all):
        mock_fetch_all.return_value = [{"id": 1}]
        collector = JobVisionCollector()

        result = collector.fetch(category="software", limit=5)

        self.assertEqual([job["id"] for job in result], [1])
        mock_fetch_all.assert_called_once_with(
            category="software",
            max_pages=None,
            limit=5,
            report=collector.report,
        )
        # The category the job was collected from is remembered for ingestion.
        self.assertEqual(result[0]["_collected_category"], "software")


class ResilienceTests(unittest.TestCase):
    """One failing page, detail or category must not stop the whole run."""

    def setUp(self):
        patcher = patch("collectors.jobvision.REQUEST_DELAY", 0)
        patcher.start()
        self.addCleanup(patcher.stop)

    @patch("collectors.jobvision.time.sleep")
    @patch("collectors.jobvision.fetch_job_detail", return_value={})
    @patch("collectors.jobvision.fetch_jobs")
    def test_later_page_failure_keeps_earlier_jobs(self, mock_fetch, mock_detail, _sleep):
        mock_fetch.side_effect = [
            {"jobs": [{"id": 1}, {"id": 2}], "count": 6},
            JobVisionAPIError("boom"),
        ]
        report = FetchReport()

        jobs = fetch_all_jobs(category="developer", page_size=2, report=report)

        self.assertEqual([j["id"] for j in jobs], [1, 2])
        self.assertEqual(report.failed_pages, ["developer:2"])
        self.assertTrue(report.partial)

    @patch("collectors.jobvision.fetch_jobs", side_effect=JobVisionAPIError("down"))
    def test_first_page_failure_raises(self, _mock_fetch):
        with self.assertRaises(JobVisionAPIError):
            fetch_all_jobs(category="developer")

    @patch("collectors.jobvision.time.sleep")
    @patch("collectors.jobvision.fetch_job_detail")
    def test_detail_failure_keeps_list_item(self, mock_detail, _sleep):
        mock_detail.side_effect = [
            JobVisionAPIError("detail down"),
            RuntimeError("unexpected"),
            {"description": "full text"},
        ]
        report = FetchReport()

        with self.assertLogs("collectors.jobvision", level="WARNING"):
            jobs = enrich_jobs_with_details(
                [{"id": 1, "title": "a"}, {"id": 2, "title": "b"}, {"id": 3, "title": "c"}],
                report=report,
            )

        self.assertEqual(len(jobs), 3)
        self.assertNotIn("description", jobs[0])
        self.assertEqual(jobs[2]["description"], "full text")
        self.assertEqual(report.failed_details, ["1", "2"])

    @patch("collectors.jobvision.requests.get")
    def test_fetch_job_detail_handles_unexpected_shapes(self, mock_get):
        mock_get.return_value = _mock_response({"data": "not-a-dict"})
        self.assertEqual(fetch_job_detail("1"), {})

        mock_get.return_value = _mock_response(["not-a-dict"])
        self.assertEqual(fetch_job_detail("1"), {})

    @patch("collectors.jobvision.fetch_all_jobs")
    def test_collector_continues_after_a_failed_category(self, mock_fetch_all):
        mock_fetch_all.side_effect = [
            JobVisionAPIError("developer down"),
            [{"id": 5}],
        ]
        collector = JobVisionCollector()

        jobs = collector.fetch(categories=["developer", "network"])

        self.assertEqual([j["id"] for j in jobs], [5])
        self.assertEqual(jobs[0]["_collected_category"], "network")
        self.assertEqual(collector.report.failed_categories, ["developer"])

    @patch("collectors.jobvision.fetch_all_jobs", side_effect=JobVisionAPIError("down"))
    def test_collector_raises_when_every_category_fails(self, _mock_fetch_all):
        with self.assertRaises(JobVisionAPIError):
            JobVisionCollector().fetch(categories=["developer", "network"])

    @patch("collectors.jobvision.fetch_all_jobs")
    def test_same_job_in_two_categories_is_kept_once(self, mock_fetch_all):
        mock_fetch_all.side_effect = [[{"id": 1}], [{"id": 1}, {"id": 2}]]

        jobs = JobVisionCollector().fetch(categories=["developer", "network"])

        self.assertEqual([j["id"] for j in jobs], [1, 2])
        self.assertEqual(jobs[0]["_collected_category"], "developer")


if __name__ == "__main__":
    unittest.main()
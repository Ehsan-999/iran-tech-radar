from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field

import requests

from collectors.base import BaseCollector

logger = logging.getLogger(__name__)
JOBVISION_CATEGORIES = [
    "developer",
    "data-science",
    "ui-ux",
    "network",
    "software-qa",
]
JOBVISION_LIST_URL = "https://candidateapi.jobvision.ir/api/v1/JobPost/List"
DEFAULT_PAGE_SIZE = 30
DEFAULT_TIMEOUT = 20

# Retry / rate-limit handling. Values can be tuned through the environment.
MAX_RETRIES = int(os.environ.get("JOBVISION_MAX_RETRIES", "3"))
BACKOFF_SECONDS = float(os.environ.get("JOBVISION_BACKOFF_SECONDS", "1.0"))
REQUEST_DELAY = float(os.environ.get("JOBVISION_REQUEST_DELAY", "0.2"))
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
MAX_RETRY_AFTER_SECONDS = 60

HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json",
    "User-Agent": "Mozilla/5.0",
    "Origin": "https://jobvision.ir",
    "Referer": "https://jobvision.ir/",
}


class JobVisionAPIError(RuntimeError):
    """Raised when the JobVision API response cannot be used."""


@dataclass
class FetchReport:
    """What went wrong (if anything) during one collection run."""

    failed_pages: list[str] = field(default_factory=list)
    failed_details: list[str] = field(default_factory=list)
    failed_categories: list[str] = field(default_factory=list)
    stopped_early: list[str] = field(default_factory=list)

    @property
    def partial(self) -> bool:
        return bool(
            self.failed_pages
            or self.failed_details
            or self.failed_categories
            or self.stopped_early
        )

    def summary(self) -> str:
        return (
            f"failed_categories={len(self.failed_categories)} "
            f"failed_pages={len(self.failed_pages)} "
            f"failed_details={len(self.failed_details)} "
            f"stopped_early={len(self.stopped_early)}"
        )


def _retry_delay(attempt: int, response=None) -> float:
    """Exponential backoff, honouring a numeric Retry-After header."""
    retry_after = None
    if response is not None:
        try:
            retry_after = float(response.headers.get("Retry-After"))
        except (AttributeError, TypeError, ValueError):
            retry_after = None
    if retry_after is not None and retry_after >= 0:
        return min(retry_after, MAX_RETRY_AFTER_SECONDS)
    return BACKOFF_SECONDS * (2 ** (attempt - 1))


def _request_json(send, url: str, what: str, timeout: int, **kwargs):
    """
    Call ``send`` (requests.post / requests.get) and return the decoded JSON.

    Timeouts, connection errors, HTTP 429 and 5xx are retried with backoff.
    Everything else (4xx, invalid JSON) fails immediately.
    Always raises JobVisionAPIError on failure.
    """
    for attempt in range(1, MAX_RETRIES + 1):
        response = None
        retryable = False
        try:
            response = send(url, headers=HEADERS, timeout=timeout, **kwargs)
            response.raise_for_status()
            return response.json()
        except requests.Timeout as exc:
            error = JobVisionAPIError(f"JobVision request timed out ({what})")
            error.__cause__ = exc
            retryable = True
        except requests.ConnectionError as exc:
            error = JobVisionAPIError(f"JobVision connection failed ({what}): {exc}")
            error.__cause__ = exc
            retryable = True
        except requests.HTTPError as exc:
            failed = exc.response if exc.response is not None else response
            status = getattr(failed, "status_code", None)
            error = JobVisionAPIError(
                f"JobVision request failed ({what}): HTTP {status}"
            )
            error.__cause__ = exc
            retryable = status in RETRYABLE_STATUS_CODES
            response = failed
        except ValueError as exc:  # invalid JSON (requests' JSONDecodeError too)
            error = JobVisionAPIError(f"JobVision returned invalid JSON ({what})")
            error.__cause__ = exc
        except requests.RequestException as exc:
            error = JobVisionAPIError(f"JobVision request failed ({what}): {exc}")
            error.__cause__ = exc

        if not retryable or attempt == MAX_RETRIES:
            raise error

        delay = _retry_delay(attempt, response)
        logger.warning(
            "%s; retrying in %.1fs (attempt %s/%s)", error, delay, attempt, MAX_RETRIES
        )
        time.sleep(delay)


def fetch_jobs(
    category: str,
    page: int,
    page_size: int = DEFAULT_PAGE_SIZE,
    timeout: int = DEFAULT_TIMEOUT,
) -> dict:
    payload = {
        "jobCategoryUrlTitle": category,
        "pageSize": page_size,
        "requestedPage": page,
        "searchId": None,
        "sortBy": 1,
    }
    body = _request_json(
        requests.post,
        JOBVISION_LIST_URL,
        what=f"page={page}, category={category}",
        timeout=timeout,
        json=payload,
    )

    if not isinstance(body, dict):
        raise JobVisionAPIError("JobVision response root must be an object")

    data = body.get("data")
    if data is None:
        return {"jobs": [], "count": 0}
    if not isinstance(data, dict):
        raise JobVisionAPIError("JobVision response 'data' must be an object")

    jobs = data.get("jobPosts") or []
    if not isinstance(jobs, list):
        jobs = []

    raw_count = data.get("jobPostCount")
    try:
        count = int(raw_count) if raw_count is not None else 0
    except (TypeError, ValueError):
        count = len(jobs)

    return {"jobs": jobs, "count": max(count, 0)}


def _job_key(job: dict) -> str | None:
    if not isinstance(job, dict):
        return None
    job_id = job.get("id")
    if job_id is None or job_id == "":
        return None
    return str(job_id)


def fetch_all_jobs(
    category: str,
    page_size: int = DEFAULT_PAGE_SIZE,
    max_pages: int | None = None,
    limit: int | None = None,
    timeout: int = DEFAULT_TIMEOUT,
    report: FetchReport | None = None,
) -> list[dict]:
    """
    Fetch all pages for a category, skipping duplicate ids across pages.

    A failure on the first page raises JobVisionAPIError. A failure on a later
    page keeps what was already collected and is recorded in ``report``.
    """
    report = report if report is not None else FetchReport()
    all_jobs: list[dict] = []
    seen_ids: set[str] = set()

    def add_page(jobs: list) -> bool:
        """Add jobs from a page; return True once ``limit`` is reached."""
        for job in jobs:
            key = _job_key(job)
            if key is None or key in seen_ids:
                continue
            seen_ids.add(key)
            all_jobs.append(job)
            if limit is not None and len(all_jobs) >= limit:
                return True
        return False

    first = fetch_jobs(
        category=category,
        page=1,
        page_size=page_size,
        timeout=timeout,
    )
    reached_limit = add_page(first["jobs"])

    if not reached_limit and (first["jobs"] or first["count"]):
        total_pages = max((first["count"] + page_size - 1) // page_size, 1)
        if max_pages is not None:
            total_pages = min(total_pages, max_pages)

        for page in range(2, total_pages + 1):
            if REQUEST_DELAY:
                time.sleep(REQUEST_DELAY)
            try:
                result = fetch_jobs(
                    category=category,
                    page=page,
                    page_size=page_size,
                    timeout=timeout,
                )
            except JobVisionAPIError as exc:
                logger.error(
                    "Category %s page %s failed; keeping %s jobs collected so far: %s",
                    category,
                    page,
                    len(all_jobs),
                    exc,
                )
                report.failed_pages.append(f"{category}:{page}")
                break

            if not result["jobs"]:
                logger.warning(
                    "JobVision page %s returned no jobs; stopping pagination early",
                    page,
                )
                report.stopped_early.append(f"{category}:{page}")
                break

            if add_page(result["jobs"]):
                break

    return enrich_jobs_with_details(all_jobs, timeout=timeout, report=report)


JOBVISION_DETAIL_URL = (
    "https://candidateapi.jobvision.ir/api/v1/JobPost/Detail"
)


def fetch_job_detail(job_id: str, timeout: int = DEFAULT_TIMEOUT) -> dict:
    body = _request_json(
        requests.get,
        JOBVISION_DETAIL_URL,
        what=f"detail job={job_id}",
        timeout=timeout,
        params={"jobPostId": job_id},
    )

    if not isinstance(body, dict):
        return {}

    detail = body.get("data")

    if not isinstance(detail, dict):
        return {}

    return detail


def enrich_jobs_with_details(
    jobs: list[dict],
    timeout: int = DEFAULT_TIMEOUT,
    report: FetchReport | None = None,
) -> list[dict]:
    """Merge detail-API data into each list item. One failure never stops the rest."""
    enriched_jobs = []

    for job in jobs:
        job_id = _job_key(job)

        if not job_id:
            enriched_jobs.append(job)
            continue

        if REQUEST_DELAY:
            time.sleep(REQUEST_DELAY)

        try:
            detail = fetch_job_detail(job_id, timeout=timeout)
        except JobVisionAPIError as exc:
            logger.warning("%s", exc)
            detail = None
        except Exception:  # noqa: BLE001 - one bad job must not stop the run
            logger.exception("Unexpected error fetching detail for job %s", job_id)
            detail = None

        if detail:
            enriched_jobs.append({**job, **detail})
        else:
            if report is not None:
                report.failed_details.append(job_id)
            enriched_jobs.append(job)

    return enriched_jobs


class JobVisionCollector(BaseCollector):
    source = "jobvision"

    def __init__(self) -> None:
        self.report = FetchReport()

    def fetch(
        self,
        category: str | None = None,
        categories: list[str] | None = None,
        max_pages: int | None = None,
        limit: int | None = None,
        **kwargs,
    ) -> list[dict]:
        self.report = FetchReport()
        selected_categories = categories or (
            [category] if category else JOBVISION_CATEGORIES
        )

        all_jobs = []
        seen_ids = set()

        for selected_category in selected_categories:
            logger.info("Collecting category: %s", selected_category)

            try:
                jobs = fetch_all_jobs(
                    category=selected_category,
                    max_pages=max_pages,
                    limit=limit,
                    report=self.report,
                )
            except JobVisionAPIError as exc:
                logger.error("Category %s failed: %s", selected_category, exc)
                self.report.failed_categories.append(selected_category)
                continue

            for job in jobs:
                job_id = _job_key(job)

                if job_id is None or job_id in seen_ids:
                    continue

                seen_ids.add(job_id)
                job["_collected_category"] = selected_category
                all_jobs.append(job)

        if len(self.report.failed_categories) == len(selected_categories):
            raise JobVisionAPIError(
                "All JobVision categories failed: "
                + ", ".join(self.report.failed_categories)
            )

        logger.info("JobVision fetch finished: %s", self.report.summary())
        return all_jobs

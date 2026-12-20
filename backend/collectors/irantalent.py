from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass, field

import requests

from collectors.base import BaseCollector

logger = logging.getLogger(__name__)

IRANTALENT_SEARCH_URL = (
    "https://api.irantalent.com/api/v1/employer/position/search-by-slug"
)
IRANTALENT_DETAIL_URL = (
    "https://api.irantalent.com/api/v1/employer/position/{job_id}"
)
DEFAULT_TIMEOUT = 20

# Software Development / Programming category on IranTalent
DEFAULT_IRANTALENT_CATEGORIES = [
    "software-development-programming-artificial-intelligence",
]

MAX_RETRIES = int(os.environ.get("IRANTALENT_MAX_RETRIES", "3"))
BACKOFF_SECONDS = float(os.environ.get("IRANTALENT_BACKOFF_SECONDS", "1.0"))
REQUEST_DELAY = float(os.environ.get("IRANTALENT_REQUEST_DELAY", "0.2"))
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
MAX_RETRY_AFTER_SECONDS = 60

HEADERS = {
    "Accept": "application/json",
    "Content-Type": "application/json",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Origin": "https://www.irantalent.com",
    "Referer": "https://www.irantalent.com/",
}

_EXCLUDED_ROLE_TERMS = (
    "تبلیغات",
    "دیجیتال مارکتینگ",
    "بازاریابی",
    "برندینگ",
    "شبکه های اجتماعی",
    "ادمین سایت",
    "مدیر سایت",
    "مدیریت سایت",
    "پشتیبان سایت",
    "پشتیبانی سایت",
    "ادمین وب",
    "ادمین اینستاگرام",
    "تولید محتوا",
    "کارشناس سئو",
    "متخصص سئو",
    "سئو کار",
    "سئوکار",
    "سئو",
    "طراح گرافیک",
    "طراحی گرافیک",
    "گرافیست",
    "تدوینگر",
    "تدوین ویدئو",
    "کارشناس فروش",
    "مشاور فروش",
)

_EXCLUDED_ROLE_EN_RE = re.compile(
    r"(?<![a-z0-9])("
    r"seo|site\s*admin|advertising|marketing|digital\s+marketing|"
    r"social\s+media|content\s+(?:creator|writer|specialist|manager|marketing)|"
    r"graphic\s+design(?:er)?|copywriter|brand\s+(?:manager|specialist)"
    r")(?![a-z0-9])"
)

_EXCLUDED_CATEGORY_TERMS = (
    "بازاریابی",
    "برند",
    "دیجیتال مارکتینگ",
    "سئو",
    "تبلیغات",
    "روابط عمومی",
    "فروش",
    "گرافیک",
    "تولید محتوا",
    "منابع انسانی",
    "مالی و حسابداری",
    "حسابداری",
)

_PROGRAMMING_AI_PERSIAN_TERMS = (
    "برنامه نویس",
    "برنامه نویسی",
    "توسعه دهنده",
    "توسعه نرم افزار",
    "مهندس نرم افزار",
    "کارشناس نرم افزار",
    "فرانت اند",
    "بک اند",
    "فول استک",
    "هوش مصنوعی",
    "یادگیری ماشین",
    "یادگیری عمیق",
    "علم داده",
    "مهندس داده",
    "داده کاوی",
    "پردازش زبان طبیعی",
    "بینایی ماشین",
    "دواپس",
)

_PROGRAMMING_AI_EN_RE = re.compile(
    r"(?<![a-z0-9])("
    r"software\s+(?:engineer|developer|architect)|"
    r"web\s+developer|"
    r"(?:back[\s-]?end|front[\s-]?end|full[\s-]?stack)(?:\s+developer|\s+engineer)?|"
    r"(?:python|django|flask|fastapi|php|laravel|react|vue(?:\.?js)?|angular|node\.?js|nodejs|"
    r"javascript|typescript|java|c#|c\+\+|\.net|asp\.net|golang|go|flutter|kotlin|swift|"
    r"android|ios|mobile|embedded|delphi|odoo|ai|ml|data)\s+(?:developer|engineer|programmer)|"
    r"developer|programmer|coder|"
    r"ai\s+(?:engineer|specialist|researcher|developer)|"
    r"artificial\s+intelligence|machine\s+learning|deep\s+learning|"
    r"data\s+(?:scientist|engineer)|nlp|llm|computer\s+vision|mlops|devops|sre|sdet"
    r")(?![a-z0-9])"
)


def _normalize_filter_text(value: str) -> str:
    text = (
        value.replace("\u200c", " ")
        .replace("\u200d", " ")
        .replace("ي", "ی")
        .replace("ك", "ک")
    )
    return " ".join(text.split()).casefold()


def _extract_primary_category_text(job: dict) -> str:
    for key in ("job_categories", "job_category", "categories", "category"):
        val = job.get(key)
        if not val:
            continue
        first = val[0] if isinstance(val, list) and val else val
        if isinstance(first, dict):
            for label_key in ("title_farsi", "title_fa", "title", "name_farsi", "name", "slug"):
                lbl = first.get(label_key)
                if isinstance(lbl, str) and lbl.strip():
                    return lbl.strip()
        elif isinstance(first, str) and first.strip():
            return first.strip()
    return ""


def _is_programming_or_ai_job(job: dict) -> bool:
    """
    Keep only programmer / software engineering / AI / ML / Data / DevOps postings.
    Explicitly exclude SEO, marketing, advertising, content, graphic design, and admin roles.
    """
    if not isinstance(job, dict):
        return False

    parts: list[str] = []
    for key in ("title_farsi", "title_fa", "title", "title_en", "name", "position_title", "job_title"):
        val = job.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(val.strip())

    slug = job.get("slug")
    if isinstance(slug, str) and slug.strip():
        parts.append(slug.replace("-", " ").strip())

    role_text = _normalize_filter_text(" ".join(parts))
    if not role_text:
        return False

    if any(term in role_text for term in _EXCLUDED_ROLE_TERMS) or _EXCLUDED_ROLE_EN_RE.search(role_text):
        return False

    has_programming_role = any(term in role_text for term in _PROGRAMMING_AI_PERSIAN_TERMS) or bool(
        _PROGRAMMING_AI_EN_RE.search(role_text)
    )
    if not has_programming_role:
        return False

    primary_cat = _normalize_filter_text(_extract_primary_category_text(job))
    if primary_cat and any(term in primary_cat for term in _EXCLUDED_CATEGORY_TERMS):
        # Primary category belongs to marketing/SEO/advertising/etc. — only allow if title is unambiguously programming
        strict_dev_in_title = (
            "برنامه نویس" in role_text
            or "برنامه نویسی" in role_text
            or "توسعه دهنده" in role_text
            or "مهندس نرم افزار" in role_text
            or bool(re.search(r"(?<![a-z0-9])(developer|programmer|software\s+engineer)(?![a-z0-9])", role_text))
        )
        if not strict_dev_in_title:
            return False

    return True


class IranTalentAPIError(RuntimeError):
    """Raised when the IranTalent API response cannot be used."""


@dataclass
class FetchReport:
    """What went wrong (if anything) during one collection run."""

    failed_pages: list[str] = field(default_factory=list)
    failed_details: list[str] = field(default_factory=list)
    stopped_early: list[str] = field(default_factory=list)

    @property
    def partial(self) -> bool:
        return bool(
            self.failed_pages or self.failed_details or self.stopped_early
        )

    def summary(self) -> str:
        return (
            f"failed_pages={len(self.failed_pages)} "
            f"failed_details={len(self.failed_details)} "
            f"stopped_early={len(self.stopped_early)}"
        )


def _retry_delay(attempt: int, response=None) -> float:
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
    for attempt in range(1, MAX_RETRIES + 1):
        response = None
        retryable = False
        try:
            response = send(url, headers=HEADERS, timeout=timeout, **kwargs)
            response.raise_for_status()
            return response.json()
        except requests.Timeout as exc:
            error = IranTalentAPIError(f"IranTalent request timed out ({what})")
            error.__cause__ = exc
            retryable = True
        except requests.ConnectionError as exc:
            error = IranTalentAPIError(
                f"IranTalent connection failed ({what}): {exc}"
            )
            error.__cause__ = exc
            retryable = True
        except requests.HTTPError as exc:
            failed = exc.response if exc.response is not None else response
            status = getattr(failed, "status_code", None)
            error = IranTalentAPIError(
                f"IranTalent request failed ({what}): HTTP {status}"
            )
            error.__cause__ = exc
            retryable = status in RETRYABLE_STATUS_CODES
            response = failed
        except ValueError as exc:
            error = IranTalentAPIError(
                f"IranTalent returned invalid JSON ({what})"
            )
            error.__cause__ = exc
        except requests.RequestException as exc:
            error = IranTalentAPIError(f"IranTalent request failed ({what}): {exc}")
            error.__cause__ = exc

        if not retryable or attempt == MAX_RETRIES:
            raise error

        delay = _retry_delay(attempt, response)
        logger.warning(
            "%s; retrying in %.1fs (attempt %s/%s)", error, delay, attempt, MAX_RETRIES
        )
        time.sleep(delay)


def _job_key(job: dict) -> str | None:
    if not isinstance(job, dict):
        return None
    job_id = job.get("id")
    if job_id in (None, ""):
        return None
    return str(job_id)


def fetch_jobs(
    page: int = 1,
    category_slugs: list[str] | None = None,
    timeout: int = DEFAULT_TIMEOUT,
    extra_payload: dict | None = None,
) -> dict:
    """
    Fetch one page from IranTalent search-by-slug API.
    Defaults to software-development-programming-artificial-intelligence.
    """
    selected_slugs = (
        DEFAULT_IRANTALENT_CATEGORIES
        if category_slugs is None
        else category_slugs
    )
    payload: dict = {}
    if selected_slugs:
        payload["category_slugs"] = list(selected_slugs)
    if extra_payload:
        payload.update(extra_payload)

    params = {"page": page} if page > 1 else None
    body = _request_json(
        requests.post,
        IRANTALENT_SEARCH_URL,
        what=f"page={page}",
        timeout=timeout,
        params=params,
        json=payload,
    )

    if not isinstance(body, dict):
        raise IranTalentAPIError("IranTalent response root must be an object")

    data = body.get("data")
    if isinstance(data, dict):
        jobs = data.get("data") or []
        raw_total = data.get("total")
        last_page = data.get("last_page")
    elif isinstance(data, list):
        jobs = data
        raw_total = len(jobs)
        last_page = 1
    else:
        jobs = []
        raw_total = 0
        last_page = 1

    if not isinstance(jobs, list):
        jobs = []

    try:
        total = int(raw_total) if raw_total is not None else len(jobs)
    except (TypeError, ValueError):
        total = len(jobs)

    try:
        total_pages = int(last_page) if last_page is not None else 1
    except (TypeError, ValueError):
        total_pages = 1

    return {"jobs": jobs, "total": max(total, 0), "last_page": max(total_pages, 1)}


def fetch_job_detail(job_id: str, timeout: int = DEFAULT_TIMEOUT) -> dict:
    body = _request_json(
        requests.get,
        IRANTALENT_DETAIL_URL.format(job_id=job_id),
        what=f"detail job={job_id}",
        timeout=timeout,
    )
    return body if isinstance(body, dict) else {}


def _merge_list_and_detail(job: dict, detail: dict) -> dict:
    merged = {**job, **detail}
    if job.get("employment_type"):
        merged["_list_employment_type"] = job["employment_type"]
    if isinstance(job.get("company"), dict) and job["company"]:
        merged["company"] = job["company"]
    return merged


def enrich_jobs_with_details(
    jobs: list[dict],
    timeout: int = DEFAULT_TIMEOUT,
    report: FetchReport | None = None,
) -> list[dict]:
    enriched_jobs: list[dict] = []

    for job in jobs:
        job_id = _job_key(job)
        if not job_id:
            enriched_jobs.append(job)
            continue

        if REQUEST_DELAY:
            time.sleep(REQUEST_DELAY)

        try:
            detail = fetch_job_detail(job_id, timeout=timeout)
        except IranTalentAPIError as exc:
            logger.warning("%s", exc)
            detail = None
        except Exception:  # noqa: BLE001
            logger.exception("Unexpected error fetching detail for job %s", job_id)
            detail = None

        if detail:
            enriched_jobs.append(_merge_list_and_detail(job, detail))
        else:
            if report is not None:
                report.failed_details.append(job_id)
            enriched_jobs.append(job)

    return enriched_jobs


def fetch_all_jobs(
    category_slugs: list[str] | None = None,
    max_pages: int | None = None,
    limit: int | None = None,
    enrich_details: bool = True,
    timeout: int = DEFAULT_TIMEOUT,
    extra_payload: dict | None = None,
    report: FetchReport | None = None,
    only_programming_ai: bool | None = None,
) -> list[dict]:
    report = report if report is not None else FetchReport()
    should_filter = (category_slugs is None) if only_programming_ai is None else only_programming_ai
    all_jobs: list[dict] = []
    seen_ids: set[str] = set()

    def add_page(jobs: list) -> tuple[int, bool]:
        unseen = 0
        for job in jobs:
            key = _job_key(job)
            if key is None or key in seen_ids:
                continue
            seen_ids.add(key)
            unseen += 1
            if should_filter and not _is_programming_or_ai_job(job):
                continue
            all_jobs.append(job)
            if limit is not None and len(all_jobs) >= limit:
                return unseen, True
        return unseen, False

    first = fetch_jobs(
        page=1,
        category_slugs=category_slugs,
        timeout=timeout,
        extra_payload=extra_payload,
    )
    _, reached_limit = add_page(first["jobs"])

    if not reached_limit and first["jobs"]:
        total_pages = first["last_page"]
        if max_pages is not None:
            total_pages = min(total_pages, max_pages)

        for page in range(2, total_pages + 1):
            if REQUEST_DELAY:
                time.sleep(REQUEST_DELAY)
            try:
                result = fetch_jobs(
                    page=page,
                    category_slugs=category_slugs,
                    timeout=timeout,
                    extra_payload=extra_payload,
                )
            except IranTalentAPIError as exc:
                logger.error(
                    "IranTalent page %s failed; keeping %s jobs: %s",
                    page,
                    len(all_jobs),
                    exc,
                )
                report.failed_pages.append(str(page))
                break

            if not result["jobs"]:
                report.stopped_early.append(str(page))
                break

            unseen, reached_limit = add_page(result["jobs"])
            if unseen == 0:
                report.stopped_early.append(str(page))
                break
            if reached_limit:
                break

    if not enrich_details:
        return all_jobs

    enriched = enrich_jobs_with_details(all_jobs, timeout=timeout, report=report)
    if should_filter:
        return [job for job in enriched if _is_programming_or_ai_job(job)]
    return enriched


class IranTalentCollector(BaseCollector):
    source = "irantalent"

    def __init__(self) -> None:
        self.report = FetchReport()

    def fetch(
        self,
        category_slugs: list[str] | None = None,
        max_pages: int | None = None,
        limit: int | None = None,
        enrich_details: bool = True,
        extra_payload: dict | None = None,
        category: str | None = "software-development",
        only_programming_ai: bool | None = None,
        **kwargs,
    ) -> list[dict]:
        self.report = FetchReport()
        logger.info(
            "Collecting IranTalent software-dev jobs (max_pages=%s, limit=%s)",
            max_pages,
            limit,
        )

        jobs = fetch_all_jobs(
            category_slugs=category_slugs,
            max_pages=max_pages,
            limit=limit,
            enrich_details=enrich_details,
            extra_payload=extra_payload,
            report=self.report,
            only_programming_ai=only_programming_ai,
        )

        if category:
            for job in jobs:
                job["_collected_category"] = category

        logger.info("IranTalent fetch finished: %s", self.report.summary())
        return jobs

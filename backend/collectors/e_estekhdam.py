from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass, field

import requests

from collectors.base import BaseCollector

logger = logging.getLogger(__name__)

EESTEKHDAM_BASE_URL = "https://www.e-estekhdam.com"
EESTEKHDAM_LIST_URL = f"{EESTEKHDAM_BASE_URL}/search-api/search"
EESTEKHDAM_DETAIL_URL = f"{EESTEKHDAM_BASE_URL}/search-api/jobs/{{job_code}}"
EESTEKHDAM_COMPANY_URL = f"{EESTEKHDAM_BASE_URL}/search-api/companies/{{company_code}}"
DEFAULT_TIMEOUT = 20

# Programmer & AI jobs on e-estekhdam (includes برنامه نویس and متخصص/کارشناس هوش مصنوعی)
DEFAULT_SOFTWARE_POSITIONS = [
    "برنامه-نویس",
]

# Retry / rate-limit handling. Values can be tuned through the environment.
MAX_RETRIES = int(os.environ.get("EESTEKHDAM_MAX_RETRIES", "3"))
BACKOFF_SECONDS = float(os.environ.get("EESTEKHDAM_BACKOFF_SECONDS", "1.0"))
REQUEST_DELAY = float(os.environ.get("EESTEKHDAM_REQUEST_DELAY", "0.2"))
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
    "Origin": EESTEKHDAM_BASE_URL,
    "Referer": f"{EESTEKHDAM_BASE_URL}/",
}

_URL_CODE_RE = re.compile(r"^/(k[a-zA-Z0-9]+)(?:-|$)")
_COMPANY_CODE_RE = re.compile(r"^/company/([a-zA-Z0-9]+)(?:-|$)")

_EXCLUDED_ROLE_TERMS = (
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
)
_EXCLUDED_ROLE_EN_RE = re.compile(r"(?<![a-z0-9])(seo|site\s*admin)(?![a-z0-9])")

_PROGRAMMING_AI_PERSIAN_TERMS = (
    "برنامه نویس",
    "برنامه نویسی",
    "توسعه دهنده",
    "توسعه نرم افزار",
    "مهندس نرم افزار",
    "فرانت اند",
    "بک اند",
    "فول استک",
    "هوش مصنوعی",
    "یادگیری ماشین",
    "یادگیری عمیق",
    "علم داده",
    "مهندس داده",
    "تحلیلگر داده",
    "پردازش زبان طبیعی",
    "بینایی ماشین",
    "دواپس",
)
_PROGRAMMING_AI_EN_RE = re.compile(
    r"(?<![a-z0-9])("
    r"software\s+(?:engineer|developer|architect)|"
    r"web\s+developer|"
    r"(?:back[\s-]?end|front[\s-]?end|full[\s-]?stack)(?:\s+developer|\s+engineer)?|"
    r"(?:python|django|flask|php|laravel|react|vue(?:\.?js)?|angular|node\.?js|java|c#|c\+\+|\.net|asp\.net|golang|go|flutter|android|ios|mobile|embedded|delphi|wordpress|odoo|ai|ml)\s+(?:developer|engineer|programmer)|"
    r"developer|programmer|"
    r"ai\s+(?:engineer|specialist|researcher)|"
    r"artificial\s+intelligence|machine\s+learning|deep\s+learning|"
    r"data\s+(?:scientist|engineer)|nlp|llm|computer\s+vision|mlops|devops"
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


def _is_programming_or_ai_job(job: dict) -> bool:
    """
    Keep only programmer / software developer and AI / ML postings.
    Explicitly exclude site-admin, SEO, content, and graphic design roles.
    """
    if not isinstance(job, dict):
        return False

    parts: list[str] = []
    for key in ("_list_short_title", "short_title", "shortTitle", "title"):
        val = job.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(val.strip())

    for pos_key in ("positions", "_list_positions"):
        pos_list = job.get(pos_key)
        if isinstance(pos_list, list):
            for p in pos_list:
                if isinstance(p, str) and p.strip():
                    parts.append(p.strip())

    role_text = _normalize_filter_text(" ".join(parts))
    if not role_text:
        return False

    if any(term in role_text for term in _EXCLUDED_ROLE_TERMS) or _EXCLUDED_ROLE_EN_RE.search(role_text):
        return False

    return any(term in role_text for term in _PROGRAMMING_AI_PERSIAN_TERMS) or bool(
        _PROGRAMMING_AI_EN_RE.search(role_text)
    )


class EEstekhdamAPIError(RuntimeError):
    """Raised when the e-estekhdam API response cannot be used."""


@dataclass
class FetchReport:
    """What went wrong (if anything) during one collection run."""

    failed_pages: list[str] = field(default_factory=list)
    failed_details: list[str] = field(default_factory=list)
    failed_companies: list[str] = field(default_factory=list)
    stopped_early: list[str] = field(default_factory=list)

    @property
    def partial(self) -> bool:
        return bool(
            self.failed_pages
            or self.failed_details
            or self.failed_companies
            or self.stopped_early
        )

    def summary(self) -> str:
        return (
            f"failed_pages={len(self.failed_pages)} "
            f"failed_details={len(self.failed_details)} "
            f"failed_companies={len(self.failed_companies)} "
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
    Always raises EEstekhdamAPIError on failure.
    """
    for attempt in range(1, MAX_RETRIES + 1):
        response = None
        retryable = False
        try:
            response = send(url, headers=HEADERS, timeout=timeout, **kwargs)
            response.raise_for_status()
            return response.json()
        except requests.Timeout as exc:
            error = EEstekhdamAPIError(f"e-estekhdam request timed out ({what})")
            error.__cause__ = exc
            retryable = True
        except requests.ConnectionError as exc:
            error = EEstekhdamAPIError(
                f"e-estekhdam connection failed ({what}): {exc}"
            )
            error.__cause__ = exc
            retryable = True
        except requests.HTTPError as exc:
            failed = exc.response if exc.response is not None else response
            status = getattr(failed, "status_code", None)
            error = EEstekhdamAPIError(
                f"e-estekhdam request failed ({what}): HTTP {status}"
            )
            error.__cause__ = exc
            retryable = status in RETRYABLE_STATUS_CODES
            response = failed
        except ValueError as exc:
            error = EEstekhdamAPIError(
                f"e-estekhdam returned invalid JSON ({what})"
            )
            error.__cause__ = exc
        except requests.RequestException as exc:
            error = EEstekhdamAPIError(
                f"e-estekhdam request failed ({what}): {exc}"
            )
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
    if job_id not in (None, ""):
        return str(job_id)
    uuid = job.get("uuid")
    if uuid not in (None, ""):
        return str(uuid)
    return None


def _detail_job_code(job: dict) -> str | None:
    """Resolve the /search-api/jobs/{job_code} identifier (e.g. 'kc3f1c')."""
    if not isinstance(job, dict):
        return None

    url = job.get("url")
    if isinstance(url, str):
        match = _URL_CODE_RE.match(url.strip())
        if match:
            return match.group(1)

    uuid = job.get("uuid")
    if uuid not in (None, ""):
        text = str(uuid).strip()
        if text:
            return text if text.startswith("k") else f"k{text}"

    return None


def _company_code(job: dict) -> str | None:
    """Extract the /search-api/companies/{code} id from employer.url."""
    if not isinstance(job, dict):
        return None
    employer = job.get("employer")
    if not isinstance(employer, dict):
        return None
    url = employer.get("url")
    if isinstance(url, str):
        match = _COMPANY_CODE_RE.match(url.strip())
        if match:
            return match.group(1)
    return None


def fetch_jobs(
    page: int = 1,
    positions: list[str] | None = None,
    timeout: int = DEFAULT_TIMEOUT,
    extra_payload: dict | None = None,
) -> dict:
    """
    Fetch a single search page from e-estekhdam (POST /search-api/search).
    Defaults to software development & programming positions.
    """
    selected_positions = (
        DEFAULT_SOFTWARE_POSITIONS if positions is None else positions
    )
    payload: dict = {}
    if selected_positions:
        payload["position"] = list(selected_positions)
    if extra_payload:
        payload.update(extra_payload)

    body = _request_json(
        requests.post,
        EESTEKHDAM_LIST_URL,
        what=f"page={page}",
        timeout=timeout,
        params={"page": page},
        json=payload,
    )

    if not isinstance(body, dict):
        raise EEstekhdamAPIError("e-estekhdam response root must be an object")

    if body.get("ok") is False:
        raise EEstekhdamAPIError(
            f"e-estekhdam API returned error status: {body.get('status')}"
        )

    jobs = body.get("data")
    if jobs is None:
        jobs = []
    elif not isinstance(jobs, list):
        raise EEstekhdamAPIError("e-estekhdam response 'data' must be a list")

    meta = body.get("meta")
    if not isinstance(meta, dict):
        meta = {}

    return {"jobs": jobs, "meta": meta}


def fetch_job_detail(job_code: str, timeout: int = DEFAULT_TIMEOUT) -> dict:
    """
    Fetch full details for a single posting using its path code (e.g. 'kc3f1c')
    or raw uuid (e.g. 'c3f1c').
    """
    code = str(job_code).strip()
    if not code:
        return {}
    if not code.startswith("k"):
        code = f"k{code}"

    body = _request_json(
        requests.get,
        EESTEKHDAM_DETAIL_URL.format(job_code=code),
        what=f"detail job={code}",
        timeout=timeout,
    )

    if not isinstance(body, dict) or body.get("ok") is False:
        return {}

    detail = body.get("data")
    if not isinstance(detail, dict):
        return {}

    meta = body.get("meta")
    canonical = meta.get("canonical") if isinstance(meta, dict) else None
    if canonical:
        detail = {**detail, "_canonical_url": canonical}

    return detail


def fetch_company_detail(company_code: str, timeout: int = DEFAULT_TIMEOUT) -> dict:
    """Fetch company profile and description from /search-api/companies/{code}."""
    code = str(company_code).strip()
    if not code:
        return {}

    body = _request_json(
        requests.get,
        EESTEKHDAM_COMPANY_URL.format(company_code=code),
        what=f"company={code}",
        timeout=timeout,
    )

    if not isinstance(body, dict) or body.get("ok") is False:
        return {}

    company_data = body.get("data")
    if not isinstance(company_data, dict):
        return {}

    return company_data


def _merge_list_and_detail(
    job: dict,
    detail: dict,
    company_detail: dict | None = None,
) -> dict:
    """
    Merge detail fields onto a list item while preserving list-only Persian
    fields that the detail endpoint overwrites with codes or dicts.
    """
    merged = {**job, **detail}

    if isinstance(job.get("contract"), list) and job.get("contract"):
        merged["_list_contract"] = job["contract"]

    if isinstance(job.get("location"), str) and job["location"].strip():
        merged["_list_location"] = job["location"].strip()

    if isinstance(job.get("provinces"), list) and job.get("provinces"):
        merged["_list_provinces"] = job["provinces"]

    if isinstance(job.get("positions"), list) and job.get("positions"):
        merged["_list_positions"] = job["positions"]

    if isinstance(job.get("short_title"), str) and job["short_title"].strip():
        merged["_list_short_title"] = job["short_title"].strip()

    if isinstance(company_detail, dict) and company_detail:
        merged["_company_detail"] = company_detail

    return merged


def enrich_jobs_with_details(
    jobs: list[dict],
    timeout: int = DEFAULT_TIMEOUT,
    include_company_details: bool = True,
    report: FetchReport | None = None,
) -> list[dict]:
    """
    Merge job detail and company profile data into each list item.
    One failure never stops the rest.
    """
    enriched_jobs: list[dict] = []
    company_cache: dict[str, dict] = {}

    for job in jobs:
        job_code = _detail_job_code(job)
        job_id = _job_key(job) or job_code

        if not job_code:
            enriched_jobs.append(job)
            continue

        if REQUEST_DELAY:
            time.sleep(REQUEST_DELAY)

        try:
            detail = fetch_job_detail(job_code, timeout=timeout)
        except EEstekhdamAPIError as exc:
            logger.warning("%s", exc)
            detail = None
        except Exception:  # noqa: BLE001 - one bad job must not stop the run
            logger.exception("Unexpected error fetching detail for job %s", job_id)
            detail = None

        if not detail:
            if report is not None and job_id:
                report.failed_details.append(job_id)
            enriched_jobs.append(job)
            continue

        company_detail: dict | None = None
        if include_company_details:
            comp_code = _company_code(detail)
            if comp_code:
                if comp_code in company_cache:
                    company_detail = company_cache[comp_code]
                else:
                    if REQUEST_DELAY:
                        time.sleep(REQUEST_DELAY)
                    try:
                        company_detail = fetch_company_detail(
                            comp_code, timeout=timeout
                        )
                        company_cache[comp_code] = company_detail
                    except EEstekhdamAPIError as exc:
                        logger.warning("%s", exc)
                        if report is not None:
                            report.failed_companies.append(comp_code)
                    except Exception:  # noqa: BLE001
                        logger.exception(
                            "Unexpected error fetching company %s", comp_code
                        )
                        if report is not None:
                            report.failed_companies.append(comp_code)

        enriched_jobs.append(_merge_list_and_detail(job, detail, company_detail))

    return enriched_jobs


def fetch_all_jobs(
    positions: list[str] | None = None,
    max_pages: int | None = None,
    limit: int | None = None,
    enrich_details: bool = True,
    include_company_details: bool = True,
    timeout: int = DEFAULT_TIMEOUT,
    extra_payload: dict | None = None,
    report: FetchReport | None = None,
    only_programming_ai: bool | None = None,
) -> list[dict]:
    """
    Fetch pages sequentially starting from page=1, deduplicating by job id.

    A failure on page 1 raises EEstekhdamAPIError. Failures on subsequent pages
    preserve already-collected postings and record the page in ``report``.
    """
    report = report if report is not None else FetchReport()
    should_filter = (positions is None) if only_programming_ai is None else only_programming_ai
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
        positions=positions,
        timeout=timeout,
        extra_payload=extra_payload,
    )
    _, reached_limit = add_page(first["jobs"])

    if not reached_limit and first["jobs"] and (max_pages is None or max_pages > 1):
        page = 2
        while max_pages is None or page <= max_pages:
            if REQUEST_DELAY:
                time.sleep(REQUEST_DELAY)

            try:
                result = fetch_jobs(
                    page=page,
                    positions=positions,
                    timeout=timeout,
                    extra_payload=extra_payload,
                )
            except EEstekhdamAPIError as exc:
                logger.error(
                    "e-estekhdam page %s failed; keeping %s jobs collected so far: %s",
                    page,
                    len(all_jobs),
                    exc,
                )
                report.failed_pages.append(str(page))
                break

            if not result["jobs"]:
                logger.info("e-estekhdam page %s returned no jobs; stopping", page)
                break

            unseen, reached_limit = add_page(result["jobs"])
            if unseen == 0:
                logger.warning(
                    "e-estekhdam page %s yielded no new jobs; stopping pagination",
                    page,
                )
                report.stopped_early.append(str(page))
                break

            if reached_limit:
                break

            page += 1

    if not enrich_details:
        return all_jobs

    return enrich_jobs_with_details(
        all_jobs,
        timeout=timeout,
        include_company_details=include_company_details,
        report=report,
    )


class EEstekhdamCollector(BaseCollector):
    source = "e_estekhdam"

    def __init__(self) -> None:
        self.report = FetchReport()

    def fetch(
        self,
        positions: list[str] | None = None,
        max_pages: int | None = None,
        limit: int | None = None,
        enrich_details: bool = True,
        include_company_details: bool = True,
        extra_payload: dict | None = None,
        category: str | None = "software-development",
        only_programming_ai: bool | None = None,
        **kwargs,
    ) -> list[dict]:
        self.report = FetchReport()
        logger.info(
            "Collecting e-estekhdam programmer & AI jobs (max_pages=%s, limit=%s)",
            max_pages,
            limit,
        )

        jobs = fetch_all_jobs(
            positions=positions,
            max_pages=max_pages,
            limit=limit,
            enrich_details=enrich_details,
            include_company_details=include_company_details,
            extra_payload=extra_payload,
            report=self.report,
            only_programming_ai=only_programming_ai,
        )

        if category:
            for job in jobs:
                job["_collected_category"] = category

        logger.info("e-estekhdam fetch finished: %s", self.report.summary())
        return jobs

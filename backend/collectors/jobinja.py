from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import atexit
import logging
import os
import queue
import random
import re
import threading
import time
from urllib.parse import urlencode, urljoin

from bs4 import BeautifulSoup
import requests

from collectors.base import BaseCollector

logger = logging.getLogger(__name__)

JOBINJA_BASE_URL = "https://jobinja.ir"
JOBINJA_LIST_URL = f"{JOBINJA_BASE_URL}/jobs"
JOBINJA_CATEGORY_URL = f"{JOBINJA_BASE_URL}/jobs/category/{{category_slug}}"

# Software Engineering & Programming category on Jobinja
DEFAULT_JOBINJA_CATEGORY = "وب، برنامه‌نویسی و نرم‌افزار"
DEFAULT_JOBINJA_CATEGORY_SLUG = "web-programming-software-jobs"
DEFAULT_TIMEOUT = 20

# Retry / concurrency / anti-bot cookie tuning via environment variables
DEFAULT_SAFETY_MAX_PAGES = int(os.environ.get("JOBINJA_SAFETY_MAX_PAGES") or "200")
MAX_RETRIES = int(os.environ.get("JOBINJA_MAX_RETRIES") or "3")
BACKOFF_SECONDS = float(os.environ.get("JOBINJA_BACKOFF_SECONDS") or "1.0")
REQUEST_DELAY = float(os.environ.get("JOBINJA_REQUEST_DELAY") or "0.8")
REQUEST_JITTER = float(os.environ.get("JOBINJA_REQUEST_JITTER") or "0.35")
MAX_WORKERS = int(os.environ.get("JOBINJA_MAX_WORKERS") or "2")
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
MAX_RETRY_AFTER_SECONDS = 60

AUTO_SOLVE_CHALLENGE = (
    os.environ.get("JOBINJA_AUTO_SOLVE_CHALLENGE", "true").strip().casefold()
    not in ("0", "false", "no", "off")
)
CHALLENGE_TIMEOUT = float(os.environ.get("JOBINJA_CHALLENGE_TIMEOUT") or "30")
MAX_CHALLENGE_SOLVES = int(os.environ.get("JOBINJA_MAX_CHALLENGE_SOLVES") or "3")
USE_CURL_CFFI = (
    os.environ.get("JOBINJA_USE_CURL_CFFI", "true").strip().casefold()
    not in ("0", "false", "no", "off")
)

HEADERS = {
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,*/*;q=0.8"
    ),
    "Accept-Language": "fa-IR,fa;q=0.9,en-US;q=0.8,en;q=0.7",
    "User-Agent": os.environ.get(
        "JOBINJA_USER_AGENT",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36",
    ),
    "Referer": f"{JOBINJA_BASE_URL}/",
}

_JOB_URL_RE = re.compile(r"/companies/([^/]+)/jobs/([^/?#]+)(?:/([^/?#]+))?")
_PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


class JobinjaAPIError(RuntimeError):
    """Raised when Jobinja HTML cannot be fetched or is blocked by anti-bot."""


@dataclass
class FetchReport:
    """What went wrong (if anything) and why pagination stopped during one run."""

    failed_pages: list[str] = field(default_factory=list)
    failed_details: list[str] = field(default_factory=list)
    stopped_early: list[str] = field(default_factory=list)
    stop_reason: str = ""
    page_stats: list[dict] = field(default_factory=list)
    challenge_solves: int = 0

    @property
    def partial(self) -> bool:
        return bool(
            self.failed_pages or self.failed_details or self.stopped_early
        )

    def summary(self) -> str:
        return (
            f"pages={len(self.page_stats)} "
            f"stop_reason={self.stop_reason or 'completed'} "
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


def _is_arvancloud_challenge(html: str) -> bool:
    if not html:
        return False
    return (
        "__arcsrcc" in html
        or "window.AR_Key" in html
        or "Checking your browser before accessing the website" in html
        or "در حال بررسی مرورگر" in html
    )


def _parse_cookie_string(cookie_str: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for part in str(cookie_str or "").split(";"):
        chunk = part.strip()
        if not chunk or "=" not in chunk:
            continue
        name, value = chunk.split("=", 1)
        name = name.strip()
        if name:
            parsed[name] = value.strip()
    return parsed


def _create_http_session():
    if USE_CURL_CFFI:
        try:
            from curl_cffi import requests as cffi_requests

            return cffi_requests.Session(impersonate="chrome")
        except ImportError:
            pass

    session_cls = getattr(requests, "Session", None)
    if callable(session_cls):
        return session_cls()
    return None


def _build_url_with_params(url: str, params: dict | None = None) -> str:
    if not params:
        return url
    query = urlencode(params, doseq=True)
    if not query:
        return url
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}{query}"


def _looks_like_ready_jobinja_html(html: str) -> bool:
    if not html or _is_arvancloud_challenge(html):
        return False
    return (
        "c-jobListView" in html
        or "c-jobView" in html
        or "c-header" in html
        or "جابینجا" in html
    )


class _PlaywrightBrowserWorker:
    """
    Runs a single headless Chromium session on a dedicated worker thread so
    sync_playwright greenlet affinity is respected across ThreadPoolExecutor workers.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._requests: queue.Queue = queue.Queue()
        self._playwright_missing = False

    def _ensure_started(self) -> bool:
        with self._lock:
            if self._playwright_missing:
                return False
            if self._thread is not None and self._thread.is_alive():
                return True

            try:
                import playwright.sync_api  # noqa: F401
            except ImportError:
                self._playwright_missing = True
                return False

            ready_event = threading.Event()
            start_error: list[BaseException] = []

            def worker_loop() -> None:
                from playwright.sync_api import sync_playwright

                browser = None
                context = None
                page = None
                current_ua = HEADERS["User-Agent"]

                try:
                    with sync_playwright() as p:
                        browser = p.chromium.launch(
                            headless=True,
                            args=[
                                "--disable-blink-features=AutomationControlled",
                                "--no-sandbox",
                            ],
                        )
                        context = browser.new_context(locale="fa-IR")
                        page = context.new_page()
                        page.add_init_script(
                            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
                        )
                        try:
                            current_ua = str(
                                page.evaluate("navigator.userAgent") or HEADERS["User-Agent"]
                            )
                        except Exception:  # noqa: BLE001
                            current_ua = HEADERS["User-Agent"]
                        ready_event.set()

                        while True:
                            item = self._requests.get()
                            if item is None:
                                break
                            op, payload, reply_q = item
                            if op == "close":
                                reply_q.put((True, None))
                                break
                            try:
                                result = self._handle_op(
                                    op=op,
                                    payload=payload,
                                    page=page,
                                    context=context,
                                    default_ua=current_ua,
                                )
                                reply_q.put((True, result))
                            except BaseException as exc:  # noqa: BLE001
                                reply_q.put((False, exc))
                except BaseException as exc:  # noqa: BLE001
                    start_error.append(exc)
                    ready_event.set()
                finally:
                    if browser is not None:
                        try:
                            browser.close()
                        except Exception:  # noqa: BLE001
                            pass

            self._thread = threading.Thread(
                target=worker_loop,
                name="jobinja-playwright-worker",
                daemon=True,
            )
            self._thread.start()
            ready_event.wait(timeout=30)
            if start_error:
                logger.warning("Playwright Chromium startup failed: %s", start_error[0])
                self._thread = None
                return False
            return self._thread.is_alive()

    @staticmethod
    def _wait_until_page_ready(page, context, timeout: float, default_ua: str) -> dict | None:
        deadline = time.monotonic() + max(5.0, float(timeout))
        settle_deadline: float | None = None

        while time.monotonic() < deadline:
            html = page.content()
            cookies = {
                c["name"]: c["value"]
                for c in context.cookies()
                if c.get("name")
            }
            if _looks_like_ready_jobinja_html(html):
                resolved_ua = page.evaluate("navigator.userAgent")
                return {
                    "cookies": cookies,
                    "user_agent": str(resolved_ua or default_ua),
                    "html": html,
                }
            if html and not _is_arvancloud_challenge(html):
                if settle_deadline is None:
                    settle_deadline = min(deadline, time.monotonic() + 2.5)
                elif time.monotonic() >= settle_deadline:
                    resolved_ua = page.evaluate("navigator.userAgent")
                    return {
                        "cookies": cookies,
                        "user_agent": str(resolved_ua or default_ua),
                        "html": html,
                    }
            else:
                settle_deadline = None

            page.wait_for_timeout(400)

        return None

    def _handle_op(self, op: str, payload: dict, page, context, default_ua: str):
        url = payload["url"]
        timeout = float(payload.get("timeout") or CHALLENGE_TIMEOUT)
        timeout_ms = max(5000, int(timeout * 1000))

        if op == "navigate":
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            return self._wait_until_page_ready(page, context, timeout, default_ua)

        if op == "fetch_html":
            current_url = page.url or ""
            if current_url.startswith(JOBINJA_BASE_URL):
                fetched = page.evaluate(
                    """async (targetUrl) => {
                        const resp = await fetch(targetUrl, {
                            credentials: "include",
                            headers: { "Accept": "text/html,application/xhtml+xml,*/*;q=0.8" }
                        });
                        return { status: resp.status, text: await resp.text() };
                    }""",
                    url,
                )
                status = int((fetched or {}).get("status") or 0)
                text = str((fetched or {}).get("text") or "")
                if 200 <= status < 400 and text and not _is_arvancloud_challenge(text):
                    return {
                        "status": status,
                        "html": text,
                        "cookies": {
                            c["name"]: c["value"]
                            for c in context.cookies()
                            if c.get("name")
                        },
                        "user_agent": str(page.evaluate("navigator.userAgent") or default_ua),
                    }

            # Fallback to full browser navigation if fetch hit challenge or status >= 400
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            resolved = self._wait_until_page_ready(page, context, timeout, default_ua)
            if resolved:
                return {"status": 200, **resolved}
            raise JobinjaAPIError(
                f"Jobinja browser navigation could not bypass ArvanCloud challenge ({url})"
            )

        return None

    def navigate(self, url: str, timeout: float = CHALLENGE_TIMEOUT) -> dict | None:
        if not self._ensure_started():
            return None
        reply_q: queue.Queue = queue.Queue(maxsize=1)
        self._requests.put(("navigate", {"url": url, "timeout": timeout}, reply_q))
        ok, result = reply_q.get(timeout=max(10.0, float(timeout) + 15.0))
        if not ok:
            logger.warning("Playwright ArvanCloud challenge attempt failed: %s", result)
            return None
        return result

    def fetch_html(self, url: str, timeout: float = DEFAULT_TIMEOUT) -> dict:
        if not self._ensure_started():
            raise JobinjaAPIError(
                "Playwright is not installed; cannot fetch Jobinja via browser transport."
            )
        reply_q: queue.Queue = queue.Queue(maxsize=1)
        self._requests.put(("fetch_html", {"url": url, "timeout": timeout}, reply_q))
        ok, result = reply_q.get(timeout=max(15.0, float(timeout) + 20.0))
        if not ok:
            if isinstance(result, JobinjaAPIError):
                raise result
            raise JobinjaAPIError(f"Jobinja browser fetch failed ({url}): {result}")
        return result

    def close(self) -> None:
        with self._lock:
            thread = self._thread
            if thread is None or not thread.is_alive():
                self._thread = None
                return
            reply_q: queue.Queue = queue.Queue(maxsize=1)
            self._requests.put(("close", {}, reply_q))
            try:
                reply_q.get(timeout=5.0)
            except queue.Empty:
                pass
            thread.join(timeout=5.0)
            self._thread = None


_PLAYWRIGHT_WORKER: _PlaywrightBrowserWorker | None = None
_PLAYWRIGHT_WORKER_LOCK = threading.Lock()


def _get_playwright_worker() -> _PlaywrightBrowserWorker:
    global _PLAYWRIGHT_WORKER
    with _PLAYWRIGHT_WORKER_LOCK:
        if _PLAYWRIGHT_WORKER is None:
            _PLAYWRIGHT_WORKER = _PlaywrightBrowserWorker()
            atexit.register(_PLAYWRIGHT_WORKER.close)
        return _PLAYWRIGHT_WORKER


def close_browser_worker() -> None:
    with _PLAYWRIGHT_WORKER_LOCK:
        if _PLAYWRIGHT_WORKER is not None:
            _PLAYWRIGHT_WORKER.close()


def solve_arvancloud_challenge(
    target_url: str,
    timeout: float = CHALLENGE_TIMEOUT,
    user_agent: str | None = None,
) -> dict | None:
    """
    Solve ArvanCloud JS browser challenge using a persistent Playwright Chromium
    worker when installed.

    Returns ``{"cookies": {name: value}, "user_agent": str, "html": str}`` on success,
    or ``None`` if Playwright is unavailable or the challenge does not clear.
    """
    return _get_playwright_worker().navigate(target_url, timeout=timeout)


class JobinjaSessionManager:
    """
    Shared HTTP session, thread-safe rate limiter, cookie persistence, and
    coordinated single-flight ArvanCloud challenge resolution (switching to
    Playwright browser transport automatically if Python HTTP still gets challenged).
    """

    def __init__(self) -> None:
        self._session = _create_http_session()
        self._request_lock = threading.Lock()
        self._challenge_lock = threading.Lock()
        self._rate_lock = threading.Lock()
        self._last_request_at = 0.0
        self._challenge_epoch = 0
        self._solve_count = 0
        self._use_browser_transport = False
        self._playwright_missing_warned = False
        self._user_agent = HEADERS["User-Agent"]
        self._cookies: dict[str, str] = {}
        env_cookie = (os.environ.get("JOBINJA_COOKIE") or "").strip()
        if env_cookie:
            self.set_cookie_string(env_cookie)
        self._sync_session_headers()

    def reset_run_budget(self) -> None:
        with self._challenge_lock:
            self._solve_count = 0

    def set_cookie_string(self, cookie_str: str) -> None:
        parsed = _parse_cookie_string(cookie_str)
        if not parsed:
            return
        with self._request_lock:
            self._cookies.update(parsed)
            if self._session is not None and hasattr(self._session, "cookies"):
                for name, value in parsed.items():
                    self._session.cookies.set(name, value, domain="jobinja.ir")

    def _sync_session_headers(self) -> None:
        if self._session is not None and hasattr(self._session, "headers"):
            self._session.headers.update(HEADERS)
            self._session.headers["User-Agent"] = self._user_agent

    def build_headers(self, cookie: str | None = None) -> dict[str, str]:
        headers = dict(HEADERS)
        headers["User-Agent"] = self._user_agent
        merged_cookies = dict(self._cookies)
        effective_cookie = (cookie or os.environ.get("JOBINJA_COOKIE") or "").strip()
        if effective_cookie:
            merged_cookies.update(_parse_cookie_string(effective_cookie))
        if merged_cookies:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in merged_cookies.items())
        return headers

    def wait_for_rate_limit(self) -> None:
        delay = float(REQUEST_DELAY)
        if delay <= 0:
            return
        jitter = random.uniform(0.0, max(0.0, float(REQUEST_JITTER)))
        target_interval = delay + jitter
        with self._rate_lock:
            now = time.monotonic()
            elapsed = now - self._last_request_at
            sleep_for = target_interval - elapsed
            if sleep_for > 0:
                time.sleep(sleep_for)
            self._last_request_at = time.monotonic()

    @property
    def challenge_epoch(self) -> int:
        return self._challenge_epoch

    @property
    def solve_count(self) -> int:
        return self._solve_count

    @property
    def uses_browser_transport(self) -> bool:
        return self._use_browser_transport

    def _apply_browser_state(self, cookies: dict[str, str], resolved_ua: str) -> None:
        with self._request_lock:
            self._user_agent = resolved_ua or self._user_agent
            self._cookies.update(cookies)
            if self._session is not None and hasattr(self._session, "cookies"):
                for name, value in cookies.items():
                    self._session.cookies.set(name, value, domain="jobinja.ir")
            self._sync_session_headers()

    def get(
        self,
        url: str,
        timeout: int = DEFAULT_TIMEOUT,
        params: dict | None = None,
        cookie: str | None = None,
    ):
        if cookie:
            self.set_cookie_string(cookie)

        with self._request_lock:
            self._sync_session_headers()
            session = self._session
            if session is not None:
                headers = dict(HEADERS)
                headers["User-Agent"] = self._user_agent
            else:
                headers = self.build_headers(cookie)

        if session is not None:
            return session.get(
                url,
                headers=headers,
                params=params,
                timeout=timeout,
            )
        return requests.get(
            url,
            headers=headers,
            params=params,
            timeout=timeout,
        )

    def fetch_via_browser(self, full_url: str, timeout: int = DEFAULT_TIMEOUT) -> str:
        with self._challenge_lock:
            result = _get_playwright_worker().fetch_html(full_url, timeout=timeout)
            cookies = result.get("cookies") or {}
            resolved_ua = str(result.get("user_agent") or self._user_agent).strip()
            if cookies or resolved_ua:
                self._apply_browser_state(cookies, resolved_ua)
            return str(result.get("html") or "")

    def refresh_challenge(self, target_url: str, failed_epoch: int) -> dict | None:
        if not AUTO_SOLVE_CHALLENGE:
            return None

        with self._challenge_lock:
            if self._challenge_epoch != failed_epoch:
                # Another worker already refreshed cookies/transport for this run
                return {"reused": True, "use_browser_transport": self._use_browser_transport}

            if self._solve_count >= max(1, int(MAX_CHALLENGE_SOLVES)):
                logger.warning(
                    "Reached JOBINJA_MAX_CHALLENGE_SOLVES=%s; skipping auto-solve for %s",
                    MAX_CHALLENGE_SOLVES,
                    target_url,
                )
                return None

            logger.info("Attempting automatic ArvanCloud challenge resolution via Playwright for %s", target_url)
            resolved = solve_arvancloud_challenge(
                target_url=target_url,
                timeout=CHALLENGE_TIMEOUT,
                user_agent=self._user_agent,
            )
            if not resolved:
                if not self._playwright_missing_warned:
                    try:
                        import playwright.sync_api  # noqa: F401
                    except ImportError:
                        self._playwright_missing_warned = True
                        logger.warning(
                            "Playwright is not installed; automatic ArvanCloud bypass is unavailable. "
                            "Install `playwright` + `playwright install chromium` or provide JOBINJA_COOKIE."
                        )
                return None

            cookies = resolved.get("cookies") or {}
            resolved_ua = str(resolved.get("user_agent") or self._user_agent).strip()
            resolved_html = str(resolved.get("html") or "")
            self._apply_browser_state(cookies, resolved_ua)

            self._solve_count += 1
            self._challenge_epoch += 1

            # If Chromium bypassed ArvanCloud without setting __arcsrcc (TLS-fingerprint check)
            # or if a previous Playwright solve still wasn't enough for Python HTTP, keep using Chromium.
            if resolved_html and not _is_arvancloud_challenge(resolved_html) and (
                "__arcsrcc" not in cookies or self._solve_count > 1
            ):
                self._use_browser_transport = True
                logger.info(
                    "Switched Jobinja collector to persistent Playwright browser transport "
                    "(solve=%s/%s, cookies=%s)",
                    self._solve_count,
                    MAX_CHALLENGE_SOLVES,
                    ",".join(sorted(cookies.keys())) or "none",
                )
            else:
                logger.info(
                    "Solved ArvanCloud challenge (solve=%s/%s, cookies=%s)",
                    self._solve_count,
                    MAX_CHALLENGE_SOLVES,
                    ",".join(sorted(cookies.keys())) or "none",
                )

            return {
                "html": resolved_html,
                "use_browser_transport": self._use_browser_transport,
            }


_DEFAULT_SESSION_MANAGER: JobinjaSessionManager | None = None


def get_session_manager() -> JobinjaSessionManager:
    global _DEFAULT_SESSION_MANAGER
    if _DEFAULT_SESSION_MANAGER is None:
        _DEFAULT_SESSION_MANAGER = JobinjaSessionManager()
    return _DEFAULT_SESSION_MANAGER


def _request_headers(cookie: str | None = None) -> dict[str, str]:
    return get_session_manager().build_headers(cookie)


def _request_html(
    url: str,
    what: str,
    timeout: int = DEFAULT_TIMEOUT,
    params: dict | None = None,
    cookie: str | None = None,
    session_manager: JobinjaSessionManager | None = None,
) -> str:
    manager = session_manager or get_session_manager()
    full_url = _build_url_with_params(url, params)
    challenge_retried = False
    http_exc_types = tuple(
        exc for exc in (getattr(requests, "HTTPError", None),) if isinstance(exc, type)
    )
    timeout_exc_types = tuple(
        exc for exc in (getattr(requests, "Timeout", None),) if isinstance(exc, type)
    )
    conn_exc_types = tuple(
        exc for exc in (getattr(requests, "ConnectionError", None),) if isinstance(exc, type)
    )
    req_exc_types = tuple(
        exc for exc in (getattr(requests, "RequestException", None),) if isinstance(exc, type)
    )

    attempt = 1
    while attempt <= MAX_RETRIES:
        response = None
        retryable = False
        manager.wait_for_rate_limit()
        request_epoch = manager.challenge_epoch
        try:
            if manager.uses_browser_transport and not cookie:
                return manager.fetch_via_browser(full_url, timeout=timeout)

            response = manager.get(
                url,
                timeout=timeout,
                params=params,
                cookie=cookie,
            )
            html = getattr(response, "text", "") or ""
            if _is_arvancloud_challenge(html):
                if not challenge_retried:
                    solved = manager.refresh_challenge(full_url, request_epoch)
                    if solved is not None:
                        challenge_retried = True
                        solved_html = str(solved.get("html") or "")
                        if solved_html and not _is_arvancloud_challenge(solved_html):
                            return solved_html
                        continue
                raise JobinjaAPIError(
                    f"Jobinja returned ArvanCloud browser challenge ({what}). "
                    "Provide a valid __arcsrcc cookie via JOBINJA_COOKIE or install Playwright."
                )
            response.raise_for_status()
            return html
        except JobinjaAPIError as exc:
            error = exc
            retryable = False
        except timeout_exc_types as exc:
            error = JobinjaAPIError(f"Jobinja request timed out ({what})")
            error.__cause__ = exc
            retryable = True
        except conn_exc_types as exc:
            error = JobinjaAPIError(
                f"Jobinja connection failed ({what}): {exc}"
            )
            error.__cause__ = exc
            retryable = True
        except http_exc_types as exc:
            failed = getattr(exc, "response", None) or response
            status = getattr(failed, "status_code", None)
            error = JobinjaAPIError(
                f"Jobinja request failed ({what}): HTTP {status}"
            )
            error.__cause__ = exc
            retryable = status in RETRYABLE_STATUS_CODES
            response = failed
        except req_exc_types as exc:
            error = JobinjaAPIError(f"Jobinja request failed ({what}): {exc}")
            error.__cause__ = exc
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status is not None:
                error = JobinjaAPIError(f"Jobinja request failed ({what}): HTTP {status}")
                error.__cause__ = exc
                retryable = status in RETRYABLE_STATUS_CODES
            else:
                error = JobinjaAPIError(f"Jobinja request failed ({what}): {exc}")
                error.__cause__ = exc
                retryable = False

        if not retryable or attempt == MAX_RETRIES:
            raise error

        delay = _retry_delay(attempt, response)
        logger.warning(
            "%s; retrying in %.1fs (attempt %s/%s)",
            error,
            delay,
            attempt,
            MAX_RETRIES,
        )
        time.sleep(delay)
        attempt += 1

    raise JobinjaAPIError(f"Jobinja request failed ({what})")


def _clean_text(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(str(value).split()).strip()


def _extract_url_parts(url: str) -> dict[str, str]:
    match = _JOB_URL_RE.search(url or "")
    if not match:
        return {"company_slug": "", "id": "", "slug": ""}
    return {
        "company_slug": match.group(1) or "",
        "id": match.group(2) or "",
        "slug": match.group(3) or "",
    }


def _parse_relative_persian_date(
    text: str | None,
    now: datetime | None = None,
) -> str | None:
    cleaned = _clean_text(text).strip("()").translate(_PERSIAN_DIGITS)
    if not cleaned:
        return None
    ref = now or datetime.now(timezone.utc)
    if "امروز" in cleaned or "لحظاتی" in cleaned or "ساعت" in cleaned:
        return ref.date().isoformat()
    if "دیروز" in cleaned:
        return (ref - timedelta(days=1)).date().isoformat()
    days_match = re.search(r"(\d+)\s*روز", cleaned)
    if days_match:
        days = int(days_match.group(1))
        return (ref - timedelta(days=days)).date().isoformat()
    weeks_match = re.search(r"(\d+)\s*هفته", cleaned)
    if weeks_match:
        weeks = int(weeks_match.group(1))
        return (ref - timedelta(days=weeks * 7)).date().isoformat()
    months_match = re.search(r"(\d+)\s*ماه", cleaned)
    if months_match:
        months = int(months_match.group(1))
        return (ref - timedelta(days=months * 30)).date().isoformat()
    return None


def _job_key(job: dict) -> str | None:
    if not isinstance(job, dict):
        return None
    for key in ("id", "url"):
        val = job.get(key)
        if val not in (None, ""):
            return str(val).strip()
    return None


def parse_list_html(html: str) -> list[dict]:
    """Parse Jobinja search results HTML (c-jobListView) into raw job dicts."""
    if not html:
        return []

    soup = BeautifulSoup(html, "html.parser")
    links = soup.select("a.c-jobListView__titleLink")
    jobs: list[dict] = []

    for link in links:
        href = _clean_text(link.get("href"))
        if not href:
            continue
        full_url = urljoin(JOBINJA_BASE_URL, href).split("?")[0]
        parts = _extract_url_parts(full_url)
        title = _clean_text(link.get_text(" ", strip=True))

        item_root = link.find_parent("li")
        passed_days = ""
        company_name = ""
        location = ""
        employment_type = ""

        if item_root is not None:
            days_el = item_root.select_one("span.c-jobListView__passedDays")
            if days_el is not None:
                passed_days = _clean_text(days_el.get_text(" ", strip=True))

            meta_items = item_root.select("li.c-jobListView__metaItem")
            for idx, meta in enumerate(meta_items):
                text = _clean_text(meta.get_text(" ", strip=True))
                if not text:
                    continue
                if idx == 0:
                    company_name = text
                elif idx == 1:
                    location = text
                elif idx == 2:
                    employment_type = text.replace("قرارداد", "").strip()

        published_at = _parse_relative_persian_date(passed_days)

        jobs.append(
            {
                "id": parts["id"] or full_url,
                "slug": parts["slug"],
                "url": full_url,
                "title": title,
                "company": {
                    "id": parts["company_slug"] or None,
                    "name": company_name,
                },
                "location": location,
                "employment_type": employment_type,
                "passed_days": passed_days,
                "published_at": published_at,
                "category": DEFAULT_JOBINJA_CATEGORY,
            }
        )

    return jobs


def parse_detail_html(html: str, job_url: str = "") -> dict:
    """
    Parse a Jobinja job detail HTML page using the selectors from
    Ehsan-999/Jobinja-Crawler plus company description and structured labels.
    """
    if not html:
        return {}

    soup = BeautifulSoup(html, "html.parser")
    canonical_el = soup.find("link", rel="canonical")
    resolved_url = (
        _clean_text(canonical_el.get("href"))
        if canonical_el and canonical_el.get("href")
        else job_url
    )
    if resolved_url:
        resolved_url = urljoin(JOBINJA_BASE_URL, resolved_url).split("?")[0]
    parts = _extract_url_parts(resolved_url)

    # 1. Company Header
    company_name = ""
    company_name_en = ""
    company_header = soup.find("h2", class_="c-companyHeader__name")
    if company_header is not None:
        raw_name = _clean_text(company_header.get_text(" ", strip=True))
        name_parts = [p.strip() for p in raw_name.split("|") if p.strip()]
        if name_parts:
            company_name = name_parts[0]
        if len(name_parts) > 1:
            company_name_en = name_parts[1]

    company_category = ""
    company_size = ""
    company_website = ""
    meta_elements = soup.find_all("span", class_="c-companyHeader__metaItem")
    for meta in meta_elements:
        ext_link = meta.find("a", class_="c-companyHeader__metaLink", target="_blank")
        if ext_link is not None:
            href = _clean_text(ext_link.get("href") or ext_link.get_text(strip=True))
            company_website = (
                href.replace("https://", "").replace("http://", "").strip("/")
            )
            continue

        cat_link = meta.find("a", class_="c-companyHeader__metaLink")
        if cat_link is not None and not company_category:
            company_category = _clean_text(cat_link.get_text(" ", strip=True))
            continue

        text = _clean_text(meta.get_text(" ", strip=True))
        if text and ("نفر" in text or re.search(r"\d", text.translate(_PERSIAN_DIGITS))):
            company_size = text

    # 2. Job Title
    title = ""
    title_container = soup.find("div", class_="c-jobView__title")
    if title_container is not None:
        h1 = title_container.find("h1")
        if h1 is not None:
            title = _clean_text(h1.get_text(" ", strip=True))
    if not title:
        h1 = soup.find("h1")
        if h1 is not None:
            title = _clean_text(h1.get_text(" ", strip=True))

    # 3. Primary Info Box (category, location, employment_type, experience, salary)
    job_category = ""
    job_location = ""
    employment_type = ""
    experience = ""
    salary = ""

    first_info_box = soup.select_one("ul.c-jobView__firstInfoBox")
    if first_info_box is not None:
        info_items = first_info_box.find_all("li", class_="c-infoBox__item")
        for idx, item in enumerate(info_items):
            heading_el = item.find("h4")
            heading = _clean_text(heading_el.get_text(" ", strip=True)) if heading_el else ""
            values = [
                _clean_text(s.get_text(" ", strip=True))
                for s in item.find_all("span", class_="black")
                if _clean_text(s.get_text(" ", strip=True))
            ]
            value = "، ".join(values)
            if not value:
                continue

            if "دسته‌بندی" in heading or "دسته بندی" in heading or (not heading and idx == 0):
                job_category = value
            elif "موقعیت مکانی" in heading or (not heading and idx == 1):
                job_location = value
            elif "نوع همکاری" in heading or (not heading and idx == 2):
                employment_type = value
            elif "سابقه کار" in heading or (not heading and idx == 3):
                experience = value
            elif "حقوق" in heading or (not heading and idx == 4):
                salary = value

    # 4. Secondary Info Box (skills, gender, military service, education)
    skills: list[str] = []
    gender = ""
    military_service = ""
    education = ""

    for box in soup.select("ul.c-infoBox"):
        if "c-jobView__firstInfoBox" in (box.get("class") or []):
            continue
        for item in box.find_all("li", class_="c-infoBox__item"):
            heading_el = item.find("h4")
            heading = _clean_text(heading_el.get_text(" ", strip=True)) if heading_el else ""
            values = [
                _clean_text(s.get_text(" ", strip=True))
                for s in item.find_all("span", class_="black")
                if _clean_text(s.get_text(" ", strip=True))
            ]
            if not values:
                continue
            if "مهارت" in heading:
                skills.extend(values)
            elif "جنسیت" in heading:
                gender = values[0]
            elif "نظام وظیفه" in heading:
                military_service = values[0]
            elif "مدرک تحصیلی" in heading:
                education = values[0]

    # 5. Job Description & Company Description
    description_html = ""
    company_description_html = ""

    desc_el = soup.select_one("div.o-box__text.s-jobDesc") or soup.select_one("div.s-jobDesc")
    if desc_el is not None:
        description_html = str(desc_el)

    for heading_el in soup.find_all(["h3", "h4"]):
        heading_text = _clean_text(heading_el.get_text(" ", strip=True))
        if "معرفی شرکت" in heading_text:
            sibling = heading_el.find_next_sibling("div", class_="o-box__text")
            if sibling is None and heading_el.parent is not None:
                sibling = heading_el.parent.find("div", class_="o-box__text")
            if sibling is not None:
                company_description_html = str(sibling)
            break

    if not company_description_html:
        comp_desc_el = soup.select_one("div.c-companyOverview__description")
        if comp_desc_el is not None:
            company_description_html = str(comp_desc_el)

    # 6. Published date from meta or time tags when present
    published_at = None
    pub_meta = soup.find("meta", attrs={"property": "article:published_time"})
    if pub_meta and pub_meta.get("content"):
        published_at = _clean_text(pub_meta.get("content"))
    else:
        time_el = soup.find("time", attrs={"datetime": True})
        if time_el and time_el.get("datetime"):
            published_at = _clean_text(time_el.get("datetime"))

    return {
        "id": parts["id"] or resolved_url,
        "slug": parts["slug"],
        "url": resolved_url,
        "title": title,
        "description": description_html,
        "category": job_category or DEFAULT_JOBINJA_CATEGORY,
        "location": job_location,
        "employment_type": employment_type,
        "experience_level": experience,
        "salary": salary,
        "skills": skills,
        "gender": gender,
        "military_service": military_service,
        "education": education,
        "published_at": published_at,
        "company": {
            "id": parts["company_slug"] or None,
            "name": company_name,
            "name_en": company_name_en,
            "category": company_category,
            "size": company_size,
            "website": company_website,
            "description": company_description_html,
        },
    }


def _merge_list_and_detail(job: dict, detail: dict) -> dict:
    merged = {**job, **detail}
    list_company = job.get("company") if isinstance(job.get("company"), dict) else {}
    detail_company = (
        detail.get("company") if isinstance(detail.get("company"), dict) else {}
    )
    if list_company or detail_company:
        merged["company"] = {
            **list_company,
            **{k: v for k, v in detail_company.items() if v not in (None, "")},
        }
    if not detail.get("published_at") and job.get("published_at"):
        merged["published_at"] = job["published_at"]
    if not detail.get("location") and job.get("location"):
        merged["location"] = job["location"]
    if not detail.get("employment_type") and job.get("employment_type"):
        merged["employment_type"] = job["employment_type"]
    return merged


def fetch_jobs(
    page: int = 1,
    job_category: str = DEFAULT_JOBINJA_CATEGORY,
    timeout: int = DEFAULT_TIMEOUT,
    cookie: str | None = None,
) -> dict:
    """
    Fetch and parse a single Jobinja search page.
    Defaults strictly to Software Engineering & Programming (وب، برنامه‌نویسی و نرم‌افزار).
    """
    if job_category.startswith("web-") or job_category.endswith("-jobs"):
        url = JOBINJA_CATEGORY_URL.format(category_slug=job_category)
        params = {"page": page}
    else:
        url = JOBINJA_LIST_URL
        params = {
            "b": "",
            "filters[job_categories][0]": job_category,
            "filters[keywords][0]": "",
            "filters[locations][0]": "",
            "page": page,
        }

    html = _request_html(
        url,
        what=f"page={page}, category={job_category}",
        timeout=timeout,
        params=params,
        cookie=cookie,
    )
    jobs = parse_list_html(html)
    return {"jobs": jobs, "html": html}


def fetch_job_detail(
    job_url: str,
    timeout: int = DEFAULT_TIMEOUT,
    cookie: str | None = None,
) -> dict:
    url = str(job_url).strip()
    if not url:
        return {}
    full_url = urljoin(JOBINJA_BASE_URL, url)
    html = _request_html(
        full_url,
        what=f"detail url={full_url}",
        timeout=timeout,
        cookie=cookie,
    )
    return parse_detail_html(html, job_url=full_url)


def enrich_jobs_with_details(
    jobs: list[dict],
    timeout: int = DEFAULT_TIMEOUT,
    cookie: str | None = None,
    max_workers: int | None = None,
    report: FetchReport | None = None,
) -> list[dict]:
    """Fetch each job's detail page with paced concurrency via shared session."""
    if not jobs:
        return []

    results: list[dict | None] = [None] * len(jobs)

    def fetch_one(index: int, job: dict) -> tuple[int, dict]:
        job_url = job.get("url")
        job_id = _job_key(job)
        if not job_url:
            return index, job
        try:
            detail = fetch_job_detail(job_url, timeout=timeout, cookie=cookie)
        except JobinjaAPIError as exc:
            logger.warning("%s", exc)
            detail = None
        except Exception:  # noqa: BLE001
            logger.exception("Unexpected error fetching Jobinja detail %s", job_id)
            detail = None

        if detail:
            return index, _merge_list_and_detail(job, detail)
        if report is not None and job_id:
            report.failed_details.append(job_id)
        return index, job

    target_workers = MAX_WORKERS if max_workers is None else max_workers
    workers = max(1, min(target_workers, len(jobs)))
    if workers == 1:
        for idx, job in enumerate(jobs):
            _, merged = fetch_one(idx, job)
            results[idx] = merged
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(fetch_one, idx, job) for idx, job in enumerate(jobs)]
            for future in as_completed(futures):
                idx, merged = future.result()
                results[idx] = merged

    return [item for item in results if item is not None]


def _is_disabled_element(el) -> bool:
    if el is None:
        return True
    classes = [str(c).casefold() for c in (el.get("class") or [])]
    if any(c in ("disabled", "is-disabled") for c in classes):
        return True
    if el.get("aria-disabled") == "true" or el.has_attr("disabled"):
        return True
    parent_li = el.find_parent("li")
    if parent_li is not None:
        li_classes = [str(c).casefold() for c in (parent_li.get("class") or [])]
        if any(c in ("disabled", "is-disabled") for c in li_classes):
            return True
    return False


def has_next_page_in_html(html: str, current_page: int) -> bool | None:
    """
    Inspect Jobinja pagination markup in ``html``.

    Returns:
        True  -> an enabled next page link exists.
        False -> pagination markup exists and indicates ``current_page`` is the last page.
        None  -> no pagination markup was found in the HTML.
    """
    if not html:
        return None

    soup = BeautifulSoup(html, "html.parser")
    containers = soup.select(
        "ul.pagination, div.paginator, nav.pagination, ul.c-pagination, div.c-pagination"
    )

    if not containers:
        next_anchors = soup.find_all("a", rel=lambda v: v and "next" in v)
        for anchor in next_anchors:
            href = _clean_text(anchor.get("href"))
            if href and href != "#" and not _is_disabled_element(anchor):
                return True
        return None

    for container in containers:
        for anchor in container.find_all("a", rel=lambda v: v and "next" in v):
            href = _clean_text(anchor.get("href"))
            if not href or href == "#" or _is_disabled_element(anchor):
                continue
            page_match = re.search(r"[?&]page=(\d+)", href)
            if page_match:
                if int(page_match.group(1)) > current_page:
                    return True
            else:
                return True

        for anchor in container.find_all("a", href=True):
            href = _clean_text(anchor.get("href"))
            if not href or href == "#" or _is_disabled_element(anchor):
                continue
            page_match = re.search(r"[?&]page=(\d+)", href)
            if page_match and int(page_match.group(1)) > current_page:
                return True
            text = _clean_text(anchor.get_text(" ", strip=True)).casefold()
            if text in ("»", "›", "بعدی", "صفحه بعد", "next"):
                return True
            parent_li = anchor.find_parent("li")
            if parent_li is not None:
                li_classes = [str(c).casefold() for c in (parent_li.get("class") or [])]
                if "next" in li_classes:
                    return True

    return False


def fetch_all_jobs(
    job_category: str = DEFAULT_JOBINJA_CATEGORY,
    max_pages: int | None = None,
    limit: int | None = None,
    enrich_details: bool = True,
    timeout: int = DEFAULT_TIMEOUT,
    cookie: str | None = None,
    report: FetchReport | None = None,
    safety_max_pages: int | None = DEFAULT_SAFETY_MAX_PAGES,
) -> list[dict]:
    report = report if report is not None else FetchReport()
    if max_pages is not None and max_pages <= 0:
        report.stop_reason = "max_pages_reached"
        logger.info("Jobinja pagination stopped immediately: reason=max_pages_reached (max_pages=%s)", max_pages)
        return []

    if safety_max_pages is not None and safety_max_pages < 1:
        raise ValueError("safety_max_pages must be >= 1")

    manager = get_session_manager()
    manager.reset_run_budget()
    if cookie:
        manager.set_cookie_string(cookie)

    all_jobs: list[dict] = []
    seen_ids: set[str] = set()

    def add_page(jobs: list) -> tuple[int, bool]:
        added = 0
        for job in jobs:
            key = _job_key(job)
            if key is None or key in seen_ids:
                continue
            seen_ids.add(key)
            all_jobs.append(job)
            added += 1
            if limit is not None and len(all_jobs) >= limit:
                return added, True
        return added, False

    def record_page_stat(page_num: int, raw_count: int, added_count: int) -> None:
        report.page_stats.append(
            {
                "page": page_num,
                "found": raw_count,
                "added": added_count,
                "total": len(all_jobs),
            }
        )
        logger.info(
            "Jobinja page %s: found=%s, added=%s, total_collected=%s",
            page_num,
            raw_count,
            added_count,
            len(all_jobs),
        )

    try:
        first = fetch_jobs(
            page=1,
            job_category=job_category,
            timeout=timeout,
            cookie=cookie,
        )
        first_jobs = first["jobs"]
        added, reached_limit = add_page(first_jobs)
        record_page_stat(1, len(first_jobs), added)

        if reached_limit:
            report.stop_reason = "limit_reached"
        elif not first_jobs:
            report.stop_reason = "empty_page"
            logger.info("Jobinja page 1 returned 0 jobs; natural end of pagination (reason=empty_page)")
        elif max_pages is not None and max_pages <= 1:
            report.stop_reason = "max_pages_reached"
        elif has_next_page_in_html(first.get("html", ""), current_page=1) is False:
            report.stop_reason = "no_next_page"
            logger.info("Jobinja page 1 has no active next page link; natural end of pagination (reason=no_next_page)")
        elif safety_max_pages is not None and safety_max_pages <= 1:
            report.stop_reason = "safety_max_pages_reached"
            report.stopped_early.append(f"1:safety_max_pages({safety_max_pages})")
            logger.warning(
                "Jobinja reached safety_max_pages=%s on page 1; stopping pagination",
                safety_max_pages,
            )
        else:
            effective_max_pages = max_pages
            if safety_max_pages is not None:
                effective_max_pages = (
                    min(max_pages, safety_max_pages)
                    if max_pages is not None
                    else safety_max_pages
                )

            page = 2
            while effective_max_pages is None or page <= effective_max_pages:
                try:
                    result = fetch_jobs(
                        page=page,
                        job_category=job_category,
                        timeout=timeout,
                        cookie=cookie,
                    )
                except JobinjaAPIError as exc:
                    logger.error(
                        "Jobinja page %s failed; keeping %s jobs: %s",
                        page,
                        len(all_jobs),
                        exc,
                    )
                    report.failed_pages.append(str(page))
                    report.stop_reason = "http_error"
                    break

                page_jobs = result["jobs"]
                if not page_jobs:
                    record_page_stat(page, 0, 0)
                    report.stop_reason = "empty_page"
                    logger.info(
                        "Jobinja page %s returned 0 jobs; natural end of pagination (reason=empty_page)",
                        page,
                    )
                    break

                added, reached_limit = add_page(page_jobs)
                record_page_stat(page, len(page_jobs), added)

                if reached_limit:
                    report.stop_reason = "limit_reached"
                    break

                if added == 0:
                    report.stop_reason = "all_duplicates"
                    report.stopped_early.append(f"{page}:all_duplicates")
                    logger.warning(
                        "Jobinja page %s returned %s jobs, all duplicates (added=0); stopping pagination (reason=all_duplicates)",
                        page,
                        len(page_jobs),
                    )
                    break

                if has_next_page_in_html(result.get("html", ""), current_page=page) is False:
                    report.stop_reason = "no_next_page"
                    logger.info(
                        "Jobinja page %s has no active next page link; natural end of pagination (reason=no_next_page)",
                        page,
                    )
                    break

                if effective_max_pages is not None and page >= effective_max_pages:
                    if max_pages is not None and (safety_max_pages is None or max_pages <= safety_max_pages):
                        report.stop_reason = "max_pages_reached"
                        logger.info(
                            "Jobinja reached requested max_pages=%s; stopping pagination (reason=max_pages_reached)",
                            max_pages,
                        )
                    else:
                        report.stop_reason = "safety_max_pages_reached"
                        report.stopped_early.append(f"{page}:safety_max_pages({safety_max_pages})")
                        logger.warning(
                            "Jobinja reached safety_max_pages=%s; stopping pagination (reason=safety_max_pages_reached)",
                            safety_max_pages,
                        )
                    break

                page += 1

        if not report.stop_reason:
            report.stop_reason = "completed"

        logger.info(
            "Jobinja pagination finished: %s",
            report.summary(),
        )

        if not enrich_details:
            report.challenge_solves = manager.solve_count
            return all_jobs

        enriched = enrich_jobs_with_details(
            all_jobs,
            timeout=timeout,
            cookie=cookie,
            report=report,
        )
        report.challenge_solves = manager.solve_count
        return enriched
    finally:
        close_browser_worker()


class JobinjaCollector(BaseCollector):
    source = "jobinja"

    def __init__(self) -> None:
        self.report = FetchReport()

    def fetch(
        self,
        job_category: str = DEFAULT_JOBINJA_CATEGORY,
        max_pages: int | None = None,
        limit: int | None = None,
        enrich_details: bool = True,
        cookie: str | None = None,
        category: str | None = "software-development",
        safety_max_pages: int | None = DEFAULT_SAFETY_MAX_PAGES,
        **kwargs,
    ) -> list[dict]:
        self.report = FetchReport()
        logger.info(
            "Collecting Jobinja software-dev jobs (category=%s, max_pages=%s, limit=%s, safety_max_pages=%s)",
            job_category,
            max_pages,
            limit,
            safety_max_pages,
        )

        jobs = fetch_all_jobs(
            job_category=job_category,
            max_pages=max_pages,
            limit=limit,
            enrich_details=enrich_details,
            cookie=cookie,
            report=self.report,
            safety_max_pages=safety_max_pages,
        )

        if category:
            for job in jobs:
                job["_collected_category"] = category

        logger.info("Jobinja fetch finished: %s", self.report.summary())
        return jobs

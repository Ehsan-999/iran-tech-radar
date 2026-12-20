"""Market statistics computed from the database (no hard-coded numbers).

Every statistic accepts an optional ``rng`` (date range) dict with any of
``days``, ``published_after`` and ``published_before``. Without it the whole
dataset is used (exactly as before). With it, only jobs that have a
``published_at`` inside the range are counted.
"""

from collections import defaultdict
from datetime import timedelta
from functools import reduce
from operator import or_

from django.conf import settings
from django.db.models import Count, Max, Q
from django.db.models.functions import TruncDay, TruncMonth, TruncWeek
from django.utils import timezone

from companies.models import Company
from jobs.models import CollectionRun, Job
from technologies.categories import TITLES, UNCATEGORIZED_KEY, category_key
from technologies.models import Technology

RANGE_KEYS = ("days", "published_after", "published_before")


def clean_range(data: dict | None) -> dict:
    """Keep only the range keys that carry a value."""
    return {key: data[key] for key in RANGE_KEYS if data and data.get(key)}


def visible_jobs():
    """Jobs that count in lists and statistics: duplicates of a posting on another site are hidden."""
    return Job.objects.filter(duplicate_of__isnull=True)


def scoped_jobs(rng: dict | None = None):
    """Visible jobs restricted to the date range (all visible jobs when no range)."""
    queryset = visible_jobs()
    rng = clean_range(rng)
    if rng.get("days"):
        queryset = queryset.filter(published_at__gte=timezone.now() - timedelta(days=rng["days"]))
    if rng.get("published_after"):
        queryset = queryset.filter(published_at__date__gte=rng["published_after"])
    if rng.get("published_before"):
        queryset = queryset.filter(published_at__date__lte=rng["published_before"])
    return queryset


def _job_technology_rows(rng: dict | None = None):
    """(job, technology) rows for jobs inside the range."""
    through = Job.technologies.through.objects.filter(job__duplicate_of__isnull=True)
    if clean_range(rng):
        through = through.filter(job__in=scoped_jobs(rng))
    return through


def _limited(items, limit: int):
    """limit == 0 means "no limit"."""
    return items[:limit] if limit > 0 else items


def _count_by_field(field: str, limit: int, rng: dict | None) -> list[dict]:
    rows = (
        scoped_jobs(rng)
        .exclude(**{f"{field}__exact": ""})
        .values(field)
        .annotate(job_count=Count("id"))
        .order_by("-job_count", field)
    )
    return [{field: row[field], "job_count": row["job_count"]} for row in _limited(rows, limit)]


def get_technology_demand(limit: int = 20, rng: dict | None = None) -> list[dict]:
    """Technologies ranked by the number of jobs requesting them."""
    rows = (
        _job_technology_rows(rng)
        .values("technology__name")
        .annotate(job_count=Count("job_id", distinct=True))
        .order_by("-job_count", "technology__name")
    )
    return [
        {"technology": row["technology__name"], "job_count": row["job_count"]}
        for row in _limited(rows, limit)
    ]


def get_jobs_by_location(limit: int = 20, rng: dict | None = None) -> list[dict]:
    return _count_by_field("location", limit, rng)


def get_jobs_by_experience(limit: int = 20, rng: dict | None = None) -> list[dict]:
    return _count_by_field("experience_level", limit, rng)


def get_jobs_by_employment_type(limit: int = 20, rng: dict | None = None) -> list[dict]:
    return _count_by_field("employment_type", limit, rng)


def get_top_companies(limit: int = 20, rng: dict | None = None) -> list[dict]:
    rows = (
        scoped_jobs(rng)
        .values("company_id", "company__name")
        .annotate(job_count=Count("id"))
        .order_by("-job_count", "company__name")
    )
    return [
        {"company_id": row["company_id"], "company": row["company__name"], "job_count": row["job_count"]}
        for row in _limited(rows, limit)
    ]


def get_technology_categories(rng: dict | None = None) -> list[dict]:
    """
    Jobs and technologies per technology category.

    ``job_count`` counts each job once per category (a job mentioning Python and
    Java counts once for "language"). Technologies outside the category map are
    reported under "uncategorized".
    """
    jobs, technologies = defaultdict(set), defaultdict(set)
    for job_id, name in _job_technology_rows(rng).values_list("job_id", "technology__name"):
        key = category_key(name) or UNCATEGORIZED_KEY
        jobs[key].add(job_id)
        technologies[key].add(name)
    results = [
        {"key": key, "title": TITLES[key], "technologies": len(technologies[key]), "job_count": len(jobs[key])}
        for key in jobs
    ]
    return sorted(results, key=lambda row: (-row["job_count"], row["title"]))


_TRUNCATORS = {"day": TruncDay, "week": TruncWeek, "month": TruncMonth}


def get_jobs_over_time(interval: str = "month", rng: dict | None = None) -> list[dict]:
    """Jobs per publish period; jobs without a publish date are not counted."""
    truncate = _TRUNCATORS[interval]
    rows = (
        scoped_jobs(rng)
        .filter(published_at__isnull=False)
        .annotate(period=truncate("published_at"))
        .values("period")
        .annotate(job_count=Count("id"))
        .order_by("period")
    )
    return [{"period": row["period"].date().isoformat(), "job_count": row["job_count"]} for row in rows]


def get_technology_trend_points(technology: Technology, interval: str = "month", rng: dict | None = None) -> list[dict]:
    """Jobs per publish period for one technology (only periods that have jobs)."""
    truncate = _TRUNCATORS[interval]
    rows = (
        scoped_jobs(rng)
        .filter(technologies=technology, published_at__isnull=False)
        .annotate(period=truncate("published_at"))
        .values("period")
        .annotate(job_count=Count("id", distinct=True))
        .order_by("period")
    )
    return [{"period": row["period"].date().isoformat(), "job_count": row["job_count"]} for row in rows]


def resolve_technology_names(names: list[str]) -> list[str]:
    """Canonical (stored) names for case-insensitive user input; unknown names are dropped."""
    wanted = [name.strip() for name in names if name.strip()]
    if not wanted:
        return []
    found = Technology.objects.filter(reduce(or_, [Q(name__iexact=name) for name in wanted])).values_list("name", flat=True)
    by_lower = {name.lower(): name for name in found}
    ordered = []
    for name in wanted:
        canonical = by_lower.get(name.lower())
        if canonical and canonical not in ordered:
            ordered.append(canonical)
    return ordered


def get_technology_trend(names: list[str] | None = None, limit: int = 5, interval: str = "month", rng: dict | None = None) -> dict:
    """
    Publish-date trend of several technologies on one shared time axis.

    Without ``names`` the ``limit`` most requested technologies of the range are used.
    Returns {"periods": [...], "series": [{"technology", "total", "counts": [aligned to periods]}]}.
    """
    if names:
        selected = resolve_technology_names(names)
    else:
        selected = [row["technology"] for row in get_technology_demand(limit=max(limit, 1), rng=rng)]
    if not selected:
        return {"periods": [], "series": []}

    truncate = _TRUNCATORS[interval]
    rows = (
        _job_technology_rows(rng)
        .filter(technology__name__in=selected, job__published_at__isnull=False)
        .annotate(period=truncate("job__published_at"))
        .values("technology__name", "period")
        .annotate(job_count=Count("job_id", distinct=True))
    )
    by_tech: dict[str, dict[str, int]] = defaultdict(dict)
    periods = set()
    for row in rows:
        period = row["period"].date().isoformat()
        periods.add(period)
        by_tech[row["technology__name"]][period] = row["job_count"]
    axis = sorted(periods)
    series = [
        {"technology": name, "total": sum(by_tech[name].values()), "counts": [by_tech[name].get(period, 0) for period in axis]}
        for name in selected
    ]
    return {"periods": axis, "series": series}


def get_last_successful_collection() -> dict | None:
    run = CollectionRun.objects.filter(status=CollectionRun.Status.SUCCESS).order_by("-finished_at").first()
    if run is None:
        return None
    return {
        "source": run.source,
        "scope": run.scope,
        "finished_at": run.finished_at.isoformat(),
        "created": run.created_count,
        "updated": run.updated_count,
    }


def get_last_collection() -> dict | None:
    """The most recent run of any status (so a failing scheduler is visible)."""
    run = CollectionRun.objects.order_by("-started_at", "-id").first()
    if run is None:
        return None
    return {
        "status": run.status,
        "started_at": run.started_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
    }


def describe_range(rng: dict | None) -> dict | None:
    rng = clean_range(rng)
    if not rng:
        return None
    return {
        "days": rng.get("days"),
        "published_after": rng["published_after"].isoformat() if rng.get("published_after") else None,
        "published_before": rng["published_before"].isoformat() if rng.get("published_before") else None,
    }


def get_dashboard_stats(rng: dict | None = None) -> dict:
    rng = clean_range(rng)
    if rng:
        jobs = scoped_jobs(rng)
        rows = _job_technology_rows(rng)
        stats = {
            "total_jobs": jobs.count(),
            "total_companies": jobs.values("company_id").distinct().count(),
            "total_technologies": rows.values("technology_id").distinct().count(),
            "jobs_with_technologies": rows.values("job_id").distinct().count(),
            "jobs_with_published_date": jobs.filter(published_at__isnull=False).count(),
        }
    else:
        stats = {
            "total_jobs": visible_jobs().count(),
            "total_companies": Company.objects.count(),
            "total_technologies": Technology.objects.count(),
            "jobs_with_technologies": visible_jobs().filter(technologies__isnull=False).distinct().count(),
            "jobs_with_published_date": visible_jobs().filter(published_at__isnull=False).count(),
        }
    stats.update(
        range=describe_range(rng),
        last_successful_collection=get_last_successful_collection(),
        last_collection=get_last_collection(),
        collection_interval_minutes=getattr(settings, "COLLECT_INTERVAL_MINUTES", None),
    )
    return stats


def get_company_top_technologies(company_ids: list[int], per_company: int = 3) -> dict[int, list[dict]]:
    """Most frequent technologies of each company (one query for all given companies)."""
    rows = (
        Job.technologies.through.objects.filter(job__company_id__in=company_ids, job__duplicate_of__isnull=True)
        .values("job__company_id", "technology__name")
        .annotate(job_count=Count("job_id", distinct=True))
        .order_by("job__company_id", "-job_count", "technology__name")
    )
    result: dict[int, list[dict]] = defaultdict(list)
    for row in rows:
        items = result[row["job__company_id"]]
        if len(items) < per_company:
            items.append({"name": row["technology__name"], "job_count": row["job_count"]})
    return result


def get_filter_options(rng: dict | None = None) -> dict:
    """Distinct values (with counts) the jobs page can filter by."""
    categories = (
        scoped_jobs(rng)
        .exclude(Q(category="") & Q(category_slug=""))
        .values("category_slug", "category")
        .annotate(job_count=Count("id"))
        .order_by("-job_count", "category")
    )
    sources = scoped_jobs(rng).values("source").annotate(job_count=Count("id")).order_by("-job_count", "source")
    return {
        "technologies": [{"value": r["technology"], "job_count": r["job_count"]} for r in get_technology_demand(limit=0, rng=rng)],
        "locations": [{"value": r["location"], "job_count": r["job_count"]} for r in get_jobs_by_location(0, rng)],
        "experience_levels": [{"value": r["experience_level"], "job_count": r["job_count"]} for r in get_jobs_by_experience(0, rng)],
        "employment_types": [{"value": r["employment_type"], "job_count": r["job_count"]} for r in get_jobs_by_employment_type(0, rng)],
        "categories": [{"slug": r["category_slug"], "title": r["category"], "job_count": r["job_count"]} for r in categories],
        "sources": [{"value": r["source"], "job_count": r["job_count"]} for r in sources],
    }

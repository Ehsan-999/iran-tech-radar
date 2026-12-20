"""Persist normalized job postings into Django models."""

from __future__ import annotations

import logging
from datetime import datetime

from django.db import transaction
from django.utils.dateparse import parse_datetime
from django.utils import timezone

from companies.models import Company
from config.textnorm import city_key, company_key, title_key
from jobs.models import Job
from technologies.models import Technology

logger = logging.getLogger(__name__)

# Text fields copied from the normalized dict onto the Job model.
_TEXT_FIELDS = (
    "title",
    "description",
    "category",
    "category_slug",
    "location",
    "experience_level",
    "employment_type",
    "source_url",
)


def _parse_published_at(value) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if timezone.is_aware(value) else timezone.make_aware(value)

    text = str(value).strip()
    parsed = parse_datetime(text)
    if parsed is None:
        # JobVision sometimes returns date-only values
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None

    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed)
    return parsed


def _get_or_create_company(company_data: dict | None) -> Company | None:
    """
    Find the company by exact name, then by its matching key, else create it.

    The key makes "دیجی‌کالا", "دیجی کالا" and "شرکت دیجی‌کالا (سهامی خاص)" — typed
    differently on different sites — resolve to ONE company. The stored name of an
    existing company is never changed.
    """
    company_data = company_data or {}
    name = (company_data.get("name") or "").strip()
    if not name:
        return None
    key = company_key(name)

    company = Company.objects.filter(name=name).first()
    if company is None and key:
        company = Company.objects.filter(normalized_name=key).order_by("id").first()
    if company is None:
        company, _ = Company.objects.get_or_create(name=name, defaults={"normalized_name": key})
    elif not company.normalized_name and company.name == name and key:
        company.normalized_name = key
        company.save(update_fields=["normalized_name"])
    return company


def _resolve_technologies(names: list[str] | None) -> list[Technology]:
    techs: list[Technology] = []
    for raw in names or []:
        name = (raw or "").strip()
        if not name:
            continue
        tech, _ = Technology.objects.get_or_create(name=name)
        techs.append(tech)
    return techs


@transaction.atomic
def ingest_normalized_job(data: dict) -> tuple[Job, bool]:
    """
    Create or update a Job from a normalized dict.

    Deduplication key: (source, source_id). Returns (job, created).

    On update, an empty incoming value never overwrites an existing non-empty
    one: an incomplete response (e.g. the detail request failed) must not
    degrade data collected earlier. If the incoming description is empty while
    the stored job has one, the technologies are left untouched as well, since
    they were derived from that description.
    """
    source = (data.get("source") or "").strip()
    source_id = (data.get("source_id") or "").strip()
    if not source or not source_id:
        raise ValueError("Normalized job requires source and source_id")

    company = _get_or_create_company(data.get("company"))
    if company is None:
        raise ValueError(f"Job {source}:{source_id} has no company name")

    incoming = {field: (data.get(field) or "").strip() for field in _TEXT_FIELDS}
    published_at = _parse_published_at(data.get("published_at"))

    job = Job.objects.filter(source=source, source_id=source_id).first()
    if job is None:
        job = Job.objects.create(
            source=source,
            source_id=source_id,
            company=company,
            published_at=published_at,
            title_key=title_key(incoming["title"])[:255],
            city_key=city_key(incoming["location"])[:100],
            **incoming,
        )
        job.technologies.set(_resolve_technologies(data.get("technologies")))
        return job, True

    incomplete = not incoming["description"] and bool(job.description)

    job.company = company
    for field, value in incoming.items():
        if value:
            setattr(job, field, value)
    if published_at is not None:
        job.published_at = published_at
    job.title_key = title_key(job.title)[:255]
    job.city_key = city_key(job.location)[:100]
    job.save()

    if incomplete:
        logger.info(
            "Job %s:%s arrived without description; keeping stored description "
            "and technologies",
            source,
            source_id,
        )
    else:
        # Sync M2M so re-ingestion clears technologies that were removed.
        job.technologies.set(_resolve_technologies(data.get("technologies")))

    return job, False


def ingest_jobs(normalized_jobs: list[dict]) -> dict:
    """Ingest many normalized jobs. Skips invalid rows and continues."""
    created = 0
    updated = 0
    skipped = 0
    errors: list[str] = []

    for item in normalized_jobs:
        try:
            _, was_created = ingest_normalized_job(item)
            if was_created:
                created += 1
            else:
                updated += 1
        except Exception as exc:  # noqa: BLE001 - keep collecting other rows
            skipped += 1
            source = item.get("source", "?") if isinstance(item, dict) else "?"
            source_id = item.get("source_id", "?") if isinstance(item, dict) else "?"
            logger.warning("Skipped job %s:%s -> %s", source, source_id, exc)
            errors.append(f"{source}:{source_id} -> {exc}")

    return {
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "errors": errors,
    }

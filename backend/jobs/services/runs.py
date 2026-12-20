"""Run a collector, ingest its output and keep a history of every run."""

from __future__ import annotations

import logging
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from jobs.models import CollectionRun
from jobs.services.dedupe import refresh_duplicates
from jobs.services.ingest import ingest_jobs

logger = logging.getLogger(__name__)

MAX_ERROR_MESSAGE_CHARS = 5000


class CollectionAlreadyRunning(RuntimeError):
    """Another collection for the same source is still in progress."""


def _stale_after() -> timedelta:
    minutes = getattr(settings, "COLLECTION_LOCK_TIMEOUT_MINUTES", 120)
    return timedelta(minutes=minutes)


def start_run(source: str, scope: str = "") -> CollectionRun:
    """
    Register a new running collection, or raise CollectionAlreadyRunning.

    The lock is a partial unique constraint (one "running" row per source), so
    it holds across processes. A run that has been "running" for longer than
    COLLECTION_LOCK_TIMEOUT_MINUTES is assumed to have crashed and is closed.
    """
    now = timezone.now()
    stale = CollectionRun.objects.filter(
        source=source,
        status=CollectionRun.Status.RUNNING,
        started_at__lt=now - _stale_after(),
    )
    for run in stale:
        logger.warning("Closing stale collection run %s (started %s)", run.pk, run.started_at)
    stale.update(
        status=CollectionRun.Status.FAILED,
        finished_at=now,
        error_message="Marked as failed: run did not finish (stale lock).",
    )

    try:
        with transaction.atomic():
            return CollectionRun.objects.create(source=source, scope=scope)
    except IntegrityError as exc:
        raise CollectionAlreadyRunning(
            f"A {source} collection is already running."
        ) from exc


def _finish(run: CollectionRun, status: str, **fields) -> CollectionRun:
    run.status = status
    run.finished_at = timezone.now()
    for name, value in fields.items():
        setattr(run, name, value)
    run.save()
    return run


def run_collection(
    collector,
    collect_kwargs: dict | None = None,
    scope: str = "",
    source: str | None = None,
) -> CollectionRun:
    """
    Collect, ingest and record the run.

    Raises CollectionAlreadyRunning if another run holds the lock, and
    re-raises collector errors after recording them as a failed run.
    """
    source = source or collector.source
    run = start_run(source, scope)
    logger.info("Collection run %s started (source=%s scope=%s)", run.pk, source, scope)

    try:
        normalized = collector.collect(**(collect_kwargs or {}))
        result = ingest_jobs(normalized)
    except Exception as exc:
        logger.exception("Collection run %s failed", run.pk)
        _finish(
            run,
            CollectionRun.Status.FAILED,
            error_message=str(exc)[:MAX_ERROR_MESSAGE_CHARS],
        )
        raise

    # Duplicate detection never decides whether a collection succeeded.
    try:
        refresh_duplicates()
    except Exception:  # noqa: BLE001
        logger.exception("Duplicate detection failed after run %s", run.pk)

    # Any collector may report partial failures (each source has its own FetchReport class).
    report = getattr(collector, "report", None)
    problems: list[str] = []
    if getattr(report, "partial", None) is True:
        problems.append(report.summary())
    problems.extend(result["errors"][:20])

    partial = bool(problems) or result["skipped"] > 0
    _finish(
        run,
        CollectionRun.Status.PARTIAL if partial else CollectionRun.Status.SUCCESS,
        created_count=result["created"],
        updated_count=result["updated"],
        skipped_count=result["skipped"],
        error_message="\n".join(problems)[:MAX_ERROR_MESSAGE_CHARS],
    )
    logger.info(
        "Collection run %s finished: status=%s created=%s updated=%s skipped=%s",
        run.pk,
        run.status,
        run.created_count,
        run.updated_count,
        run.skipped_count,
    )
    return run

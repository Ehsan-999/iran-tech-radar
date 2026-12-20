"""Built-in scheduler: collect every active source every N minutes, surviving restarts."""

import logging
import time
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from collectors import ACTIVE_SOURCES, SOURCE_CATEGORIES, get_collector
from jobs.models import CollectionRun
from jobs.services.runs import CollectionAlreadyRunning, run_collection

logger = logging.getLogger(__name__)

RETRY_AFTER_FAILURE_MINUTES = 30


def seconds_until_next_run(interval_minutes: int, now=None, source: str = "jobvision") -> float:
    """
    How long to wait before the next collection, based on the recorded history.

    - never collected before                  -> 0 (run now)
    - last run succeeded / was partial        -> wait until finished_at + interval
    - last run failed                         -> retry sooner: finished_at + min(interval, 30 min)
    A restart therefore does not trigger a fresh 15-30 minute collection if the
    data is still recent.
    """
    now = now or timezone.now()
    last = CollectionRun.objects.filter(source=source).exclude(status=CollectionRun.Status.RUNNING).order_by("-started_at", "-id").first()
    if last is None:
        return 0.0
    ok = last.status in (CollectionRun.Status.SUCCESS, CollectionRun.Status.PARTIAL)
    wait_minutes = interval_minutes if ok else min(interval_minutes, RETRY_AFTER_FAILURE_MINUTES)
    due = (last.finished_at or last.started_at) + timedelta(minutes=wait_minutes)
    return max(0.0, (due - now).total_seconds())


class Command(BaseCommand):
    help = (
        "Run the collectors periodically in the foreground (Ctrl+C to stop). "
        "Keep it running as a service (see README: Docker Compose or systemd)."
    )

    def add_arguments(self, parser):
        default = getattr(settings, "COLLECT_INTERVAL_MINUTES", 360)
        parser.add_argument(
            "--interval-minutes",
            type=int,
            default=default,
            help=f"Minutes between runs (default: {default}, from COLLECT_INTERVAL_MINUTES)",
        )
        parser.add_argument(
            "--source",
            default="all",
            choices=["all", *ACTIVE_SOURCES],
            help="Source to collect (default: all active sources, each on its own schedule)",
        )
        parser.add_argument(
            "--category",
            default=None,
            help="Collect a single category instead of all (requires --source)",
        )
        parser.add_argument("--limit", type=int, default=None, help="Max jobs per category")
        parser.add_argument("--run-now", action="store_true", help="Collect immediately on start instead of waiting until the next due time")
        parser.add_argument("--once", action="store_true", help="Run a single collection now and exit")

    def handle(self, *args, **options):
        interval = options["interval_minutes"]
        category = options["category"]
        limit = options["limit"]
        sources = list(ACTIVE_SOURCES) if options["source"] == "all" else [options["source"]]

        if interval < 1:
            raise CommandError("--interval-minutes must be at least 1.")
        if category:
            if len(sources) != 1:
                raise CommandError("--category needs a single --source.")
            if category not in SOURCE_CATEGORIES.get(sources[0], []):
                raise CommandError(f"Unknown {sources[0]} category '{category}'.")

        collect_kwargs = {"category": category} if category else {}
        scope = f"category={category}" if category else "all-categories"
        if limit:
            collect_kwargs["limit"] = limit
            scope += f" limit={limit}"

        self.stdout.write(f"Scheduler started: {', '.join(sources)} every {interval} minute(s) ({scope}).")

        try:
            if options["once"]:
                for source in sources:
                    self._run_once(source, collect_kwargs, scope)
                return
            force_first = options["run_now"]
            blocked_until: dict[str, float] = {}  # source -> monotonic time (it was locked by another run)
            while True:
                now = time.monotonic()
                delays = {
                    source: 0.0 if force_first else max(seconds_until_next_run(interval, source=source), blocked_until.get(source, 0.0) - now)
                    for source in sources
                }
                force_first = False
                wait = min(delays.values())
                if wait > 0:
                    self.stdout.write(f"Next collection in {wait / 60:.1f} minute(s).")
                    time.sleep(wait)
                for source in (name for name in sources if delays[name] <= wait + 1.0):
                    if self._run_once(source, collect_kwargs, scope) == "locked":
                        # another run (e.g. a manual one) is in progress: look again later
                        blocked_until[source] = time.monotonic() + min(interval, RETRY_AFTER_FAILURE_MINUTES) * 60
        except KeyboardInterrupt:
            self.stdout.write("Scheduler stopped.")

    def _run_once(self, source, collect_kwargs, scope) -> str:
        try:
            run = run_collection(get_collector(source), dict(collect_kwargs), scope=scope, source=source)
        except CollectionAlreadyRunning as exc:
            logger.warning("Skipping scheduled run: %s", exc)
            self.stderr.write(self.style.WARNING(str(exc)))
            return "locked"
        except Exception as exc:  # noqa: BLE001 - the scheduler must keep running
            logger.error("Scheduled collection failed: %s", exc)
            self.stderr.write(self.style.ERROR(f"Collection failed: {exc}"))
            return "failed"
        self.stdout.write(
            self.style.SUCCESS(
                f"[{source}] run {run.pk} {run.status}: created={run.created_count} "
                f"updated={run.updated_count} skipped={run.skipped_count}"
            )
        )
        return run.status

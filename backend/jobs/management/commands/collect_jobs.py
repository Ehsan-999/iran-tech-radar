import logging

from django.core.management.base import BaseCommand, CommandError

from collectors import COLLECTORS, SOURCE_CATEGORIES, get_collector
from collectors.jobvision import fetch_job_detail
from collectors.normalizer import normalize_jobs
from collectors.normalizer import normalize_job
from jobs.models import Job
from jobs.services.ingest import ingest_normalized_job
from jobs.services.runs import CollectionAlreadyRunning, run_collection

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Collect job postings from a source, normalize, and save to the database."

    def add_arguments(self, parser):
        parser.add_argument(
            "--source",
            default="jobvision",
            choices=sorted(COLLECTORS.keys()),
            help="Job source to collect from (default: jobvision)",
        )
        known = "; ".join(f"{name}: {', '.join(values)}" for name, values in SOURCE_CATEGORIES.items())
        parser.add_argument(
            "--category",
            default=None,
            help=f"Category of the source (default: its first one, e.g. developer for jobvision). Known: {known}",
        )
        parser.add_argument(
            "--all-categories",
            action="store_true",
            help="Collect every configured category of the source",
        )
        parser.add_argument(
            "--show-raw",
            action="store_true",
            help="With --dry-run: print the first raw API item and which normalized fields came out empty",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Fetch and normalize only; do not write to the database",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=None,
            help="Optional max number of jobs to fetch/process (per category)",
        )
        parser.add_argument(
            "--refresh-missing-descriptions",
            action="store_true",
            help="Refresh empty JobVision descriptions using detail API",
        )

    def refresh_missing_descriptions(self):
        jobs = Job.objects.filter(source="jobvision", description="")

        total = jobs.count()
        updated = 0
        failed = 0

        self.stdout.write(f"Found {total} jobs with empty descriptions.")

        for job in jobs.iterator():
            try:
                detail = fetch_job_detail(str(job.source_id))
                normalized = normalize_job(detail, source="jobvision") if detail else {}

                if not normalized.get("description"):
                    failed += 1
                    self.stdout.write(
                        self.style.WARNING(f"No description found for job {job.source_id}")
                    )
                    continue

                # The detail payload has no id; keep the stored identity.
                normalized["source_id"] = job.source_id
                normalized["company"] = normalized.get("company") or {}
                if not normalized["company"].get("name"):
                    normalized["company"] = {"name": job.company.name}
                ingest_normalized_job(normalized)
                updated += 1

            except Exception as exc:  # noqa: BLE001 - keep going with other jobs
                failed += 1
                logger.warning("Failed refreshing job %s: %s", job.source_id, exc)
                self.stderr.write(
                    self.style.ERROR(f"Failed job {job.source_id}: {exc}")
                )

        self.stdout.write(
            self.style.SUCCESS(f"Backfill completed. updated={updated}, failed={failed}")
        )

    def handle(self, *args, **options):
        source = options["source"]
        category = options["category"]
        all_categories = options["all_categories"]
        dry_run = options["dry_run"]
        limit = options["limit"]

        if options["refresh_missing_descriptions"]:
            if source != "jobvision":
                raise CommandError(
                    "Description refresh is currently supported only for JobVision."
                )
            self.refresh_missing_descriptions()
            return

        if limit is not None and limit < 1:
            raise CommandError("--limit must be a positive integer.")

        try:
            collector = get_collector(source)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        collect_kwargs = {}
        categories = SOURCE_CATEGORIES.get(source)

        if categories:
            if all_categories:
                scope = "all-categories"
                self.stdout.write(f"Collecting from {source} (all configured categories)...")
            else:
                category = category or categories[0]
                if category not in categories:
                    raise CommandError(
                        f"Unknown {source} category '{category}'. Choose one of: {', '.join(categories)}"
                    )
                collect_kwargs["category"] = category
                scope = f"category={category}"
                self.stdout.write(f"Collecting from {source} (category={category})...")
        else:
            if all_categories:
                raise CommandError(f"--all-categories is not supported for {source}.")
            scope = ""
            self.stdout.write(f"Collecting from {source}...")

        if limit is not None:
            collect_kwargs["limit"] = limit
            scope = f"{scope} limit={limit}".strip()

        if options["show_raw"] and not dry_run:
            raise CommandError("--show-raw can only be used together with --dry-run.")

        if dry_run:
            self._dry_run(collector, collect_kwargs, show_raw=options["show_raw"])
            return

        try:
            run = run_collection(collector, collect_kwargs, scope=scope, source=source)
        except CollectionAlreadyRunning as exc:
            raise CommandError(str(exc)) from exc
        except NotImplementedError as exc:
            raise CommandError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise CommandError(f"Collection failed: {exc}") from exc

        self.stdout.write(
            self.style.SUCCESS(
                f"Done ({run.status}). created={run.created_count} "
                f"updated={run.updated_count} skipped={run.skipped_count}"
            )
        )
        if run.error_message:
            for line in run.error_message.splitlines()[:10]:
                self.stderr.write(self.style.WARNING(line))

    def _dry_run(self, collector, collect_kwargs, show_raw=False):
        try:
            if show_raw:
                raw = collector.fetch(**collect_kwargs)
                normalized = normalize_jobs(raw, source=collector.source)
                self._print_raw(raw)
            else:
                normalized = collector.collect(**collect_kwargs)
        except NotImplementedError as exc:
            raise CommandError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise CommandError(f"Collection failed: {exc}") from exc

        self.stdout.write(f"Normalized {len(normalized)} jobs.")
        if normalized:
            sample = normalized[0]
            msg = (
                f"\n--- Sample Details ---\n"
                f"Source ID: {sample.get('source_id')}\n"
                f"Title: {sample.get('title')}\n"
                f"Company: {((sample.get('company') or {}).get('name'))}\n"
                f"\nDescription:\n{(sample.get('description') or '')[:1000]}\n"
                f"\nTechnologies:\n{sample.get('technologies', [])}\n"
                f"----------------------"
            )
            # Console encodings on some Windows setups cannot print Persian text.
            self.stdout.write(msg.encode("ascii", "backslashreplace").decode("ascii"))
            empty = [key for key in ("title", "description", "location", "experience_level", "employment_type", "category", "published_at", "source_url") if not sample.get(key)]
            if not (sample.get("company") or {}).get("name"):
                empty.append("company.name")
            if empty:
                self.stdout.write(self.style.WARNING(f"Empty in the first normalized job: {', '.join(empty)}"))
                if show_raw:
                    self.stdout.write(self.style.WARNING(
                        "If one of these should have a value, its key in the raw item above differs from "
                        "the names collectors/normalizer.py expects: adjust the key lists there."
                    ))
        self.stdout.write(self.style.WARNING("Dry run - nothing saved."))

    def _print_raw(self, raw):
        import json

        if not raw:
            self.stdout.write("No raw items were returned.")
            return
        first = raw[0]
        keys = sorted(first) if isinstance(first, dict) else type(first).__name__
        self.stdout.write(f"\n--- First raw item ({len(raw)} fetched) ---\nTop-level keys: {keys}")
        text = json.dumps(first, ensure_ascii=True, indent=2, default=str)  # ascii: safe in any console
        self.stdout.write(text[:4000] + ("\n... (truncated)" if len(text) > 4000 else ""))
        self.stdout.write("--- end of raw item ---")

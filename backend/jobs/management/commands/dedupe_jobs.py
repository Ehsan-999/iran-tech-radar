import logging

from django.core.management.base import BaseCommand

from jobs.models import Job
from jobs.services.dedupe import refresh_duplicates

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = (
        "Detect the same job posted on several sites and hide the extra copies "
        "(nothing is deleted). Runs automatically after every collection."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Show what would change without saving")
        parser.add_argument("--show", type=int, default=10, help="How many duplicate pairs to list (default 10)")

    def handle(self, *args, **options):
        result = refresh_duplicates(dry_run=options["dry_run"])
        self.stdout.write(
            f"Examined {result['companies']} multi-source company(ies): "
            f"{result['duplicates']} duplicate(s), {result['possible']} possible, {result['changed']} flag(s) changed."
        )
        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("Dry run - nothing saved."))
            return
        pairs = Job.objects.filter(duplicate_of__isnull=False).select_related("duplicate_of", "company")[: options["show"]]
        for job in pairs:
            line = f"  [{job.source}#{job.source_id}] {job.title}  ==  [{job.duplicate_of.source}#{job.duplicate_of.source_id}]  ({job.company.name})"
            self.stdout.write(line.encode("ascii", "backslashreplace").decode("ascii"))

from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Count

from companies.models import Company
from config.textnorm import company_key
from jobs.models import Job
from jobs.services.dedupe import refresh_duplicates


class Command(BaseCommand):
    help = (
        "Merge companies whose names are spelling variants of each other "
        "(e.g. 'دیجی‌کالا' / 'دیجی کالا' / 'شرکت دیجی‌کالا (سهامی خاص)'). "
        "Shows the plan by default; --apply performs it. No job is ever deleted."
    )

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Actually merge (default: only show the plan)")

    def handle(self, *args, **options):
        apply = options["apply"]
        # make sure every company has its matching key
        for company in Company.objects.filter(normalized_name=""):
            key = company_key(company.name)
            if key:
                Company.objects.filter(pk=company.pk).update(normalized_name=key)

        keys = (
            Company.objects.exclude(normalized_name="")
            .values("normalized_name")
            .annotate(n=Count("id"))
            .filter(n__gt=1)
            .values_list("normalized_name", flat=True)
        )
        if not keys:
            self.stdout.write("No duplicate companies found.")
            return

        merged_into = []
        for key in keys:
            members = list(Company.objects.filter(normalized_name=key).annotate(job_total=Count("jobs")).order_by("-job_total", "id"))
            primary, others = members[0], members[1:]
            names = " | ".join(f"{c.name} ({c.job_total})" for c in members)
            self.stdout.write((f"{'MERGE' if apply else 'would merge'}: {names}").encode("ascii", "backslashreplace").decode("ascii"))
            if not apply:
                continue
            with transaction.atomic():
                for other in others:
                    Job.objects.filter(company=other).update(company=primary)
                    for field in ("site", "description", "category"):
                        if not getattr(primary, field) and getattr(other, field):
                            setattr(primary, field, getattr(other, field))
                    primary.members = max(primary.members, other.members)
                    other.delete()
                primary.save()
            merged_into.append(primary.id)

        if apply:
            result = refresh_duplicates(company_ids=merged_into)
            self.stdout.write(self.style.SUCCESS(
                f"Merged {len(merged_into)} group(s). Duplicate postings now flagged: {result['duplicates']}."
            ))
        else:
            self.stdout.write(self.style.WARNING("Nothing changed. Run again with --apply to merge."))

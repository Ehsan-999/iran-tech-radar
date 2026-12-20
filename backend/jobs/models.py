from django.db import models
from django.db.models import Q, UniqueConstraint

from companies.models import Company
from technologies.models import Technology


class Job(models.Model):
    company = models.ForeignKey(
        Company,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="jobs",
    )
    technologies = models.ManyToManyField(
        Technology,
        related_name="jobs",
        blank=True,
    )
    title = models.CharField(max_length=200, default="")
    description = models.TextField(default="")
    category = models.CharField(max_length=200, default="")
    # JobVision category URL slug the job was collected from (e.g. "developer").
    category_slug = models.CharField(
        max_length=150, default="", blank=True, db_index=True
    )
    location = models.CharField(max_length=100, default="")
    experience_level = models.CharField(max_length=50,blank=True,default="")
    employment_type = models.CharField(max_length=50, default="")

    source = models.CharField(max_length=100, default="")
    source_id = models.CharField(max_length=100, default="")
    source_url = models.URLField(max_length=1000 ,default="", blank=True)

    published_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, null=True, blank=True)

    # --- cross-source duplicate detection (see jobs/services/dedupe.py) ---------------
    # Matching keys derived from title / location (config.textnorm). Never shown.
    title_key = models.CharField(max_length=255, default="", blank=True)
    city_key = models.CharField(max_length=100, default="", blank=True)
    # Set when this posting is the same job as `duplicate_of`, listed on ANOTHER site.
    # The row is kept (idempotent collection, no data loss) but hidden from lists and statistics.
    duplicate_of = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="duplicates"
    )
    # Looks similar but is not certain enough to merge: only a hint, nothing is hidden.
    possible_duplicate_of = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="possible_duplicates"
    )

    class Meta:
        constraints = [
            UniqueConstraint(
                fields=["source", "source_id"],
                name="unique_job",
            )
        ]

    def __str__(self):
        return self.title or f"{self.source}:{self.source_id}"


class CollectionRun(models.Model):
    """One execution of a collector. Used for history, last-success and locking."""

    class Status(models.TextChoices):
        RUNNING = "running", "Running"
        SUCCESS = "success", "Success"
        PARTIAL = "partial", "Partial"
        FAILED = "failed", "Failed"

    source = models.CharField(max_length=100)
    scope = models.CharField(max_length=200, default="", blank=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.RUNNING
    )
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    created_count = models.PositiveIntegerField(default=0)
    updated_count = models.PositiveIntegerField(default=0)
    skipped_count = models.PositiveIntegerField(default=0)
    error_message = models.TextField(default="", blank=True)

    class Meta:
        ordering = ["-started_at", "-id"]
        constraints = [
            # At most one running collection per source (race-free lock).
            UniqueConstraint(
                fields=["source"],
                condition=Q(status="running"),
                name="one_running_collection_per_source",
            )
        ]

    def __str__(self):
        return f"{self.source} {self.status} @ {self.started_at:%Y-%m-%d %H:%M}"

from drf_spectacular.utils import extend_schema_field, inline_serializer
from rest_framework import serializers

from companies.serializers import CompanyRefSerializer

from .models import CollectionRun, Job


class ListingRefSerializer(serializers.Serializer):
    """The same job as listed on another site."""

    id = serializers.IntegerField()
    source = serializers.CharField()
    source_url = serializers.CharField(allow_blank=True)


class JobListSerializer(serializers.ModelSerializer):
    company = CompanyRefSerializer(read_only=True)
    duplicate_of = serializers.IntegerField(
        source="duplicate_of_id", read_only=True, allow_null=True,
        help_text="Id of the visible posting this one duplicates (only returned with include_duplicates=true)",
    )
    technologies = serializers.SlugRelatedField(
        many=True, read_only=True, slug_field="name"
    )

    class Meta:
        model = Job
        fields = [
            "id",
            "title",
            "company",
            "category",
            "category_slug",
            "location",
            "experience_level",
            "employment_type",
            "technologies",
            "source",
            "source_url",
            "published_at",
            "duplicate_of",
        ]


class JobDetailSerializer(JobListSerializer):
    possible_duplicate_of = serializers.IntegerField(
        source="possible_duplicate_of_id", read_only=True, allow_null=True,
        help_text="Id of a similar posting on another site (a hint, not a confirmed duplicate)",
    )
    also_listed_on = serializers.SerializerMethodField(help_text="The same job on other sites")

    class Meta(JobListSerializer.Meta):
        fields = JobListSerializer.Meta.fields + [
            "possible_duplicate_of",
            "also_listed_on",
            "description",
            "source_id",
            "created_at",
        ]

    @extend_schema_field(ListingRefSerializer(many=True))
    def get_also_listed_on(self, obj) -> list[dict]:
        root = obj.duplicate_of or obj
        members = [root] + list(root.duplicates.all())
        return [{"id": m.id, "source": m.source, "source_url": m.source_url} for m in members if m.id != obj.id]


class CategorySerializer(serializers.Serializer):
    slug = serializers.CharField(help_text="JobVision category slug; empty for older rows")
    title = serializers.CharField()
    job_count = serializers.IntegerField()


def list_envelope(name, item_serializer):
    """Schema of the plain ``{"count": n, "results": [...]}`` list responses."""
    return inline_serializer(
        name=name,
        fields={
            "count": serializers.IntegerField(),
            "results": item_serializer(many=True),
        },
    )


# ---- analytics ---------------------------------------------------------

class LimitQuerySerializer(serializers.Serializer):
    limit = serializers.IntegerField(
        required=False,
        default=20,
        min_value=0,
        max_value=100,
        help_text="Max rows to return (1-100). 0 returns all rows.",
    )


class RangeQuerySerializer(serializers.Serializer):
    """Optional date range for statistics. Only jobs with a publish date inside it are counted."""

    days = serializers.IntegerField(
        required=False, min_value=1, max_value=3650,
        help_text="Only jobs published in the last N days (e.g. 7 or 30).",
    )
    published_after = serializers.DateField(required=False, help_text="Only jobs published on/after this date (YYYY-MM-DD).")
    published_before = serializers.DateField(required=False, help_text="Only jobs published on/before this date (YYYY-MM-DD).")

    def validate(self, attrs):
        if attrs.get("days") and (attrs.get("published_after") or attrs.get("published_before")):
            raise serializers.ValidationError("Use either `days` or `published_after`/`published_before`, not both.")
        if attrs.get("published_after") and attrs.get("published_before") and attrs["published_after"] > attrs["published_before"]:
            raise serializers.ValidationError("`published_after` must not be later than `published_before`.")
        return attrs


class LimitRangeQuerySerializer(RangeQuerySerializer, LimitQuerySerializer):
    pass


class TrendQuerySerializer(serializers.Serializer):
    interval = serializers.ChoiceField(
        choices=["day", "week", "month"], required=False, default="month"
    )


class TechnologyDemandSerializer(serializers.Serializer):
    technology = serializers.CharField()
    job_count = serializers.IntegerField()


class LocationCountSerializer(serializers.Serializer):
    location = serializers.CharField()
    job_count = serializers.IntegerField()


class ExperienceCountSerializer(serializers.Serializer):
    experience_level = serializers.CharField()
    job_count = serializers.IntegerField()


class EmploymentTypeCountSerializer(serializers.Serializer):
    employment_type = serializers.CharField()
    job_count = serializers.IntegerField()


class TopCompanySerializer(serializers.Serializer):
    company_id = serializers.IntegerField()
    company = serializers.CharField()
    job_count = serializers.IntegerField()


class TrendRangeQuerySerializer(RangeQuerySerializer, TrendQuerySerializer):
    pass


class TechnologyTrendQuerySerializer(TrendRangeQuerySerializer):
    technologies = serializers.CharField(
        required=False, help_text="Comma-separated technology names (e.g. Python,Docker). Default: the most requested ones."
    )
    limit = serializers.IntegerField(
        required=False, default=5, min_value=1, max_value=10,
        help_text="How many of the most requested technologies to include when `technologies` is not given.",
    )

    def validate_technologies(self, value):
        names = [part.strip() for part in value.split(",") if part.strip()]
        if len(names) > 10:
            raise serializers.ValidationError("At most 10 technologies can be compared.")
        return names


class TechnologyCategoryStatSerializer(serializers.Serializer):
    key = serializers.CharField(help_text="Machine key, usable as `category` in /technologies/")
    title = serializers.CharField()
    technologies = serializers.IntegerField(help_text="Distinct technologies of this category found in the jobs")
    job_count = serializers.IntegerField(help_text="Jobs that mention at least one technology of this category")


class TechnologyTrendSeriesSerializer(serializers.Serializer):
    technology = serializers.CharField()
    total = serializers.IntegerField()
    counts = serializers.ListField(child=serializers.IntegerField(), help_text="Jobs per period, aligned with `periods`")


class TrendPointSerializer(serializers.Serializer):
    period = serializers.CharField(help_text="ISO date of the period start")
    job_count = serializers.IntegerField()


class CollectionRunSerializer(serializers.ModelSerializer):
    """Run history. Error details are intentionally not exposed publicly."""

    duration_seconds = serializers.SerializerMethodField()

    class Meta:
        model = CollectionRun
        fields = [
            "id", "source", "scope", "status", "started_at", "finished_at",
            "duration_seconds", "created_count", "updated_count", "skipped_count",
        ]

    def get_duration_seconds(self, obj) -> int | None:
        if not obj.finished_at:
            return None
        return int((obj.finished_at - obj.started_at).total_seconds())


class DashboardStatsSerializer(serializers.Serializer):
    total_jobs = serializers.IntegerField()
    total_companies = serializers.IntegerField()
    total_technologies = serializers.IntegerField()
    jobs_with_technologies = serializers.IntegerField()
    jobs_with_published_date = serializers.IntegerField()
    range = serializers.DictField(allow_null=True, help_text="The applied date range, or null for all-time totals")
    last_successful_collection = serializers.DictField(allow_null=True)
    last_collection = serializers.DictField(allow_null=True, help_text="Most recent run of any status")
    collection_interval_minutes = serializers.IntegerField(
        allow_null=True, help_text="Configured scheduler interval; it only applies while run_scheduler is running"
    )

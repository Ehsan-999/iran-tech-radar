import django_filters
from django.db.models import Exists, F, OuterRef, Q

from .models import Job

ORDERING_CHOICES = [("newest", "Newest first"), ("oldest", "Oldest first")]


class JobFilter(django_filters.FilterSet):
    search = django_filters.CharFilter(
        method="filter_search",
        help_text="Every word must appear in the title, description or company name.",
    )
    category = django_filters.CharFilter(
        method="filter_category",
        help_text="Category slug (e.g. developer) or exact category title.",
    )
    company = django_filters.NumberFilter(field_name="company_id", help_text="Company id.")
    company_name = django_filters.CharFilter(
        field_name="company__name", lookup_expr="icontains"
    )
    technology = django_filters.CharFilter(
        method="filter_technology",
        help_text="Technology name; comma-separated names require ALL of them (e.g. Python,Django).",
    )
    source = django_filters.CharFilter(lookup_expr="iexact", help_text="Job source, e.g. jobvision.")
    employment_type = django_filters.CharFilter(lookup_expr="iexact")
    experience_level = django_filters.CharFilter(lookup_expr="iexact")
    location = django_filters.CharFilter(lookup_expr="icontains")
    published_after = django_filters.DateFilter(
        field_name="published_at", lookup_expr="date__gte"
    )
    published_before = django_filters.DateFilter(
        field_name="published_at", lookup_expr="date__lte"
    )
    include_duplicates = django_filters.BooleanFilter(
        method="filter_noop",
        help_text="By default a job posted on several sites is listed once. Set true to list every posting.",
    )
    ordering = django_filters.ChoiceFilter(
        choices=ORDERING_CHOICES,
        method="filter_ordering",
        empty_label=None,
        help_text="Sort by publish date. Default: newest.",
    )

    class Meta:
        model = Job
        fields: list[str] = []

    def filter_noop(self, queryset, name, value):
        return queryset  # applied in filter_queryset below

    def filter_queryset(self, queryset):
        queryset = super().filter_queryset(queryset)
        if not self.form.cleaned_data.get("include_duplicates"):
            queryset = queryset.filter(duplicate_of__isnull=True)
        return queryset

    def filter_search(self, queryset, name, value):
        for term in value.split():
            queryset = queryset.filter(
                Q(title__icontains=term)
                | Q(description__icontains=term)
                | Q(company__name__icontains=term)
            )
        return queryset

    def filter_category(self, queryset, name, value):
        value = value.strip()
        return queryset.filter(Q(category_slug__iexact=value) | Q(category__iexact=value))

    def filter_technology(self, queryset, name, value):
        through = Job.technologies.through
        for tech_name in (part.strip() for part in value.split(",")):
            if not tech_name:
                continue
            queryset = queryset.filter(
                Exists(
                    through.objects.filter(
                        job_id=OuterRef("pk"), technology__name__iexact=tech_name
                    )
                )
            )
        return queryset

    def filter_ordering(self, queryset, name, value):
        # Applied by the view's default ordering; "oldest" flips it.
        if value == "oldest":
            return queryset.order_by(F("published_at").asc(nulls_last=True), "id")
        return queryset.order_by(F("published_at").desc(nulls_last=True), "-id")

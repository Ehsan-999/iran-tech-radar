import django_filters

from .models import Company


class CompanyFilter(django_filters.FilterSet):
    category = django_filters.CharFilter(lookup_expr="iexact")
    min_jobs = django_filters.NumberFilter(field_name="job_count", lookup_expr="gte", help_text="Only companies with at least this many jobs.")

    class Meta:
        model = Company
        fields: list[str] = []

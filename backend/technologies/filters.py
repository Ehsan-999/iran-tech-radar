import django_filters
from django.db.models.functions import Lower

from .categories import CHOICES, UNCATEGORIZED_KEY, all_classified_names, names_in_category
from .models import Technology


class TechnologyFilter(django_filters.FilterSet):
    category = django_filters.ChoiceFilter(
        choices=CHOICES,
        method="filter_category",
        help_text="Technology category key (see /analytics/technology-categories/). Use `uncategorized` for unclassified ones.",
    )

    class Meta:
        model = Technology
        fields: list[str] = []

    def filter_category(self, queryset, name, value):
        queryset = queryset.annotate(_lower_name=Lower("name"))
        if value == UNCATEGORIZED_KEY:
            return queryset.exclude(_lower_name__in=all_classified_names())
        return queryset.filter(_lower_name__in=names_in_category(value))

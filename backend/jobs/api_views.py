from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Count, F, Prefetch, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import OpenApiExample, extend_schema, extend_schema_view, inline_serializer
from rest_framework import filters, serializers, viewsets
from rest_framework.response import Response
from rest_framework.views import APIView

from technologies.models import Technology

from .filters import JobFilter
from .models import CollectionRun, Job
from .services import analytics
from .serializers import (
    CategorySerializer,
    CollectionRunSerializer,
    JobDetailSerializer,
    JobListSerializer,
    RangeQuerySerializer,
    list_envelope,
)

JOB_EXAMPLE = {
    "id": 17,
    "title": "Python Developer",
    "company": {"id": 4, "name": "شرکت نمونه"},
    "category": "برنامه‌نویسی و توسعه نرم‌افزار",
    "category_slug": "developer",
    "location": "تهران، تهران",
    "experience_level": "میان‌سطح",
    "employment_type": "تمام وقت",
    "technologies": ["Django", "PostgreSQL", "Python"],
    "source": "jobvision",
    "source_url": "https://jobvision.ir/jobs/1234567",
    "published_at": "2026-11-01T08:30:00Z",
}


def job_queryset():
    """Jobs with related rows loaded up-front (avoids N+1 queries)."""
    return (
        Job.objects.select_related("company")
        .prefetch_related(
            Prefetch("technologies", queryset=Technology.objects.order_by("name"))
        )
        .order_by(F("published_at").desc(nulls_last=True), "-id")
    )


@extend_schema_view(
    list=extend_schema(
        tags=["Jobs"],
        summary="List jobs",
        description=(
            "Paginated job list. All filters can be combined. "
            "Errors use the shape `{\"error\": {\"status_code\", \"message\", \"details\"}}`."
        ),
        examples=[
            # drf-spectacular wraps this single item in the pagination envelope.
            OpenApiExample("Job in a page of results", value=JOB_EXAMPLE, response_only=True)
        ],
    ),
    retrieve=extend_schema(
        tags=["Jobs"],
        summary="Job detail",
        examples=[
            OpenApiExample(
                "Job",
                value={
                    **JOB_EXAMPLE,
                    "description": "شرح کامل آگهی ...",
                    "source_id": "1234567",
                    "created_at": "2026-11-02T10:00:00Z",
                },
                response_only=True,
            )
        ],
    ),
)
class JobViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only access to collected job postings."""

    filterset_class = JobFilter

    def get_queryset(self):
        queryset = job_queryset()
        if self.action == "retrieve":
            queryset = queryset.prefetch_related("duplicates")
        return queryset

    def get_object(self):
        # A single posting is always reachable by id, even when it is hidden from lists as a
        # duplicate: list filters (including the duplicate filter) must not apply here.
        try:
            obj = get_object_or_404(self.get_queryset(), pk=self.kwargs[self.lookup_field])
        except (ValueError, TypeError, DjangoValidationError) as exc:
            raise Http404 from exc
        self.check_object_permissions(self.request, obj)
        return obj

    def get_serializer_class(self):
        return JobDetailSerializer if self.action == "retrieve" else JobListSerializer


@extend_schema(
    tags=["Categories"],
    summary="List job categories with job counts",
    parameters=[RangeQuerySerializer],
    responses=list_envelope("CategoryList", CategorySerializer),
    examples=[
        OpenApiExample(
            "Categories",
            value={
                "count": 1,
                "results": [
                    {
                        "slug": "developer",
                        "title": "برنامه‌نویسی و توسعه نرم‌افزار",
                        "job_count": 11,
                    }
                ],
            },
            response_only=True,
        )
    ],
)
class CategoryListView(APIView):
    def get(self, request):
        query = RangeQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        rows = (
            analytics.scoped_jobs(query.validated_data)
            .exclude(Q(category="") & Q(category_slug=""))
            .values("category_slug", "category")
            .annotate(job_count=Count("id"))
            .order_by("-job_count", "category")
        )
        results = [
            {
                "slug": row["category_slug"],
                "title": row["category"],
                "job_count": row["job_count"],
            }
            for row in rows
        ]
        return Response({"count": len(results), "results": results})


@extend_schema(
    tags=["Jobs"],
    summary="Values the jobs list can be filtered by",
    description=(
        "Distinct technologies, locations, experience levels, employment types, categories and sources "
        "with their job counts, in one request. Use them to fill filter dropdowns."
    ),
    parameters=[RangeQuerySerializer],
    responses=inline_serializer(
        "JobFilterOptions",
        fields={
            name: serializers.ListField(child=serializers.DictField())
            for name in ("technologies", "locations", "experience_levels", "employment_types", "categories", "sources")
        },
    ),
)
class JobFilterOptionsView(APIView):
    def get(self, request):
        query = RangeQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        return Response(analytics.get_filter_options(analytics.clean_range(query.validated_data)))


@extend_schema_view(
    list=extend_schema(
        tags=["Collection"],
        summary="History of data collection runs",
        description=(
            "Newest first. Shows when the data was last refreshed and whether each run succeeded, was partial "
            "or failed. Error details are not exposed."
        ),
    ),
    retrieve=extend_schema(tags=["Collection"], summary="One collection run"),
)
class CollectionRunViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = CollectionRun.objects.all()
    serializer_class = CollectionRunSerializer
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ["source", "status"]
    ordering_fields = ["started_at", "finished_at"]
    ordering = ["-started_at", "-id"]

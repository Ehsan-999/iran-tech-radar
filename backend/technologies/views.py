from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import OpenApiExample, extend_schema, extend_schema_view, inline_serializer
from rest_framework import filters, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from jobs.api_views import job_queryset
from jobs.filters import JobFilter
from jobs.serializers import JobListSerializer, TrendPointSerializer, TrendRangeQuerySerializer
from jobs.services import analytics

from .filters import TechnologyFilter
from .models import Technology
from .serializers import TechnologySerializer


@extend_schema_view(
    list=extend_schema(
        tags=["Technologies"],
        summary="List technologies with job counts and category",
        examples=[
            OpenApiExample(
                "Technology in a page of results",
                value={"id": 3, "name": "Python", "job_count": 14, "category_key": "language", "category": "زبان برنامه‌نویسی"},
                response_only=True,
            )
        ],
    ),
    retrieve=extend_schema(tags=["Technologies"], summary="Technology detail"),
)
class TechnologyViewSet(viewsets.ReadOnlyModelViewSet):
    """Technologies mentioned in jobs. `job_count` is how many jobs use each."""

    filterset_class = TechnologyFilter  # replaced per action where needed
    serializer_class = TechnologySerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["name"]
    ordering_fields = ["name", "job_count"]
    ordering = ["-job_count", "name"]

    def get_queryset(self):
        if self.action == "jobs":
            return job_queryset()
        return Technology.objects.annotate(job_count=Count("jobs", filter=Q(jobs__duplicate_of__isnull=True), distinct=True))

    @extend_schema(
        tags=["Technologies"],
        summary="Jobs that use a technology",
        responses=JobListSerializer(many=True),
    )
    @action(
        detail=True,
        methods=["get"],
        serializer_class=JobListSerializer,
        filter_backends=[DjangoFilterBackend],
        filterset_class=JobFilter,
    )
    def jobs(self, request, pk=None):
        technology = get_object_or_404(Technology, pk=pk)
        queryset = self.filter_queryset(self.get_queryset().filter(technologies=technology))
        page = self.paginate_queryset(queryset)
        serializer = self.get_serializer(page, many=True)
        return self.get_paginated_response(serializer.data)

    @extend_schema(
        tags=["Technologies"],
        summary="Demand trend of one technology",
        description="Jobs per publish period that mention this technology. Only periods that have jobs are listed; undated jobs are not counted.",
        parameters=[TrendRangeQuerySerializer],
        responses=inline_serializer(
            "TechnologyTrendPoints",
            fields={
                "technology": serializers.CharField(),
                "interval": serializers.CharField(),
                "count": serializers.IntegerField(),
                "results": TrendPointSerializer(many=True),
            },
        ),
    )
    @action(detail=True, methods=["get"], filter_backends=[], pagination_class=None, filterset_class=None)
    def trend(self, request, pk=None):
        technology = get_object_or_404(Technology, pk=pk)
        query = TrendRangeQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        data = query.validated_data
        points = analytics.get_technology_trend_points(technology, data["interval"], analytics.clean_range(data))
        return Response({"technology": technology.name, "interval": data["interval"], "count": len(points), "results": points})

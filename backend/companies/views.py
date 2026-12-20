from django.db.models import Count, Max, Q
from django.shortcuts import get_object_or_404
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import OpenApiExample, extend_schema, extend_schema_view
from rest_framework import filters, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from jobs.api_views import job_queryset
from jobs.filters import JobFilter
from jobs.serializers import JobListSerializer
from jobs.services.analytics import get_company_top_technologies

from .filters import CompanyFilter
from .models import Company
from .serializers import CompanySerializer


@extend_schema_view(
    list=extend_schema(
        tags=["Companies"],
        summary="List companies with job counts",
        examples=[
            OpenApiExample(
                "Company in a page of results",
                value={
                    "id": 4,
                    "name": "شرکت نمونه",
                    "site": "",
                    "description": "",
                    "category": "",
                    "members": 0,
                    "job_count": 6,
                    "latest_job_at": "2026-11-01T08:30:00Z",
                    "top_technologies": [{"name": "Python", "job_count": 4}, {"name": "Docker", "job_count": 3}],
                },
                response_only=True,
            )
        ],
    ),
    retrieve=extend_schema(tags=["Companies"], summary="Company detail"),
)
class CompanyViewSet(viewsets.ReadOnlyModelViewSet):
    """Companies that posted jobs. `job_count` is the number of their jobs."""

    filterset_class = CompanyFilter
    serializer_class = CompanySerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["name"]
    ordering_fields = ["name", "job_count"]
    ordering = ["-job_count", "name"]

    def get_queryset(self):
        if self.action == "jobs":
            return job_queryset()
        visible = Q(jobs__duplicate_of__isnull=True)  # a job posted on several sites counts once
        return Company.objects.annotate(
            job_count=Count("jobs", filter=visible), latest_job_at=Max("jobs__published_at", filter=visible)
        )

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        context = {**self.get_serializer_context(), "top_technologies": get_company_top_technologies([c.id for c in page])}
        return self.get_paginated_response(self.get_serializer(page, many=True, context=context).data)

    def retrieve(self, request, *args, **kwargs):
        company = self.get_object()
        context = {**self.get_serializer_context(), "top_technologies": get_company_top_technologies([company.id])}
        return Response(self.get_serializer(company, context=context).data)

    @extend_schema(
        tags=["Companies"],
        summary="Jobs of a company",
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
        company = get_object_or_404(Company, pk=pk)
        queryset = self.filter_queryset(self.get_queryset().filter(company=company))
        page = self.paginate_queryset(queryset)
        serializer = self.get_serializer(page, many=True)
        return self.get_paginated_response(serializer.data)

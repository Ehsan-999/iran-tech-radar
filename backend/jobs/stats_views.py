from django.urls import reverse
from drf_spectacular.utils import OpenApiExample, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from jobs.serializers import (
    DashboardStatsSerializer,
    EmploymentTypeCountSerializer,
    ExperienceCountSerializer,
    LimitRangeQuerySerializer,
    LocationCountSerializer,
    RangeQuerySerializer,
    TechnologyCategoryStatSerializer,
    TechnologyDemandSerializer,
    TechnologyTrendQuerySerializer,
    TechnologyTrendSeriesSerializer,
    TopCompanySerializer,
    TrendPointSerializer,
    TrendRangeQuerySerializer,
    list_envelope,
)
from jobs.services import analytics

TAG = ["Analytics"]


def _validated(serializer_class, request) -> dict:
    query = serializer_class(data=request.query_params)
    query.is_valid(raise_exception=True)
    return query.validated_data


class LimitedStatsView(APIView):
    """Base for ranked statistics: validates ?limit= and the date range, wraps the rows."""

    service = None

    def get(self, request):
        data = _validated(LimitRangeQuerySerializer, request)
        results = type(self).service(limit=data["limit"], rng=analytics.clean_range(data))
        return Response({"count": len(results), "results": results})


@extend_schema(
    tags=TAG,
    summary="Most requested technologies",
    parameters=[LimitRangeQuerySerializer],
    responses=list_envelope("TechnologyDemandList", TechnologyDemandSerializer),
    examples=[
        OpenApiExample(
            "Top technologies",
            value={
                "count": 2,
                "results": [
                    {"technology": "Python", "job_count": 14},
                    {"technology": "Docker", "job_count": 9},
                ],
            },
            response_only=True,
        )
    ],
)
class TechnologyDemandView(LimitedStatsView):
    service = staticmethod(analytics.get_technology_demand)


@extend_schema(
    tags=TAG,
    summary="Jobs per location",
    parameters=[LimitRangeQuerySerializer],
    responses=list_envelope("LocationCountList", LocationCountSerializer),
)
class JobsByLocationView(LimitedStatsView):
    service = staticmethod(analytics.get_jobs_by_location)


@extend_schema(
    tags=TAG,
    summary="Jobs per experience level",
    parameters=[LimitRangeQuerySerializer],
    responses=list_envelope("ExperienceCountList", ExperienceCountSerializer),
)
class JobsByExperienceView(LimitedStatsView):
    service = staticmethod(analytics.get_jobs_by_experience)


@extend_schema(
    tags=TAG,
    summary="Jobs per employment type",
    parameters=[LimitRangeQuerySerializer],
    responses=list_envelope("EmploymentTypeCountList", EmploymentTypeCountSerializer),
)
class JobsByEmploymentTypeView(LimitedStatsView):
    service = staticmethod(analytics.get_jobs_by_employment_type)


@extend_schema(
    tags=TAG,
    summary="Companies with the most jobs",
    parameters=[LimitRangeQuerySerializer],
    responses=list_envelope("TopCompanyList", TopCompanySerializer),
)
class TopCompaniesView(LimitedStatsView):
    service = staticmethod(analytics.get_top_companies)


@extend_schema(
    tags=TAG,
    summary="Job postings over time",
    description="Counts jobs by publish date. Jobs without a publish date are not included.",
    parameters=[TrendRangeQuerySerializer],
    responses=list_envelope("TrendList", TrendPointSerializer),
    examples=[
        OpenApiExample(
            "Monthly trend",
            value={
                "count": 2,
                "results": [
                    {"period": "2026-09-01", "job_count": 12},
                    {"period": "2026-10-01", "job_count": 21},
                ],
            },
            response_only=True,
        )
    ],
)
class JobsOverTimeView(APIView):
    def get(self, request):
        data = _validated(TrendRangeQuerySerializer, request)
        results = analytics.get_jobs_over_time(data["interval"], rng=analytics.clean_range(data))
        return Response({"count": len(results), "results": results})


@extend_schema(
    tags=TAG,
    summary="Dashboard totals",
    description=(
        "All-time totals, or totals for a date range (`days`, or `published_after`/`published_before`). "
        "With a range, only jobs that have a publish date inside it are counted, and companies/technologies "
        "are those found in those jobs."
    ),
    parameters=[RangeQuerySerializer],
    responses=DashboardStatsSerializer,
    examples=[
        OpenApiExample(
            "Totals",
            value={
                "total_jobs": 50,
                "total_companies": 49,
                "total_technologies": 59,
                "jobs_with_technologies": 41,
                "jobs_with_published_date": 50,
                "range": None,
                "last_collection": {
                    "status": "success",
                    "started_at": "2026-11-03T18:20:00+00:00",
                    "finished_at": "2026-11-03T18:45:00+00:00",
                },
                "collection_interval_minutes": 360,
                "last_successful_collection": {
                    "source": "jobvision",
                    "scope": "all-categories",
                    "finished_at": "2026-11-03T18:45:00+00:00",
                    "created": 3,
                    "updated": 47,
                },
            },
            response_only=True,
        )
    ],
)
class DashboardStatsView(APIView):
    def get(self, request):
        data = _validated(RangeQuerySerializer, request)
        return Response(analytics.get_dashboard_stats(analytics.clean_range(data)))


@extend_schema(
    tags=TAG,
    summary="Jobs and technologies per technology category",
    description=(
        "Technologies are classified by an explicit map in `technologies/categories.py` (JobVision does not "
        "classify them). Technologies that are not in the map are reported as `uncategorized`."
    ),
    parameters=[RangeQuerySerializer],
    responses=list_envelope("TechnologyCategoryList", TechnologyCategoryStatSerializer),
    examples=[
        OpenApiExample(
            "Categories",
            value={
                "count": 2,
                "results": [
                    {"key": "language", "title": "زبان برنامه‌نویسی", "technologies": 6, "job_count": 31},
                    {"key": "database", "title": "پایگاه داده", "technologies": 4, "job_count": 18},
                ],
            },
            response_only=True,
        )
    ],
)
class TechnologyCategoriesView(APIView):
    def get(self, request):
        data = _validated(RangeQuerySerializer, request)
        results = analytics.get_technology_categories(analytics.clean_range(data))
        return Response({"count": len(results), "results": results})


@extend_schema(
    tags=TAG,
    summary="Demand trend of several technologies over time",
    description=(
        "Jobs per publish period for the chosen technologies (or the most requested ones) on a shared time axis. "
        "Jobs without a publish date are not counted."
    ),
    parameters=[TechnologyTrendQuerySerializer],
    responses=inline_serializer(
        "TechnologyTrend",
        fields={
            "interval": serializers.CharField(),
            "periods": serializers.ListField(child=serializers.CharField()),
            "count": serializers.IntegerField(),
            "results": TechnologyTrendSeriesSerializer(many=True),
        },
    ),
    examples=[
        OpenApiExample(
            "Monthly trend",
            value={
                "interval": "month",
                "periods": ["2026-09-01", "2026-10-01"],
                "count": 2,
                "results": [
                    {"technology": "Python", "total": 9, "counts": [4, 5]},
                    {"technology": "Docker", "total": 5, "counts": [2, 3]},
                ],
            },
            response_only=True,
        )
    ],
)
class TechnologyTrendView(APIView):
    def get(self, request):
        data = _validated(TechnologyTrendQuerySerializer, request)
        trend = analytics.get_technology_trend(
            names=data.get("technologies"),
            limit=data["limit"],
            interval=data["interval"],
            rng=analytics.clean_range(data),
        )
        return Response({"interval": data["interval"], "periods": trend["periods"], "count": len(trend["series"]), "results": trend["series"]})


ANALYTICS_ENDPOINTS = [
    ("dashboard-stats", "Totals: jobs, companies, technologies, last collection"),
    ("technology-demand", "Most requested technologies"),
    ("technology-categories", "Jobs and technologies per technology category"),
    ("technology-trend", "Demand trend of several technologies over time"),
    ("top-companies", "Companies with the most jobs"),
    ("jobs-by-location", "Jobs per location"),
    ("jobs-by-experience", "Jobs per experience level"),
    ("jobs-by-employment-type", "Jobs per employment type"),
    ("jobs-over-time", "Job postings over time"),
]


@extend_schema(
    tags=TAG,
    summary="List of analytics endpoints",
    responses=inline_serializer(
        "AnalyticsIndex",
        fields={
            "count": serializers.IntegerField(),
            "results": inline_serializer(
                "AnalyticsIndexItem",
                fields={"name": serializers.CharField(), "url": serializers.URLField(), "description": serializers.CharField()},
                many=True,
            ),
        },
    ),
)
class AnalyticsIndexView(APIView):
    def get(self, request):
        results = [
            {"name": name, "url": request.build_absolute_uri(reverse(name)), "description": description}
            for name, description in ANALYTICS_ENDPOINTS
        ]
        return Response({"count": len(results), "results": results})

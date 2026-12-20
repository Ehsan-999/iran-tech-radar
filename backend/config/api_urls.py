from django.urls import path
from rest_framework import routers

from companies.views import CompanyViewSet
from jobs import stats_views
from jobs.api_views import CategoryListView, CollectionRunViewSet, JobFilterOptionsView, JobViewSet
from technologies.views import TechnologyViewSet

router = routers.DefaultRouter()
router.register("jobs", JobViewSet, basename="job")
router.register("companies", CompanyViewSet, basename="company")
router.register("technologies", TechnologyViewSet, basename="technology")
router.register("collection-runs", CollectionRunViewSet, basename="collection-run")

urlpatterns = [
    path("jobs/filter-options/", JobFilterOptionsView.as_view(), name="job-filter-options"),  # before the router: not a job id
    path("analytics/", stats_views.AnalyticsIndexView.as_view(), name="analytics-index"),
    path("categories/", CategoryListView.as_view(), name="category-list"),
    path("analytics/dashboard-stats/", stats_views.DashboardStatsView.as_view(), name="dashboard-stats"),
    path("analytics/technology-demand/", stats_views.TechnologyDemandView.as_view(), name="technology-demand"),
    path("analytics/technology-categories/", stats_views.TechnologyCategoriesView.as_view(), name="technology-categories"),
    path("analytics/technology-trend/", stats_views.TechnologyTrendView.as_view(), name="technology-trend"),
    path("analytics/top-companies/", stats_views.TopCompaniesView.as_view(), name="top-companies"),
    path("analytics/jobs-by-location/", stats_views.JobsByLocationView.as_view(), name="jobs-by-location"),
    path("analytics/jobs-by-experience/", stats_views.JobsByExperienceView.as_view(), name="jobs-by-experience"),
    path("analytics/jobs-by-employment-type/", stats_views.JobsByEmploymentTypeView.as_view(), name="jobs-by-employment-type"),
    path("analytics/jobs-over-time/", stats_views.JobsOverTimeView.as_view(), name="jobs-over-time"),
    *router.urls,
]

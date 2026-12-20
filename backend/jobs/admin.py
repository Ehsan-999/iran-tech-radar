from django.contrib import admin

from .models import CollectionRun, Job


@admin.register(Job)
class JobAdmin(admin.ModelAdmin):
    list_display = ("title", "company", "source", "source_id", "location", "published_at")
    list_filter = ("source", "category_slug", "employment_type")
    search_fields = ("title", "source_id", "company__name")


@admin.register(CollectionRun)
class CollectionRunAdmin(admin.ModelAdmin):
    list_display = (
        "source",
        "scope",
        "status",
        "started_at",
        "finished_at",
        "created_count",
        "updated_count",
        "skipped_count",
    )
    list_filter = ("source", "status")
    readonly_fields = [field.name for field in CollectionRun._meta.fields]

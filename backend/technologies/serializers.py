from rest_framework import serializers

from .categories import category_key, category_title
from .models import Technology


class TechnologySerializer(serializers.ModelSerializer):
    job_count = serializers.IntegerField(read_only=True)
    category_key = serializers.SerializerMethodField(help_text="Category key, or null when the technology is not classified")
    category = serializers.SerializerMethodField(help_text="Persian category title, or null when not classified")

    class Meta:
        model = Technology
        fields = ["id", "name", "job_count", "category_key", "category"]

    def get_category_key(self, obj) -> str | None:
        return category_key(obj.name)

    def get_category(self, obj) -> str | None:
        return category_title(obj.name)

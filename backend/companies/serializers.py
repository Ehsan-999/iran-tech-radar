from rest_framework import serializers

from .models import Company


class CompanyRefSerializer(serializers.ModelSerializer):
    """Minimal company representation nested inside jobs."""

    class Meta:
        model = Company
        fields = ["id", "name"]


class CompanyTopTechnologySerializer(serializers.Serializer):
    name = serializers.CharField()
    job_count = serializers.IntegerField()


class CompanySerializer(serializers.ModelSerializer):
    job_count = serializers.IntegerField(read_only=True)
    latest_job_at = serializers.DateTimeField(read_only=True, allow_null=True, help_text="Publish date of the company's newest job (null if none has a date)")
    top_technologies = serializers.SerializerMethodField(help_text="The company's three most requested technologies")

    class Meta:
        model = Company
        fields = [
            "id",
            "name",
            "site",
            "description",
            "category",
            "members",
            "job_count",
            "latest_job_at",
            "top_technologies",
        ]

    def get_top_technologies(self, obj) -> list[dict]:
        return self.context.get("top_technologies", {}).get(obj.id, [])

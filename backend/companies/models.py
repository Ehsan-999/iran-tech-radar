from django.db import models


class Company(models.Model):
    name = models.CharField(max_length=200, unique=True)
    site = models.CharField(max_length=200, default="", blank=True)
    description = models.TextField(default="", blank=True)
    category = models.CharField(max_length=200, default="", blank=True)
    members = models.IntegerField(default=0)
    # Matching key (config.textnorm.company_key): spelling variants of one company share it.
    # Not unique on purpose: existing duplicates are merged explicitly (merge_duplicate_companies).
    normalized_name = models.CharField(max_length=200, default="", blank=True, db_index=True)

    def __str__(self):
        return self.name

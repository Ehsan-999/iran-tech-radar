from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("jobs", "0003_job_unique_job"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="job",
            name="unique_job",
        ),
        migrations.AddField(
            model_name="job",
            name="source_id",
            field=models.CharField(default="", max_length=100),
        ),
        migrations.AlterField(
            model_name="job",
            name="source_url",
            field=models.URLField(blank=True, default=""),
        ),
        migrations.AddConstraint(
            model_name="job",
            constraint=models.UniqueConstraint(
                fields=("source", "source_id"),
                name="unique_job",
            ),
        ),
    ]

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("technologies", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="technology",
            name="name",
            field=models.CharField(max_length=100, unique=True),
        ),
    ]

"""Small helpers for building test data."""

from datetime import datetime, timezone

from companies.models import Company
from config.textnorm import city_key, company_key, title_key
from jobs.models import Job
from technologies.models import Technology


def make_job(
    source_id,
    title="Python Developer",
    company="Acme",
    technologies=(),
    published_at=None,
    **fields,
):
    company_obj, _ = Company.objects.get_or_create(name=company, defaults={"normalized_name": company_key(company)})
    defaults = {
        "description": f"Description of {title}",
        "category": "برنامه‌نویسی",
        "category_slug": "developer",
        "location": "تهران، تهران",
        "experience_level": "میان‌سطح",
        "employment_type": "تمام وقت",
        "source": "jobvision",
        "source_url": f"https://jobvision.ir/jobs/{source_id}",
    }
    defaults.update(fields)
    defaults.setdefault("title_key", title_key(title))
    defaults.setdefault("city_key", city_key(defaults.get("location", "")))
    job = Job.objects.create(
        source_id=str(source_id),
        title=title,
        company=company_obj,
        published_at=published_at,
        **defaults,
    )
    job.technologies.set(
        [Technology.objects.get_or_create(name=name)[0] for name in technologies]
    )
    return job


def utc(year, month, day, hour=12):
    return datetime(year, month, day, hour, tzinfo=timezone.utc)

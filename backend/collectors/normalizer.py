"""Normalize raw job postings from different sources into one schema.

Normalized job schema (aligned with Django models):
{
    "source": str,
    "source_id": str,
    "source_url": str,
    "title": str,
    "description": str,
    "company": {"name": str, "source_id": str | None},
    "category": str,
    "category_slug": str,
    "location": str,
    "experience_level": str,
    "employment_type": str,
    "technologies": list[str],
    "published_at": str | None,
}
"""

from __future__ import annotations
import html
import re
from datetime import datetime, timezone


def _safe_str(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _format_location(city: str | None, province: str | None) -> str:
    parts = [p for p in (_safe_str(city), _safe_str(province)) if p]
    return "، ".join(parts) if parts else ""


def _clean_html(value: str | None) -> str:
    text = _safe_str(value)
    if not text:
        return ""
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(td|th)>", " | ", text)
    text = re.sub(r"(?i)</(p|div|li|tr|h[1-6])>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text).replace("\u200c", "\u200c")
    lines = []
    for raw_line in text.splitlines():
        cleaned = " ".join(raw_line.split()).strip(" |")
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines)


TECHNOLOGY_ALIASES = {
    "Python": ["python", "پایتون"],
    "Django": ["django", "جنگو"],
    "FastAPI": ["fastapi", "fast api"],
    "Flask": ["flask", "فلسک"],
    "PHP": ["php", "پی‌اچ‌پی", "پی اچ پی"],
    "Laravel": ["laravel", "لاراول"],
    "JavaScript": ["javascript", "java script", "js", "جاوااسکریپت", "جاوا اسکریپت"],
    "TypeScript": ["typescript", "تایپ‌اسکریپت", "تایپ اسکریپت"],
    "React": ["react", "react.js", "reactjs", "ری‌اکت", "ری اکت"],
    "Next.js": ["next.js", "nextjs"],
    "Vue.js": ["vue", "vue.js", "vuejs", "ویو"],
    "Nuxt.js": ["nuxt", "nuxt.js", "nuxtjs"],
    "Angular": ["angular", "angularjs", "انگولار"],
    "Node.js": ["node.js", "nodejs", "نود جی اس", "نودجی‌اس"],
    "Express.js": ["express.js", "expressjs"],
    "NestJS": ["nestjs", "nest.js"],
    "C#": ["c#", "c sharp", "سی‌شارپ", "سی شارپ"],
    "C++": ["c++", "cpp"],
    "ASP.NET": ["asp.net", "aspnet"],
    ".NET": [".net", ".net core", "dotnet", "دات نت", "دات‌نت"],
    "Java": ["java", "جاوا"],
    "Go": ["golang", "زبان go"],
    "Kotlin": ["kotlin", "کاتلین"],
    "Swift": ["swift", "سوئیفت"],
    "Dart": ["dart", "دارت"],
    "Flutter": ["flutter", "فلاتر"],
    "React Native": ["react native", "react-native"],
    "WordPress": ["wordpress", "word press", "وردپرس", "ورد پرس"],
    "WooCommerce": ["woocommerce", "woo commerce", "ووکامرس"],
    "HTML": ["html", "html5"],
    "CSS": ["css", "css3"],
    "Tailwind CSS": ["tailwind", "tailwind css", "tailwindcss", "تیلویند"],
    "Bootstrap": ["bootstrap", "بوت‌استرپ", "بوت استرپ"],
    "SASS": ["sass", "scss"],
    "PostgreSQL": ["postgresql", "postgres", "pgsql", "پستگرس"],
    "MySQL": ["mysql", "مای‌اس‌کیوال", "مای اس کیو ال"],
    "Microsoft SQL Server": [
        "microsoft sql server",
        "sql server",
        "mssql",
    ],
    "SQLite": ["sqlite"],
    "SQL": ["sql"],
    "MongoDB": ["mongodb", "mongo db"],
    "Redis": ["redis", "ردیس"],
    "Elasticsearch": ["elasticsearch", "elastic search"],
    "Docker": ["docker", "داکر"],
    "Kubernetes": ["kubernetes", "k8s", "کوبرنتیز"],
    "Git": ["git", "گیت"],
    "Linux": ["linux", "لینوکس"],
    "Nginx": ["nginx"],
    "GraphQL": ["graphql"],
    "REST API": ["rest api", "restful api", "restful"],
    "CI/CD": ["ci/cd", "ci cd"],
    "Photoshop": ["photoshop", "adobe photoshop", "فتوشاپ"],
    "Illustrator": ["illustrator", "adobe illustrator", "ایلاستریتور", "ایلستریتور", "ایلوستریتور"],
    "Figma": ["figma", "فیگما"],
    "Adobe XD": ["adobe xd"],
    "CorelDRAW": ["coreldraw", "corel draw", "کورل"],
}

# Design/creative tools still stored in ``technologies``, kept distinct from
# software engineering stack when classifying job categories.
DESIGN_TOOL_TECHNOLOGIES = {
    "Photoshop",
    "Illustrator",
    "Figma",
    "Adobe XD",
    "CorelDRAW",
}

NON_SOFTWARE_STACK_TECHNOLOGIES = DESIGN_TOOL_TECHNOLOGIES | {
    "WordPress",
    "WooCommerce",
}

IGNORED_TECHNOLOGY_TERMS = {
    "icdl",
    "office",
    "ms office",
    "microsoft office",
    "word",
    "ms word",
    "microsoft word",
    "excel",
    "ms excel",
    "microsoft excel",
    "powerpoint",
    "ms powerpoint",
    "microsoft powerpoint",
    "آفیس",
    "مایکروسافت آفیس",
    "ورد",
    "اکسل",
    "پاورپوینت",
    "اصول رایانه",
    "مبانی کامپیوتر",
    "آشنایی با کامپیوتر",
    "کار با کامپیوتر",
    "تایپ",
    "ادمین",
    "ادمین سایت",
    "پنل مدیریت",
    "پنل مدیریت سایت",
    "مدیریت سایت",
    "سئو",
    "seo",
}


def _canonicalize_technology(name: str) -> str:
    """Convert known technology aliases to canonical names."""

    normalized = " ".join(name.split()).casefold()
    if normalized in IGNORED_TECHNOLOGY_TERMS:
        return ""

    # Exact match first
    for technology, aliases in TECHNOLOGY_ALIASES.items():
        if normalized == technology.casefold():
            return technology

        if normalized in {alias.casefold() for alias in aliases}:
            return technology

    if normalized == "go":
        return "Go"

    return name.strip()


def _extract_technologies(job: dict) -> list[str]:
    names = []

    def add_technology(name):
        name = _safe_str(name)

        if not name:
            return

        name = _canonicalize_technology(name)
        if not name:
            return

        if name.casefold() not in {
            existing.casefold() for existing in names
        }:
            names.append(name)

    # 1. Structured software requirements from JobVision
    software_requirements = job.get("softwareRequirements") or []

    if isinstance(software_requirements, list):
        for item in software_requirements:
            if not isinstance(item, dict):
                continue

            software = _as_dict(item.get("software"))

            name = (
                software.get("titleEn")
                or software.get("titleFa")
                or software.get("title")
            )

            add_technology(name)

    # If JobVision provided structured requirements,
    # use them as the source of truth.
    if names:
        return sorted(names)

    # 2. Other structured skill fields
    for key in (
        "skills",
        "tags",
        "technologies",
        "requiredSkills",
        "keyword_product_tools_skills",
        "keyword_product_tools_skills_farsi",
    ):
        items = job.get(key) or []

        if not isinstance(items, list):
            continue

        for item in items:
            if isinstance(item, str):
                add_technology(item)

            elif isinstance(item, dict):
                add_technology(
                    item.get("title_farsi")
                    or item.get("name_farsi")
                    or item.get("titleEn")
                    or item.get("titleFa")
                    or item.get("title")
                    or item.get("name")
                    or item.get("nameFa")
                )

    # 3. Extract known technologies from title and description
    text = " ".join(
        _safe_str(job.get(key))
        for key in ("title", "description", "jobDescription")
    ).casefold()

    for technology, aliases in TECHNOLOGY_ALIASES.items():
        for alias in aliases:
            # Enforce boundaries across ASCII and Persian letters so substrings
            # like "ریویو" or "javascript" do not trigger false positives.
            pattern = (
                r"(?<![a-z0-9\u0621-\u064A\u067E\u0686\u0698\u06A9\u06AF\u06BE\u06C0-\u06CC+#.])"
                + re.escape(alias.casefold())
                + r"(?![a-z0-9\u0621-\u064A\u067E\u0686\u0698\u06A9\u06AF\u06BE\u06C0-\u06CC+#])(?!\.[a-z0-9])"
            )

            if re.search(pattern, text):
                add_technology(technology)
                break

    return sorted(names)


def normalize_jobvision(job: dict) -> dict:
    job = _as_dict(job)
    company = _as_dict(job.get("company"))
    company_name = _as_dict(company.get("name"))

    if company_name:
        company_name_value = (
            company_name.get("titleFa")
            or company_name.get("titleEn")
            or ""
        )
    else:
        company_name_value = (
            company.get("nameFa")
            or company.get("name")
            or ""
        )
    location = _as_dict(job.get("location"))
    province = _as_dict(location.get("province"))
    city = _as_dict(location.get("city"))
    work_type = _as_dict(job.get("workType"))
    seniority = _as_dict(job.get("seniorityLevel"))
    activation = _as_dict(job.get("activationTime"))

    categories = job.get("jobCategories") or []
    category = ""
    if isinstance(categories, list) and categories:
        first = categories[0]
        if isinstance(first, dict):
            category = _safe_str(first.get("titleFa") or first.get("title"))
        else:
            category = _safe_str(first)

    source_id = _safe_str(job.get("id"))
    source_url = f"https://jobvision.ir/jobs/{source_id}" if source_id else ""

    published_at = activation.get("date") or job.get("publishedAt")
    if published_at is not None:
        published_at = _safe_str(published_at) or None

    return {
        "source": "jobvision",
        "source_id": source_id,
        "source_url": source_url,
        "title": _safe_str(job.get("title")),
        "description": _safe_str(job.get("description") or job.get("jobDescription")),
        "company": {
            "source_id": _safe_str(company.get("id")) or None,
            "name": _safe_str(company_name_value),
        },
        "category": category,
        "category_slug": _safe_str(job.get("_collected_category")),
        "location": _format_location(city.get("titleFa"), province.get("titleFa")),
        "experience_level": _safe_str(seniority.get("titleFa") or seniority.get("title")),
        "employment_type": _safe_str(work_type.get("titleFa") or work_type.get("title")),
        "technologies": _extract_technologies(job),
        "published_at": published_at,
    }


def _normalize_jobinja_employment_type(value: str) -> str:
    text = _safe_str(value)
    if not text:
        return ""
    lowered = text.casefold()
    if "تمام وقت" in text or "full" in lowered:
        return "تمام وقت"
    if "پاره وقت" in text or "part" in lowered:
        return "پاره وقت"
    if "دورکاری" in text or "remote" in lowered:
        return "دورکاری"
    if "کارآموزی" in text or "intern" in lowered:
        return "کارآموزی"
    if "پروژه" in text or "freelance" in lowered:
        return "پروژه‌ای"
    return text


def normalize_jobinja(job: dict) -> dict:
    """
    Normalize a Jobinja posting from JobinjaCollector HTML parser or
    Ehsan-999/Jobinja-Crawler dict/CSV fields.
    """
    job = _as_dict(job)

    source_url = _safe_str(_first(job, "url", "link", "Job URL"))
    if source_url.startswith("/"):
        source_url = f"https://jobinja.ir{source_url}"
    source_url = source_url.split("?")[0]

    url_match = re.search(r"/companies/([^/]+)/jobs/([^/?#]+)(?:/([^/?#]+))?", source_url)
    url_company_slug = url_match.group(1) if url_match else ""
    url_job_id = url_match.group(2) if url_match else ""

    source_id = _safe_str(_first(job, "id", "source_id", "slug")) or url_job_id

    raw_company = job.get("company")
    if isinstance(raw_company, str):
        company = {"name": raw_company}
    else:
        company = _as_dict(raw_company)

    company_name = _safe_str(
        _first(company, "name", "title")
        or _first(job, "company_name", "Company Name")
    )
    company_source_id = _safe_str(
        _first(company, "id", "source_id", "slug") or url_company_slug
    ) or None
    company_description = _clean_html(
        _first(company, "description", "about")
        or _first(job, "company_description")
    )

    title = _safe_str(_first(job, "title", "Job Position"))
    description = _clean_html(_first(job, "description", "Job Description"))

    raw_skills = _first(job, "skills", "Skills", "technologies", "tags")
    if isinstance(raw_skills, str):
        skills_list = [s.strip() for s in raw_skills.split(",") if s.strip()]
    elif isinstance(raw_skills, list):
        skills_list = raw_skills
    else:
        skills_list = []

    experience_level = _safe_str(
        _first(job, "experience_level", "Experience", "seniority")
    )
    if experience_level in {"مهم نیست", "بدون محدودیت", "-"}:
        experience_level = ""

    employment_type = _normalize_jobinja_employment_type(
        _safe_str(_first(job, "employment_type", "Employment Type", "work_type"))
    )

    category = _safe_str(_first(job, "category", "Job Category"))
    location = _safe_str(_first(job, "location", "Job Location"))
    published_at = _iso_datetime(
        _first(job, "published_at", "publishedAt", "date")
    )

    technologies = _extract_technologies({
        **job,
        "title": title,
        "description": description,
        "skills": skills_list,
    })

    return {
        "source": "jobinja",
        "source_id": source_id,
        "source_url": source_url,
        "title": title,
        "description": description,
        "company": {
            "source_id": company_source_id,
            "name": company_name,
            "description": company_description,
        },
        "category": category,
        "category_slug": _safe_str(job.get("_collected_category")),
        "location": location,
        "experience_level": experience_level,
        "employment_type": employment_type,
        "technologies": technologies,
        "published_at": published_at,
    }


def _first(source: dict, *keys):
    """First non-empty value among ``keys`` of ``source`` (None when all are empty)."""
    for key in keys:
        value = source.get(key)
        if value not in (None, "", [], {}):
            return value
    return None


def _label(value) -> str:
    """Extract a readable label from a string or API object."""
    if isinstance(value, dict):
        for key in (
            "title_farsi",
            "name_farsi",
            "title_fa",
            "name_fa",
            "titleFa",
            "nameFa",
            "title",
            "name",
            "label",
            "title_en",
            "name_en",
        ):
            text = _safe_str(value.get(key))
            if text:
                return text
        return ""

    return _safe_str(value)


def _iso_datetime(value) -> str | None:
    """ISO text for a date given as text or as a unix timestamp (seconds or milliseconds)."""
    if value in (None, "") or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 1e11 else value
        try:
            return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    return _safe_str(value) or None


_IRANTALENT_EMPLOYMENT_TYPES = {
    "full time": "تمام وقت",
    "full-time": "تمام وقت",
    "part time": "پاره وقت",
    "part-time": "پاره وقت",
    "remote": "دورکاری",
    "internship": "کارآموزی",
    "project": "پروژه‌ای",
    "freelance": "پروژه‌ای",
    "contract": "قراردادی",
}


def normalize_irantalent(job: dict) -> dict:
    """
    Normalize an IranTalent position using the actual API response fields.
    Supports both list and detail API responses.
    """
    job = _as_dict(job)

    # Company / Employer
    employer = _as_dict(job.get("employer"))
    company_obj = _as_dict(job.get("company"))
    organization = _as_dict(job.get("organization"))
    primary_company = employer or company_obj or organization

    company_name = (
        _label(primary_company)
        or _label(company_obj)
        or _safe_str(_first(job, "employer_name", "company_name"))
    )
    company_id = _safe_str(
        _first(primary_company, "id", "uuid")
        or _first(company_obj, "id", "uuid")
    ) or None

    company_description = _clean_html(
        _first(company_obj, "about_fa", "about", "description")
        or _first(employer, "about_fa", "description", "about")
        or _first(company_obj, "about_en")
    )

    # Title: prefer Persian title
    title = _safe_str(
        _first(
            job,
            "title_farsi",
            "title_fa",
            "title",
            "name",
            "position_title",
            "job_title",
        )
    )

    # Description: combine role_description_farsi and requirements_description_farsi
    role_desc = _clean_html(
        _first(
            job,
            "role_description_farsi",
            "role_description",
            "description",
            "body",
            "content",
            "job_description",
            "details",
            "about",
        )
    )
    req_desc = _clean_html(
        _first(
            job,
            "requirements_description_farsi",
            "requirements_description",
        )
    )
    desc_parts = [p for p in (role_desc, req_desc) if p]
    description = "\n\n".join(desc_parts)

    # Location
    location = _as_dict(job.get("location"))

    location_text = _safe_str(
        _first(
            job,
            "location_text_farsi",
            "location_text",
        )
    )

    if not location_text:
        location_text = _label(location)

    if not location_text:
        city = _label(
            _first(job, "city", "city_name")
        )
        province = _label(
            _first(job, "province", "state", "province_name")
        )

        if location:
            city = city or _label(location.get("city"))
            province = province or _label(location.get("province"))

        location_text = _format_location(city, province)

    # Categories: list API uses job_category;
    # detail API may use job_categories.
    categories = _first(
        job,
        "job_categories",
        "job_category",
        "categories",
        "category",
    )

    category = ""
    if isinstance(categories, list):
        if categories:
            category = _label(categories[0])
    else:
        category = _label(categories)

    # Experience / Seniority
    seniorities = _first(
        job,
        "seniorities",
        "seniority",
        "experience_level",
        "seniority_level",
        "work_experience",
        "experience",
        "job_level",
    )

    experience_level = ""
    if isinstance(seniorities, list):
        if seniorities:
            experience_level = _label(seniorities[0])
    else:
        experience_level = _label(seniorities)

    # Employment type (map English detail labels like "Full Time" to Persian)
    raw_emp_type = _label(
        _first(
            job,
            "_list_employment_type",
            "employment_type",
            "job_type",
            "work_type",
            "contract_type",
            "cooperation_type",
        )
    )
    employment_type = _IRANTALENT_EMPLOYMENT_TYPES.get(
        raw_emp_type.casefold(),
        raw_emp_type,
    )

    # Date
    published_at = _iso_datetime(
        _first(
            job,
            "published_at",
            "publish_date",
            "published_date",
            "lived_at",
            "created_at",
            "start_date",
            "date",
        )
    )

    # Technologies
    technologies = _extract_technologies({
        **job,
        "title": title,
        "description": description,
    })

    source_id = _safe_str(job.get("id"))
    slug = _safe_str(job.get("slug"))

    source_url = _safe_str(
        _first(job, "url", "link", "absolute_url", "share_url")
    )

    if not source_url and source_id and slug:
        source_url = f"https://www.irantalent.com/job/{slug}/{source_id}"

    return {
        "source": "irantalent",
        "source_id": source_id,
        "source_url": source_url,
        "title": title,
        "description": description,
        "company": {
            "source_id": company_id,
            "name": company_name,
            "description": company_description,
        },
        "category": category,
        "category_slug": _safe_str(
            job.get("_collected_category")
        ),
        "location": location_text,
        "experience_level": experience_level,
        "employment_type": employment_type,
        "technologies": technologies,
        "published_at": published_at,
    }


_E_ESTEKHDAM_CONTRACTS = {
    "full": "تمام وقت",
    "part": "پاره وقت",
    "remote": "دورکاری",
    "intern": "کارآموزی",
    "internship": "کارآموزی",
    "project": "پروژه‌ای",
    "freelance": "پروژه‌ای",
}

_CORE_ENGINEERING_STACK = {
    "Python",
    "Django",
    "FastAPI",
    "Flask",
    "PHP",
    "Laravel",
    "JavaScript",
    "TypeScript",
    "React",
    "Next.js",
    "Vue.js",
    "Nuxt.js",
    "Angular",
    "Node.js",
    "Express.js",
    "NestJS",
    "C#",
    "C++",
    "ASP.NET",
    ".NET",
    "Java",
    "Go",
    "Kotlin",
    "Swift",
    "Dart",
    "Flutter",
    "React Native",
    "PostgreSQL",
    "MySQL",
    "Microsoft SQL Server",
    "SQLite",
    "MongoDB",
    "Redis",
    "Elasticsearch",
    "Docker",
    "Kubernetes",
    "GraphQL",
    "REST API",
    "CI/CD",
}

_SOFTWARE_DEV_PERSIAN_TERMS = (
    "برنامه نویس",
    "برنامه نویسی",
    "توسعه دهنده",
    "توسعه نرم افزار",
    "توسعه وب",
    "مهندس نرم افزار",
    "مهندسی نرم افزار",
    "کارشناس نرم افزار",
    "تست نرم افزار",
    "تضمین کیفیت نرم افزار",
    "فرانت اند",
    "بک اند",
    "فول استک",
    "متخصص پایگاه داده",
    "مهندس پایگاه داده",
    "پایگاه داده",
    "دیتابیس",
    "هوش مصنوعی",
    "یادگیری ماشین",
    "علم داده",
    "مهندس داده",
    "تحلیلگر داده",
    "داده کاوی",
    "دواپس",
    "کدنویسی",
)

_SOFTWARE_DEV_EN_RE = re.compile(
    r"(?<![a-z0-9])("
    r"software\s+(?:engineer|developer|architect|qa)|"
    r"web\s+developer|"
    r"(?:back[\s-]?end|front[\s-]?end|full[\s-]?stack)(?:\s+developer|\s+engineer)?|"
    r"(?:python|django|flask|php|laravel|react|vue|angular|node\.?js|java|c#|c\+\+|\.net|golang|go|flutter|android|ios|mobile)\s+(?:developer|engineer|programmer)|"
    r"programmer|developer|devops|data\s+(?:scientist|engineer|analyst)|"
    r"machine\s+learning|ai\s+engineer|database\s+administrator|dba|qa\s+engineer"
    r")(?![a-z0-9])"
)

_UI_UX_PERSIAN_TERMS = (
    "رابط کاربری",
    "تجربه کاربری",
    "طراح رابط",
    "طراح تجربه",
    "طراح محصول دیجیتال",
)

_UI_UX_EN_RE = re.compile(
    r"(?<![a-z0-9])(ui\s*/?\s*ux|ux\s*/?\s*ui|ui\s+designer|ux\s+designer|product\s+designer)(?![a-z0-9])"
)

_GRAPHIC_DESIGN_TERMS = (
    "طراح گرافیک",
    "طراحی گرافیک",
    "گرافیست",
    "موشن گرافیک",
    "طراحی بصری",
)

_GRAPHIC_DESIGN_EN_RE = re.compile(
    r"(?<![a-z0-9])(graphic\s+designer|graphic\s+design|motion\s+graphic)(?![a-z0-9])"
)

_SITE_ADMIN_TERMS = (
    "ادمین سایت",
    "مدیریت سایت",
    "مدیر سایت",
    "پشتیبان سایت",
    "پشتیبانی سایت",
    "ادمین وب سایت",
    "پنل مدیریت سایت",
    "وردپرس",
)

_CONTENT_SEO_TERMS = (
    "تولید محتوا",
    "کارشناس سئو",
    "متخصص سئو",
    "سئو کار",
    "سئوکار",
    "دیجیتال مارکتینگ",
    "بازاریابی دیجیتال",
    "ادمین اینستاگرام",
    "شبکه های اجتماعی",
    "محتوا نویسی",
)

_CONTENT_SEO_EN_RE = re.compile(
    r"(?<![a-z0-9])(seo|content\s+writer|content\s+creator|digital\s+marketing|social\s+media)(?![a-z0-9])"
)

_IT_NETWORK_TERMS = (
    "کارشناس شبکه",
    "مهندس شبکه",
    "پشتیبان شبکه",
    "پشتیبانی شبکه",
    "کارشناس فناوری اطلاعات",
    "پشتیبان نرم افزار",
    "پشتیبانی نرم افزار",
    "پشتیبان سیستم",
    "هلپ دسک",
)

_IT_NETWORK_EN_RE = re.compile(
    r"(?<![a-z0-9])(network\s+engineer|help\s*desk|sysadmin|system\s+administrator|it\s+support|it\s+specialist)(?![a-z0-9])"
)

_NON_TECH_ROLE_TERMS = (
    "حسابدار",
    "حسابداری",
    "کارشناس فروش",
    "فروشنده",
    "بازاریاب",
    "منشی",
    "مسئول دفتر",
    "انباردار",
    "راننده",
    "مترجم",
    "نگهبان",
    "منابع انسانی",
)


def _normalize_match_text(value: str) -> str:
    text = _safe_str(value)
    if not text:
        return ""
    text = (
        text.replace("\u200c", " ")
        .replace("\u200d", " ")
        .replace("ي", "ی")
        .replace("ك", "ک")
    )
    return " ".join(text.split()).casefold()


def _has_any_term(text: str, terms: tuple[str, ...]) -> bool:
    return any(term in text for term in terms)


def _classify_e_estekhdam_category(
    title: str,
    short_title: str,
    position_names: list[str],
    description: str,
    technologies: list[str],
) -> tuple[str, str]:
    """
    Derive (category, category_slug) strictly from job role fields and verified
    technical signals — never from employer/company industry sectors.
    """
    role_raw = " ".join(
        part for part in (short_title, *position_names, title) if part
    )
    role_text = _normalize_match_text(role_raw)
    desc_text = _normalize_match_text(description)
    full_text = f"{role_text} {desc_text}".strip()

    core_stack = [t for t in technologies if t in _CORE_ENGINEERING_STACK]

    role_is_dev = _has_any_term(role_text, _SOFTWARE_DEV_PERSIAN_TERMS) or bool(
        _SOFTWARE_DEV_EN_RE.search(role_text)
    )
    role_is_uiux = _has_any_term(role_text, _UI_UX_PERSIAN_TERMS) or bool(
        _UI_UX_EN_RE.search(role_text)
    )
    role_is_graphic = _has_any_term(role_text, _GRAPHIC_DESIGN_TERMS) or bool(
        _GRAPHIC_DESIGN_EN_RE.search(role_text)
    )
    role_is_site_admin = _has_any_term(role_text, _SITE_ADMIN_TERMS) or (
        "ادمین" in role_text and "سایت" in role_text
    )
    role_is_content_seo = (
        _has_any_term(role_text, _CONTENT_SEO_TERMS)
        or "سئو" in role_text
        or bool(_CONTENT_SEO_EN_RE.search(role_text))
    )
    role_is_it_network = _has_any_term(role_text, _IT_NETWORK_TERMS) or bool(
        _IT_NETWORK_EN_RE.search(role_text)
    )
    role_is_non_tech = _has_any_term(role_text, _NON_TECH_ROLE_TERMS)

    desc_is_dev = _has_any_term(desc_text, _SOFTWARE_DEV_PERSIAN_TERMS) or bool(
        _SOFTWARE_DEV_EN_RE.search(desc_text)
    )

    # 1. Explicit software development / programming / DB / QA / Data / AI roles
    if role_is_dev:
        return ("توسعه نرم‌افزار و برنامه‌نویسی", "software-development")

    # 2. UI/UX product design roles
    if role_is_uiux and not core_stack:
        return ("طراحی رابط و تجربه کاربری", "ui-ux")

    # 3. Graphic design + site/WordPress admin (must NOT be labeled software-development)
    if (role_is_graphic or (set(technologies) & DESIGN_TOOL_TECHNOLOGIES and role_is_site_admin)) and not core_stack:
        if role_is_site_admin or "وردپرس" in full_text or "WordPress" in technologies:
            return ("طراحی گرافیک و مدیریت سایت", "")
        return ("طراحی گرافیک", "")

    # 4. Content creation / SEO / Digital marketing without core engineering stack
    if role_is_content_seo and not core_stack:
        return ("تولید محتوا و سئو", "")

    # 5. Pure website / WordPress admin without coding stack
    if role_is_site_admin and not core_stack and not desc_is_dev:
        return ("مدیریت و پشتیبانی سایت", "")

    # 6. Web designer: classify as software-development only when coding/engineering stack exists
    is_web_designer = "طراح وب" in role_text or "طراح سایت" in role_text
    if is_web_designer:
        if core_stack or desc_is_dev:
            return ("توسعه نرم‌افزار و برنامه‌نویسی", "software-development")
        if (set(technologies) & DESIGN_TOOL_TECHNOLOGIES) and "WordPress" not in technologies:
            return ("طراحی گرافیک و رابط کاربری", "")
        return ("طراحی و مدیریت سایت", "")

    # 7. IT support / network / CRM support without engineering stack
    if role_is_it_network and not core_stack:
        if "پشتیبان نرم افزار" in role_text or "پشتیبانی نرم افزار" in role_text:
            return ("پشتیبانی نرم‌افزار و سیستم", "")
        return ("فناوری اطلاعات و شبکه", "")

    # 8. Broad computer engineering role: decide by engineering stack / description
    if ("مهندس کامپیوتر" in role_text or "کارشناس کامپیوتر" in role_text) and not role_is_non_tech:
        if core_stack or desc_is_dev:
            return ("توسعه نرم‌افزار و برنامه‌نویسی", "software-development")
        return ("فناوری اطلاعات و کامپیوتر", "")

    # 9. Description-backed software role (when title lacks explicit Persian keywords)
    if not role_is_non_tech and (desc_is_dev and core_stack or len(core_stack) >= 2):
        return ("توسعه نرم‌افزار و برنامه‌نویسی", "software-development")

    # 10. Valid non-software job positions preserved without software-development slug
    if position_names:
        return (position_names[0], "")

    # Insufficient evidence — do not fabricate a wrong category
    return ("", "")


def _extract_e_estekhdam_company_description(company_detail: dict) -> str:
    """Extract clean company description from /search-api/companies/{code} data."""
    if not isinstance(company_detail, dict):
        return ""

    parts: list[str] = []
    page = _as_dict(company_detail.get("page"))

    interview_text = _clean_html(page.get("interview"))
    if interview_text:
        parts.append(interview_text)

    content_rows = page.get("content")
    if isinstance(content_rows, list):
        for row in content_rows:
            blocks = row if isinstance(row, list) else [row]
            for block in blocks:
                if not isinstance(block, dict):
                    continue
                model = block.get("model")
                if not isinstance(model, dict):
                    continue
                for key in ("text", "description", "content", "body"):
                    cleaned = _clean_html(model.get(key))
                    if cleaned and cleaned not in parts:
                        parts.append(cleaned)

    return "\n\n".join(parts)


def normalize_e_estekhdam(job: dict) -> dict:
    """
    Normalize an e-estekhdam.com posting.
    Supports list API items, detail API items, and merged list+detail dicts.
    """
    job = _as_dict(job)

    source_id = _safe_str(_first(job, "id", "uuid"))
    uuid = _safe_str(job.get("uuid"))

    raw_url = _safe_str(_first(job, "_canonical_url", "url"))
    if raw_url.startswith("http"):
        source_url = raw_url
    elif raw_url.startswith("/"):
        source_url = f"https://www.e-estekhdam.com{raw_url}"
    elif uuid:
        code = uuid if uuid.startswith("k") else f"k{uuid}"
        source_url = f"https://www.e-estekhdam.com/{code}"
    else:
        source_url = ""

    short_title = _safe_str(
        _first(job, "_list_short_title", "short_title", "shortTitle")
    )
    title = _safe_str(_first(job, "title")) or short_title

    # Description: combine top, otherqualifications, qualificationParts, and HTML content
    desc_parts: list[str] = []
    top_text = _clean_html(job.get("top"))
    if top_text:
        desc_parts.append(top_text)

    qualifications = job.get("otherqualifications")
    if isinstance(qualifications, list):
        qual_lines = [_clean_html(item) for item in qualifications]
        qual_lines = [line for line in qual_lines if line]
        if qual_lines:
            desc_parts.append("\n".join(qual_lines))

    qual_parts = job.get("qualificationParts")
    if isinstance(qual_parts, list):
        for part in qual_parts:
            if not isinstance(part, dict):
                continue
            part_title = _clean_html(part.get("title"))
            part_text = _clean_html(part.get("text"))
            if part_title and part_text:
                desc_parts.append(f"{part_title}:\n{part_text}")
            elif part_text:
                desc_parts.append(part_text)

    html_content = _clean_html(job.get("content"))
    if html_content and html_content not in desc_parts:
        desc_parts.append(html_content)

    if not desc_parts:
        fallback_desc = _clean_html(_first(job, "description", "jobDescription"))
        if fallback_desc:
            desc_parts.append(fallback_desc)

    position_names: list[str] = []
    for pos_source in (job.get("positions"), job.get("_list_positions")):
        if not isinstance(pos_source, list):
            continue
        for p in pos_source:
            p_str = _safe_str(p)
            if p_str and p_str not in position_names:
                position_names.append(p_str)

    if not desc_parts and len(position_names) > 1:
        desc_parts.append("عناوین شغلی: " + "، ".join(position_names))

    description = "\n\n".join(desc_parts)

    # Company (from employer object, list brand_name, and optional _company_detail)
    employer = _as_dict(job.get("employer"))
    company_detail = _as_dict(job.get("_company_detail"))
    brand_detail = _as_dict(company_detail.get("brand"))

    company_name = _safe_str(
        _first(
            employer,
            "name",
        )
        or _first(
            brand_detail,
            "name",
        )
        or _first(job, "brand_name", "company_name")
    )
    if not company_name and isinstance(job.get("company"), dict):
        company_name = _label(job.get("company"))

    company_source_id = _safe_str(brand_detail.get("uuid")) or None
    if not company_source_id:
        emp_url = _safe_str(employer.get("url"))
        match = re.match(r"^/company/([a-zA-Z0-9]+)(?:-|$)", emp_url)
        if match:
            company_source_id = match.group(1)

    company_description = _extract_e_estekhdam_company_description(company_detail)
    if not company_description:
        company_description = _clean_html(
            _first(employer, "description", "about")
            or _first(job, "company_description")
        )

    # Location: detail uses dict {text, ...}; list uses string + provinces[]
    raw_location = job.get("location")
    location_text = ""
    if isinstance(raw_location, dict):
        location_text = _safe_str(raw_location.get("text"))

    if not location_text:
        city_part = _safe_str(
            job.get("_list_location")
            or (raw_location if isinstance(raw_location, str) else "")
        )
        provinces = _first(job, "_list_provinces", "provinces")
        province_part = _safe_str(job.get("province"))
        if not province_part and isinstance(provinces, list) and provinces:
            province_part = _safe_str(provinces[0])

        if city_part and province_part:
            if province_part in city_part:
                location_text = city_part
            else:
                location_text = _format_location(city_part, province_part)
        else:
            location_text = city_part or province_part

    # Experience level
    experience_level = ""
    position_levels = job.get("position_levels")
    if isinstance(position_levels, list) and position_levels:
        experience_level = _label(position_levels[0])
    else:
        exp_val = job.get("experience")
        if isinstance(exp_val, str):
            exp_stripped = _safe_str(exp_val)
            if exp_stripped.isdigit():
                exp_num = int(exp_stripped)
                if exp_num == 0:
                    experience_level = "بدون سابقه کار"
                elif 0 < exp_num < 100:
                    experience_level = f"{exp_num} سال"
            else:
                experience_level = exp_stripped
        elif isinstance(exp_val, (int, float)) and not isinstance(exp_val, bool):
            # e-estekhdam uses 1000 as sentinel for "unspecified / no preference"
            if exp_val == 0:
                experience_level = "بدون سابقه کار"
            elif 0 < exp_val < 100:
                experience_level = f"{int(exp_val)} سال"

    # Employment type: prefer list Persian labels over detail short codes
    raw_contracts = _first(job, "_list_contract", "contract")
    contract_labels: list[str] = []
    if isinstance(raw_contracts, list):
        for item in raw_contracts:
            raw_item = _safe_str(item)
            if not raw_item:
                continue
            mapped = _E_ESTEKHDAM_CONTRACTS.get(raw_item.casefold(), raw_item)
            if mapped not in contract_labels:
                contract_labels.append(mapped)
    elif isinstance(raw_contracts, str):
        mapped = _E_ESTEKHDAM_CONTRACTS.get(
            raw_contracts.strip().casefold(),
            raw_contracts.strip(),
        )
        if mapped:
            contract_labels.append(mapped)

    employment_type = "، ".join(contract_labels)

    # Published date (present in detail API as YYYY-MM-DD)
    published_at = _iso_datetime(
        _first(job, "date", "published_at", "created_at")
    )

    tech_scan_title = " ".join(
        part for part in (
            title,
            short_title,
            " ".join(position_names),
        )
        if part
    )

    technologies = _extract_technologies({
        **job,
        "title": tech_scan_title,
        "description": description,
    })

    # Category & category_slug: derived from job role + technologies, never company industry
    category, category_slug = _classify_e_estekhdam_category(
        title=title,
        short_title=short_title,
        position_names=position_names,
        description=description,
        technologies=technologies,
    )

    return {
        "source": "e_estekhdam",
        "source_id": source_id,
        "source_url": source_url,
        "title": title,
        "description": description,
        "company": {
            "source_id": company_source_id,
            "name": company_name,
            "description": company_description,
        },
        "category": category,
        "category_slug": category_slug,
        "location": location_text,
        "experience_level": experience_level,
        "employment_type": employment_type,
        "technologies": technologies,
        "published_at": published_at,
    }


_NORMALIZERS = {
    "jobvision": normalize_jobvision,
    "jobinja": normalize_jobinja,
    "irantalent": normalize_irantalent,
    "e_estekhdam": normalize_e_estekhdam,
    "e-estekhdam": normalize_e_estekhdam,
}


def normalize_job(job: dict, source: str = "jobvision") -> dict:
    normalizer = _NORMALIZERS.get(source)
    if normalizer is None:
        raise ValueError(f"Unsupported source: {source}")
    return normalizer(job)


def normalize_jobs(jobs: list[dict], source: str = "jobvision") -> list[dict]:
    if not isinstance(jobs, list):
        return []

    import json

    normalized_jobs = [
        normalize_job(job, source)
        for job in jobs
    ]

    if normalized_jobs:
        print("\n--- Full Normalized Job ---")
        print(json.dumps(
            normalized_jobs[0],
            ensure_ascii=False,
            indent=2
        ))

    return normalized_jobs

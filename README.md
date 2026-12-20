<div align="center">

# Iran Tech Radar | رادار فناوری ایران

**Automated collection, normalization, and market analytics for Iranian programming & AI job postings**  
**جمع‌آوری، یکسان‌سازی و تحلیل هوشمند آگهی‌های برنامه‌نویسی و هوش مصنوعی ایران**

![Python](https://img.shields.io/badge/Python-3.x-3776AB?style=for-the-badge&logo=python&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-React%20%2B%20Vite-3178C6?style=for-the-badge&logo=typescript&logoColor=white)
![Playwright](https://img.shields.io/badge/Playwright-ArvanCloud%20Bypass-2EAD33?style=for-the-badge&logo=playwright&logoColor=white)
![Sources](https://img.shields.io/badge/Sources-4%20Job%20Boards-F59E0B?style=for-the-badge)
![Tests](https://img.shields.io/badge/Unit%20Tests-31%20Passing-10B981?style=for-the-badge)

**[English](#english)** • **[فارسی](#persian)**

</div>

---

<a id="english"></a>

## English

Iran Tech Radar aggregates software development, programming, and artificial intelligence job postings from Iran's four major job boards (**JobVision**, **Jobinja**, **IranTalent**, and **E-Estekhdam**), normalizes them into a unified schema, filters out unrelated roles, and powers market analytics dashboards.

### Table of Contents

- [Screenshots](#screenshots)
- [Key Features](#key-features)
- [Supported Job Sources](#supported-job-sources)
- [Normalized Job Schema](#normalized-job-schema)
- [Project Structure](#project-structure)
- [Installation & Usage](#installation--usage)
- [Environment Variables](#environment-variables)
- [Running Tests](#running-tests)
- [Contributing & License](#contributing--license)

### Screenshots

> Drop your actual screenshots into `docs/screenshots/` using the filenames below.

#### Overview & Market Analytics (`index.html`)

| Dashboard Overview | Market Insights (`marketInsights`) |
| :---: | :---: |
| ![Dashboard Overview](docs/screenshots/overview.png) | ![Market Insights](docs/screenshots/market-insights.png) |
| *KPI summary, date range filters (`all` / `30` / `7`), and overview stats* | *Technology demand charts and experience-level breakdown* |

#### Jobs, Technologies & Companies

| Jobs Listing & Detail (`jobs.html`) | Technologies (`technologies.html`) |
| :---: | :---: |
| ![Jobs Page](docs/screenshots/jobs.png) | ![Technologies Page](docs/screenshots/technologies.png) |
| *Search, filter, and inspect normalized job postings* | *Technology rankings and demand trends* |

| Companies (`companies.html`) | Normalizer & Dry-run Workbench |
| :---: | :---: |
| ![Companies Page](docs/screenshots/companies.png) | ![Workbench](docs/screenshots/workbench.png) |
| *Employer directory and active job openings* | *Compare raw payloads, normalized output, and dry-run samples* |

<!-- Uncomment if you add a dark mode screenshot:
#### Dark Mode
![Dark Mode Overview](docs/screenshots/overview-dark.png)
-->

### Key Features

- **4 Iranian Job Boards:** Collects independently from **JobVision**, **Jobinja**, **IranTalent**, and **E-Estekhdam**.
- **Programming & AI Filtering:** Excludes unrelated postings such as SEO, advertising, marketing, content writing, graphic design, and site administration.
- **Unified Schema Normalization:** Converts heterogeneous source payloads into a single consistent JSON structure.
- **Bilingual Technology Extraction:** Detects technologies from structured fields and Persian/English descriptions with canonical aliases, ignoring generic non-programming terms (`ICDL`, `Office`, `Word`, `Excel`, `SEO`).
- **Full & Safe Pagination:** Jobinja collects all available pages by default (`max_pages=None`) with HTML next-page detection, duplicate-page loop protection, and a configurable safety cap.
- **ArvanCloud Challenge Handling (Jobinja):** Shared session manager (`JobinjaSessionManager`), optional `curl_cffi` support, and automatic persistent **Playwright** browser worker fallback when Python HTTP requests are blocked.
- **Dry-run Sample Inspector:** Quickly inspect normalized samples for `Python`/`Django`, Frontend (`React`/`Vue`), missing company names, and missing `experience_level` without writing to the database.
- **Interactive Web Workbench:** React + TypeScript + Vite UI to inspect raw payloads, schema mappings, and dry-run samples.

### Supported Job Sources

| Source | Collector | Normalizer | Collection Method & Scope | Technical Notes & Filters |
| :--- | :--- | :--- | :--- | :--- |
| **JobVision** | `jobvision.py` *(Django backend)* | `normalize_jobvision` | Official list API (`candidateapi.jobvision.ir/api/v1/JobPost/List`), `DEFAULT_PAGE_SIZE = 30` | Categories: `developer`, `data-science`, `ui-ux`, `network`, `software-qa` with configurable retry/backoff |
| **Jobinja** | `python/collectors/jobinja.py` | `normalize_jobinja` | HTML scraping for Software Development (`وب، برنامه‌نویسی و نرم‌افزار`) | `max_pages=None` default, `JOBINJA_SAFETY_MAX_PAGES=200`, HTML next-page check, rate limiting, optional `curl_cffi` & Playwright ArvanCloud bypass |
| **IranTalent** | `python/collectors/irantalent.py` | `normalize_irantalent` | `search-by-slug` + detail API, category `software-development-programming-artificial-intelligence` | Strict `_is_programming_or_ai_job` filter removing advertising, SEO, marketing, content, graphic design, and site-admin postings |
| **E-Estekhdam** | `python/collectors/e_estekhdam.py` | `normalize_e_estekhdam` | `/search-api/search`, `/search-api/jobs/{job_code}`, `/search-api/companies/{company_code}` | Default position `برنامه-نویس` with `_is_programming_or_ai_job` filtering |

### Normalized Job Schema

All four sources are normalized in `python/normalizer.py` (`_NORMALIZERS` supports `jobvision`, `jobinja`, `irantalent`, `e_estekhdam`, and `e-estekhdam`):

```json
{
  "source": "jobvision | jobinja | irantalent | e_estekhdam",
  "source_id": "123456",
  "source_url": "https://example.com/job/123456",
  "title": "Senior Python / Django Developer",
  "description": "Full job description...",
  "company": {
    "source_id": "comp-42",
    "name": "Company Name",
    "description": "Company description"
  },
  "category": "Backend",
  "category_slug": "backend",
  "location": "Tehran",
  "experience_level": "senior",
  "employment_type": "full-time",
  "technologies": ["Python", "Django", "PostgreSQL", "Docker", "Redis"],
  "published_at": "2026-12-17T10:30:00Z"
}
```

#### Sample Canonical Technologies

- **Backend & Languages:** `Python`, `Django`, `FastAPI`, `Flask`, `PHP`, `Laravel`, `Node.js`, `Express.js`, `NestJS`, `C#`, `C++`, `ASP.NET`, `.NET`, `Java`, `Go`, `Kotlin`, `Swift`
- **Frontend & Mobile:** `JavaScript`, `TypeScript`, `React`, `Next.js`, `Vue.js`, `Nuxt.js`, `Angular`, `Dart`, `Flutter`, `React Native`, `WordPress`, `WooCommerce`
- **Databases & Infra:** `PostgreSQL`, `MySQL`, `Microsoft SQL Server`, `SQLite`, `SQL`, `MongoDB`, `Redis`, `Elasticsearch`, `Docker`, `Kubernetes`, `Git`, `Linux`, `Nginx`, `GraphQL`, `REST API`, `CI/CD`
- **Design Tools (when present in job fields):** `Figma`, `Adobe XD`, `Photoshop`, `Illustrator`, `CorelDRAW`

### Project Structure

```text
.
├── python/
│   ├── collectors/
│   │   ├── jobinja.py                  # Jobinja collector, pagination & Playwright bypass
│   │   ├── irantalent.py               # IranTalent collector & programming/AI filter
│   │   └── e_estekhdam.py              # E-Estekhdam collector & programming/AI filter
│   ├── tests/
│   │   ├── test_dry_run_samples.py
│   │   ├── test_e_estekhdam_normalizer.py
│   │   ├── test_irantalent_collector.py
│   │   └── test_jobinja_collector.py
│   ├── normalizer.py                   # Unified normalizer (includes normalize_jobvision)
│   └── dry_run_samples.py              # Dry-run sample inspector
├── src/
│   ├── components/
│   │   ├── CodeWorkbench.tsx           # Raw vs. normalized payload workbench
│   │   ├── DryRunSamplesView.tsx       # Categorized dry-run sample viewer
│   │   └── SchemaMappingView.tsx       # Source-to-canonical schema mapping
│   ├── data/
│   │   └── samplePayloads.ts           # Sample raw job payloads
│   ├── shared/
│   │   ├── dryRunSamples.ts
│   │   └── normalizer.ts
│   ├── App.tsx
│   ├── index.css
│   └── main.tsx
├── docs/
│   └── screenshots/                    # Place project screenshots here
├── server.ts                           # Express server with Vite integration
├── package.json
├── metadata.json
└── README.md
```

> **Note:** `jobvision.py` lives in the Django backend collector layer and is normalized via `normalize_jobvision` in `python/normalizer.py`.  
> **Main dashboard frontend pages:** `index.html` (overview & `marketInsights`), `jobs.html`, `job-detail.html`, `technologies.html`, `technology-detail.html`, `companies.html`, and `company-detail.html`.

### Installation & Usage

#### 1. Python Dependencies

```bash
pip install requests beautifulsoup4
```

Optional (recommended for automatic Jobinja ArvanCloud challenge resolution):

```bash
pip install playwright curl_cffi
playwright install chromium
```

#### 2. Django Dry-run Collection

```bash
# JobVision
python manage.py collect_jobs --source jobvision --dry-run --limit 20

# Jobinja (without --limit, fetches all pages until end or safety limit)
python manage.py collect_jobs --source jobinja --dry-run

# IranTalent
python manage.py collect_jobs --source irantalent --dry-run --limit 20

# E-Estekhdam
python manage.py collect_jobs --source e_estekhdam --dry-run --limit 20
```

Run the standalone dry-run sample inspector:

```bash
python python/dry_run_samples.py
```

#### 3. Web Workbench (React + Vite)

```bash
npm install
npm run dev
```

Build and lint:

```bash
npm run build
npm run lint
```

### Environment Variables

| Source | Variable | Default / Description |
| :--- | :--- | :--- |
| **JobVision** | `JOBVISION_MAX_RETRIES` | Max retry attempts on network/server errors |
| **JobVision** | `JOBVISION_BACKOFF_SECONDS` | Exponential backoff delay between retries |
| **JobVision** | `JOBVISION_REQUEST_DELAY` | Delay between API requests |
| **Jobinja** | `JOBINJA_SAFETY_MAX_PAGES` | `200` — Configurable pagination safety cap |
| **Jobinja** | `JOBINJA_COOKIE` | Optional browser cookie header (e.g., `__arcsrcc`) |
| **Jobinja** | `JOBINJA_AUTO_SOLVE_CHALLENGE` | Enable automatic Playwright challenge solving |
| **Jobinja** | `JOBINJA_CHALLENGE_TIMEOUT` | Timeout for browser challenge resolution |
| **Jobinja** | `JOBINJA_MAX_CHALLENGE_SOLVES` | Max challenge solve attempts per run |
| **Jobinja** | `JOBINJA_MAX_WORKERS` | `2` — Concurrent detail-fetch workers |
| **Jobinja** | `JOBINJA_REQUEST_DELAY` | `0.8` — Base delay between requests (seconds) |
| **Jobinja** | `JOBINJA_REQUEST_JITTER` | `0.35` — Random jitter added to delay (seconds) |
| **Jobinja** | `JOBINJA_USE_CURL_CFFI` | Use `curl_cffi` when installed |
| **IranTalent** | `IRANTALENT_MAX_RETRIES` | Max retry attempts on API errors |
| **IranTalent** | `IRANTALENT_BACKOFF_SECONDS` | Backoff delay between retries |
| **IranTalent** | `IRANTALENT_REQUEST_DELAY` | Delay between API requests |
| **E-Estekhdam** | `EESTEKHDAM_MAX_RETRIES` | Max retry attempts on API errors |
| **E-Estekhdam** | `EESTEKHDAM_BACKOFF_SECONDS` | Backoff delay between retries |
| **E-Estekhdam** | `EESTEKHDAM_REQUEST_DELAY` | Delay between API requests |

### Running Tests

Run all 31 Python unit tests (normalizers, filters, Jobinja pagination, and dry-run samples):

```bash
python3 -m unittest discover -s python/tests -v
```

### Contributing & License

Issues, bug reports, and pull requests improving technology extraction, filters, or dashboard analytics are welcome.  
If publishing publicly, add your preferred license (for example, `MIT`) in a `LICENSE` file.

---

<a id="persian"></a>

## فارسی

**رادار فناوری ایران** پلتفرمی برای تجمیع خودکار آگهی‌های شغلی حوزه **برنامه‌نویسی، مهندسی نرم‌افزار و هوش مصنوعی** از چهار پلتفرم اصلی کاریابی ایران (**جاب‌ویژن**، **جابینجا**، **ایران‌تلنت** و **ای‌استخدام**)، نرمال‌سازی داده‌ها به یک اسکیمای واحد و نمایش آمار و روندهای بازار کار فناوری است.

### فهرست مطالب

- [اسکرین‌شات‌ها](#اسکرین‌شات‌ها)
- [ویژگی‌های کلیدی](#ویژگی‌های-کلیدی)
- [منابع داده (۴ پلتفرم کاریابی)](#منابع-داده-۴-پلتفرم-کاریابی)
- [اسکیمای استاندارد آگهی‌ها](#اسکیمای-استاندارد-آگهی‌ها)
- [ساختار پروژه](#ساختار-پروژه)
- [نصب و راه‌اندازی](#نصب-و-راه‌اندازی)
- [متغیرهای محیطی](#متغیرهای-محیطی)
- [اجرای تست‌ها](#اجرای-تست‌ها)
- [مشارکت و لایسنس](#مشارکت-و-لایسنس)

### اسکرین‌شات‌ها

> برای نمایش تصاویر واقعی پروژه، اسکرین‌شات‌ها را با نام‌های زیر در مسیر `docs/screenshots/` قرار دهید.

#### نمای کلی و تحلیل بازار (`index.html`)

| نمای کلی داشبورد | بینش‌های بازار (`marketInsights`) |
| :---: | :---: |
| ![نمای کلی داشبورد](docs/screenshots/overview.png) | ![تحلیل بازار فناوری](docs/screenshots/market-insights.png) |
| *آمار کل، بازه‌های زمانی (`all` / `30` / `7`) و خلاصه بازار* | *نمودار تقاضای تکنولوژی‌ها و توزیع سطح تجربه* |

#### آگهی‌ها، تکنولوژی‌ها و شرکت‌ها

| لیست و جزئیات آگهی‌ها (`jobs.html`) | تکنولوژی‌ها (`technologies.html`) |
| :---: | :---: |
| ![صفحه آگهی‌ها](docs/screenshots/jobs.png) | ![صفحه تکنولوژی‌ها](docs/screenshots/technologies.png) |
| *جستجو، فیلتر و مشاهده جزئیات آگهی نرمال‌شده* | *رتبه‌بندی و روند تقاضای فناوری‌ها* |

| شرکت‌ها و کارفرمایان (`companies.html`) | میزکار بررسی نرمالایزر و Dry-run |
| :---: | :---: |
| ![صفحه شرکت‌ها](docs/screenshots/companies.png) | ![میزکار تست و نرمال‌سازی](docs/screenshots/workbench.png) |
| *فهرست شرکت‌ها و فرصت‌های شغلی فعال* | *بررسی تبدیل Payload خام به اسکیمای استاندارد و نمونه‌های Dry-run* |

<!-- در صورت داشتن حالت تاریک (Dark Mode) بخش زیر را فعال کنید:
#### حالت تاریک (Dark Mode)
![نمای تاریک داشبورد](docs/screenshots/overview-dark.png)
-->

### ویژگی‌های کلیدی

- **پشتیبانی از ۴ منبع بزرگ کاریابی ایران:** جمع‌آوری مستقل از **JobVision (جاب‌ویژن)**، **Jobinja (جابینجا)**، **IranTalent (ایران‌تلنت)** و **E-Estekhdam (ای‌استخدام)**.
- **فیلتر دقیق برنامه‌نویسی و هوش مصنوعی:** حذف آگهی‌های غیرمرتبط مانند سئو، تبلیغات، بازاریابی، تولید محتوا، طراحی گرافیک و ادمین سایت.
- **نرمال‌سازی یکپارچه:** تبدیل ساختار متفاوت هر سایت به یک اسکیمای واحد برای ذخیره، مقایسه و تحلیل دقیق.
- **استخراج تکنولوژی‌ها با پشتیبانی فارسی و انگلیسی:** شناسایی فناوری‌ها از فیلدهای ساختاریافته و متن آگهی، با یکسان‌سازی نام‌های معادل (Aliases) و حذف اصطلاحات عمومی مانند `ICDL`، `Office`، `Word`، `Excel` و `SEO`.
- **صفحه‌بندی کامل و ایمن:** دریافت تمام صفحات موجود در جابینجا (`max_pages=None`)، تشخیص دقیق صفحه آخر از HTML، جلوگیری از حلقه بی‌نهایت روی صفحات تکراری و سقف ایمنی قابل تنظیم.
- **عبور از چالش ArvanCloud در جابینجا:** مدیریت نشست (`JobinjaSessionManager`)، پشتیبانی اختیاری از `curl_cffi` و راه‌اندازی Worker پایدار با **Playwright** در صورت مسدود شدن درخواست‌های HTTP پایتون.
- **ابزار بررسی نمونه‌های Dry-run:** بازبینی نمونه‌هایی از آگهی‌های `Python`/`Django`، فرانت‌اند (`React`/`Vue`)، آگهی‌های بدون نام شرکت و بدون `experience_level` بدون ذخیره در دیتابیس.
- **میزکار تعاملی (Workbench):** رابط وب React + TypeScript + Vite برای مقایسه Payload خام منابع و مشاهده نتیجه نرمال‌سازی و نگاشت اسکیما.

### منابع داده (۴ پلتفرم کاریابی)

| منبع | فایل Collector | نرمالایزر | روش دریافت و محدوده داده | نکات فنی و فیلترها |
| :--- | :--- | :--- | :--- | :--- |
| **JobVision (جاب‌ویژن)** | `jobvision.py` *(بک‌اند Django)* | `normalize_jobvision` | API رسمی لیست آگهی‌ها (`candidateapi.jobvision.ir/api/v1/JobPost/List`) با `DEFAULT_PAGE_SIZE = 30` | پوشش دسته‌های `developer`، `data-science`، `ui-ux`، `network` و `software-qa` همراه با مکانیزم Retry و Backoff |
| **Jobinja (جابینجا)** | `python/collectors/jobinja.py` | `normalize_jobinja` | اسکرپ HTML دسته «وب، برنامه‌نویسی و نرم‌افزار» | `max_pages=None` به‌صورت پیش‌فرض، سقف ایمنی `JOBINJA_SAFETY_MAX_PAGES=200`، تشخیص صفحه بعد در HTML، Rate Limit، پشتیبانی `curl_cffi` و دورزدن چالش ArvanCloud با Playwright |
| **IranTalent (ایران‌تلنت)** | `python/collectors/irantalent.py` | `normalize_irantalent` | API جستجو (`search-by-slug`) و جزئیات، دسته `software-development-programming-artificial-intelligence` | فیلتر سخت‌گیرانه `_is_programming_or_ai_job` برای حذف آگهی‌های تبلیغات، سئو، مارکتینگ، تولید محتوا، طراحی گرافیک و ادمین سایت |
| **E-Estekhdam (ای‌استخدام)** | `python/collectors/e_estekhdam.py` | `normalize_e_estekhdam` | APIهای `/search-api/search`، `/search-api/jobs/{job_code}` و `/search-api/companies/{company_code}` | موقعیت پیش‌فرض `برنامه-نویس`، فیلتر `_is_programming_or_ai_job` و جداسازی ابزارهای غیرمرتبط |

### اسکیمای استاندارد آگهی‌ها

تمامی خروجی‌های چهار منبع در `python/normalizer.py` به ساختار زیر تبدیل می‌شوند (`_NORMALIZERS` از کلیدهای `jobvision`، `jobinja`، `irantalent`، `e_estekhdam` و `e-estekhdam` پشتیبانی می‌کند):

```json
{
  "source": "jobvision | jobinja | irantalent | e_estekhdam",
  "source_id": "123456",
  "source_url": "https://example.com/job/123456",
  "title": "برنامه‌نویس ارشد Python / Django",
  "description": "متن کامل شرح شغل...",
  "company": {
    "source_id": "comp-42",
    "name": "نام شرکت",
    "description": "توضیحات شرکت"
  },
  "category": "Backend",
  "category_slug": "backend",
  "location": "تهران",
  "experience_level": "senior",
  "employment_type": "full-time",
  "technologies": ["Python", "Django", "PostgreSQL", "Docker", "Redis"],
  "published_at": "2026-12-17T10:30:00Z"
}
```

#### نمونه فناوری‌های پشتیبانی‌شده

- **Backend و زبان‌ها:** `Python`, `Django`, `FastAPI`, `Flask`, `PHP`, `Laravel`, `Node.js`, `Express.js`, `NestJS`, `C#`, `C++`, `ASP.NET`, `.NET`, `Java`, `Go`, `Kotlin`, `Swift`
- **Frontend و Mobile:** `JavaScript`, `TypeScript`, `React`, `Next.js`, `Vue.js`, `Nuxt.js`, `Angular`, `Dart`, `Flutter`, `React Native`, `WordPress`, `WooCommerce`
- **دیتابیس و زیرساخت:** `PostgreSQL`, `MySQL`, `Microsoft SQL Server`, `SQLite`, `SQL`, `MongoDB`, `Redis`, `Elasticsearch`, `Docker`, `Kubernetes`, `Git`, `Linux`, `Nginx`, `GraphQL`, `REST API`, `CI/CD`
- **ابزارهای طراحی (در صورت وجود در فیلدهای آگهی):** `Figma`, `Adobe XD`, `Photoshop`, `Illustrator`, `CorelDRAW`

### ساختار پروژه

```text
.
├── python/
│   ├── collectors/
│   │   ├── jobinja.py                  # جمع‌آوری جابینجا + صفحه‌بندی و Playwright
│   │   ├── irantalent.py               # جمع‌آوری ایران‌تلنت + فیلتر برنامه‌نویسی/هوش مصنوعی
│   │   └── e_estekhdam.py              # جمع‌آوری ای‌استخدام + فیلتر برنامه‌نویسی/هوش مصنوعی
│   ├── tests/
│   │   ├── test_dry_run_samples.py
│   │   ├── test_e_estekhdam_normalizer.py
│   │   ├── test_irantalent_collector.py
│   │   └── test_jobinja_collector.py
│   ├── normalizer.py                   # نرمالایزر یکپارچه (شامل normalize_jobvision و سایر منابع)
│   └── dry_run_samples.py              # ابزار بررسی نمونه‌های Dry-run
├── src/
│   ├── components/
│   │   ├── CodeWorkbench.tsx           # میزکار مقایسه و تست نرمال‌سازی
│   │   ├── DryRunSamplesView.tsx       # نمایش دسته‌بندی‌شده نمونه‌های Dry-run
│   │   └── SchemaMappingView.tsx       # نگاشت اسکیمای منابع به ساختار واحد
│   ├── data/
│   │   └── samplePayloads.ts           # نمونه‌های خام آگهی برای بررسی
│   ├── shared/
│   │   ├── dryRunSamples.ts
│   │   └── normalizer.ts
│   ├── App.tsx
│   ├── index.css
│   └── main.tsx
├── docs/
│   └── screenshots/                    # محل قرارگیری اسکرین‌شات‌های واقعی پروژه
├── server.ts                           # سرور Express و یکپارچه‌سازی Vite
├── package.json
├── metadata.json
└── README.md
```

> **نکته:** کلکتور **`jobvision.py`** در لایه بک‌اند Django پروژه قرار دارد و نرمال‌سازی خروجی آن از طریق تابع `normalize_jobvision` در فایل `python/normalizer.py` پشتیبانی می‌شود.  
> **صفحات فرانت‌اند داشبورد اصلی:** `index.html` (نمای کلی و `marketInsights`)، `jobs.html`، `job-detail.html`، `technologies.html`، `technology-detail.html`، `companies.html` و `company-detail.html`.

### نصب و راه‌اندازی

#### ۱. پیش‌نیازهای Python و Collectorها

```bash
pip install requests beautifulsoup4
```

برای عبور خودکار از چالش ArvanCloud در **جابینجا** (اختیاری ولی پیشنهادی):

```bash
pip install playwright curl_cffi
playwright install chromium
```

#### ۲. اجرای Dry-run در پروژه Django

```bash
# جاب‌ویژن
python manage.py collect_jobs --source jobvision --dry-run --limit 20

# جابینجا (بدون limit تمام صفحات تا پایان یا سقف ایمنی دریافت می‌شوند)
python manage.py collect_jobs --source jobinja --dry-run

# ایران‌تلنت
python manage.py collect_jobs --source irantalent --dry-run --limit 20

# ای‌استخدام
python manage.py collect_jobs --source e_estekhdam --dry-run --limit 20
```

اجرای مستقیم ابزار بررسی نمونه‌های Dry-run:

```bash
python python/dry_run_samples.py
```

#### ۳. اجرای میزکار وب (React + Vite)

```bash
npm install
npm run dev
```

دستورات بیلد و بررسی کد:

```bash
npm run build
npm run lint
```

### متغیرهای محیطی

| منبع | متغیر | پیش‌فرض / توضیح |
| :--- | :--- | :--- |
| **JobVision** | `JOBVISION_MAX_RETRIES` | حداکثر تلاش مجدد در خطای شبکه/سرور |
| **JobVision** | `JOBVISION_BACKOFF_SECONDS` | زمان انتظار افزایشی بین تلاش‌های مجدد |
| **JobVision** | `JOBVISION_REQUEST_DELAY` | فاصله زمانی بین درخواست‌ها |
| **Jobinja** | `JOBINJA_SAFETY_MAX_PAGES` | `200` — سقف ایمنی تعداد صفحات |
| **Jobinja** | `JOBINJA_COOKIE` | کوکی اختیاری مرورگر (مانند `__arcsrcc`) |
| **Jobinja** | `JOBINJA_AUTO_SOLVE_CHALLENGE` | فعال‌سازی حل خودکار چالش ArvanCloud با Playwright |
| **Jobinja** | `JOBINJA_CHALLENGE_TIMEOUT` | حداکثر زمان انتظار برای حل چالش مرورگر |
| **Jobinja** | `JOBINJA_MAX_CHALLENGE_SOLVES` | حداکثر دفعات حل چالش در یک اجرا |
| **Jobinja** | `JOBINJA_MAX_WORKERS` | `2` — تعداد Worker هم‌زمان برای دریافت جزئیات |
| **Jobinja** | `JOBINJA_REQUEST_DELAY` | `0.8` — تأخیر پایه بین درخواست‌ها (ثانیه) |
| **Jobinja** | `JOBINJA_REQUEST_JITTER` | `0.35` — لرزش تصادفی تأخیر (ثانیه) |
| **Jobinja** | `JOBINJA_USE_CURL_CFFI` | استفاده از `curl_cffi` در صورت نصب بودن |
| **IranTalent** | `IRANTALENT_MAX_RETRIES` | حداکثر تلاش مجدد در خطای API |
| **IranTalent** | `IRANTALENT_BACKOFF_SECONDS` | زمان انتظار افزایشی بین تلاش‌ها |
| **IranTalent** | `IRANTALENT_REQUEST_DELAY` | فاصله زمانی بین درخواست‌ها |
| **E-Estekhdam** | `EESTEKHDAM_MAX_RETRIES` | حداکثر تلاش مجدد در خطای API |
| **E-Estekhdam** | `EESTEKHDAM_BACKOFF_SECONDS` | زمان انتظار افزایشی بین تلاش‌ها |
| **E-Estekhdam** | `EESTEKHDAM_REQUEST_DELAY` | فاصله زمانی بین درخواست‌ها |

### اجرای تست‌ها

برای اجرای مجموعه تست‌های واحد Python (شامل ۳۱ تست برای نرمالایزرها، فیلترها، صفحه‌بندی جابینجا و نمونه‌های Dry-run):

```bash
python3 -m unittest discover -s python/tests -v
```

### مشارکت و لایسنس

پیشنهادها، گزارش باگ‌ها و Pull Requestها برای بهبود دقت استخراج فناوری‌ها، پشتیبانی از منابع جدید یا ارتقای داشبورد خوش‌آمدگویی می‌شوند.  
برای انتشار عمومی مخزن، لایسنس مورد نظر خود (مثلاً `MIT`) را در فایل `LICENSE` قرار دهید.

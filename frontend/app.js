import { api, ApiError, formatDate, formatDateTime, formatNumber, formatPeriod, MISSING, mapCompany, mapJob, mapTechnology } from "./api.js";
import { barChart, distributionChart, lineChart } from "./charts.js";
import { descriptionHtml } from "./sanitize.js";

const CONFIG = {
  pageSize: 10,
  techPageSize: 20,
  aggregatePageSize: 100, // largest page the API allows; used for per-entity summaries
  searchDebounceMs: 350,
};

const icons = {
  radar: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4"/><path d="M12 12 18 6M12 2v2M22 12h-2M12 22v-2M2 12h2"/></svg>',
  grid: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/></svg>',
  briefcase: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M3 12h18M10 12v2h4v-2"/></svg>',
  trend: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 18 10 12l4 4 6-8"/><path d="M15 8h5v5"/></svg>',
  building: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 21V5l8-3v19M12 8h8v13M2 21h20"/><path d="M7 7h2M7 11h2M7 15h2M15 12h2M15 16h2"/></svg>',
  info: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7h.01"/></svg>',
  search: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/></svg>',
  sun: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.42 1.42M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.42-1.42M17.66 6.34l1.41-1.41"/></svg>',
  menu: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 7h16M4 12h16M4 17h16"/></svg>',
  code: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="m8 9-3 3 3 3M16 9l3 3-3 3M14 5l-4 14"/></svg>',
  database: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/></svg>',
  users: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="9" cy="8" r="3"/><path d="M3 20v-2a5 5 0 0 1 5-5h2a5 5 0 0 1 5 5v2M16 4a3 3 0 0 1 0 6M17 13a5 5 0 0 1 4 5v2"/></svg>',
  arrow: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="m9 18 6-6-6-6"/></svg>',
};

const page = document.body.dataset.page || "overview";
const pageTitles = {
  overview: "نمای کلی",
  jobs: "آگهی‌های شغلی",
  "job-detail": "جزئیات آگهی",
  technologies: "روند تکنولوژی‌ها",
  "technology-detail": "جزئیات تکنولوژی",
  companies: "شرکت‌ها",
  "company-detail": "جزئیات شرکت",
};

const nav = [
  ["overview", "index.html", "نمای کلی", icons.grid],
  ["jobs", "jobs.html", "آگهی‌های شغلی", icons.briefcase],
  ["technologies", "technologies.html", "روند تکنولوژی‌ها", icons.trend],
  ["companies", "companies.html", "شرکت‌ها", icons.building],
];

function activeFor(key) {
  if (key === "jobs") return ["jobs", "job-detail"].includes(page);
  if (key === "technologies") return ["technologies", "technology-detail"].includes(page);
  if (key === "companies") return ["companies", "company-detail"].includes(page);
  return page === key;
}

function shell(content) {
  return `<div class="app-shell">
    <header class="site-header">
      <div class="site-header-inner">
        <a class="brand public-brand" href="index.html">
        <span class="brand-mark" aria-hidden="true">${icons.radar}<img data-brand-image src="./itr-mark.webp" alt="" width="384" height="173"></span>
        <span><strong>رادار فناوری ایران</strong><small>IRAN TECH RADAR</small></span>
        </a>
        <nav class="public-nav" aria-label="ناوبری اصلی">
          ${nav.map(([key, href, label]) => `<a class="${activeFor(key) ? "active" : ""}" href="${href}">${label}</a>`).join("")}
          <a href="index.html#about">درباره پروژه</a>
        </nav>
        <div class="header-tools">
          <form class="header-search" id="globalSearch">
            <label class="sr-only" for="globalSearchInput">جست‌وجوی سراسری</label>
            ${icons.search}<input id="globalSearchInput" type="search" placeholder="جست‌وجو..." autocomplete="off" />
          </form>
          <button class="public-theme" type="button" data-theme-toggle aria-label="تغییر پوسته">${icons.sun}</button>
          <button class="mobile-menu" id="mobileMenu" type="button" aria-label="باز کردن منو" aria-expanded="false">${icons.menu}</button>
        </div>
      </div>
      <nav class="mobile-public-nav" id="mobileNav" aria-label="منوی موبایل">
        ${nav.map(([key, href, label, icon]) => `<a class="${activeFor(key) ? "active" : ""}" href="${href}">${icon}<span>${label}</span></a>`).join("")}
        <a href="index.html#about">${icons.info}<span>درباره پروژه</span></a>
      </nav>
    </header>
    <main class="main-content ${page === "overview" ? "home-content" : ""}" id="mainContent">${content}</main>
  </div>`;
}

// ---- small helpers ----------------------------------------------------------

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" })[character]);
}

const esc = escapeHtml;
const fmt = formatNumber;
const urlParams = () => new URLSearchParams(location.search);

function debounce(fn, wait) {
  let timer;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), wait);
  };
}

/** Resolve a map of promises into { key: {ok, value} | {ok:false, error} } without throwing. */
async function settleAll(promises) {
  const entries = Object.entries(promises);
  const results = await Promise.allSettled(entries.map(([, promise]) => promise));
  return Object.fromEntries(entries.map(([key], index) => [key, results[index].status === "fulfilled" ? { ok: true, value: results[index].value } : { ok: false, error: results[index].reason }]));
}

/** If nothing at all could be loaded, surface the first error on the page-level error screen. */
function throwIfAllFailed(results) {
  const all = Object.values(results);
  if (all.length && all.every((item) => !item.ok)) throw all[0].error;
}

function unavailable(text) {
  return `<div class="empty-state"><div><strong>داده ناموجود</strong><br><span>${esc(text)}</span></div></div>`;
}

function sectionError(error) {
  return `<div class="empty-state"><div><strong>دریافت اطلاعات ناموفق بود</strong><br><span>${esc(error?.message || "خطای ناشناخته")}</span></div></div>`;
}

function tags(items, limit = 4) {
  return `<div class="tags">${items.slice(0, limit).map((item) => `<span class="tag">${esc(item)}</span>`).join("")}${items.length > limit ? `<span class="tag">+${items.length - limit}</span>` : ""}</div>`;
}

function pageHeader(eyebrow, title, subtitle, actions = "") {
  return `<header class="page-header"><div><p class="eyebrow">${eyebrow}</p><h1>${title}</h1><p>${subtitle}</p></div><div class="header-actions">${actions}</div></header>`;
}

function metricCard(label, value, meta, icon) {
  return `<article class="metric-card"><div class="metric-head"><span>${label}</span><span class="metric-icon">${icon}</span></div><strong class="metric-value">${value}</strong><span class="metric-meta">${meta}</span></article>`;
}

function jobsTable(items, options = {}) {
  if (!items.length) return '<div class="empty-state"><div><strong>نتیجه‌ای پیدا نشد</strong><br><span>فیلترها یا عبارت جست‌وجو را تغییر دهید.</span></div></div>';
  const rows = items.map((job) => `<tr data-href="job-detail.html?id=${job.id}" tabindex="0">
    <td><span class="cell-title">${esc(job.title)}</span><span class="cell-subtitle">${esc(job.company)}</span></td>
    <td>${tags(job.tech, 3)}</td><td>${esc(job.location)}</td><td>${esc(job.level)}</td>
    ${options.full ? `<td>${esc(job.type)}</td>` : ""}<td>${job.date}</td>
    ${options.full ? `<td><span class="latin">${esc(job.source)}</span></td>` : ""}
    <td><a class="action-link" href="job-detail.html?id=${job.id}">جزئیات</a></td></tr>`).join("");
  const cards = items.map((job) => `<article class="mobile-job">
    <div class="mobile-job-head"><div><h3><a href="job-detail.html?id=${job.id}">${esc(job.title)}</a></h3><p>${esc(job.company)}</p></div><a class="action-link" href="job-detail.html?id=${job.id}">مشاهده</a></div>
    ${tags(job.tech, 4)}<div class="mobile-job-meta"><span>${esc(job.location)}</span><span>${esc(job.level)}</span><span>${esc(job.type)}</span><span>${job.date}</span></div>
  </article>`).join("");
  return `<div class="desktop-table table-wrap"><table><thead><tr><th>عنوان و شرکت</th><th>تکنولوژی‌ها</th><th>موقعیت</th><th>سطح تجربه</th>${options.full ? "<th>نوع همکاری</th>" : ""}<th>تاریخ انتشار</th>${options.full ? "<th>منبع</th>" : ""}<th></th></tr></thead><tbody>${rows}</tbody></table></div><div class="mobile-cards">${cards}</div>`;
}

function marketInsights({ stats, demand, experience, total, rangeLabel }) {
  const top = demand?.[0] || null;
  const topExperience = experience?.length
    ? [...experience].sort((a, b) => b.value - a.value)[0]
    : null;
  const hasCoverage = stats && typeof stats.jobs_with_technologies === "number" && total > 0;
  const pct = (part, whole) =>
    ((part / whole) * 100).toLocaleString("fa-IR", { maximumFractionDigits: 1 });
  const scope = rangeLabel ? ` ${rangeLabel}` : "";

  const items = [
    {
      icon: icons.code,
      title: "پرتکرارترین مهارت",
      value: top ? `<bdi class="latin">${esc(top.name)}</bdi>` : MISSING,
      detail: top
        ? total
          ? `در ${fmt(top.count)} مورد از ${fmt(total)} آگهی${scope} ذکر شده است (${pct(top.count, total)}٪).`
          : `در ${fmt(top.count)} آگهی${scope} ذکر شده است.`
        : demand
          ? "هنوز داده‌ای در این بازه ثبت نشده است."
          : "دریافت اطلاعات مهارت‌ها ناموفق بود.",
    },
    {
      icon: icons.users,
      title: "پرتکرارترین سطح تجربه",
      value: topExperience ? esc(topExperience.label) : MISSING,
      detail: topExperience
        ? total
          ? `${fmt(topExperience.value)} مورد از ${fmt(total)} آگهی${scope} برای این سطح ثبت شده است (${pct(topExperience.value, total)}٪).`
          : `${fmt(topExperience.value)} آگهی${scope} برای این سطح ثبت شده است.`
        : experience
          ? "هنوز داده‌ای در این بازه ثبت نشده است."
          : "دریافت اطلاعات سطح تجربه ناموفق بود.",
    },
    {
      icon: icons.database,
      title: "پوشش استخراج مهارت‌ها",
      value: hasCoverage
        ? `${fmt(stats.jobs_with_technologies)} آگهی`
        : total !== null
          ? `${fmt(total)} آگهی`
          : MISSING,
      detail: hasCoverage
        ? `در ${fmt(stats.jobs_with_technologies)} از ${fmt(total)} آگهی${scope} حداقل یک تکنولوژی شناسایی شده است (${pct(stats.jobs_with_technologies, total)}٪).`
        : stats
          ? total === 0
            ? "در این بازه آگهی‌ای ثبت نشده است."
            : `تعداد کل آگهی‌های ثبت‌شده${scope} در پایگاه داده.`
          : "دریافت آمار پایگاه داده ناموفق بود.",
    },
  ];

  return `<section class="card market-insights" aria-labelledby="market-insights-title">
    <div class="market-insights-heading">
      <div><p class="eyebrow">خوانش رادار</p><h2 id="market-insights-title">بینش‌های بازار کار</h2><p>مهارت‌ها، سطح تجربه و پوشش مهارت‌های آگهی‌ها در یک نگاه.</p></div>
    </div>
    <div class="market-insights-grid">${items.map(({ icon, title, value, detail }) => `
      <article class="market-insight">
        <span class="insight-icon" aria-hidden="true">${icon}</span>
        <h3>${title}</h3><strong>${value}</strong><p>${detail}</p>
      </article>`).join("")}</div>
  </section>`;
}
// ---- pagination + live lists ---------------------------------------------------

function pageButtons(current, total) {
  const wanted = new Set([1, total, current - 1, current, current + 1]);
  const numbers = [...wanted].filter((n) => n >= 1 && n <= total).sort((a, b) => a - b);
  let previous = 0;
  const parts = [];
  numbers.forEach((n) => {
    if (n - previous > 1) parts.push('<span class="page-gap" aria-hidden="true">…</span>');
    parts.push(`<button class="page-btn ${n === current ? "active" : ""}" data-page="${n}" ${n === current ? 'aria-current="page"' : ""}>${fmt(n)}</button>`);
    previous = n;
  });
  return parts.join("");
}

function tableFooter({ count, page: current, pageSize, totalPages }) {
  const start = count ? (current - 1) * pageSize + 1 : 0;
  const end = Math.min(current * pageSize, count);
  const pages = Math.max(totalPages || 1, 1);
  return `<div class="table-footer"><span>نمایش ${fmt(start)} تا ${fmt(end)} از ${fmt(count)}</span>
    <div class="pagination"><button class="page-btn" data-page="${current - 1}" aria-label="صفحه قبل" ${current <= 1 ? "disabled" : ""}>‹</button>${pageButtons(current, pages)}<button class="page-btn" data-page="${current + 1}" aria-label="صفحه بعد" ${current >= pages ? "disabled" : ""}>›</button></div></div>`;
}

/**
 * A container whose content comes from a paginated/filterable API call.
 * Handles loading, errors (with retry), cancelling stale requests and
 * ignoring out-of-order responses.
 */
function liveList(container, { fetcher, render, onPage }) {
  let controller = null;
  let sequence = 0;

  const load = async () => {
    controller?.abort();
    controller = new AbortController();
    const mine = ++sequence;
    container.classList.add("is-loading");
    container.setAttribute("aria-busy", "true");
    try {
      const data = await fetcher(controller.signal);
      if (mine !== sequence) return;
      container.innerHTML = render(data);
      container.querySelectorAll("[data-page]").forEach((button) => button.addEventListener("click", () => onPage(Number(button.dataset.page))));
      wireClickableRows(container);
    } catch (error) {
      if (mine !== sequence || error?.name === "AbortError") return;
      container.innerHTML = `<div class="empty-state"><div><strong>دریافت اطلاعات ناموفق بود</strong><br><span>${esc(error?.message)}</span><br><br><button class="btn" type="button" data-retry>تلاش دوباره</button></div></div>`;
      container.querySelector("[data-retry]").addEventListener("click", load);
    } finally {
      if (mine === sequence) {
        container.classList.remove("is-loading");
        container.removeAttribute("aria-busy");
      }
    }
  };
  return load;
}

const LOADING = '<div class="empty-state">در حال دریافت اطلاعات…</div>';

// ---- overview ----------------------------------------------------------------

const toDemand = (response) => response.results.map((item) => ({ name: item.technology, count: item.job_count }));

const RANGE_LABELS = { all: "", 7: "در ۷ روز اخیر", 30: "در ۳۰ روز اخیر" };

function readRange() {
  const value = urlParams().get("range");
  return value === "7" || value === "30" ? value : "all";
}

async function overviewPage() {
  const range = readRange();
  const rangeLabel = RANGE_LABELS[range];
  const sinceDate = range === "all" ? null : new Date(Date.now() - Number(range) * 86400000).toISOString().slice(0, 10);
  const result = await settleAll({
    stats: api.dashboardStats(range),
    demand: api.technologyDemand(10, range),
    experience: api.jobsByExperience(0, range),
    employment: api.jobsByEmploymentType(0, range),
    latest: api.jobs({ page_size: 5, published_after: sinceDate }),
    newest: range === "all" ? Promise.resolve(null) : api.jobs({ page_size: 1 }),
  });
  // `newest` is an optional extra (a resolved placeholder in all-time mode), so it must not hide a total outage
  throwIfAllFailed({ stats: result.stats, demand: result.demand, experience: result.experience, employment: result.employment, latest: result.latest });

  const stats = result.stats.ok ? result.stats.value : null;
  const demand = result.demand.ok ? toDemand(result.demand.value) : null;
  const experience = result.experience.ok ? result.experience.value.results.map((item) => ({ label: item.experience_level, value: item.job_count })) : null;
  const employment = result.employment.ok ? result.employment.value.results.map((item) => ({ label: item.employment_type, value: item.job_count })) : null;
  const latest = result.latest.ok ? result.latest.value.results.map(mapJob) : null;
  const total = stats?.total_jobs ?? null;
  const lastRun = stats?.last_successful_collection ?? null;

  const body = (res, build) => (res.ok ? build() : sectionError(res.error));
  const emptyRange = `<div class="empty-state">${rangeLabel ? `${rangeLabel} داده‌ای وجود ندارد.` : "داده‌ای برای نمایش وجود ندارد."}</div>`;
  const newestJob = result.newest?.ok ? result.newest.value?.results?.[0] : null;
  const daysSinceNewest = newestJob?.published_at ? Math.max(0, Math.floor((Date.now() - new Date(newestJob.published_at).getTime()) / 86400000)) : null;
  // A range with no dated jobs would otherwise show only zeros and empty boxes: explain why and offer a way out.
  const emptyRangeNotice = range !== "all" && total === 0
    ? `<section class="notice" role="status"><div><strong>${rangeLabel} آگهی‌ای با تاریخ انتشار ثبت نشده است.</strong><p>${newestJob ? `آخرین آگهی منتشرشده مربوط به ${formatDate(newestJob.published_at)} است${daysSinceNewest !== null ? ` (${fmt(daysSinceNewest)} روز پیش)` : ""}. ` : ""}${lastRun ? `آخرین جمع‌آوری موفق: ${formatDateTime(lastRun.finished_at)}.` : "هنوز هیچ جمع‌آوری موفقی ثبت نشده است."} اگر انتظار آگهی تازه دارید، مطمئن شوید جمع‌آوری خودکار (run_scheduler) در سرور اجرا می‌شود. آگهی‌های بدون تاریخ انتشار در بازه‌های زمانی شمرده نمی‌شوند.</p><div class="notice-actions"><button class="btn btn-primary" type="button" data-range="all">نمایش همه زمان‌ها</button>${range === "7" ? '<button class="btn" type="button" data-range="30">۳۰ روز اخیر</button>' : ""}</div></div></section>`
    : "";
  const top = demand?.[0];
  const chipSlots = ["chip-python", "chip-react", "chip-docker"]; // layout positions only
  const chips = (demand || []).slice(0, 3).map((item, index) => `<span class="radar-chip ${chipSlots[index]} latin">${esc(item.name)} <b>${fmt(item.count)} فرصت</b></span>`).join("");
  const freshness = lastRun ? `آخرین جمع‌آوری موفق: ${formatDateTime(lastRun.finished_at)}` : "زمان آخرین جمع‌آوری موفق در دسترس نیست.";

  const html = `<section class="home-hero">
      <svg class="hero-brand-signal" viewBox="0 0 720 720" fill="none" aria-hidden="true" focusable="false">
        <path class="signal-trace" d="M28 22a670 670 0 0 1 670 670M28 140a552 552 0 0 1 552 552M28 258a434 434 0 0 1 434 434"/>
        <path class="signal-wave" d="M28 22a670 670 0 0 1 670 670M28 140a552 552 0 0 1 552 552"/>
        <path class="signal-trace" d="M28 692h670M28 22v670"/>
        <circle cx="28" cy="692" r="6" fill="currentColor"/>
      </svg>
      <div class="hero-copy">
        <div class="hero-kicker"><span class="live-pulse"></span> رصد هوشمند فرصت‌های نرم‌افزاری ایران</div>
        <h1>قبل از انتخاب مسیر،<br><span>نبض بازار فناوری</span> را ببین.</h1>
        <p>رادار فناوری ایران آگهی‌های شغلی نرم‌افزار را بررسی می‌کند تا بفهمید شرکت‌ها واقعاً دنبال چه مهارت‌هایی هستند؛ از Python و React تا Docker و PostgreSQL.</p>
        <div class="hero-actions">
          <a class="btn btn-primary hero-primary" href="jobs.html">دیدن فرصت‌های شغلی ${icons.arrow}</a>
          <a class="btn hero-secondary" href="technologies.html">کدام تکنولوژی‌ها پرتقاضاترند؟</a>
        </div>
        <div class="hero-note"><span>${freshness}</span></div>
      </div>
      <div class="radar-stage" role="img" aria-label="رادار در حال پیدا کردن فرصت‌های شغلی نرم‌افزار">
        <div class="radar-caption"><span class="status-dot"></span><span>رصد آگهی‌های نرم‌افزاری</span><b>رادار فناوری</b></div>
        <div class="radar-screen">
          <svg class="radar-svg" viewBox="0 0 520 520" aria-hidden="true">
            <defs>
              <radialGradient id="radarGlow">
                <stop offset="0" stop-color="#0c9e90" stop-opacity=".18"/>
                <stop offset="1" stop-color="#0c9e90" stop-opacity="0"/>
              </radialGradient>
              <linearGradient id="sweepFill" x1="0" y1="1" x2="1" y2="0">
                <stop offset="0" stop-color="#0c9e90" stop-opacity="0"/>
                <stop offset="1" stop-color="#0c9e90" stop-opacity=".38"/>
              </linearGradient>
            </defs>
            <circle cx="260" cy="260" r="236" fill="url(#radarGlow)"/>
            <g class="radar-grid">
              <circle cx="260" cy="260" r="70"/><circle cx="260" cy="260" r="135"/><circle cx="260" cy="260" r="200"/>
              <path d="M60 260h400M260 60v400M119 119l282 282M401 119 119 401"/>
            </g>
            <g class="radar-sweep">
              <path d="M260 260 260 58a202 202 0 0 1 143 59Z" fill="url(#sweepFill)"/>
              <path d="M260 260 260 58" class="sweep-line"/>
            </g>
            <circle cx="260" cy="260" r="7" class="radar-core"/>
            <g class="radar-point point-1"><circle cx="188" cy="166" r="7"/><circle cx="188" cy="166" r="16" class="ping"/></g>
            <g class="radar-point point-2"><circle cx="365" cy="210" r="7"/><circle cx="365" cy="210" r="16" class="ping"/></g>
            <g class="radar-point point-3"><circle cx="310" cy="362" r="7"/><circle cx="310" cy="362" r="16" class="ping"/></g>
            <g class="radar-point point-4"><circle cx="142" cy="319" r="7"/><circle cx="142" cy="319" r="16" class="ping"/></g>
          </svg>
          ${chips}
          <div class="scan-status"><span class="scan-bars"><i></i><i></i><i></i></span><span><b>${total === null ? MISSING : `${fmt(total)} آگهی`}</b><small>${total === null ? "تعداد آگهی در دسترس نیست" : rangeLabel || "در پایگاه داده ثبت شده است"}</small></span></div>
        </div>
      </div>
    </section>
    <section class="trust-strip" aria-label="ویژگی‌های سامانه">
      <span>${icons.radar}<b>رصد متمرکز</b><small>فقط مشاغل فناوری</small></span>
      <span>${icons.code}<b>مهارت‌های واقعی</b><small>استخراج از متن آگهی</small></span>
      <span>${icons.trend}<b>تصمیم آگاهانه</b><small>بر پایه داده بازار</small></span>
    </section>
    <section class="source-strip" aria-label="منابع آگهی‌های شغلی">
      <div><span class="eyebrow">منابع رادار</span><strong>مراجع کاریابی</strong></div>
      <div class="source-list">
        <span><b class="latin">JobVision</b><small>جاب‌ویژن</small></span>
        <span><b class="latin">Jobinja</b><small>جابینجا</small></span>
        <span><b class="latin">E-Estekhdam</b><small>ای‌استخدام</small></span>
        <span><b class="latin">IranTalent</b><small>ایران‌تلنت</small></span>
      </div>
    </section>
    <section class="section-intro">
      <div><p class="eyebrow">یک نگاه به بازار</p><h2>داده‌های پراکنده، در یک تصویر روشن</h2><p>اعداد زیر از آگهی‌های جمع‌آوری‌شده در پایگاه داده محاسبه می‌شوند.</p></div>
      <div class="segmented" id="dateRange" aria-label="بازه زمانی"><button class="${range === "all" ? "active" : ""}" data-range="all">همه زمان‌ها</button><button class="${range === "30" ? "active" : ""}" data-range="30">۳۰ روز اخیر</button><button class="${range === "7" ? "active" : ""}" data-range="7">۷ روز اخیر</button></div>
    </section>
    ${emptyRangeNotice}
    <section class="metrics public-metrics" aria-label="شاخص‌های کلیدی">
      ${metricCard("کل آگهی‌های جمع‌آوری‌شده", total === null ? MISSING : fmt(total), total === null ? "دریافت نشد" : rangeLabel || "در پایگاه داده", icons.briefcase)}
      ${metricCard("شرکت‌های شناسایی‌شده", stats ? fmt(stats.total_companies) : MISSING, stats ? rangeLabel || "سازمان منتشرکننده آگهی" : "دریافت نشد", icons.building)}
      ${metricCard("تکنولوژی‌های رصدشده", stats ? fmt(stats.total_technologies) : MISSING, stats ? rangeLabel || "مهارت استانداردشده" : "دریافت نشد", icons.code)}
      ${metricCard("پرتکرارترین تکنولوژی", top ? `<span class="latin">${esc(top.name)}</span>` : MISSING, top ? `${fmt(top.count)} آگهی` : demand ? "هنوز داده‌ای وجود ندارد" : "دریافت نشد", icons.trend)}
    </section>
    <section class="card table-card"><div class="card-header"><div><h2>جدیدترین آگهی‌های شغلی</h2><small>بر اساس تاریخ انتشار ${rangeLabel}</small></div><a class="btn" href="jobs.html">مشاهده همه آگهی‌ها ${icons.arrow}</a></div>${body(result.latest, () => (latest.length ? jobsTable(latest) : emptyRange))}</section>
    ${marketInsights({ stats, demand, experience, total, rangeLabel })}
    <section class="how-it-works">
      <div class="section-intro"><div><p class="eyebrow">رادار چطور کار می‌کند؟</p><h2>از یک آگهی خام تا یک بینش کاربردی</h2></div></div>
      <div class="steps">
        <article><span>۱</span><div class="step-icon">${icons.radar}</div><h3>جمع‌آوری آگهی‌ها</h3><p>فرصت‌های مرتبط با برنامه‌نویسی و فناوری از منابع شغلی گردآوری می‌شوند.</p></article>
        <article><span>۲</span><div class="step-icon">${icons.code}</div><h3>تشخیص مهارت‌ها</h3><p>نام تکنولوژی‌ها یکپارچه می‌شود تا مهارت‌های مشابه دوباره شمرده نشوند.</p></article>
        <article><span>۳</span><div class="step-icon">${icons.trend}</div><h3>ساخت تصویر بازار</h3><p>فراوانی مهارت‌ها به یک نمای ساده و قابل فهم برای انتخاب مسیر تبدیل می‌شود.</p></article>
      </div>
    </section>
    ${aboutSection(stats)}`;

  return {
    html,
    wire() {
      document.querySelectorAll("[data-range]").forEach((button) => button.addEventListener("click", () => {
        if (button.dataset.range === range) return;
        const query = urlParams();
        if (button.dataset.range === "all") query.delete("range");
        else query.set("range", button.dataset.range);
        history.replaceState(null, "", query.toString() ? `?${query}` : location.pathname);
        init();
      }));
    },
  };
}

const RUN_STATUS_FA = { success: "موفق", partial: "ناقص (بخشی از داده دریافت نشد)", failed: "ناموفق", running: "در حال اجرا" };

function intervalLabel(minutes) {
  if (!minutes) return MISSING;
  if (minutes % 1440 === 0) return `هر ${fmt(minutes / 1440)} روز`;
  if (minutes % 60 === 0) return `هر ${fmt(minutes / 60)} ساعت`;
  return `هر ${fmt(minutes)} دقیقه`;
}

function aboutSection(stats) {
  const lastRun = stats?.last_successful_collection;
  const lastAttempt = stats?.last_collection;
  return `<section class="card" id="about" style="margin-top:20px"><div class="card-header"><h2>درباره پروژه</h2><span class="latin">Iran Tech Radar</span></div><div class="card-body about-grid">
    <div class="about-copy"><p>Iran Tech Radar یک پروژه برای جمع‌آوری، یکپارچه‌سازی و تحلیل آگهی‌های شغلی حوزه نرم‌افزار در ایران است. این پلتفرم با بررسی تکنولوژی‌های ذکرشده در آگهی‌ها تلاش می‌کند تصویری شفاف‌تر از تقاضای مهارت‌ها در بازار کار ارائه دهد.</p><h2>روش محاسبه</h2><p>تقاضای هر تکنولوژی از تعداد آگهی‌هایی محاسبه می‌شود که نام استانداردشده آن مهارت را در خود دارند. شمارش‌ها فقط بازتاب داده جمع‌آوری‌شده‌اند و لزوماً نماینده کل بازار کار ایران نیستند.</p></div>
    <div class="about-brand">
      <figure class="about-lockup" aria-label="نشان ایران تک رادار">
        <span aria-hidden="true"><strong>ایران تک رادار</strong><bdi class="latin">Iran Tech Radar</bdi></span>
        <img data-brand-image src="./itr-lockup.webp" alt="" width="461" height="395" loading="lazy">
      </figure>
      <div class="info-list"><div class="info-row"><span>حوزه پوشش</span><strong>نرم‌افزار و فناوری اطلاعات</strong></div><div class="info-row"><span>آخرین جمع‌آوری موفق</span><strong>${lastRun ? formatDateTime(lastRun.finished_at) : "در دسترس نیست"}</strong></div><div class="info-row"><span>وضعیت آخرین تلاش</span><strong>${lastAttempt ? esc(RUN_STATUS_FA[lastAttempt.status] || lastAttempt.status) : "در دسترس نیست"}</strong></div><div class="info-row"><span>فاصله به‌روزرسانی (تنظیم‌شده)</span><strong>${stats ? intervalLabel(stats.collection_interval_minutes) : MISSING}</strong></div><div class="info-row"><span>وضعیت اتصال</span><strong>${stats ? "متصل به API" : "دریافت نشد"}</strong></div></div>
    </div>
  </div></section>`;
}

// ---- jobs --------------------------------------------------------------------

function selectOptions(items, selected) {
  const options = items.map((item) => (typeof item === "string" ? { value: item, label: item } : item));
  if (selected && !options.some((option) => option.value === selected)) options.push({ value: selected, label: selected });
  return options.map((option) => `<option value="${esc(option.value)}" ${option.value === selected ? "selected" : ""}>${esc(option.label)}</option>`).join("");
}

const JOB_FILTER_KEYS = { search: "search", tech: "technology", location: "location", level: "level", type: "type", category: "category" };

function readJobState() {
  const query = urlParams();
  const state = { sort: query.get("sort") === "oldest" ? "oldest" : "newest", page: Math.max(Number(query.get("page")) || 1, 1) };
  state.search = query.get("search") ?? query.get("q") ?? "";
  Object.entries(JOB_FILTER_KEYS).forEach(([key, param]) => {
    if (key !== "search") state[key] = query.get(param) || "";
  });
  return state;
}

function writeJobState(state) {
  const query = new URLSearchParams();
  Object.entries(JOB_FILTER_KEYS).forEach(([key, param]) => {
    if (state[key]) query.set(param, state[key]);
  });
  if (state.sort !== "newest") query.set("sort", state.sort);
  if (state.page > 1) query.set("page", state.page);
  history.replaceState(null, "", query.toString() ? `?${query}` : location.pathname);
}

async function jobsPage() {
  const state = readJobState();
  const options = await settleAll({ all: api.filterOptions() });
  throwIfAllFailed(options); // backend unreachable: show the page-level error with retry instead of dead filters
  const known = options.all.ok ? options.all.value : null;
  const values = (rows) => (rows || []).map((item) => item.value);
  const categoryOptions = [];
  (known?.categories || []).map((item) => ({ value: item.title || item.slug, label: item.title || item.slug })).forEach((option) => {
    if (option.value && !categoryOptions.some((existing) => existing.value === option.value)) categoryOptions.push(option);
  });

  const html = `${pageHeader("فرصت‌های نرم‌افزاری", "آگهی‌های شغلی", "جست‌وجو و بررسی فرصت‌های شغلی حوزه نرم‌افزار")}
    <section class="card filters"><div class="card-body"><form id="jobFilters" class="filter-grid">
      <div class="field"><label for="jobSearch">جست‌وجو</label><input class="control" id="jobSearch" name="search" type="search" value="${esc(state.search)}" placeholder="عنوان شغلی، شرکت یا توضیحات..." /></div>
      <div class="field"><label for="techFilter">تکنولوژی</label><select class="control" id="techFilter" name="tech"><option value="">همه تکنولوژی‌ها</option>${selectOptions(values(known?.technologies), state.tech)}</select></div>
      <div class="field"><label for="locationFilter">موقعیت</label><select class="control" id="locationFilter" name="location"><option value="">همه موقعیت‌ها</option>${selectOptions(values(known?.locations), state.location)}</select></div>
      <div class="field"><label for="levelFilter">سطح تجربه</label><select class="control" id="levelFilter" name="level"><option value="">همه سطوح</option>${selectOptions(values(known?.experience_levels), state.level)}</select></div>
      <div class="field"><label for="typeFilter">نوع همکاری</label><select class="control" id="typeFilter" name="type"><option value="">همه انواع</option>${selectOptions(values(known?.employment_types), state.type)}</select></div>
      <div class="field"><label for="categoryFilter">دسته شغلی</label><select class="control" id="categoryFilter" name="category"><option value="">همه دسته‌ها</option>${selectOptions(categoryOptions, state.category)}</select></div>
      <div class="field"><label for="sortFilter">مرتب‌سازی</label><select class="control" id="sortFilter" name="sort"><option value="newest" ${state.sort === "newest" ? "selected" : ""}>جدیدترین</option><option value="oldest" ${state.sort === "oldest" ? "selected" : ""}>قدیمی‌ترین</option></select></div>
      <div class="filter-actions"><button class="btn" id="resetFilters" type="button">پاک‌کردن فیلترها</button></div>
    </form><div class="filter-chips" id="filterChips"></div></div></section>
    <div class="results-meta"><span id="resultCount"></span><span id="resultPage"></span></div>
    <section class="card table-card" id="jobResults" aria-live="polite">${LOADING}</section>`;

  return {
    html,
    wire() {
      const form = document.querySelector("#jobFilters");
      const resultCount = document.querySelector("#resultCount");
      const resultPage = document.querySelector("#resultPage");

      const load = liveList(document.querySelector("#jobResults"), {
        fetcher: async (signal) => {
          const request = (pageNumber) => api.jobs({ search: state.search, technology: state.tech, location: state.location, experience_level: state.level, employment_type: state.type, category: state.category, ordering: state.sort, page: pageNumber, page_size: CONFIG.pageSize }, { signal });
          try {
            return await request(state.page);
          } catch (error) {
            // filters changed while on a later page that no longer exists
            if (error instanceof ApiError && error.kind === "notfound" && state.page > 1) {
              state.page = 1;
              return request(1);
            }
            throw error;
          }
        },
        render: (data) => {
          writeJobState(state);
          renderFilterChips();
          resultCount.textContent = `${fmt(data.count)} نتیجه`;
          resultPage.textContent = data.count ? `صفحه ${fmt(data.page)} از ${fmt(data.total_pages)}` : "";
          return `${jobsTable(data.results.map(mapJob), { full: true })}${tableFooter({ count: data.count, page: data.page, pageSize: data.page_size, totalPages: data.total_pages })}`;
        },
        onPage: (pageNumber) => {
          state.page = pageNumber;
          load();
          document.querySelector("#jobResults").scrollIntoView({ block: "nearest" });
        },
      });

      const labels = { search: "جست‌وجو", tech: "تکنولوژی", location: "موقعیت", level: "تجربه", type: "همکاری", category: "دسته" };
      function renderFilterChips() {
        const container = document.querySelector("#filterChips");
        container.innerHTML = Object.entries(labels).filter(([key]) => state[key]).map(([key, label]) => `<button class="filter-chip" type="button" data-remove-filter="${key}">${label}: ${esc(state[key])}<b>×</b></button>`).join("");
        container.querySelectorAll("[data-remove-filter]").forEach((button) => button.addEventListener("click", () => {
          const key = button.dataset.removeFilter;
          state[key] = "";
          state.page = 1;
          const control = form.elements[key];
          if (control) control.value = "";
          load();
        }));
      }

      const apply = () => {
        const values = Object.fromEntries(new FormData(form).entries());
        Object.keys(labels).forEach((key) => { state[key] = String(values[key] ?? "").trim(); });
        state.sort = values.sort === "oldest" ? "oldest" : "newest";
        state.page = 1;
        load();
      };
      const applyDebounced = debounce(apply, CONFIG.searchDebounceMs);
      form.addEventListener("submit", (event) => { event.preventDefault(); apply(); });
      form.addEventListener("input", (event) => { if (event.target.name === "search") applyDebounced(); });
      form.addEventListener("change", (event) => { if (event.target.name !== "search") apply(); });
      document.querySelector("#resetFilters").addEventListener("click", () => {
        Array.from(form.elements).forEach((control) => { if (control.name) control.value = control.name === "sort" ? "newest" : ""; });
        apply();
      });
      load();
    },
  };
}

// ---- job detail ----------------------------------------------------------------

function notFoundPage(title, text, href, action) {
  return { html: emptyPage(title, text, href, action) };
}

async function jobDetailPage() {
  const id = urlParams().get("id");
  if (!id || !/^\d+$/.test(id)) return notFoundPage("آگهی پیدا نشد", "شناسه آگهی در آدرس مشخص نشده یا نامعتبر است.", "jobs.html", "بازگشت به آگهی‌ها");

  let apiJob;
  try {
    apiJob = await api.job(id);
  } catch (error) {
    if (error instanceof ApiError && error.kind === "notfound") return notFoundPage("آگهی پیدا نشد", "این آگهی وجود ندارد یا حذف شده است.", "jobs.html", "بازگشت به آگهی‌ها");
    throw error;
  }
  const job = mapJob(apiJob);
  const firstTech = job.tech[0];
  const extra = await settleAll({
    company: job.companyId ? api.company(job.companyId) : Promise.resolve(null),
    related: firstTech ? api.jobs({ technology: firstTech, page_size: 4 }) : Promise.resolve(null),
  });
  const company = extra.company.ok && extra.company.value ? mapCompany(extra.company.value) : null;
  const related = extra.related.ok && extra.related.value ? extra.related.value.results.filter((item) => item.id !== job.id).slice(0, 3).map(mapJob) : [];

  const html = `${pageHeader("جزئیات فرصت شغلی", "مشاهده آگهی", "اطلاعات کامل آگهی، تکنولوژی‌ها و شرکت منتشرکننده")}
    <div class="detail-layout"><div class="detail-stack">
      <article class="card detail-hero"><span class="status-badge">${esc(job.category || "آگهی نرم‌افزاری")}</span><h1>${esc(job.title)}</h1><p>${esc(job.company)}</p><div class="meta-list"><span>${esc(job.location)}</span><span>${esc(job.type)}</span><span>${esc(job.level)}</span><span>${job.date}</span><span class="latin">${esc(job.source)}</span></div></article>
      <article class="card"><div class="card-header"><h2>شرح موقعیت شغلی</h2></div><div class="card-body prose">${descriptionHtml(job.description) || '<p class="unavailable">متن توضیحات برای این آگهی ثبت نشده است.</p>'}</div></article>
      <article class="card"><div class="card-header"><h2>تکنولوژی‌های مرتبط</h2></div><div class="card-body">${job.tech.length ? `<div class="tags">${job.tech.map((name) => `<a class="tag" href="technology-detail.html?name=${encodeURIComponent(name)}">${esc(name)}</a>`).join("")}</div>` : '<div class="unavailable">تکنولوژی‌ای برای این آگهی شناسایی نشده است.</div>'}</div></article>
      <article class="card table-card"><div class="card-header"><h2>آگهی‌های مرتبط</h2></div>${extra.related.ok ? (related.length ? jobsTable(related) : '<div class="empty-state">آگهی مرتبطی وجود ندارد.</div>') : sectionError(extra.related.error)}</article>
    </div><aside class="detail-stack">
      <article class="card"><div class="card-header"><h2>منبع آگهی</h2></div><div class="card-body"><div class="info-list"><div class="info-row"><span>وب‌سایت منبع</span><strong class="latin">${esc(job.source)}</strong></div><div class="info-row"><span>پیوند اصلی</span><strong>${job.sourceUrl ? `<a class="action-link" href="${esc(job.sourceUrl)}" target="_blank" rel="noopener noreferrer">مشاهده در منبع</a>` : "در دسترس نیست"}</strong></div></div>${job.sourceUrl ? "" : '<p class="muted-block">پیوند اصلی این آگهی در داده ثبت نشده است.</p>'}</div></article>
      <article class="card"><div class="card-header"><h2>درباره شرکت</h2></div><div class="card-body"><div class="company-heading"><span class="avatar">${esc(job.company.slice(0, 1))}</span><div><h3>${esc(job.company)}</h3><p>${esc(company?.category || "دسته‌بندی ثبت نشده")}</p></div></div><p class="muted-block">${esc(company?.description || (extra.company.ok ? "توضیح شرکت ثبت نشده است." : "اطلاعات شرکت دریافت نشد."))}</p>${company?.site ? `<p><a class="action-link" href="${esc(company.site)}" target="_blank" rel="noopener noreferrer">وب‌سایت شرکت</a></p>` : ""}${job.companyId ? `<a class="btn" href="company-detail.html?id=${job.companyId}">مشاهده صفحه شرکت</a>` : ""}</div></article>
    </aside></div>`;
  return { html };
}

// ---- technologies -----------------------------------------------------------

async function technologiesPage() {
  const result = await settleAll({
    stats: api.dashboardStats(),
    demand: api.technologyDemand(10),
    categories: api.technologyCategories(),
    trend: api.technologyTrend({ limit: 5, interval: "month" }),
  });
  throwIfAllFailed(result);
  const total = result.stats.ok ? result.stats.value.total_jobs : null;
  const categoryRows = result.categories.ok ? result.categories.value.results : [];
  const trend = result.trend.ok ? result.trend.value : null;
  const trendCard = !result.trend.ok
    ? sectionError(result.trend.error)
    : trend.periods.length
      ? `<div class="card-body">${lineChart(trend.periods.map((period) => formatPeriod(period, "month")), trend.results.map((item) => ({ name: item.technology, counts: item.counts, total: item.total })), { label: "روند ماهانه تقاضای تکنولوژی‌های پرتقاضا" })}</div>`
      : '<div class="empty-state">هنوز آگهی دارای تاریخ انتشار برای رسم روند وجود ندارد.</div>';
  const html = `${pageHeader("تحلیل مهارت‌ها", "روند تکنولوژی‌ها", "بررسی تقاضای مهارت‌ها در آگهی‌های شغلی نرم‌افزار")}
    <section class="grid-2"><article class="card"><div class="card-header"><div><h2>۱۰ تکنولوژی پرتکرار</h2><small>بر اساس تعداد آگهی‌ها</small></div></div><div class="card-body">${result.demand.ok ? barChart(toDemand(result.demand.value)) : sectionError(result.demand.error)}</div></article>
    <article class="card"><div class="card-header"><div><h2>دسته‌بندی تکنولوژی‌ها</h2><small>تعداد آگهی‌هایی که حداقل یک تکنولوژی از هر دسته دارند</small></div></div><div class="card-body">${result.categories.ok ? (categoryRows.length ? distributionChart(categoryRows.map((row) => ({ label: row.title, value: row.job_count })), "توزیع دسته‌بندی تکنولوژی‌ها") : '<div class="empty-state">هنوز داده‌ای وجود ندارد.</div>') : sectionError(result.categories.error)}</div></article></section>
    <section class="card table-card"><div class="card-header"><div><h2>رتبه‌بندی تکنولوژی‌ها</h2><small>${total === null ? "سهم از کل آگهی‌ها" : `درصد از ${fmt(total)} آگهی`}</small></div><div class="card-tools"><div class="field"><label class="sr-only" for="techCategory">دسته‌بندی</label><select class="control" id="techCategory"><option value="">همه دسته‌ها</option>${categoryRows.map((row) => `<option value="${esc(row.key)}">${esc(row.title)}</option>`).join("")}</select></div><div class="field"><label class="sr-only" for="techSearch">جست‌وجوی تکنولوژی</label><input class="control" id="techSearch" type="search" placeholder="جست‌وجوی تکنولوژی..." /></div></div></div><div id="technologyTable" aria-live="polite">${LOADING}</div></section>
    <section class="card" style="margin-top:20px"><div class="card-header"><div><h2>روند زمانی تقاضا</h2><small>۵ تکنولوژی پرتقاضا، ماهانه، فقط آگهی‌های دارای تاریخ انتشار</small></div></div>${trendCard}</section>`;

  return {
    html,
    wire() {
      const state = { search: "", page: 1, category: "" };
      const load = liveList(document.querySelector("#technologyTable"), {
        fetcher: (signal) => api.technologies({ search: state.search, category: state.category, page: state.page, page_size: CONFIG.techPageSize }, { signal }),
        render: (data) => {
          if (!data.results.length) return `<div class="empty-state">${state.search ? "این تکنولوژی هنوز رصد نشده است." : "هنوز تکنولوژی‌ای ثبت نشده است."}</div>`;
          const offset = (data.page - 1) * data.page_size;
          const rows = data.results.map(mapTechnology).map((item, index) => {
            const rank = state.search || state.category ? null : offset + index + 1; // rank is only meaningful in the unfiltered ranking
            const percentage = total ? (item.count / total) * 100 : null;
            const href = `technology-detail.html?name=${encodeURIComponent(item.name)}`;
            return `<tr data-href="${href}" tabindex="0"><td>${rank === null ? MISSING : `<span class="rank ${rank <= 3 ? "top" : ""}">${fmt(rank)}</span>`}</td><td><span class="tech-name">${esc(item.name)}</span></td><td>${item.category ? esc(item.category) : '<span class="unavailable">دسته‌بندی‌نشده</span>'}</td><td>${fmt(item.count)}</td><td class="progress-cell">${percentage === null ? MISSING : `<span>${percentage.toLocaleString("fa-IR", { maximumFractionDigits: 1 })}٪</span><div class="mini-track"><i class="mini-fill" style="--bar-size:${percentage}%"></i></div>`}</td><td><a class="action-link" href="${href}">جزئیات</a></td></tr>`;
          }).join("");
          return `<div class="table-wrap"><table><thead><tr><th>رتبه</th><th>تکنولوژی</th><th>دسته‌بندی</th><th>تعداد آگهی</th><th>سهم از کل آگهی‌ها</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>${tableFooter({ count: data.count, page: data.page, pageSize: data.page_size, totalPages: data.total_pages })}`;
        },
        onPage: (pageNumber) => { state.page = pageNumber; load(); },
      });
      document.querySelector("#techCategory").addEventListener("change", (event) => {
        state.category = event.target.value;
        state.page = 1;
        load();
      });
      document.querySelector("#techSearch").addEventListener("input", debounce((event) => {
        state.search = event.target.value.trim();
        state.page = 1;
        load();
      }, CONFIG.searchDebounceMs));
      load();
    },
  };
}

/** The trend API lists only periods that have jobs; draw a continuous monthly axis. */
function fillMonthlyGaps(points) {
  if (!points.length) return [];
  const counts = new Map(points.map((point) => [point.period, point.job_count]));
  const [firstYear, firstMonth] = points[0].period.split("-").map(Number);
  const [lastYear, lastMonth] = points[points.length - 1].period.split("-").map(Number);
  const filled = [];
  let year = firstYear, month = firstMonth;
  while ((year < lastYear || (year === lastYear && month <= lastMonth)) && filled.length < 120) {
    const key = `${year}-${String(month).padStart(2, "0")}-01`;
    filled.push({ period: key, job_count: counts.get(key) || 0 });
    month += 1;
    if (month > 12) { month = 1; year += 1; }
  }
  return filled;
}

function countBy(items, pick) {
  const counts = new Map();
  items.forEach((item) => {
    const key = pick(item);
    if (key && key !== MISSING) counts.set(key, (counts.get(key) || 0) + 1);
  });
  return [...counts.entries()].map(([label, value]) => ({ label, value })).sort((a, b) => b.value - a.value || a.label.localeCompare(b.label));
}

async function technologyDetailPage() {
  const name = urlParams().get("name")?.trim();
  if (!name) return notFoundPage("تکنولوژی پیدا نشد", "نام تکنولوژی در آدرس مشخص نشده است.", "technologies.html", "بازگشت به تکنولوژی‌ها");
  const technology = await api.technologyByName(name);
  if (!technology) return notFoundPage("تکنولوژی پیدا نشد", "این تکنولوژی هنوز رصد نشده است.", "technologies.html", "بازگشت به تکنولوژی‌ها");

  const tech = mapTechnology(technology);
  const result = await settleAll({
    jobs: api.technologyJobs(tech.id, { page_size: CONFIG.aggregatePageSize }),
    stats: api.dashboardStats(),
    trend: api.technologyTrendOf(tech.id, { interval: "month" }),
  });
  throwIfAllFailed(result);
  const jobsResponse = result.jobs.ok ? result.jobs.value : null;
  const jobs = jobsResponse ? jobsResponse.results.map(mapJob) : [];
  const partial = jobsResponse ? jobsResponse.count > jobs.length : false;
  const scope = partial ? `بر اساس ${fmt(jobs.length)} آگهی اخیر از ${fmt(jobsResponse.count)}` : "بر اساس همه آگهی‌های این تکنولوژی";
  const total = result.stats.ok ? result.stats.value.total_jobs : null;

  const companies = new Map();
  jobs.forEach((job) => {
    if (job.companyId) companies.set(job.companyId, { id: job.companyId, name: job.company, count: (companies.get(job.companyId)?.count || 0) + 1 });
  });
  const locations = countBy(jobs, (job) => job.location);
  const levels = countBy(jobs, (job) => job.level);
  const related = countBy(jobs.flatMap((job) => job.tech.filter((item) => item.toLowerCase() !== tech.name.toLowerCase()).map((item) => ({ item }))), (entry) => entry.item).slice(0, 8);
  const jobsBlock = (build) => (result.jobs.ok ? build() : sectionError(result.jobs.error));
  const trendPoints = result.trend.ok ? fillMonthlyGaps(result.trend.value.results) : [];
  const trendBlock = !result.trend.ok
    ? sectionError(result.trend.error)
    : trendPoints.length
      ? `<div class="card-body">${lineChart(trendPoints.map((point) => formatPeriod(point.period, "month")), [{ name: tech.name, counts: trendPoints.map((point) => point.job_count) }], { label: `روند ماهانه ${tech.name}` })}</div>`
      : '<div class="empty-state">آگهی دارای تاریخ انتشار برای این تکنولوژی وجود ندارد.</div>';

  const html = `${pageHeader("پروفایل تکنولوژی", `<span class="latin" dir="ltr">${esc(tech.name)}</span>`, `تحلیل حضور ${esc(tech.name)} در آگهی‌های نرم‌افزاری`)}
    <section class="metrics">
      ${metricCard("آگهی‌های مرتبط", fmt(tech.count), "در پایگاه داده", icons.briefcase)}
      ${metricCard("سهم از کل آگهی‌ها", total ? `${((tech.count / total) * 100).toLocaleString("fa-IR", { maximumFractionDigits: 1 })}٪` : MISSING, total ? `از ${fmt(total)} آگهی` : "دریافت نشد", icons.trend)}
      ${metricCard("شرکت‌های مرتبط", result.jobs.ok ? `${partial ? "حداقل " : ""}${fmt(companies.size)}` : MISSING, result.jobs.ok ? scope : "دریافت نشد", icons.building)}
      ${metricCard("دسته‌بندی", tech.category ? esc(tech.category) : "دسته‌بندی‌نشده", tech.category ? "بر پایه نگاشت داخلی پروژه" : "در نگاشت دسته‌بندی ثبت نشده است", icons.code)}
    </section>
    <section class="grid-2"><article class="card"><div class="card-header"><div><h2>توزیع موقعیت مکانی</h2><small>${scope}</small></div></div><div class="card-body">${jobsBlock(() => (locations.length ? distributionChart(locations.slice(0, 6), "توزیع موقعیت") : '<div class="empty-state">داده‌ای وجود ندارد.</div>'))}</div></article><article class="card"><div class="card-header"><div><h2>سطح تجربه</h2><small>${scope}</small></div></div><div class="card-body">${jobsBlock(() => (levels.length ? distributionChart(levels.slice(0, 6), "توزیع تجربه") : '<div class="empty-state">داده‌ای وجود ندارد.</div>'))}</div></article></section>
    <section class="card table-card"><div class="card-header"><div><h2>جدیدترین آگهی‌های مرتبط</h2>${tech.count > 10 ? `<small>۱۰ آگهی اخیر از ${fmt(tech.count)}</small>` : ""}</div>${tech.count > 10 ? `<a class="btn" href="jobs.html?technology=${encodeURIComponent(tech.name)}">مشاهده همه آگهی‌ها ${icons.arrow}</a>` : ""}</div>${jobsBlock(() => jobsTable(jobs.slice(0, 10)))}</section>
    <section class="grid-2" style="margin-top:20px"><article class="card"><div class="card-header"><h2>شرکت‌های درخواست‌کننده</h2></div><div class="card-body">${jobsBlock(() => (companies.size ? [...companies.values()].sort((a, b) => b.count - a.count || a.name.localeCompare(b.name)).slice(0, 10).map((company) => `<a class="info-row" href="company-detail.html?id=${company.id}"><span>${esc(company.name)}</span><strong>${fmt(company.count)} آگهی</strong></a>`).join("") : '<div class="empty-state">شرکتی یافت نشد.</div>'))}</div></article><article class="card"><div class="card-header"><h2>تکنولوژی‌های مرتبط</h2></div><div class="card-body">${jobsBlock(() => (related.length ? `<div class="tags">${related.map((item) => `<a class="tag" href="technology-detail.html?name=${encodeURIComponent(item.label)}">${esc(item.label)}</a>`).join("")}</div>` : '<div class="empty-state">داده هم‌رخدادی وجود ندارد.</div>'))}</div></article></section>
    <section class="card" style="margin-top:20px"><div class="card-header"><div><h2>روند زمانی</h2><small>تعداد آگهی‌های ماهانه این تکنولوژی (فقط آگهی‌های دارای تاریخ انتشار)</small></div></div>${trendBlock}</section>`;
  return { html };
}

// ---- companies -----------------------------------------------------------------

function companyHeading(company) {
  return `<div class="company-heading"><span class="avatar">${esc(company.name.slice(0, 1))}</span><div><h3>${esc(company.name)}</h3>${company.category ? `<p>${esc(company.category)}</p>` : ""}</div></div>`;
}

async function companiesPage() {
  const html = `${pageHeader("سازمان‌ها", "شرکت‌ها", "سازمان‌های منتشرکننده فرصت‌های شغلی نرم‌افزار")}
    <section class="card filters"><div class="card-body"><div class="filter-grid"><div class="field"><label for="companySearch">نام شرکت</label><input class="control" id="companySearch" type="search" placeholder="جست‌وجوی نام شرکت..." /></div></div></div></section>
    <section class="card table-card"><div class="card-header"><div><h2>فهرست شرکت‌ها</h2><small id="companyCount"></small></div></div><div id="companyTable" aria-live="polite">${LOADING}</div></section>`;
  return {
    html,
    wire() {
      const state = { search: "", page: 1 };
      const count = document.querySelector("#companyCount");
      const load = liveList(document.querySelector("#companyTable"), {
        fetcher: (signal) => api.companies({ search: state.search, page: state.page, page_size: CONFIG.pageSize }, { signal }),
        render: (data) => {
          count.textContent = `${fmt(data.count)} شرکت`;
          if (!data.results.length) return '<div class="empty-state">شرکتی با این مشخصات پیدا نشد.</div>';
          const items = data.results.map(mapCompany);
          const rows = items.map((company) => `<tr data-href="company-detail.html?id=${company.id}" tabindex="0"><td>${companyHeading(company)}</td><td>${company.topTechnologies.length ? tags(company.topTechnologies.map((item) => item.name), 3) : MISSING}</td><td>${fmt(company.jobCount)}</td><td>${company.latestJobAt ? formatDate(company.latestJobAt) : MISSING}</td><td><a class="action-link" href="company-detail.html?id=${company.id}">مشاهده شرکت</a></td></tr>`).join("");
          const cards = items.map((company) => `<article class="mobile-job"><div class="mobile-job-head">${companyHeading(company)}<a class="action-link" href="company-detail.html?id=${company.id}">مشاهده</a></div>${company.topTechnologies.length ? tags(company.topTechnologies.map((item) => item.name), 3) : ""}<div class="mobile-job-meta"><span>${fmt(company.jobCount)} آگهی</span><span>${company.latestJobAt ? `آخرین آگهی: ${formatDate(company.latestJobAt)}` : "تاریخ آگهی ثبت نشده"}</span></div></article>`).join("");
          return `<div class="desktop-table table-wrap"><table><thead><tr><th>شرکت</th><th>تکنولوژی‌های پرتکرار</th><th>تعداد آگهی</th><th>آخرین آگهی</th><th></th></tr></thead><tbody>${rows}</tbody></table></div><div class="mobile-cards">${cards}</div>${tableFooter({ count: data.count, page: data.page, pageSize: data.page_size, totalPages: data.total_pages })}`;
        },
        onPage: (pageNumber) => { state.page = pageNumber; load(); },
      });
      document.querySelector("#companySearch").addEventListener("input", debounce((event) => {
        state.search = event.target.value.trim();
        state.page = 1;
        load();
      }, CONFIG.searchDebounceMs));
      load();
    },
  };
}

async function companyDetailPage() {
  const id = urlParams().get("id");
  if (!id || !/^\d+$/.test(id)) return notFoundPage("شرکت پیدا نشد", "شناسه شرکت در آدرس مشخص نشده یا نامعتبر است.", "companies.html", "بازگشت به شرکت‌ها");
  let apiCompany;
  try {
    apiCompany = await api.company(id);
  } catch (error) {
    if (error instanceof ApiError && error.kind === "notfound") return notFoundPage("شرکت پیدا نشد", "این شرکت وجود ندارد.", "companies.html", "بازگشت به شرکت‌ها");
    throw error;
  }
  const company = mapCompany(apiCompany);
  // Summary figures come from the company's newest jobs (largest page the API allows).
  const summary = await settleAll({ jobs: api.companyJobs(company.id, { page_size: CONFIG.aggregatePageSize }) });
  const summaryJobs = summary.jobs.ok ? summary.jobs.value.results.map(mapJob) : [];
  const partial = summary.jobs.ok && summary.jobs.value.count > summaryJobs.length;
  const techCounts = countBy(summaryJobs.flatMap((job) => job.tech.map((item) => ({ item }))), (entry) => entry.item);
  const latestDate = company.latestJobAt ? formatDate(company.latestJobAt) : null;

  const html = `${pageHeader("پروفایل شرکت", esc(company.name), "نمایی از مهارت‌ها و آگهی‌های گردآوری‌شده این شرکت")}
    <section class="card detail-hero"><div class="company-heading"><span class="avatar">${esc(company.name.slice(0, 1))}</span><div><h1>${esc(company.name)}</h1>${company.category ? `<p>${esc(company.category)}</p>` : ""}</div></div><div class="meta-list"><span>${fmt(company.jobCount)} آگهی جمع‌آوری‌شده</span><span>وب‌سایت: ${company.site ? `<a class="action-link" href="${esc(company.site)}" target="_blank" rel="noopener noreferrer">${esc(company.site)}</a>` : "در دسترس نیست"}</span><span>توضیحات: ${company.description ? "ثبت شده" : "ثبت نشده"}</span></div></section>
    <section class="metrics" style="margin-top:18px">
      ${metricCard("آگهی‌های جمع‌آوری‌شده", fmt(company.jobCount), "در پایگاه داده", icons.briefcase)}
      ${metricCard("مهارت‌های پرتکرار", summary.jobs.ok ? fmt(techCounts.length) : MISSING, summary.jobs.ok ? (partial ? `در ${fmt(summaryJobs.length)} آگهی اخیر` : "در آگهی‌های این شرکت") : "دریافت نشد", icons.code)}
      ${metricCard("آخرین آگهی", latestDate || MISSING, latestDate ? "بر اساس تاریخ انتشار همه آگهی‌ها" : "آگهی‌ای با تاریخ انتشار ثبت نشده", icons.trend)}
      ${metricCard("دسته‌بندی", company.category ? esc(company.category) : "ناموجود", company.category ? "حوزه فعالیت" : "برای این شرکت ثبت نشده است", icons.building)}
    </section>
    <section class="grid-2"><article class="card"><div class="card-header"><h2>تکنولوژی‌های متداول</h2></div><div class="card-body">${summary.jobs.ok ? (techCounts.length ? `<div class="tags">${techCounts.slice(0, 10).map((item) => `<a class="tag" href="technology-detail.html?name=${encodeURIComponent(item.label)}">${esc(item.label)}</a>`).join("")}</div>` : '<div class="empty-state">تکنولوژی‌ای شناسایی نشده است.</div>') : sectionError(summary.jobs.error)}</div></article><article class="card"><div class="card-header"><h2>اطلاعات شرکت</h2></div><div class="card-body">${company.description ? descriptionHtml(company.description) : '<div class="muted-block">توضیحات این شرکت در پایگاه داده ثبت نشده است.</div>'}</div></article></section>
    <section class="card table-card"><div class="card-header"><div><h2>آگهی‌های شرکت</h2><small id="companyJobCount"></small></div><div class="field"><label class="sr-only" for="companyJobTech">فیلتر تکنولوژی</label><select class="control" id="companyJobTech"><option value="">همه تکنولوژی‌ها</option>${selectOptions(techCounts.map((item) => item.label), "")}</select></div></div><div id="companyJobs" aria-live="polite">${LOADING}</div></section>`;

  return {
    html,
    wire() {
      const state = { tech: "", page: 1 };
      const count = document.querySelector("#companyJobCount");
      const load = liveList(document.querySelector("#companyJobs"), {
        fetcher: (signal) => api.companyJobs(company.id, { technology: state.tech, page: state.page, page_size: CONFIG.pageSize }, { signal }),
        render: (data) => {
          count.textContent = `${fmt(data.count)} آگهی`;
          return `${jobsTable(data.results.map(mapJob), { full: true })}${tableFooter({ count: data.count, page: data.page, pageSize: data.page_size, totalPages: data.total_pages })}`;
        },
        onPage: (pageNumber) => { state.page = pageNumber; load(); },
      });
      document.querySelector("#companyJobTech").addEventListener("change", (event) => {
        state.tech = event.target.value;
        state.page = 1;
        load();
      });
      load();
    },
  };
}

// ---- shared chrome ---------------------------------------------------------------

function emptyPage(title, text, href, action) {
  return `<section class="card empty-state"><div><h1>${esc(title)}</h1><p>${esc(text)}</p><a class="btn btn-primary" href="${href}">${action}</a></div></section>`;
}

function wireClickableRows(scope = document) {
  scope.querySelectorAll("tr[data-href]").forEach((row) => {
    const navigate = (event) => {
      if (event.target.closest("a")) return;
      location.href = row.dataset.href;
    };
    row.addEventListener("click", navigate);
    row.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") navigate(event);
    });
  });
}

function showToast(message) {
  document.querySelector(".toast")?.remove();
  const toast = document.createElement("div");
  toast.className = "toast";
  toast.setAttribute("role", "status");
  toast.textContent = message;
  document.body.append(toast);
  setTimeout(() => toast.remove(), 2600);
}

function wireShell() {
  document.querySelectorAll("[data-brand-image]").forEach((image) => {
    if (image.complete && !image.naturalWidth) image.remove();
    else image.addEventListener("error", () => image.remove(), { once: true });
  });
  const root = document.documentElement;
  const savedTheme = localStorage.getItem("iran-tech-radar-theme");
  if (savedTheme === "dark") root.dataset.theme = "dark";
  document.querySelectorAll("[data-theme-toggle]").forEach((button) => button.addEventListener("click", () => {
    root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
    localStorage.setItem("iran-tech-radar-theme", root.dataset.theme);
  }));
  const mobileNav = document.querySelector("#mobileNav");
  const menu = document.querySelector("#mobileMenu");
  const setDrawer = (open) => {
    mobileNav.classList.toggle("open", open);
    menu.setAttribute("aria-expanded", String(open));
  };
  menu.addEventListener("click", () => setDrawer(!mobileNav.classList.contains("open")));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") setDrawer(false);
  });
  document.querySelector("#globalSearch").addEventListener("submit", (event) => {
    event.preventDefault();
    const query = document.querySelector("#globalSearchInput").value.trim();
    if (query) location.href = `jobs.html?q=${encodeURIComponent(query)}`;
  });
}

const pages = {
  overview: overviewPage,
  jobs: jobsPage,
  "job-detail": jobDetailPage,
  technologies: technologiesPage,
  "technology-detail": technologyDetailPage,
  companies: companiesPage,
  "company-detail": companyDetailPage,
};

let showingError = false;

async function init() {
  const app = document.querySelector("#app");
  showingError = false;
  app.innerHTML = '<div class="empty-state">در حال آماده‌سازی داشبورد…</div>';
  try {
    const view = await (pages[page] || overviewPage)();
    app.innerHTML = shell(view.html);
    wireShell();
    view.wire?.();
  } catch (error) {
    showingError = true;
    app.innerHTML = shell(`<section class="card empty-state"><div><h1>دریافت اطلاعات ناموفق بود</h1><p>${esc(error?.message || "خطای ناشناخته")}</p><button class="btn btn-primary" type="button" id="retryButton">تلاش دوباره</button></div></section>`);
    wireShell();
    document.querySelector("#retryButton").addEventListener("click", init);
  }
}

// When the connection comes back while the error screen is showing, retry automatically.
window.addEventListener("online", () => { if (showingError) init(); });

const favicon = document.querySelector('link[rel~="icon"]') ?? document.createElement("link");
favicon.rel = "icon";
favicon.type = "image/png";
favicon.href = "./itr-favicon.png";
if (!favicon.isConnected) document.head.append(favicon);

init();

// Central API layer. Every request to the Django backend goes through `request()`.
// Components never call fetch() directly and never see raw API shapes: use the
// mappers at the bottom of this file.

const DEFAULT_BASE_URL = "http://127.0.0.1:8000/api/";
const TIMEOUT_MS = 15000;
const CACHE_TTL_MS = 30000;

// Set VITE_API_BASE_URL (see .env.example) to point at another backend.
export const API_BASE_URL = (import.meta.env?.VITE_API_BASE_URL || DEFAULT_BASE_URL).replace(/\/?$/, "/");

export class ApiError extends Error {
  // kind: "network" | "offline" | "timeout" | "http" | "notfound" | "json" | "shape"
  constructor(message, kind, status = 0) {
    super(message);
    this.name = "ApiError";
    this.kind = kind;
    this.status = status;
  }
}

const cache = new Map(); // url -> { time, data }
const inflight = new Map(); // url -> Promise (shared by identical concurrent requests)

function buildUrl(path, params) {
  const url = new URL(path, API_BASE_URL);
  Object.entries(params || {}).forEach(([key, value]) => {
    if (value !== undefined && value !== null && String(value).trim() !== "") url.searchParams.set(key, String(value).trim());
  });
  return url.toString();
}

async function errorFromResponse(response) {
  let apiMessage = "";
  try {
    apiMessage = (await response.json())?.error?.message || "";
  } catch {
    /* body is not JSON; fall through to the generic message */
  }
  if (response.status === 404) return new ApiError("موردی که دنبال آن هستید پیدا نشد.", "notfound", 404);
  if (response.status === 400) return new ApiError("پارامترهای درخواست نامعتبر است.", "http", 400);
  if (response.status === 429) return new ApiError("تعداد درخواست‌ها زیاد است. کمی بعد دوباره تلاش کنید.", "http", 429);
  if (response.status >= 500) return new ApiError(`سرور با خطا روبه‌رو شد (${response.status}). کمی بعد دوباره تلاش کنید.`, "http", response.status);
  return new ApiError(apiMessage || `خطای دریافت اطلاعات (${response.status})`, "http", response.status);
}

function timeoutSignal(ms) {
  if (AbortSignal.timeout) return AbortSignal.timeout(ms);
  const controller = new AbortController();
  setTimeout(() => controller.abort(new DOMException("timeout", "TimeoutError")), ms);
  return controller.signal;
}

function anySignal(signals) {
  if (AbortSignal.any) return AbortSignal.any(signals);
  const controller = new AbortController();
  signals.forEach((item) => {
    if (item.aborted) controller.abort(item.reason);
    else item.addEventListener("abort", () => controller.abort(item.reason), { once: true });
  });
  return controller.signal;
}

async function fetchJson(url, signal) {
  const timeout = timeoutSignal(TIMEOUT_MS);
  const combined = signal ? anySignal([signal, timeout]) : timeout;
  let response;
  try {
    response = await fetch(url, { headers: { Accept: "application/json" }, signal: combined });
  } catch (error) {
    if (signal?.aborted) throw error; // cancelled by the caller: not an error to show
    if (error?.name === "TimeoutError") throw new ApiError("پاسخ سرور بیش از حد طول کشید.", "timeout");
    if (typeof navigator !== "undefined" && navigator.onLine === false) throw new ApiError("اتصال اینترنت قطع است.", "offline");
    // A blocked CORS request and a stopped backend look identical to JavaScript, so name both causes.
    const origin = typeof location !== "undefined" ? location.origin : "";
    throw new ApiError(
      `اتصال به سرور برقرار نشد. (۱) بک‌اند باید روی ${API_BASE_URL} در حال اجرا باشد. (۲) آدرس این صفحه (${origin}) باید در CORS_ALLOWED_ORIGINS بک‌اند باشد.`,
      "network",
    );
  }
  if (!response.ok) throw await errorFromResponse(response);
  try {
    return await response.json();
  } catch {
    throw new ApiError("پاسخ سرور ساختار JSON معتبری ندارد.", "json");
  }
}

/**
 * GET `path` relative to the API base.
 * - identical concurrent requests share one network call
 * - successful responses are cached for CACHE_TTL_MS
 * - pass `signal` to make a request cancellable (used while typing in search boxes)
 */
export function request(path, { params, signal } = {}) {
  const url = buildUrl(path, params);
  const hit = cache.get(url);
  if (hit && Date.now() - hit.time < CACHE_TTL_MS) return Promise.resolve(hit.data);
  if (!signal && inflight.has(url)) return inflight.get(url);

  const promise = fetchJson(url, signal).then((data) => {
    cache.set(url, { time: Date.now(), data });
    return data;
  });
  if (!signal) {
    inflight.set(url, promise);
    promise.then(() => inflight.delete(url), () => inflight.delete(url));
  }
  return promise;
}

function expectResults(payload) {
  if (!Array.isArray(payload?.results)) throw new ApiError("ساختار پاسخ سرور غیرمنتظره است.", "shape");
  return payload;
}

const pageOf = (promise) => promise.then(expectResults);

/** UI range key ("all" | "7" | "30") -> API query params. */
export function rangeParams(range) {
  return range && range !== "all" ? { days: Number(range) } : {};
}

export const api = {
  dashboardStats: (range) => request("analytics/dashboard-stats/", { params: rangeParams(range) }),
  technologyDemand: (limit = 10, range) => pageOf(request("analytics/technology-demand/", { params: { limit, ...rangeParams(range) } })),
  jobsByExperience: (limit = 0, range) => pageOf(request("analytics/jobs-by-experience/", { params: { limit, ...rangeParams(range) } })),
  jobsByEmploymentType: (limit = 0, range) => pageOf(request("analytics/jobs-by-employment-type/", { params: { limit, ...rangeParams(range) } })),
  technologyCategories: (range) => pageOf(request("analytics/technology-categories/", { params: rangeParams(range) })),
  technologyTrend: (params) => request("analytics/technology-trend/", { params }).then((payload) => {
    if (!Array.isArray(payload?.results) || !Array.isArray(payload?.periods)) throw new ApiError("ساختار پاسخ سرور غیرمنتظره است.", "shape");
    return payload;
  }),
  categories: () => pageOf(request("categories/")),
  filterOptions: () => request("jobs/filter-options/").then((payload) => {
    if (!Array.isArray(payload?.locations)) throw new ApiError("ساختار پاسخ سرور غیرمنتظره است.", "shape");
    return payload;
  }),

  jobs: (params, opts) => pageOf(request("jobs/", { params, ...opts })),
  job: (id) => request(`jobs/${encodeURIComponent(id)}/`),

  companies: (params, opts) => pageOf(request("companies/", { params, ...opts })),
  company: (id) => request(`companies/${encodeURIComponent(id)}/`),
  companyJobs: (id, params, opts) => pageOf(request(`companies/${encodeURIComponent(id)}/jobs/`, { params, ...opts })),

  technologies: (params, opts) => pageOf(request("technologies/", { params, ...opts })),
  technologyTrendOf: (id, params) => pageOf(request(`technologies/${encodeURIComponent(id)}/trend/`, { params })),
  technologyJobs: (id, params, opts) => pageOf(request(`technologies/${encodeURIComponent(id)}/jobs/`, { params, ...opts })),

  // The UI links technologies by name; the API addresses them by id.
  async technologyByName(name) {
    const page = await this.technologies({ search: name, page_size: 100 });
    const wanted = String(name).toLowerCase();
    return page.results.find((item) => item.name.toLowerCase() === wanted) || null;
  },
};

// ---- formatting ---------------------------------------------------------

const persianDate = new Intl.DateTimeFormat("fa-IR-u-ca-persian", { year: "numeric", month: "2-digit", day: "2-digit", timeZone: "UTC" });
const tehranDay = new Intl.DateTimeFormat("fa-IR-u-ca-persian", { year: "numeric", month: "2-digit", day: "2-digit", timeZone: "Asia/Tehran" });
const tehranTime = new Intl.DateTimeFormat("fa-IR", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Tehran" });

const persianMonth = new Intl.DateTimeFormat("fa-IR-u-ca-persian", { year: "numeric", month: "long", timeZone: "UTC" });

/** Label of a trend period start date ("2026-10-01") for the given interval. */
export function formatPeriod(iso, interval = "month") {
  const date = iso ? new Date(`${iso}T00:00:00Z`) : null;
  if (!date || Number.isNaN(date.getTime())) return MISSING;
  return interval === "month" ? persianMonth.format(date) : persianDate.format(date);
}

export const MISSING = "—";

export function formatNumber(value) {
  return Number(value || 0).toLocaleString("fa-IR");
}

export function formatDate(iso) {
  const date = iso ? new Date(iso) : null;
  return date && !Number.isNaN(date.getTime()) ? persianDate.format(date) : MISSING;
}

/** A real instant (e.g. last collection) shown in Tehran time. */
export function formatDateTime(iso) {
  const date = iso ? new Date(iso) : null;
  return date && !Number.isNaN(date.getTime()) ? `${tehranDay.format(date)}، ساعت ${tehranTime.format(date)}` : MISSING;
}

/** Only http(s) links are ever rendered as hrefs (blocks javascript: URLs). */
export function safeUrl(value) {
  try {
    const url = new URL(String(value || ""));
    return url.protocol === "http:" || url.protocol === "https:" ? url.href : "";
  } catch {
    return "";
  }
}

// ---- mappers: API shapes -> the view models the components use -----------

const text = (value) => (typeof value === "string" && value.trim() ? value.trim() : MISSING);

export function mapJob(job) {
  return {
    id: job.id,
    title: text(job.title),
    company: job.company?.name || MISSING,
    companyId: job.company?.id ?? null,
    tech: Array.isArray(job.technologies) ? job.technologies : [],
    location: text(job.location),
    level: text(job.experience_level),
    type: text(job.employment_type),
    date: formatDate(job.published_at),
    source: text(job.source),
    sourceUrl: safeUrl(job.source_url),
    category: job.category || "",
    description: typeof job.description === "string" ? job.description : "",
  };
}

export function mapCompany(company) {
  return {
    id: company.id,
    name: text(company.name),
    category: company.category || "",
    description: company.description || "",
    site: safeUrl(company.site),
    jobCount: company.job_count ?? 0,
    latestJobAt: company.latest_job_at || null,
    topTechnologies: Array.isArray(company.top_technologies) ? company.top_technologies : [],
  };
}

export function mapTechnology(technology) {
  return { id: technology.id ?? null, name: technology.name, count: technology.job_count ?? 0, category: technology.category || "", categoryKey: technology.category_key || "" };
}

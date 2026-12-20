const escapeHtml = (value) => String(value).replace(/[&<>"']/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" })[character]);

export function barChart(items, options = {}) {
  if (!items.length) return '<div class="empty-state">داده‌ای برای نمایش وجود ندارد.</div>';
  const max = Math.max(...items.map((item) => item.count), 1);
  return `<div class="bar-chart" role="img" aria-label="${escapeHtml(options.label || "نمودار میله‌ای")}">
    ${items.map((item, index) => `
      <a class="bar-row" href="technology-detail.html?name=${encodeURIComponent(item.name)}" aria-label="${escapeHtml(item.name)}: ${item.count} آگهی">
        <span class="bar-name latin" dir="ltr">${escapeHtml(item.name)}</span>
        <span class="bar-track"><span class="bar-fill ${index === 0 ? "accent" : ""}" style="--bar-size:${(item.count / max) * 100}%"></span></span>
        <strong class="bar-value">${item.count.toLocaleString("fa-IR")}</strong>
      </a>`).join("")}
  </div>`;
}

export function distributionChart(items, label) {
  if (!items.length) return '<div class="empty-state">داده‌ای برای نمایش وجود ندارد.</div>';
  const total = items.reduce((sum, item) => sum + item.value, 0) || 1;
  return `<div class="distribution" aria-label="${escapeHtml(label)}">
    ${items.map((item, index) => `
      <div class="distribution-row">
        <div class="distribution-label"><span><i class="legend-dot dot-${(index % 3) + 1}"></i>${escapeHtml(item.label)}</span><strong>${item.value.toLocaleString("fa-IR")}</strong></div>
        <div class="mini-track"><span class="mini-fill fill-${(index % 3) + 1}" style="--bar-size:${(item.value / total) * 100}%"></span></div>
      </div>`).join("")}
  </div>`;
}

const SERIES_COLORS = ["var(--primary, #2563eb)", "var(--teal, #0f9d8a)", "#7c3aed", "#d97706", "#dc2626", "#0891b2", "#65a30d", "#c026d3"];

/**
 * Multi-series line chart on a shared period axis.
 * series: [{ name, counts: number[] }]; labels: string[] (one per period).
 */
export function lineChart(labels, series, options = {}) {
  if (!labels.length || !series.length) return '<div class="empty-state">داده‌ای برای نمایش وجود ندارد.</div>';
  const width = 960, height = 300, left = 52, right = 48, top = 18, bottom = 44; // right/left leave room for the first/last axis label
  const max = Math.max(...series.flatMap((item) => item.counts), 1);
  const x = (index) => (labels.length === 1 ? (left + width - right) / 2 : left + (index * (width - left - right)) / (labels.length - 1));
  const y = (value) => top + (1 - value / max) * (height - top - bottom);
  const ticks = [0, 0.5, 1].map((fraction) => Math.round(max * fraction));
  const step = Math.max(1, Math.ceil(labels.length / 6));
  const grid = ticks.map((tick) => `<line x1="${left}" x2="${width - right}" y1="${y(tick)}" y2="${y(tick)}" class="chart-grid" /><text x="${left - 8}" y="${y(tick) + 4}" class="chart-tick" text-anchor="end">${tick.toLocaleString("fa-IR")}</text>`).join("");
  const xLabels = labels.map((label, index) => (index % step === 0 ? `<text x="${x(index)}" y="${height - 14}" class="chart-tick" text-anchor="middle">${escapeHtml(label)}</text>` : "")).join("");
  const lines = series.map((item, index) => {
    const color = SERIES_COLORS[index % SERIES_COLORS.length];
    const points = item.counts.map((value, position) => `${x(position)},${y(value)}`).join(" ");
    const dots = item.counts.map((value, position) => `<circle cx="${x(position)}" cy="${y(value)}" r="3.5" fill="${color}"><title>${escapeHtml(item.name)}: ${value.toLocaleString("fa-IR")}</title></circle>`).join("");
    return `<polyline points="${points}" fill="none" stroke="${color}" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round" />${dots}`;
  }).join("");
  const legend = series.map((item, index) => `<span class="legend-item"><i class="legend-dot" style="background:${SERIES_COLORS[index % SERIES_COLORS.length]}"></i><span class="latin" dir="ltr">${escapeHtml(item.name)}</span><b>${(item.total ?? item.counts.reduce((sum, value) => sum + value, 0)).toLocaleString("fa-IR")}</b></span>`).join("");
  return `<div class="line-chart" role="img" aria-label="${escapeHtml(options.label || "نمودار روند")}">
    <svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="xMidYMid meet" direction="ltr">${grid}${xLabels}${lines}</svg>
    <div class="chart-legend">${legend}</div>
  </div>`;
}

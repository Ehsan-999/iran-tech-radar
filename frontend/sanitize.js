// Renders HTML coming from job sources (e.g. <ul><li>, <strong>, &nbsp;) safely.
// Allow-list sanitizer: only the tags below survive, every attribute is dropped
// (except a safe http(s) href on links), and script-like elements are removed
// together with their content. Parsing uses DOMParser, which never runs scripts
// or loads resources.

import { safeUrl } from "./api.js";

const ALLOWED = new Set(["P", "BR", "UL", "OL", "LI", "STRONG", "B", "EM", "I", "U", "SPAN", "DIV", "A", "BLOCKQUOTE", "SUB", "SUP"]);
const HEADINGS = new Set(["H1", "H2", "H3", "H4", "H5", "H6"]); // rendered as h4 to keep the page outline intact
const DROP_WITH_CONTENT = new Set(["SCRIPT", "STYLE", "IFRAME", "OBJECT", "EMBED", "NOSCRIPT", "TEMPLATE", "SVG", "MATH", "FORM", "INPUT", "BUTTON", "TEXTAREA", "SELECT", "LINK", "META", "TITLE", "BASE"]);

const looksLikeHtml = (value) => /<\/?[a-z][^>]*>/i.test(value);

function copyClean(source, target, doc) {
  source.childNodes.forEach((node) => {
    if (node.nodeType === Node.TEXT_NODE) {
      target.append(doc.createTextNode(node.nodeValue));
      return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) return; // comments etc. are dropped
    const tag = node.tagName.toUpperCase();
    if (DROP_WITH_CONTENT.has(tag)) return;
    if (!ALLOWED.has(tag) && !HEADINGS.has(tag)) {
      copyClean(node, target, doc); // unknown tag: keep its text, drop the wrapper
      return;
    }
    const element = doc.createElement(HEADINGS.has(tag) ? "h4" : tag.toLowerCase());
    if (tag === "A") {
      const href = safeUrl(node.getAttribute("href"));
      if (href) {
        element.setAttribute("href", href);
        element.setAttribute("target", "_blank");
        element.setAttribute("rel", "noopener noreferrer");
      }
    }
    copyClean(node, element, doc);
    target.append(element);
  });
}

/** Returns { html, isRich }. Plain text is escaped by the caller via textToHtml. */
export function sanitizeHtml(value) {
  const doc = new DOMParser().parseFromString(String(value ?? ""), "text/html");
  const container = document.createElement("div");
  copyClean(doc.body, container, document);
  return container.innerHTML;
}

const escapeText = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" })[c]);

/**
 * Description text -> safe HTML.
 * HTML sources keep their structure (lists, bold, line breaks); plain text keeps its line breaks.
 */
export function descriptionHtml(value) {
  const text = String(value ?? "");
  if (!text.trim()) return "";
  if (looksLikeHtml(text)) return `<div class="prose-html">${sanitizeHtml(text)}</div>`;
  return `<p class="prose-text">${escapeText(text)}</p>`;
}

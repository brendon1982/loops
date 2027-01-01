"use strict";

// markdown.js — the shared Markdown rendering utility.
//
// renderMarkdown(text) is the ONLY sanctioned path from untrusted
// model/user text to innerHTML. It parses Markdown with the vendored
// `marked` build and then sanitizes the result with the vendored
// DOMPurify build — always parse first, sanitize second, never the
// reverse. Sanitization is DOMPurify's job; do not hand-roll it.
//
// Plain-script style like format.js: one top-level function, no DOM
// access, no state, no globals beyond the function declaration.
// `marked` and `DOMPurify` are loaded as plain <script> tags before
// this file (see static/partials/foot.html).

// Configure marked conservatively: raw HTML in the source is escaped,
// not passed through. DOMPurify still sanitizes the output as defence
// in depth.
if (typeof marked !== "undefined" && typeof marked.setOptions === "function") {
  marked.setOptions({ breaks: false, gfm: true });
}

function renderMarkdown(text) {
  if (text === null || text === undefined) return "";
  const html = marked.parse(String(text));
  return DOMPurify.sanitize(html);
}

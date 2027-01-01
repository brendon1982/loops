"use strict";

// The shared selector engine of the test harness's fake DOM: one
// matcher for compound selectors, one matcher for comma lists, one for
// descendant combinators ("nav.side-nav button"). Both the document
// (harness-doc.js buildDom) and elements (harness-events.js
// FakeElement.querySelectorAll) route through it, so the supported
// surface and the failure mode are identical everywhere.
//
// Failure mode is deliberate: unsupported syntax THROWS. A selector
// that silently matches nothing would make a test pass vacuously while
// production sees different results — the divergence class the fake
// DOM exists to prevent.

// One compound selector: optional tag, "#id", ".class" parts in any
// order ("div", ".hint", "#main", "button.item-button", "#ok"). Returns
// a matcher or null when the part has no supported content (an
// attribute selector, say — handled by the element-level matcher, not
// here).
function parseCompound(part) {
  let i = 0;
  let tag = null;
  let id = null;
  const classes = [];
  let sawPart = false;
  while (i < part.length) {
    const ch = part[i];
    if (/[a-zA-Z]/.test(ch)) {
      const m = /^[a-zA-Z][a-zA-Z0-9-]*/.exec(part.slice(i));
      if (tag) return undefined;
      tag = m[0];
      i += m[0].length;
    } else if (ch === "#") {
      const m = /^#([a-zA-Z0-9_-]+)/.exec(part.slice(i));
      if (!m || id) return undefined;
      id = m[1];
      i += m[0].length;
    } else if (ch === ".") {
      const m = /^\.([a-zA-Z0-9_-]+)/.exec(part.slice(i));
      if (!m) return undefined;
      classes.push(m[1]);
      i += m[0].length;
    } else {
      return undefined;
    }
    sawPart = true;
  }
  if (!sawPart) return undefined;
  return { tag, id, classes };
}

function compoundMatcher(part) {
  const parsed = parseCompound(part);
  if (!parsed) return null;
  return (node) =>
    (!parsed.tag || node.tagName === parsed.tag.toUpperCase()) &&
    (!parsed.id || node.getAttribute("id") === parsed.id) &&
    parsed.classes.every((c) => node.hasClass(c));
}

// A comma-separated list of compounds, matched against descendants in
// document order (the shape every caller uses).
function matchCommaList(selector, root) {
  const parts = String(selector).split(",").map((s) => s.trim())
    .filter(Boolean);
  if (!parts.length) throw new Error("querySelector: empty selector");
  const matchers = parts.map((part) => {
    const m = compoundMatcher(part);
    if (!m) throw new Error("querySelector does not support: " + part);
    return m;
  });
  const out = [];
  const walk = (node) => {
    for (const child of node.children) {
      if (matchers.some((m) => m(child))) out.push(child);
      walk(child);
    }
  };
  walk(root);
  return out;
}

// Space-separated compounds = descendant combinator: parts must match
// nested elements in order (a nested element may restart the match, so
// "nav nav button" works).
function matchDescendant(selector, root) {
  const parts = String(selector).trim().split(/\s+/).filter(Boolean);
  if (!parts.length) throw new Error("querySelector: empty selector");
  const parsed = parts.map((part) => {
    const p = parseCompound(part);
    if (!p) throw new Error("querySelector does not support: " + part);
    return p;
  });
  const matches = (node, p) =>
    (!p.tag || node.tagName === p.tag.toUpperCase()) &&
    (!p.id || node.getAttribute("id") === p.id) &&
    p.classes.every((c) => node.hasClass(c));
  const out = [];
  // ``depth`` is the index of the next part to match. Each child is
  // checked against that part, and also against the same part again so
  // a nested element can restart the match.
  const walk = (node, depth) => {
    for (const child of node.children) {
      if (matches(child, parsed[depth])) {
        if (depth === parsed.length - 1) out.push(child);
        else walk(child, depth + 1);
      }
      walk(child, depth);
    }
  };
  walk(root, 0);
  return out;
}

// One selector, one result set: single compounds and comma lists go to
// matchCommaList; anything with whitespace goes to the descendant
// matcher (which rejects unsupported compound parts).
function selectAll(selector, root) {
  const sel = String(selector);
  if (sel.includes(",")) return matchCommaList(sel, root);
  if (/\s/.test(sel.trim())) return matchDescendant(sel, root);
  const m = compoundMatcher(sel.trim());
  if (!m) throw new Error("querySelector does not support: " + sel);
  const out = [];
  const walk = (node) => {
    for (const child of node.children) {
      if (m(child)) out.push(child);
      walk(child);
    }
  };
  walk(root);
  return out;
}

// A predicate for ONE compound selector (tag/#id/.class), or null when
// the part is not a supported compound (e.g. an attribute selector).
function compoundPredicate(part) {
  const p = parseCompound(part);
  if (!p) return null;
  return (node) =>
    (!p.tag || node.tagName === p.tag.toUpperCase()) &&
    (!p.id || node.getAttribute("id") === p.id) &&
    p.classes.every((c) => node.hasClass(c));
}

module.exports = { selectAll, compoundPredicate };
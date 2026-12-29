"use strict";

// Selector matching for the DOM shim: a minimal CSS selector engine used
// by ShimElement/ShimDocument querySelector(All). This is a test shim,
// not a browser: the supported subset is deliberately small and every
// selector outside it throws loudly — a silently unsupported selector
// would make tests pass vacuously while production sees different
// results (the divergence class this module exists to prevent).
//
// Supported per compound selector (all parts optional except one):
//   tag | * | #id | .class | [attr] | [attr=value] | [attr="value"]
// e.g. "div", ".chat-row-menu", "button.item-button", "textarea[x]",
//      "tool-bubble[data-tool-call-id]", "#main".
// Comma-separated lists of compounds are supported ("table,tbody,tr").
// Descendant/child combinators, pseudo-classes, and attribute-value
// operators beyond "=" are NOT supported and throw.

class UnsupportedSelectorError extends Error {
  constructor(selector) {
    super("DOM shim selector not supported: " + selector +
      " (supported: tag, *, #id, .class, [attr], [attr=value], comma lists)");
    this.name = "UnsupportedSelectorError";
  }
}

const COMPOUND_RE = /^(\*|[a-zA-Z][\w-]*)?(#[\w-]+)?(\.[\w-]+)?(\[[\w-]+(?:=["'][^"']*["'])?\])?$/;

// Parses one compound selector into parts. Throws on unsupported syntax.
function parseCompound(part) {
  const m = COMPOUND_RE.exec(part);
  if (!m || (!m[1] && !m[2] && !m[3] && !m[4])) {
    throw new UnsupportedSelectorError(part);
  }
  let attrName = null;
  let attrValue;
  if (m[4]) {
    const am = /^\[([\w-]+)(?:=(?:"([^"]*)"|'([^']*)'|([^\]]*)))?\]$/.exec(m[4]);
    if (!am) throw new UnsupportedSelectorError(part);
    attrName = am[1];
    attrValue = am[2] !== undefined ? am[2]
      : am[3] !== undefined ? am[3]
      : am[4] !== undefined ? am[4] : undefined;
  }
  return {
    tag: m[1] && m[1] !== "*" ? m[1].toLowerCase() : null,
    id: m[2] ? m[2].slice(1) : null,
    classes: m[3] ? m[3].slice(1).split(".") : [],
    attrName, attrValue,
  };
}

// Parses a full selector (comma-separated compounds) into a predicate.
function compileSelector(selector) {
  const parts = String(selector).split(",");
  const compounds = parts.map((p) => {
    const trimmed = p.trim();
    if (!trimmed) throw new UnsupportedSelectorError(selector);
    return parseCompound(trimmed);
  });
  return (el) => {
    const local = (el._localName || "").toLowerCase();
    return compounds.some((c) => {
      if (c.tag && c.tag !== local) return false;
      if (c.id && el.getAttribute("id") !== c.id) return false;
      for (const cls of c.classes) {
        if (!el._classList.contains(cls)) return false;
      }
      if (c.attrName) {
        const have = el.getAttribute(c.attrName);
        if (have === null) return false;
        if (c.attrValue !== undefined && have !== c.attrValue) return false;
      }
      return true;
    });
  };
}

module.exports = { UnsupportedSelectorError, compileSelector };
"use strict";

// Minimal HTML parser and escaping helpers of the DOM shim, extracted
// from the dom-shim monolith. dom-shim.js re-exports createShimWindow;
// dom-shim-dom.js requires this module for parseHTML/escapes. The node
// classes the parser builds (ShimText, ShimComment) are required lazily
// from dom-shim-dom.js — in the monolith the class declarations were
// hoisted past their first textual definition, and this seam preserves
// that exactly (by parse time the requiring module has fully loaded).

// ---------------------------------------------------------------------------
// Minimal HTML parser
// ---------------------------------------------------------------------------

// Tokenizes and builds a tree from an HTML string. Handles:
// - Opening/closing tags with attributes
// - Self-closing tags
// - Text content
// - Comments
// - Void elements
// This is intentionally minimal — it only needs to handle the HTML that
// marked.js produces and the HTML that DOMPurify needs to sanitize.

const VOID_ELEMENTS = new Set([
  "area", "base", "br", "col", "embed", "hr", "img", "input",
  "link", "meta", "param", "source", "track", "wbr"
]);

function parseHTML(html, root, doc) {
  const stack = [root];
  let i = 0;
  const len = html.length;

  while (i < len) {
    if (html[i] === "<") {
      // Check for comment
      if (html.startsWith("<!--", i)) {
        const end = html.indexOf("-->", i + 4);
        if (end === -1) {
          // Unclosed comment — treat rest as comment
          const comment = new (_nodes().ShimComment)(html.slice(i + 4));
          comment._ownerDocument = doc;
          stack[stack.length - 1].appendChild(comment);
          i = len;
        } else {
          const comment = new (_nodes().ShimComment)(html.slice(i + 4, end));
          comment._ownerDocument = doc;
          stack[stack.length - 1].appendChild(comment);
          i = end + 3;
        }
        continue;
      }
      // Check for doctype
      if (html.startsWith("<!", i) || html.startsWith("<?", i)) {
        // Skip to >
        const end = html.indexOf(">", i);
        i = end === -1 ? len : end + 1;
        continue;
      }
      // Check for closing tag
      if (html[i + 1] === "/") {
        const end = html.indexOf(">", i);
        if (end === -1) { i = len; continue; }
        const tagName = html.slice(i + 2, end).trim().toLowerCase();
        // Pop stack until we find the matching tag
        for (let j = stack.length - 1; j > 0; j--) {
          if (stack[j]._localName === tagName) {
            stack.length = j;
            break;
          }
        }
        i = end + 1;
        continue;
      }
      // Opening tag
      const tagEnd = findTagEnd(html, i);
      if (tagEnd === -1) { i = len; continue; }
      const tagContent = html.slice(i + 1, tagEnd);
      i = tagEnd + 1;

      // Check for self-closing
      const selfClosing = tagContent.endsWith("/");
      if (selfClosing) {
        tagContent = tagContent.slice(0, -1);
      }

      // Parse tag name and attributes
      const { tagName, attributes } = parseTag(tagContent);
      if (!tagName) continue;

      const el = doc.createElement(tagName);
      for (const [name, value] of attributes) {
        el.setAttribute(name, value);
      }
      stack[stack.length - 1].appendChild(el);

      if (!selfClosing && !VOID_ELEMENTS.has(tagName.toLowerCase())) {
        stack.push(el);
      }
    } else {
      // Text content
      let textEnd = html.indexOf("<", i);
      if (textEnd === -1) textEnd = len;
      const text = html.slice(i, textEnd);
      if (text) {
        const textNode = new (_nodes().ShimText)(unescapeHTML(text));
        textNode._ownerDocument = doc;
        stack[stack.length - 1].appendChild(textNode);
      }
      i = textEnd;
    }
  }
}

function findTagEnd(html, start) {
  // Find the > that ends the tag, but don't stop at > inside quoted attributes
  let i = start + 1;
  let inQuote = null;
  while (i < html.length) {
    const ch = html[i];
    if (inQuote) {
      if (ch === inQuote) inQuote = null;
    } else {
      if (ch === '"' || ch === "'") {
        inQuote = ch;
      } else if (ch === ">") {
        return i;
      }
    }
    i++;
  }
  return -1;
}

function parseTag(content) {
  // Parse "tagname attr1="val1" attr2='val2' attr3=val3"
  const trimmed = content.trim();
  if (!trimmed) return { tagName: null, attributes: [] };

  // Extract tag name
  let nameEnd = 0;
  while (nameEnd < trimmed.length && !/\s/.test(trimmed[nameEnd])) nameEnd++;
  const tagName = trimmed.slice(0, nameEnd);
  if (!tagName) return { tagName: null, attributes: [] };

  // Parse attributes
  const attributes = [];
  let i = nameEnd;
  while (i < trimmed.length) {
    // Skip whitespace
    while (i < trimmed.length && /\s/.test(trimmed[i])) i++;
    if (i >= trimmed.length) break;

    // Attribute name
    let attrNameEnd = i;
    while (attrNameEnd < trimmed.length && !/[\s=]/.test(trimmed[attrNameEnd])) attrNameEnd++;
    const attrName = trimmed.slice(i, attrNameEnd);
    i = attrNameEnd;

    // Skip whitespace
    while (i < trimmed.length && /\s/.test(trimmed[i])) i++;

    // Check for =
    if (i < trimmed.length && trimmed[i] === "=") {
      i++; // skip =
      // Skip whitespace
      while (i < trimmed.length && /\s/.test(trimmed[i])) i++;
      // Parse value
      let value;
      if (i < trimmed.length && (trimmed[i] === '"' || trimmed[i] === "'")) {
        const quote = trimmed[i];
        i++;
        const valueEnd = trimmed.indexOf(quote, i);
        if (valueEnd === -1) {
          value = trimmed.slice(i);
          i = trimmed.length;
        } else {
          value = trimmed.slice(i, valueEnd);
          i = valueEnd + 1;
        }
      } else {
        // Unquoted value
        let valueEnd = i;
        while (valueEnd < trimmed.length && !/\s/.test(trimmed[valueEnd])) valueEnd++;
        value = trimmed.slice(i, valueEnd);
        i = valueEnd;
      }
      attributes.push([attrName, value]);
    } else {
      // Boolean attribute (no value)
      attributes.push([attrName, ""]);
    }
  }

  return { tagName, attributes };
}

function escapeHTML(str) {
  return str
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function unescapeHTML(str) {
  return str
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&amp;/g, "&");
}

function escapeAttr(str) {
  return str.replace(/&/g, "&amp;").replace(/"/g, "&quot;");
}

// Lazy seam for the node classes parseHTML builds (see module header).
function _nodes() { return require("./dom-shim-dom.js"); }

module.exports = { parseHTML, escapeHTML, unescapeHTML, escapeAttr };

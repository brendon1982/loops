"use strict";

// The document half of the test harness: buildDom, FakeResizeObserver,
// and the shared custom-element registry, split out of harness-dom.js
// (element/parser half). harness.js re-exports everything; consumers
// keep requiring harness.js.

// Lazy require: harness-dom needs parseFragment back for its innerHTML
// setter, so the two halves must not form a load-time cycle. Called at
// use time.
function FakeElementRef() { return require("./harness-dom.js").FakeElement; }

// Creates an element for the parser: <option> goes to the option
// subclass (property/attribute value reflection, like a browser's
// HTMLOptionElement); every other tag is a plain FakeElement.
function createElementRef(tag) {
  const dom = require("./harness-dom.js");
  return String(tag).toLowerCase() === "option"
    ? new dom.FakeOption()
    : new dom.FakeElement(tag);
}

// Minimal ResizeObserver stand-in: a real browser fires the observer
// after an observed element's size changes (and once on initial
// observation). The fake DOM ignores CSS, so tests apply layout deltas
// by hand (the watch-pending banner's withBannerLayout wrapper) and
// then fire the observer explicitly — the same hook a production
// browser resize would provide. observe() records the observer on the
// target (target._resizeObserver), which is the seam tests use to fire
// it; nothing fires on a hidden timer.
class FakeResizeObserver {
  constructor(callback) {
    this.callback = callback;
    this.targets = [];
  }
  observe(target) {
    this.targets.push(target);
    // Test seam: the fake element records its observer so a test can
    // fire a resize at the exact moment its hand-applied layout delta
    // lands. Production code never reads this property.
    target._resizeObserver = this;
  }
  unobserve(target) {
    const index = this.targets.indexOf(target);
    if (index !== -1) this.targets.splice(index, 1);
  }
  disconnect() { this.targets = []; }
  // Fire every observed element's callback like the browser would
  // after a layout change (entries carry borderBoxSize, unused here).
  fire() {
    const entries = this.targets.map((target) => ({ target }));
    for (const target of this.targets.slice()) {
      this.callback(entries, this);
    }
  }
}
// Minimal HTML parser: enough for the RalphMan index.html structure
  // (tags, attributes, nesting). Parses `html` into a list of top-level
  // nodes; when `byId` is given, elements with an id are registered in it.
  const voidTags = new Set(["meta", "link", "input", "br", "img", "hr"]);
  // Minimal HTML entity decoding for attribute values and text: the
  // attribute-value pattern only spans double quotes, so values that
  // contain double quotes themselves (e.g. a <stylized-field>
  // options JSON wrapped in single quotes) must escape them as
  // &quot; — the browser decodes on parse, and so does this.
  const decodeEntities = (text) => String(text)
    .replace(/&quot;/g, '"')
    .replace(/&apos;/g, "'")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&amp;/g, "&");
  function parseFragment(html, byId) {
    const roots = [];
    const stack = [null];
    // The attribute value pattern allows newlines so tags whose
    // attributes wrap onto the next line (e.g. multi-line <input> tags in
    // the partials) are matched as a single tag.
    const tagRe = /<\/?([a-zA-Z0-9-]+)((?:\s+[a-zA-Z0-9-]+(?:="[^"]*"|='[^']*')?)*)\s*\/?>|([^<]+)/gs;
    let match;
    while ((match = tagRe.exec(html)) !== null) {
      const [full, tag, attrs, text] = match;
      if (text !== undefined) {
        if (text.trim()) {
          const top = stack[stack.length - 1];
          if (top) top._text += decodeEntities(text.trim());
        }
        continue;
      }
      if (full.startsWith("</")) {
        if (stack.length > 1) stack.pop();
        continue;
      }
      const node = createElementRef(tag);
      if (attrs) {
        // Attribute names may carry underscores (HTML attribute names
        // allow them; the form fields' ids and data-* keys do): the old
        // class-less pattern silently skipped them.
        const attrRe = /([a-zA-Z0-9_-]+)(?:="([^"]*)"|='([^']*)')?/g;
        let a;
        while ((a = attrRe.exec(attrs)) !== null) {
          const name = a[1];
          const value = a[2] === undefined
            ? (a[3] === undefined ? "" : decodeEntities(a[3]))
            : decodeEntities(a[2]);
          if (name === "id") {
            node.attributes.id = value;
            if (byId) byId[value] = node;
          } else if (name === "class") {
            for (const c of value.split(/\s+/)) if (c) node.classList.add(c);
          } else if (name === "hidden") {
            node._hidden = true;
          } else if (name.startsWith("data-")) {
            node.dataset[name.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase())] = value;
          } else {
            node.attributes[name] = value;
          }
        }
      }
      const parent = stack[stack.length - 1];
      if (parent) parent.appendChild(node); else roots.push(node);
      if (!voidTags.has(tag) && !full.endsWith("/>")) stack.push(node);
    }
    return roots;
  }





function buildDom(html) {
  const root = new (FakeElementRef())("root");
  const byId = {};
  // Parse into a throwaway root, then move the top-level nodes onto the
  // real root element (parseFragment only builds the tree).
  for (const node of parseFragment(html, byId)) root.appendChild(node);
  const body = root.find((node) => node.tagName === "BODY");
  const doc = {
    root,
    byId,
    body,
    activeElement: null,
    listeners: {},
    addEventListener(type, handler) {
      (this.listeners[type] = this.listeners[type] || []).push(handler);
    },
    removeEventListener(type, handler) {
      const list = this.listeners[type];
      if (!list) return;
      const index = list.indexOf(handler);
      if (index !== -1) list.splice(index, 1);
    },
    createElement: (tag) => {
      const node = createElementRef(tag);
      node._ownerDocument = doc;
      return node;
    },
    // Text nodes are FakeElements with a "#text" tag and no children, so
    // they participate in textContent concatenation like real text nodes.
    createTextNode: (text) => {
      const node = new (FakeElementRef())("#text");
      node._text = String(text);
      node._ownerDocument = doc;
      return node;
    },
    // Minimal DocumentFragment: a detached container whose children are
    // moved (not copied) into the DOM on insertBefore, like a real
    // browser. The chat window's prepend path builds chunks in one.
    createDocumentFragment: () => {
      const node = new (FakeElementRef())("#fragment");
      node._ownerDocument = doc;
      return node;
    },
    getElementById: (id) => byId[id] || null,
    // Minimal custom element registry: `define` records the class and
    // `upgrade` instantiates it for a tag in the document, so tests can
    // boot the real <confirm-dialog> element without a browser. The
    // registry is shared across contexts (like the real one per window),
    // so a class defined by one loaded confirm.js upgrades elements in
    // every test's fake DOM.
    customElements: sharedCustomElements(),
    querySelectorAll: (selector) => {
      // Supports simple descendant selectors like "nav.side-nav button"
      // or a bare custom-element tag like "confirm-dialog": each part is
      // "tag", "tag.class" or ".class"; parts must match nested elements
      // in order.
      const parts = selector.trim().split(/\s+/).map((part) => {
        const m = /^([a-zA-Z][a-zA-Z0-9-]*)?(?:\.([a-zA-Z0-9_-]+))?$/.exec(part);
        if (!m || (!m[1] && !m[2])) {
          throw new Error("buildDom.querySelectorAll does not support: " + part);
        }
        return {
          tag: m[1] ? m[1].toUpperCase() : null,
          cls: m[2] || null,
        };
      });
      const matches = (node, part) =>
        (!part.tag || node.tagName === part.tag) &&
        (!part.cls || node.hasClass(part.cls));
      const out = [];
      // ``depth`` is the index of the next part to match. Each child is
      // checked against that part, and also against the same part again
      // so a nested element can restart the match (e.g. "nav nav button").
      const walk = (node, depth) => {
        for (const child of node.children) {
          if (matches(child, parts[depth])) {
            if (depth === parts.length - 1) out.push(child);
            else walk(child, depth + 1);
          }
          walk(child, depth);
        }
      };
      walk(root, 0);
      return out;
    },
    // Supports bare tag selectors (e.g. "confirm-dialog"); class and
    // compound selectors are not needed by the app.
    querySelector: (selector) => doc.querySelectorAll(selector)[0] || null,
  };
  // Track which document each element belongs to so focus() can update
  // doc.activeElement (needed to test focus traps).
  const link = (node) => {
    node._ownerDocument = doc;
    for (const child of node.children) link(child);
  };
  link(root);
  // Upgrade custom elements present in the markup (e.g. <confirm-dialog>).
  // appendChild/insertBefore already upgrade on insert (see
  // FakeElement._upgradeOnInsert), but the swap must also update the
  // byId map, which the parent does not know about. Walk the tree and
  // fix up any stale byId entries afterwards.
  const upgrade = (node) => {
    for (const child of [...node.children]) {
      upgrade(child);
      if (doc.customElements) {
        const swapped = doc.customElements.upgrade(child);
        if (swapped && swapped !== child) {
          const i = node._children.indexOf(child);
          if (i !== -1) node._children[i] = swapped;
          swapped.parentNode = node;
          const id = swapped.attributes && swapped.attributes.id;
          if (id && byId[id] === child) byId[id] = swapped;
        }
      }
    }
  };
  upgrade(root);
  return doc;
}

// The custom element registry shared by every fake document (see
// loadClientModules). Defined lazily so harness.js stays standalone.
let _sharedCustomElements = null;
function sharedCustomElements() {
  if (!_sharedCustomElements) {
    _sharedCustomElements = {
      _registry: {},
      define(name, ctor) { this._registry[name] = ctor; },
      get(name) { return this._registry[name] || undefined; },
      upgrade(node) {
        const ctor = this._registry[node.tagName.toLowerCase()];
        // The registry is process-global while each test defines its class
        // in a fresh vm context, so a node may already be an instance of a
        // PREVIOUS test's class for the same tag. `instanceof` alone
        // cannot tell that apart from an up-to-date upgrade, because both
        // are instance checks against a class that was never registered
        // under this tag in the current context. `upgradeWith` stamps the
        // constructed instance with `_upgradedTo`; a node whose recorded
        // class differs from the registry's current one is stale and
        // must be re-upgraded, while a node already upgraded to exactly
        // this class is left alone (re-upgrading would swap node identity
        // on every insert and break keyed-render identity assertions).
        if (!ctor) return node;
        if (node._upgradedTo === ctor) return node;
        if (!(node instanceof ctor) && node.upgradeWith) {
          return node.upgradeWith(ctor);
        }
        return node;
      },
    };
  }
  return _sharedCustomElements;
}

module.exports = { buildDom, sharedCustomElements, FakeResizeObserver, parseFragment };

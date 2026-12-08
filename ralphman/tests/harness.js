"use strict";

// A tiny behavior-driven test harness with a rich DSL.
//
// Usage:
//   const { describe, it, expect, run } = require("./harness.js");
//   describe("something", () => { it("does a thing", async () => { ... }); });
//   run();  // exits with code 1 if any test fails
//
// The harness also provides a fake DOM (buildDom) and a fake fetch
// (installFetch) so UI modules can be exercised end-to-end without a
// browser.

const assert = require("assert");

// ---------------------------------------------------------------- registry

const suites = [];
let currentSuite = null;

function describe(name, fn) {
  const suite = { name, tests: [], before: [], beforeEach: [], afterEach: [], after: [] };
  suites.push(suite);
  const previous = currentSuite;
  currentSuite = suite;
  fn();
  currentSuite = previous;
}

function it(name, fn) {
  if (!currentSuite) throw new Error("it() must be called inside describe()");
  currentSuite.tests.push({ name, fn });
}

function before(fn) { currentSuite.before.push(fn); }
function beforeEach(fn) { currentSuite.beforeEach.push(fn); }
function afterEach(fn) { currentSuite.afterEach.push(fn); }
function after(fn) { currentSuite.after.push(fn); }

// ----------------------------------------------------------------- expect

function expect(actual) {
  return {
    toBe(expected) {
      assert.strictEqual(actual, expected);
    },
    toEqual(expected) {
      assert.deepStrictEqual(actual, expected);
    },
    toBeTruthy() {
      assert.ok(actual, "expected value to be truthy, got " + String(actual));
    },
    toBeFalsy() {
      assert.ok(!actual, "expected value to be falsy, got " + String(actual));
    },
    toBeUndefined() {
      assert.strictEqual(actual, undefined,
        "expected value to be undefined, got " + String(actual));
    },
    toContain(item) {
      if (typeof actual === "string") {
        assert.ok(actual.includes(item),
          "expected " + JSON.stringify(actual) + " to contain " + JSON.stringify(item));
      } else {
        assert.ok(actual.includes(item),
          "expected array to contain " + JSON.stringify(item));
      }
    },
    toHaveLength(n) {
      assert.strictEqual(actual.length, n,
        "expected length " + n + ", got " + actual.length);
    },
    toThrow(matcher) {
      assert.strictEqual(typeof actual, "function", "toThrow expects a function");
      let threw = false;
      let error = null;
      try { actual(); } catch (err) { threw = true; error = err; }
      assert.ok(threw, "expected function to throw");
      if (matcher instanceof RegExp) {
        assert.ok(matcher.test(error.message),
          "expected error message " + JSON.stringify(error.message) +
          " to match " + matcher);
      }
      if (typeof matcher === "string") {
        assert.ok(error.message.includes(matcher),
          "expected error message to contain " + JSON.stringify(matcher));
      }
    },
    async toRejectWith(matcher) {
      let threw = false;
      let error = null;
      try { await actual; } catch (err) { threw = true; error = err; }
      assert.ok(threw, "expected promise to reject");
      if (matcher instanceof RegExp) {
        assert.ok(matcher.test(error.message),
          "expected rejection " + JSON.stringify(error.message) + " to match " + matcher);
      }
      if (typeof matcher === "string") {
        assert.ok(error.message.includes(matcher),
          "expected rejection to contain " + JSON.stringify(matcher));
      }
    },
  };
}

// -------------------------------------------------------------- fake DOM

class FakeClassList {
  constructor(node) { this.node = node; this.set = new Set(); }
  add(...names) { for (const n of names) this.set.add(n); }
  remove(...names) { for (const n of names) this.set.delete(n); }
  toggle(name, force) {
    const on = force === undefined ? !this.set.has(name) : Boolean(force);
    if (on) this.set.add(name); else this.set.delete(name);
    return on;
  }
  contains(name) { return this.set.has(name); }
}

class FakeElement {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.parentNode = null;
    this.attributes = {};
    this.dataset = {};
    this.listeners = {};
    this._text = "";
    this._value = "";
    this.scrollTop = 0;
    this.scrollHeight = 0;
    this.clientHeight = 0;
    // Pixels of vertical content each direct child adds to scrollHeight
    // when appended (a stand-in for real layout). Tests can override it
    // to simulate tall messages.
    this._childHeight = 0;
    this.disabled = false;
    this._hidden = false;
    this.focused = false;
    this.classList = new FakeClassList(this);
  }
  focus() {
    this.focused = true;
    if (this._ownerDocument) this._ownerDocument.activeElement = this;
  }
  blur() {
    this.focused = false;
    if (this._ownerDocument && this._ownerDocument.activeElement === this) {
      this._ownerDocument.activeElement = null;
    }
  }
  get className() { return Array.from(this.classList.set).join(" "); }
  set className(value) {
    this.classList.set.clear();
    for (const c of String(value).split(/\s+/)) if (c) this.classList.set.add(c);
  }
  get textContent() {
    if (this.children.length === 0) return this._text;
    return this.children.map((c) => c.textContent).join("");
  }
  set textContent(value) {
    const text = String(value);
    // Appending text to existing content grows scrollHeight by the
    // appended text's height (one line per "\n"), mirroring a real
    // browser. Setting text on an element with no children (or replacing
    // content wholesale) does not change scrollHeight.
    if (this.children.length === 0 && this._text !== "" && text.startsWith(this._text)) {
      const added = text.slice(this._text);
      const lines = added.split("\n").length - 1;
      this.scrollHeight += Math.max(0, lines) * this._childHeight;
    }
    this._text = text;
    this.children = [];
  }
  get innerHTML() { return this._html || ""; }
  set innerHTML(value) {
    this._html = value;
    if (value === "") { this.children = []; this._text = ""; }
  }
  get hidden() { return this._hidden; }
  set hidden(v) { this._hidden = Boolean(v); }
  toggleAttribute(name, force) {
    if (name === "hidden") {
      const on = force === undefined ? !this._hidden : Boolean(force);
      this._hidden = on;
      return on;
    }
    throw new Error("FakeElement.toggleAttribute does not support: " + name);
  }
  get value() { return this._value; }
  set value(v) { this._value = String(v); }
  appendChild(child) {
    child.parentNode = this;
    this.children.push(child);
    // Appending a child grows scrollHeight by the child's height, like a
    // real browser's layout. scrollHeight is a plain field so tests can
    // still override it directly.
    this.scrollHeight += this._childHeight;
    return child;
  }
  insertBefore(child, reference) {
    child.parentNode = this;
    const index = reference ? this.children.indexOf(reference) : -1;
    if (index === -1) this.children.push(child);
    else this.children.splice(index, 0, child);
    this.scrollHeight += this._childHeight;
    return child;
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) {
    return Object.prototype.hasOwnProperty.call(this.attributes, name)
      ? this.attributes[name] : null;
  }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener(type, handler) {
    (this.listeners[type] = this.listeners[type] || []).push(handler);
  }
  // Fires a keydown event that bubbles from this element up through its
  // ancestors and finally the document (like a real browser). Used by tests
  // to simulate keyboard input (e.g. Escape on the confirm modal).
  keydown(key, options) {
    const event = { key, target: this };
    event.shiftKey = Boolean(options && options.shiftKey);
    event.defaultPrevented = false;
    event.preventDefault = () => { event.defaultPrevented = true; };
    event.stopPropagation = () => { event._stopped = true; };
    let node = this;
    while (node) {
      for (const handler of node.listeners.keydown || []) handler(event);
      if (event._stopped) break;
      node = node.parentNode;
    }
    if (!event._stopped && this._ownerDocument) {
      for (const handler of this._ownerDocument.listeners.keydown || []) handler(event);
    }
    return event;
  }
  click() {
    // Real DOM clicks bubble: fire the element's own handlers first, then
    // walk up to ancestors (stoppable via stopPropagation). The event
    // object is shared so handlers see the same target/stopPropagation.
    const event = { target: this };
    event.stopPropagation = () => { event._stopped = true; };
    let node = this;
    while (node) {
      for (const handler of node.listeners.click || []) handler(event);
      if (event._stopped) break;
      node = node.parentNode;
    }
  }
  // -- test helpers ------------------------------------------------------
  // Minimal selector support for focus-trap style queries: comma-separated
  // simple selectors ("tag", ".class", "[attr]"), matched against the
  // element's descendants in document order.
  querySelectorAll(selector) {
    const parts = selector.split(",").map((s) => s.trim()).filter(Boolean);
    const matches = (node) => parts.some((part) => {
      if (part.startsWith("[")) {
        const name = /^\[([a-zA-Z0-9-]+)\]$/.exec(part);
        return name ? node.getAttribute(name[1]) !== null : false;
      }
      const m = /^([a-zA-Z]+)?(?:\.([a-zA-Z0-9_-]+))?$/.exec(part);
      if (!m) throw new Error("FakeElement.querySelectorAll does not support: " + part);
      return (!m[1] || node.tagName === m[1].toUpperCase()) &&
             (!m[2] || node.hasClass(m[2]));
    });
    const out = [];
    const walk = (node) => {
      for (const child of node.children) {
        if (matches(child)) out.push(child);
        walk(child);
      }
    };
    walk(this);
    return out;
  }
  find(predicate) {
    if (predicate(this)) return this;
    for (const child of this.children) {
      const found = child.find(predicate);
      if (found) return found;
    }
    return null;
  }
  findAll(predicate) {
    const out = [];
    const walk = (node) => {
      if (predicate(node)) out.push(node);
      for (const child of node.children) walk(child);
    };
    walk(this);
    return out;
  }
  text() { return this.textContent; }
  hasClass(name) { return this.classList.contains(name); }
}

function buildDom(html) {
  // Minimal HTML parser: enough for the RalphMan index.html structure
  // (tags, attributes, nesting).
  const root = new FakeElement("root");
  const byId = {};
  const stack = [root];
  const voidTags = new Set(["meta", "link", "input", "br", "img", "hr"]);
  const tagRe = /<\/?([a-zA-Z0-9]+)((?:\s+[a-zA-Z0-9-]+(?:="[^"]*")?)*)\s*\/?>|([^<]+)/g;
  let match;
  while ((match = tagRe.exec(html)) !== null) {
    const [full, tag, attrs, text] = match;
    if (text !== undefined) {
      if (text.trim()) stack[stack.length - 1]._text += text.trim();
      continue;
    }
    if (full.startsWith("</")) {
      if (stack.length > 1) stack.pop();
      continue;
    }
    const node = new FakeElement(tag);
    if (attrs) {
      const attrRe = /([a-zA-Z0-9-]+)(?:="([^"]*)")?/g;
      let a;
      while ((a = attrRe.exec(attrs)) !== null) {
        const name = a[1];
        const value = a[2] === undefined ? "" : a[2];
        if (name === "id") {
          node.attributes.id = value;
          byId[value] = node;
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
    stack[stack.length - 1].appendChild(node);
    if (!voidTags.has(tag) && !full.endsWith("/>")) stack.push(node);
  }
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
    createElement: (tag) => new FakeElement(tag),
    getElementById: (id) => byId[id] || null,
    querySelectorAll: (selector) => {
      // Supports simple descendant selectors like "nav.side-nav button":
      // each part is "tag" or "tag.class" or ".class"; parts must match
      // nested elements in order.
      const parts = selector.trim().split(/\s+/).map((part) => {
        const m = /^([a-zA-Z]+)?(?:\.([a-zA-Z0-9_-]+))?$/.exec(part);
        if (!m) throw new Error("buildDom.querySelectorAll does not support: " + part);
        return {
          tag: m[1] ? m[1].toUpperCase() : null,
          cls: m[2] || null,
        };
      });
      const matches = (node, part) =>
        (!part.tag || node.tagName === part.tag) &&
        (!part.cls || node.hasClass(part.cls));
      const out = [];
      const walk = (node, depth) => {
        if (depth === parts.length - 1) {
          if (matches(node, parts[depth])) out.push(node);
        }
        for (const child of node.children) {
          if (depth === parts.length - 1) {
            walk(child, 0);
          } else {
            if (matches(child, parts[depth])) walk(child, depth + 1);
            walk(child, depth);
          }
        }
      };
      walk(root, 0);
      return out;
    },
  };
  // Track which document each element belongs to so focus() can update
  // doc.activeElement (needed to test focus traps).
  const link = (node) => {
    node._ownerDocument = doc;
    for (const child of node.children) link(child);
  };
  link(root);
  return doc;
}

// ------------------------------------------------------------ fake fetch

function installFetch(routes) {
  // routes: array of { method, url (string or RegExp), status?, body }
  const calls = [];
  const original = globalThis.fetch;
  globalThis.fetch = async function (url, options) {
    const method = (options && options.method) || "GET";
    calls.push({ method, url, options });
    for (const route of routes) {
      if (route.method && route.method !== method) continue;
      const urlMatches = route.url instanceof RegExp
        ? route.url.test(url)
        : url === route.url;
      if (!urlMatches) continue;
      const status = route.status || 200;
      const body = typeof route.body === "function" ? route.body(url) : route.body;
      return {
        ok: status >= 200 && status < 300,
        status,
        json: async () => body,
      };
    }
    return { ok: false, status: 404, json: async () => ({ error: "Not found: " + url }) };
  };
  return {
    calls,
    restore() { globalThis.fetch = original; },
  };
}

// ---------------------------------------------------------------- runner

async function run() {
  let passed = 0;
  let failed = 0;
  for (const suite of suites) {
    console.log("\n" + suite.name);
    for (const hook of suite.before) await hook();
    for (const test of suite.tests) {
      try {
        for (const hook of suite.beforeEach) await hook();
        await test.fn();
        for (const hook of suite.afterEach) await hook();
        passed++;
        console.log("  \u2713 " + test.name);
      } catch (err) {
        failed++;
        console.log("  \u2717 " + test.name);
        console.log("      " + (err && err.message ? err.message : err));
        try { for (const hook of suite.afterEach) await hook(); } catch (_) { /* ignore */ }
      }
    }
    for (const hook of suite.after) await hook();
  }
  console.log("\n" + passed + " passed, " + failed + " failed");
  process.exit(failed > 0 ? 1 : 0);
}

// Let pending microtasks (e.g. async click handlers) settle.
function flush() {
  return new Promise((resolve) => setImmediate(resolve));
}

module.exports = {
  describe, it, before, beforeEach, afterEach, after,
  expect, buildDom, installFetch, run, flush, FakeElement,
};

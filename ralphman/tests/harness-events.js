"use strict";

// FakeElement query/event helpers, split out of harness-dom.js and
// attached to FakeElement.prototype below. Both halves form one class;
// the split is purely by area. Consumers keep requiring harness-dom.js,
// which pulls this in for its side effect.

const { FakeElement } = require("./harness-dom.js");
const { compoundPredicate } = require("./harness-selectors.js");

const METHODS = {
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
  },
  click() {
    // Real DOM clicks bubble: fire the element's own handlers first, then
    // walk up to ancestors (stoppable via stopPropagation). The event
    // object is shared so handlers see the same target/stopPropagation.
    const event = { target: this };
    event.stopPropagation = () => { event._stopped = true; };
    // Real clicks on a shadow-DOM node carry a composedPath(); the
    // tool-bubble element uses it to tell clicks that originated on its
    // inner summary button from clicks elsewhere on the host.
    event.composedPath = () => {
      const path = [];
      let node = this;
      while (node) { path.push(node); node = node.parentNode; }
      return path;
    };
    let node = this;
    while (node) {
      // A handler assigned as the `onclick` property (h()'s
      // plain-property path) fires like a registered listener would,
      // with the same shared event object.
      if (typeof node.onclick === "function") {
        try {
          node.onclick(event);
        } catch (err) {
          console.error("click handler failed", err);
        }
      }
      for (const handler of node.listeners.click || []) {
        // Real DOM event listeners never propagate exceptions to the
        // dispatcher: the browser reports them as uncaught errors and
        // keeps dispatching. Mirroring that here keeps a throwing
        // handler (e.g. an app bug) from crashing the whole test file
        // mid-run — the test fails on its own assertion instead.
        try {
          handler(event);
        } catch (err) {
          console.error("click handler failed", err);
        }
      }
      if (event._stopped) break;
      node = node.parentNode;
    }
    // Real clicks also reach document-level listeners (the
    // outside-dismissal discipline of the flyouts); the keydown path
    // above already mirrors this.
    if (!event._stopped && this._ownerDocument) {
      for (const handler of this._ownerDocument.listeners.click || []) handler(event);
    }
  },
  // Fires a custom event (e.g. the tool-bubble's "toggle") that bubbles
  // from this element up through its ancestors, like a real browser.
  dispatchEvent(event) {
    event.target = this;
    event.stopPropagation = () => { event._stopped = true; };
    let node = this;
    while (node) {
      for (const handler of node.listeners[event.type] || []) handler(event);
      if (event._stopped) break;
      node = node.parentNode;
    }
    return true;
  },
  // Test helper: first descendant matching a simple selector ("tag",
  // ".class", "tag.class"). Used by element code on its shadow root.
  querySelector(selector) {
    return this.querySelectorAll(selector)[0] || null;
  },
  // Test helper: id lookup within this element's subtree (shadow roots).
  // The element's own id is not part of its subtree, so it is skipped.
  getElementById(id) {
    for (const child of this.children) {
      if (child.attributes.id === id) return child;
      const found = child.getElementById(id);
      if (found) return found;
    }
    return null;
  },
  // Selector support shared with the document (harness-selectors.js):
  // tag, "#id", ".class" and their combinations, comma lists, plus an
  // element-only ``[attr]`` / ``[attr="value"]`` extension (dataset
  // fallback for data-*). Unsupported syntax throws — a silently
  // non-matching selector would make tests pass vacuously.
  querySelectorAll(selector) {
    const parts = String(selector).split(",").map((s) => s.trim())
      .filter(Boolean);
    if (!parts.length) throw new Error("querySelector: empty selector");
    const matchers = parts.map((part) => {
      if (part.startsWith("[")) {
        // ``[attr]`` and ``[attr="value"]`` (the value may be quoted).
        // Double- or single-quoted value (a real browser accepts both).
        const name = /^\[([a-zA-Z0-9-]+)(?:=(?:"([^"]*)"|'([^']*)'))?\]$/.exec(part);
        if (!name) throw new Error("querySelector does not support: " + part);
        const attr = name[1];
        const value = name[2] !== undefined ? name[2] : name[3];
        if (value === undefined) {
          return (node) => node.getAttribute(attr) !== null;
        }
        return (node) => {
          if (node.getAttribute(attr) === value) return true;
          // ``dataset.x = v`` sets a plain property, not an attribute;
          // also consult the dataset (kebab attr name -> camelCase
          // property) so ``[data-run-id="2"]`` matches
          // ``dataset.runId === "2"``.
          if (attr.startsWith("data-")) {
            const prop = attr.slice(5)
              .replace(/-([a-z])/g, (_, c) => c.toUpperCase());
            if (node.dataset && node.dataset[prop] === value) return true;
          }
          return false;
        };
      }
      const m = compoundPredicate(part);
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
    walk(this);
    return out;
  },
  find(predicate) {
    if (predicate(this)) return this;
    for (const child of this.children) {
      const found = child.find(predicate);
      if (found) return found;
    }
    return null;
  },
  findAll(predicate) {
    const out = [];
    const walk = (node) => {
      if (predicate(node)) out.push(node);
      for (const child of node.children) walk(child);
    };
    walk(this);
    return out;
  },
  text() { return this.textContent; },
  hasClass(name) { return this.classList.contains(name); }
};

for (const name of Object.keys(METHODS)) {
  Object.defineProperty(FakeElement.prototype, name,
    Object.getOwnPropertyDescriptor(METHODS, name));
}

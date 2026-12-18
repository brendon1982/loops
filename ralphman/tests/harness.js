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
const util = require("util");

// A browser never dies on an uncaught error: it reports it (console /
// window.onerror) and keeps running. Node's default is the opposite —
// an unhandled promise rejection kills the process — which would take
// the whole test run down with it when an app bug throws inside an
// async handler the test never awaits (e.g. a click listener that
// fires loadStepTranscript without awaiting it). Mirroring the browser
// here keeps the run alive: the affected test fails on its own
// assertion instead of the process dying mid-suite.
process.on("unhandledRejection", (reason) => {
  console.error("unhandled rejection", reason);
});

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

// Formats a value for assertion failure messages. FakeElement nodes must
// NEVER be passed to util.inspect/String() directly: every node
// back-references its _ownerDocument (which holds body, byId, and every
// element), so a full inspection recursively formats the entire document
// tree with circular refs expanded — measured at 100-150MB per string in
// the runs.test.js stall investigation (investigations/jsdiag/). Depth is
// capped and the output truncated so any failure stays a readable message.
function formatForMessage(value) {
  if (value && typeof value === "object") {
    const tag = value.tagName ? "<" + value.tagName.toLowerCase() + ">" : null;
    const text = tag ? (value._text || "") : null;
    return util.inspect(value, {
      depth: 1,
      maxStringLength: 200,
      maxArrayLength: 10,
      getters: false,
      customInspect: false,
    } + (tag ? ` [tag=${tag} text=${JSON.stringify(text.slice(0, 80))}]` : ""));
  }
  return String(value);
}

function expect(actual) {
  const api = {
    toBe(expected) {
      // Custom message instead of assert.strictEqual's default: the
      // default inspects both values, which on DOM nodes means the
      // catastrophic full-tree formatting described in formatForMessage.
      if (actual !== expected) {
        assert.fail("expected " + formatForMessage(actual) +
          " to be " + formatForMessage(expected));
      }
    },
    toEqual(expected) {
      assert.deepStrictEqual(actual, expected);
    },
    toBeTruthy() {
      assert.ok(actual, "expected value to be truthy, got " + formatForMessage(actual));
    },
    toBeFalsy() {
      assert.ok(!actual, "expected value to be falsy, got " + formatForMessage(actual));
    },
    toBeUndefined() {
      assert.strictEqual(actual, undefined,
        "expected value to be undefined, got " + formatForMessage(actual));
    },
    toBeNull() {
      assert.strictEqual(actual, null,
        "expected value to be null, got " + formatForMessage(actual));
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
    toMatch(regex) {
      assert.ok(regex.test(String(actual)),
        "expected " + JSON.stringify(String(actual)) + " to match " + regex);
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
  // `not` inverts the positive matchers (toThrow/toRejectWith stay as-is).
  api.not = {};
  for (const key of ["toBe", "toEqual", "toBeTruthy", "toBeFalsy",
                     "toBeUndefined", "toBeNull", "toContain", "toHaveLength",
                     "toMatch"]) {
    api.not[key] = function (expected) {
      try {
        api[key](expected);
      } catch (_) {
        return; // the positive assertion failed, so the negation holds
      }
      assert.fail("expected NOT to pass: " + key + "(" +
        (typeof expected === "string" ? JSON.stringify(expected) : formatForMessage(expected)) + ")");
    };
  }
  return api;
}

// -------------------------------------------------------------- fake DOM

// A browser's `element.children` is an HTMLCollection: it has `length`,
// numeric index access, `item()`, `namedItem()` and iteration — but NO
// array methods (`find`, `filter`, `map`, `forEach`, `indexOf`, `slice`,
// `push`, `splice`, ...). Calling one throws TypeError, exactly like the
// browser. Implemented as a Proxy over the element's internal `_children`
// array so the view is always live; every property that is not part of
// the real HTMLCollection surface falls through to `undefined`.
function makeHTMLCollection(arr) {
  const proxy = new Proxy(arr, {
    get(target, prop) {
      if (prop === "__arr") return target; // staleness check hook (see below)
      if (prop === "length") return target.length;
      if (typeof prop === "string" && /^\d+$/.test(prop)) return target[Number(prop)];
      if (prop === "item") return (i) => target[i] || null;
      if (prop === "namedItem") {
        return (name) => target.find((c) =>
          (c.attributes && c.attributes.id === name) ||
          (c.attributes && c.attributes.name === name)) || null;
      }
      if (prop === Symbol.iterator) return () => target[Symbol.iterator]();
      // Everything else (find/filter/map/forEach/indexOf/slice/push/...)
      // is undefined on a real HTMLCollection, so calling it throws
      // TypeError just like in the browser.
      return undefined;
    },
    // Spread (`[...children]`) and Object.keys-style enumeration go
    // through the target array's own keys; the get trap above keeps the
    // proxy invariants satisfied for those keys.
    ownKeys(target) { return Reflect.ownKeys(target); },
    getOwnPropertyDescriptor(target, prop) {
      return Reflect.getOwnPropertyDescriptor(target, prop);
    },
  });
  // `__arr` exposes the underlying array (via the get trap above) so the
  // `children` getter can detect reassignment of `_children` and rebuild
  // a stale view.
  return proxy;
}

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

// Minimal stand-in for the browser's Node base class. Every fake node
// (elements, text nodes, fragments) inherits from it, so the client's
// `value instanceof Node` guard (dom.js isNode) works in tests the same
// way it does in a browser. load.js exposes it as the vm context's
// `Node` global.
class FakeNode {}

class FakeElement extends FakeNode {
  constructor(tag) {
    // Initialize the base class first: a derived class (a custom
    // element) that calls super() with no arguments would otherwise
    // hit "Must call super constructor..." on the first `this` access.
    super();
    // Custom-element subclasses call `super()` with no arguments (the
    // browser supplies the tag via `new.target`); default to a generic
    // tag so the base constructor stays usable as an HTMLElement stand-in.
    this.tagName = String(tag || "div").toUpperCase();
    // Internal mutation array; the public `children` getter below hands
    // out a browser-faithful HTMLCollection view of it.
    this._children = [];
    this.parentNode = null;
    this.attributes = {};
    this.dataset = {};
    this.listeners = {};
    this._text = "";
    this._value = "";
    // Inline style stand-in: a plain object, like the dom-shim's
    // ShimElement.style. Code that sets inline geometry (e.g. the
    // ask-agent popover's measured offsets) writes camelCase keys here.
    this.style = {};
    // Scroll geometry as plain writable fields, like a browser's DOM
    // (no automatic clamping or reflow; tests apply layout deltas by
    // hand and fire the recorded ResizeObserver — see FakeResizeObserver).
    this.scrollTop = 0;
    this.scrollHeight = 0;
    this.clientHeight = 0;
    // Opt-in realism: when true, removing/inserting children clamps
    // scrollTop when scrollHeight shrinks below it, like a real
    // browser's layout. Off by default so existing tests that track
    // scrollHeight manually are unaffected.
    this._clampScroll = false;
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
    // Focus is exclusive: only one element is focused at a time.
    if (this._ownerDocument && this._ownerDocument.activeElement === this) return;
    if (this._ownerDocument && this._ownerDocument.activeElement) {
      this._ownerDocument.activeElement.focused = false;
    }
    this.focused = true;
    if (this._ownerDocument) this._ownerDocument.activeElement = this;
  }
  attachShadow() {
    // The shadow root is a plain container node, not an element: it has
    // no tagName (FakeElement's constructor requires one).
    const root = Object.create(FakeElement.prototype);
    root.tagName = "#shadow-root";
    root._children = [];
    root.parentNode = null;
    root.attributes = {};
    root.dataset = {};
    root.listeners = {};
    root._text = "";
    root._value = "";
    root.style = {};
    root.scrollTop = 0;
    root.scrollHeight = 0;
    root.clientHeight = 0;
    root._childHeight = 0;
    root.disabled = false;
    root._hidden = false;
    root.focused = false;
    root.classList = new FakeClassList(root);
    root._ownerDocument = this._ownerDocument;
    this._shadowRoot = root;
    return root;
  }
  blur() {
    this.focused = false;
    if (this._ownerDocument && this._ownerDocument.activeElement === this) {
      this._ownerDocument.activeElement = null;
    }
  }
  // The native tooltip (the `title` attribute). A real browser reflects
  // the attribute into a `title` property; mirror that so code that sets
  // `el.title = ...` is observable via both the property and the attribute.
  get title() { return this.attributes.title || ""; }
  set title(value) { this.attributes.title = String(value); }
  get className() { return Array.from(this.classList.set).join(" "); }
  set className(value) {
    this.classList.set.clear();
    for (const c of String(value).split(/\s+/)) if (c) this.classList.set.add(c);
  }
  // Browser-faithful `children`: an HTMLCollection view over the
  // internal `_children` array (see makeHTMLCollection). Cached per
  // element so repeated reads return the same live view.
  get children() {
    if (!this._childrenCollection || this._childrenCollection.__arr !== this._children) {
      this._childrenCollection = makeHTMLCollection(this._children);
    }
    return this._childrenCollection;
  }
  get textContent() {
    if (this._children.length === 0) return this._text;
    return this._children.map((c) => c.textContent).join("");
  }
  // Test helper: the element's text content *including* its shadow tree.
  // A real browser's textContent does not cross the shadow boundary, but
  // tests that assert on custom-element content (e.g. <tool-bubble>'s
  // summary/detail) want the whole picture in one call.
  get fullText() {
    let text = this._text;
    for (const child of this.children) text += child.fullText;
    if (this._shadowRoot) {
      for (const child of this._shadowRoot.children) text += child.fullText;
    }
    return text;
  }
  set textContent(value) {
    const text = String(value);
    // Appending text to existing content grows scrollHeight by the
    // appended text's height (one line per "\n"), mirroring a real
    // browser. Setting text on an element with no children (or replacing
    // content wholesale) does not change scrollHeight.
    if (this._children.length === 0 && this._text !== "" && text.startsWith(this._text)) {
      const added = text.slice(this._text);
      const lines = added.split("\n").length - 1;
      this.scrollHeight += Math.max(0, lines) * this._childHeight;
    }
    this._text = text;
    this._children = [];
  }
  get innerHTML() { return this._html || ""; }
  set innerHTML(value) {
    this._html = value;
    if (value === "") {
      // A real browser detaches every child when the content is wiped.
      // The keyed renderer (dom.js renderList) relies on this: it reads
      // container.children to build its reuse map, so children left in
      // the array after innerHTML = "" would be treated as reusable
      // entries and re-inserted by reconciliation even though the app
      // just cleared the list.
      for (const child of this._children) child.parentNode = null;
      this._children = []; this._text = ""; return;
    }
    // Non-empty innerHTML: parse it with the same minimal parser the
    // document uses, so shadow-DOM markup (e.g. the confirm dialog's
    // template) becomes real nodes the tests can query and click.
    const parsed = parseFragment(value);
    this._children = [];
    this._text = "";
    for (const child of parsed) this.appendChild(child);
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
    // A DocumentFragment appends its children (in order) and ends up
    // empty, like a real browser — the mirror of the insertBefore path.
    // (The constructor uppercases the tag, so compare that form.)
    if (child.tagName === "#FRAGMENT") {
      for (const kid of child._children.slice()) this.appendChild(kid);
      return child;
    }
    child.parentNode = this;
    this._children.push(child);
    // Appending a child grows scrollHeight by the child's height, like a
    // real browser's layout. scrollHeight is a plain field so tests can
    // still override it directly.
    this.scrollHeight += this._childHeight;
    return this._upgradeOnInsert(child);
  }
  insertBefore(child, reference) {
    // A real browser moves a node that is already in the tree: detach it
    // from its previous parent before inserting at the new position. A
    // same-parent move detaches without the scrollHeight accounting of a
    // cross-parent move (the child's height leaves and re-enters the same
    // container; scrollHeight is unchanged).
    if (child.parentNode === this) {
      const oldIndex = this._children.indexOf(child);
      if (oldIndex !== -1) this._children.splice(oldIndex, 1);
    } else if (child.parentNode) {
      child.parentNode.removeChild(child);
    }
    // A DocumentFragment inserts its children (in order) and ends up
    // empty, like a real browser. The tag is stored uppercased by the
    // constructor, so compare against the uppercase form. The children
    // are moved one by one (not via a recursive insertBefore on the
    // fragment) so each child's upgrade-on-insert sees this container
    // as its parent.
    if (child.tagName === "#FRAGMENT") {
      const kids = child._children.slice();
      child._children = [];
      child.parentNode = null;
      for (const kid of kids) {
        kid.parentNode = null;
        // Insert at the reference position (when given) so the chunk
        // lands BEFORE the current first child, in order — like a real
        // browser. appendChild would place the chunk after existing
        // children. Each child is inserted individually (not via a
        // recursive insertBefore on the fragment) so its upgrade-on-
        // insert sees this container as its parent.
        kid.parentNode = null;
        const index = reference ? this._children.indexOf(reference) : -1;
        if (index === -1) this._children.push(kid);
        else this._children.splice(index, 0, kid);
        kid.parentNode = this;
        this.scrollHeight += this._childHeight;
        this._upgradeOnInsert(kid);
      }
      return child;
    }
    child.parentNode = this;
    const index = reference ? this._children.indexOf(reference) : -1;
    if (index === -1) this._children.push(child);
    else this._children.splice(index, 0, child);
    this.scrollHeight += this._childHeight;
    return this._upgradeOnInsert(child);
  }
  removeChild(child) {
    const index = this._children.indexOf(child);
    if (index !== -1) this._children.splice(index, 1);
    child.parentNode = null;
    // Removing a child shrinks scrollHeight by its height, like a real
    // browser's layout (the mirror of appendChild/insertBefore).
    this.scrollHeight -= this._childHeight;
    this._maybeClampScroll();
    return child;
  }
  // A real browser clamps scrollTop to the largest offset the shrunken
  // content still allows. Called from the mutating paths when the test
  // opted in via _clampScroll; a no-op otherwise.
  _maybeClampScroll() {
    if (this._clampScroll && this.scrollTop > this.scrollHeight - this.clientHeight) {
      this.scrollTop = Math.max(0, this.scrollHeight - this.clientHeight);
    }
  }
  removeEventListener(type, handler) {
    const list = this.listeners[type];
    if (!list) return;
    const index = list.indexOf(handler);
    if (index !== -1) list.splice(index, 1);
  }
  get firstChild() { return this.children[0] || null; }
  get nextSibling() {
    const parent = this.parentNode;
    if (!parent) return null;
    const index = parent._children.indexOf(this);
    return index === -1 ? null : parent._children[index + 1] || null;
  }
  // A browser upgrades a custom element when it is inserted into the
  // document (if its tag is already registered). Mirror that here so
  // dynamically created <tool-bubble> / <confirm-dialog> elements get
  // their real class. upgradeWith swaps node identity, so the parent's
  // children array is updated to the constructed instance.
  _upgradeOnInsert(child) {
    const registry = this._ownerDocument && this._ownerDocument.customElements;
    if (!registry || !child.tagName) return child;
    const swapped = registry.upgrade(child);
    if (swapped && swapped !== child) {
      const i = this._children.indexOf(child);
      if (i !== -1) this._children[i] = swapped;
      swapped.parentNode = this;
      return swapped;
    }
    return child;
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) {
    return Object.prototype.hasOwnProperty.call(this.attributes, name)
      ? this.attributes[name] : null;
  }
  removeAttribute(name) { delete this.attributes[name]; }
  hasAttribute(name) { return this.attributes[name] !== undefined; }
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
  }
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
  }
  // Test helper: simulates the browser upgrading a custom element.
  // The element class is a real ES class (loaded in a vm context), so it
  // must be constructed with `new` — the constructor's `super()` call
  // then runs FakeElement's constructor on this node, giving it the
  // element's behaviour. The node's identity (and its place in the
  // document tree) is preserved, so focus tracking keeps working.
  upgradeWith(ctor) {
    // Already-upgraded guard: a node that is already an instance of the
    // target class must not be re-upgraded. Without this, every MOVE of an
    // upgraded node (renderList reconciliation calls insertBefore on
    // reused entries) constructs a brand-new element instance — a fresh
    // shadow tree plus a full template parse — and swaps node identity.
    // The identity swap breaks keyed-render node-identity assertions and,
    // with a stale class from a previous test's vm context, was the
    // amplifier behind the runs.test.js stall (see
    // investigations/js-test-harness-exit-hang-and-runs-stall.md).
    if (this instanceof ctor) return this;
    const tag = this.tagName.toLowerCase();
    // The element class extends HTMLElement (FakeElement), whose
    // constructor expects a tag name. In a browser the subclass's
    // implicit `super()` forwards the node's tag via `new.target`; the
    // fake base class takes it as a plain argument, so pass the node's
    // own tag name explicitly. The subclass constructor ignores extra
    // arguments, so this is safe for any element class.
    //
    // The fake document is installed as the global `document` before
    // the upgrade (tests do `ctx.document = dom`), so the element's
    // constructor can parse its shadow template against this document
    // and get real FakeElement nodes back.
    const upgraded = new ctor(tag);
    // The constructor's listeners and instance fields (e.g. the
    // confirm dialog's click handlers) close over the constructed
    // instance, so copying them onto this node would leave them
    // settling a throwaway object. Instead, swap identities: this node
    // takes over the constructed instance's state, and the constructed
    // instance takes over this node's place in the document tree. The
    // document then holds the very object the constructor's closures
    // refer to.
    const parent = this.parentNode;
    const index = parent ? parent._children.indexOf(this) : -1;
    // Give the constructed instance this node's document identity and
    // tree position.
    upgraded.parentNode = parent;
    upgraded._ownerDocument = this._ownerDocument;
    upgraded.tagName = tag.toUpperCase();
    upgraded.classList = new FakeClassList(upgraded);
    if (this.focused && this._ownerDocument) {
      this._ownerDocument.activeElement = upgraded;
    }
    if (parent) {
      if (index === -1) parent._children.push(upgraded);
      else parent._children[index] = upgraded;
    }
    // Relink the document tree (and the shadow tree) to the new owner.
    const link = (node) => {
      node._ownerDocument = upgraded._ownerDocument;
      for (const child of node.children) link(child);
    };
    link(upgraded);
    if (upgraded._shadowRoot) {
      upgraded._shadowRoot._ownerDocument = upgraded._ownerDocument;
      for (const child of upgraded._shadowRoot.children) link(child);
    }
    // Carry over any own properties the caller set on this node before
    // it was inserted (e.g. `bubble.summary = ...` on a pre-upgrade
    // node). A real browser keeps the same object across the upgrade,
    // so such writes survive; without this they would be silently lost.
    //
    // The element's own instance fields (set in its constructor, e.g.
    // _button/_detail/_expanded) are NOT carried over: they reference
    // nodes of the throwaway instance's shadow tree, and the element's
    // real API (summary/detail/expanded accessors) reads them. Copying
    // them would make the live element point at a dead shadow tree.
    // Only fields the element class does not define are copied.
    const elementFields = new Set();
    for (let proto = ctor.prototype; proto && proto !== Object.prototype;
         proto = Object.getPrototypeOf(proto)) {
      for (const key of Object.getOwnPropertyNames(proto)) {
        const desc = Object.getOwnPropertyDescriptor(proto, key);
        if (desc && "value" in desc) elementFields.add(key);
      }
    }
    for (const key of Object.keys(this)) {
      if (key === "parentNode" || key === "_children"
          || key === "listeners" || key === "_shadowRoot"
          || key === "_ownerDocument" || key === "classList"
          || key === "focused" || key === "tagName") continue;
      if (elementFields.has(key)) continue;
      upgraded[key] = this[key];
    }
    // Hand this node the constructed instance's old (empty) state so it
    // is no longer referenced as the live element.
    this.parentNode = null;
    this._children = [];
    this.listeners = {};
    this._shadowRoot = null;
    return upgraded;
  }
  // Test helper: the shadow root the element attached its markup to.
  get shadowRoot() { return this._shadowRoot || null; }
  // Test helper: first descendant matching a simple selector ("tag",
  // ".class", "tag.class"). Used by element code on its shadow root.
  querySelector(selector) {
    return this.querySelectorAll(selector)[0] || null;
  }
  // Test helper: id lookup within this element's subtree (shadow roots).
  // The element's own id is not part of its subtree, so it is skipped.
  getElementById(id) {
    for (const child of this.children) {
      if (child.attributes.id === id) return child;
      const found = child.getElementById(id);
      if (found) return found;
    }
    return null;
  }

  // -- test helpers ------------------------------------------------------
  // Minimal selector support for focus-trap style queries: comma-separated
  // simple selectors ("tag", ".class", "[attr]"), matched against the
  // element's descendants in document order.
  querySelectorAll(selector) {
    const parts = selector.split(",").map((s) => s.trim()).filter(Boolean);
    const matches = (node) => parts.some((part) => {
      if (part.startsWith("[")) {
        // ``[attr]`` and ``[attr="value"]`` (the value may be quoted).
        const name = /^\[([a-zA-Z0-9-]+)(?:="([^']*)")?\]$/.exec(part);
        if (!name) return false;
        const attr = name[1];
        const value = name[2];
        if (value === undefined) return node.getAttribute(attr) !== null;
        if (node.getAttribute(attr) === value) return true;
        // ``dataset.x = v`` sets a plain property, not an attribute; also
        // consult the dataset (kebab attr name -> camelCase property) so
        // ``[data-run-id="2"]`` matches ``dataset.runId === "2"``.
        if (attr.startsWith("data-")) {
          const prop = attr.slice(5)
            .replace(/-([a-z])/g, (_, c) => c.toUpperCase());
          if (node.dataset && node.dataset[prop] === value) return true;
        }
        return false;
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

// Minimal HTML parser: enough for the RalphMan index.html structure
  // (tags, attributes, nesting). Parses `html` into a list of top-level
  // nodes; when `byId` is given, elements with an id are registered in it.
  const voidTags = new Set(["meta", "link", "input", "br", "img", "hr"]);
  function parseFragment(html, byId) {
    const roots = [];
    const stack = [null];
    // The attribute value pattern allows newlines so tags whose
    // attributes wrap onto the next line (e.g. multi-line <input> tags in
    // the partials) are matched as a single tag.
    const tagRe = /<\/?([a-zA-Z0-9-]+)((?:\s+[a-zA-Z0-9-]+(?:="[^"]*")?)*)\s*\/?>|([^<]+)/gs;
    let match;
    while ((match = tagRe.exec(html)) !== null) {
      const [full, tag, attrs, text] = match;
      if (text !== undefined) {
        if (text.trim()) {
          const top = stack[stack.length - 1];
          if (top) top._text += text.trim();
        }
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




function buildDom(html) {
  const root = new FakeElement("root");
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
    createElement: (tag) => {
      const node = new FakeElement(tag);
      node._ownerDocument = doc;
      return node;
    },
    // Text nodes are FakeElements with a "#text" tag and no children, so
    // they participate in textContent concatenation like real text nodes.
    createTextNode: (text) => {
      const node = new FakeElement("#text");
      node._text = String(text);
      node._ownerDocument = doc;
      return node;
    },
    // Minimal DocumentFragment: a detached container whose children are
    // moved (not copied) into the DOM on insertBefore, like a real
    // browser. The chat window's prepend path builds chunks in one.
    createDocumentFragment: () => {
      const node = new FakeElement("#fragment");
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
        // PREVIOUS test's class for the same tag. Re-upgrading against the
        // stale class is both wasteful and the source of stale-closure
        // contamination; skip when the node is already upgraded to any
        // class registered for its tag.
        if (ctor && node instanceof ctor) return node;
        if (ctor) return node.upgradeWith(ctor);
        return node;
      },
    };
  }
  return _sharedCustomElements;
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

// Per-test timeout. A test that never settles (e.g. awaiting a promise
// that never resolves) would otherwise wedge the whole run silently:
// no further output, no exit, and the process looks "hung" to anyone
// wrapping it in `timeout`. With this, the wedged test is reported as
// a failure and the run continues.
const TEST_TIMEOUT_MS = Number(process.env.HARNESS_TEST_TIMEOUT_MS) || 30000;

// Runs `fn` with a timeout. Resolves true if fn settled in time,
// false if it timed out. The losing promise is left dangling on
// purpose: a test that eventually settles after its timeout has been
// reported must not corrupt the run's output.
function withTimeout(fn, ms, label) {
  let timer;
  const timeout = new Promise((resolve) => {
    timer = setTimeout(() => resolve(false), ms);
    // NOTE: deliberately NOT unref'd. An unref'd timer does not keep
    // the event loop alive, so if the test's own promise never settles
    // and nothing else holds the loop, Node exits silently (beforeExit)
    // before the timeout ever fires — the run ends with no summary and
    // exit code 0, which is worse than a hang. A ref'd timer fires,
    // the race resolves, and run() force-exits with a proper failure.
  });
  return Promise.race([Promise.resolve().then(fn).then(() => true), timeout])
    .then((settled) => {
      clearTimeout(timer);
      if (!settled) {
        console.log("      (timed out after " + ms + "ms: " + label + ")");
      }
      return settled;
    });
}

async function run() {
  let passed = 0;
  let failed = 0;
  for (const suite of suites) {
    console.log("\n" + suite.name);
    for (const hook of suite.before) await hook();
    for (const test of suite.tests) {
      try {
        for (const hook of suite.beforeEach) await hook();
        const settled = await withTimeout(test.fn, TEST_TIMEOUT_MS, test.name);
        if (!settled) throw new Error("test timed out after " + TEST_TIMEOUT_MS + "ms");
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
  // Force-exit so a failing test is never mistaken for a hanging one:
  // a test that left a ref'd timer/handle pending would otherwise keep
  // the event loop alive after the results were printed. process.exit()
  // flushes already-written console output synchronously on POSIX and
  // Windows, and the exit code is passed explicitly.
  process.exit(failed > 0 ? 1 : 0);
}

// Let pending microtasks (e.g. async click handlers) settle.
function flush() {
  return new Promise((resolve) => setImmediate(resolve));
}

module.exports = {
  describe, it, before, beforeEach, afterEach, after,
  expect, buildDom, installFetch, run, flush, FakeElement, FakeNode,
  sharedCustomElements, FakeResizeObserver,
};

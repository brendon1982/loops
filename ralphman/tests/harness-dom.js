"use strict";

// The fake DOM elements half of the test harness: FakeElement/FakeNode
// and the HTML fragment parser, extracted from the harness monolith.
// harness.js re-exports everything; consumers keep requiring it.

// Lazy require: harness-doc needs FakeElement back for its parser, so
// the two halves must not form a load-time cycle. Called at use time.
function parseFragmentRef() { return require("./harness-doc.js").parseFragment; }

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
    this.checked = false;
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
    const parsed = parseFragmentRef()(value);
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
  // Query/event helpers (keydown, click, dispatchEvent, querySelector*)
  // live in harness-events.js; requiring it below attaches them to this
  // class.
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
    // The fake document is installed as the global `document` before
    // the upgrade (tests do `ctx.document = dom`), so the element's
    // constructor can parse its shadow template against this document
    // and get real FakeElement nodes back.
    const upgraded = new ctor(tag);
    // Record which class upgraded this node so the registry can tell a
    // node upgraded against a PREVIOUS test's class for the same tag
    // apart from one already upgraded to the CURRENT class (the
    // `instanceof` check alone conflates the two when the registry is
    // shared process-globally).
    upgraded._upgradedTo = ctor;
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
          || key === "focused" || key === "tagName"
          || key === "checked") continue;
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
}

// Minimal stand-in for the browser's HTMLOptionElement: writing the
// `value` property also reflects into the `value` attribute (a real
// <option> submits the value attribute when present, else its label as
// the text). Only the property write reflects; a direct write to the
// attributes map stays an attributes-only change, so this cannot mask a
// component that sets the attribute directly.
class FakeOption extends FakeElement {
  constructor() {
    super("option");
  }
  set value(value) {
    this.attributes.value = String(value);
    this._optionValue = String(value);
  }
  get value() {
    if (this._optionValue !== undefined) return this._optionValue;
    if (this.attributes.value !== undefined) return this.attributes.value;
    return this.textContent;
  }
}

// Routes createElement("option") to the option subclass. Defined here
// (after FakeElement) because the document factory in harness-doc.js
// calls this hook through the shared module cache.
function createElementWithOption(tag) {
  return String(tag).toLowerCase() === "option"
    ? new FakeOption()
    : new FakeElement(tag);
}

module.exports = {
  FakeElement, FakeNode, FakeOption, createElementWithOption,
};

// Attaches the query/event helper methods (keydown, click,
// dispatchEvent, querySelector*, find/findAll, text, hasClass) to
// FakeElement.prototype. Required after module.exports because this
// module pulls harness-events in lazily and it needs FakeElement
// already exported (two-way lazy require breaks the cycle).
require("./harness-events.js");

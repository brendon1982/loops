"use strict";

// The element-side DOM classes of the shim plus the window factory,
// extracted from the dom-shim monolith. The leaf node classes live in
// dom-shim-nodes.js and ShimDocument in dom-shim-document.js; both are
// re-exported here. dom-shim.js re-exports createShimWindow and the
// original four public symbols; consumers keep requiring that file.

const {
  NODE_TYPE, XHTML_NS,
  SHOW_ELEMENT, SHOW_ATTRIBUTE, SHOW_TEXT, SHOW_CDATA_SECTION,
  SHOW_ENTITY_REFERENCE, SHOW_ENTITY, SHOW_PROCESSING_INSTRUCTION,
  SHOW_COMMENT, SHOW_DOCUMENT, SHOW_DOCUMENT_TYPE,
  SHOW_DOCUMENT_FRAGMENT, SHOW_NOTATION,
  FILTER_ACCEPT, FILTER_REJECT, FILTER_SKIP,
  ShimNode,
} = require("./dom-shim-core.js");
const { escapeHTML, escapeAttr } = require("./dom-shim-parser.js");
const {
  ShimText, ShimComment, ShimCDATASection, ShimProcessingInstruction, ShimAttr,
} = require("./dom-shim-nodes.js");
const { makeHTMLCollection, makeNodeList } = require("./dom-shim-collections.js");
const { compileSelector } = require("./dom-shim-selectors.js");

// Lazy seam for the utility shims (see dom-shim-utils.js header):
// createShimWindow constructs a ShimDOMParser and ShimMutationObserver
// at call time, well after both modules load.
function _utils() { return require("./dom-shim-utils.js"); }

// The document class lives in its sibling module (extracted when this
// file grew past the per-file line budget); it lazily requires this one
// back for the element classes, so it must be required here rather than
// at the top of dom-shim-document.js.
const { ShimDocument } = require("./dom-shim-document.js");
// ---------------------------------------------------------------------------
// Element node
// ---------------------------------------------------------------------------

class ShimElement extends ShimNode {
  constructor(tagName, namespaceURI) {
    super(NODE_TYPE.ELEMENT, tagName.toUpperCase());
    this._tagName = tagName.toUpperCase();
    this._localName = tagName.toLowerCase();
    this._namespaceURI = namespaceURI || XHTML_NS;
    this._attributes = []; // array of ShimAttr
    this._classList = new ShimClassList(this);
    this._style = {};
    this._dataset = {};
  }

  get tagName() { return this._tagName; }
  get attributes() { return this._attributes; }
  get classList() { return this._classList; }
  get style() { return this._style; }
  get dataset() { return this._dataset; }

  // A browser's `children` is an HTMLCollection: length + indexed access
  // + item()/namedItem(), but NO array methods. Cached per element; the
  // view is live, so no staleness rebuild is needed (mirrors the
  // harness's makeHTMLCollection).
  get children() {
    if (!this._childrenCollection) {
      this._childrenCollection = makeHTMLCollection(this);
    }
    return this._childrenCollection;
  }
  get firstElementChild() {
    return this._childNodes.find(c => c._nodeType === NODE_TYPE.ELEMENT) || null;
  }
  get lastElementChild() {
    const els = this._childNodes.filter(c => c._nodeType === NODE_TYPE.ELEMENT);
    return els[els.length - 1] || null;
  }

  hasAttribute(name) {
    return this._attributes.some(a => a._name.toLowerCase() === name.toLowerCase());
  }
  getAttribute(name) {
    const attr = this._attributes.find(a => a._name.toLowerCase() === name.toLowerCase());
    return attr ? attr._value : null;
  }
  setAttribute(name, value) {
    const lower = name.toLowerCase();
    let attr = this._attributes.find(a => a._name.toLowerCase() === lower);
    if (attr) {
      attr._value = String(value);
    } else {
      attr = new ShimAttr(lower);
      attr._value = String(value);
      attr._ownerDocument = this._ownerDocument;
      this._attributes.push(attr);
    }
  }
  removeAttribute(name) {
    const lower = name.toLowerCase();
    const idx = this._attributes.findIndex(a => a._name.toLowerCase() === lower);
    if (idx !== -1) this._attributes.splice(idx, 1);
  }
  getAttributeNode(name) {
    return this._attributes.find(a => a._name.toLowerCase() === name.toLowerCase()) || null;
  }
  removeAttributeNode(attr) {
    const idx = this._attributes.indexOf(attr);
    if (idx !== -1) this._attributes.splice(idx, 1);
    return attr;
  }
  setAttributeNS(ns, name, value) {
    const lower = name.toLowerCase();
    let attr = this._attributes.find(a => a._name.toLowerCase() === lower);
    if (attr) {
      attr._value = String(value);
      attr._namespaceURI = ns;
    } else {
      attr = new ShimAttr(lower, ns);
      attr._value = String(value);
      attr._ownerDocument = this._ownerDocument;
      this._attributes.push(attr);
    }
  }
  getAttributeNS(ns, name) {
    const attr = this._attributes.find(a => a._name.toLowerCase() === name.toLowerCase());
    return attr ? attr._value : null;
  }
  getAttributeNames() {
    return this._attributes.map(a => a._name);
  }

  _cloneShallow() {
    const c = new ShimElement(this._localName, this._namespaceURI);
    c._ownerDocument = this._ownerDocument;
    for (const attr of this._attributes) {
      const a = attr.cloneNode(false);
      a._ownerDocument = this._ownerDocument;
      c._attributes.push(a);
    }
    return c;
  }

  get innerHTML() {
    return this._childNodes.map(c => c.outerHTML).join("");
  }
  set innerHTML(html) {
    this._childNodes = [];
    const frag = this._ownerDocument._parseHTML(String(html));
    while (frag.firstChild) {
      this.appendChild(frag.firstChild);
    }
  }
  get outerHTML() {
    let html = "<" + this._localName;
    for (const attr of this._attributes) {
      html += " " + attr._name + '="' + escapeAttr(attr._value) + '"';
    }
    html += ">";
    // Void elements
    const voidElements = new Set([
      "area", "base", "br", "col", "embed", "hr", "img", "input",
      "link", "meta", "param", "source", "track", "wbr"
    ]);
    if (voidElements.has(this._localName)) return html;
    html += this.innerHTML;
    html += "</" + this._localName + ">";
    return html;
  }

  querySelectorAll(sel) {
    // Compiles through the shared selector engine, which THROWS on
    // unsupported syntax rather than silently matching nothing.
    const matches = compileSelector(sel);
    const results = [];
    const walk = (node) => {
      for (const child of node._childNodes) {
        if (child._nodeType === NODE_TYPE.ELEMENT) {
          if (matches(child)) results.push(child);
          walk(child);
        }
      }
    };
    walk(this);
    return makeNodeList(results);
  }
  querySelector(sel) {
    return this.querySelectorAll(sel)[0] || null;
  }
  getElementsByTagName(name) {
    const lower = name.toLowerCase();
    const results = [];
    const walk = (node) => {
      for (const child of node._childNodes) {
        if (child._nodeType === NODE_TYPE.ELEMENT) {
          if (lower === "*" || child._localName === lower) results.push(child);
          walk(child);
        }
      }
    };
    walk(this);
    return makeNodeList(results);
  }
  getElementsByClassName(name) {
    const results = [];
    const walk = (node) => {
      for (const child of node._childNodes) {
        if (child._nodeType === NODE_TYPE.ELEMENT) {
          if (child._classList.contains(name)) results.push(child);
          walk(child);
        }
      }
    };
    walk(this);
    return makeNodeList(results);
  }
}

// ---------------------------------------------------------------------------
// ClassList shim
// ---------------------------------------------------------------------------

class ShimClassList {
  constructor(element) {
    this._element = element;
  }
  _getClasses() {
    const val = this._element.getAttribute("class") || "";
    return val.split(/\s+/).filter(Boolean);
  }
  _setClasses(classes) {
    this._element.setAttribute("class", classes.join(" "));
  }
  add(...names) {
    const classes = this._getClasses();
    for (const name of names) {
      if (!classes.includes(name)) classes.push(name);
    }
    this._setClasses(classes);
  }
  remove(...names) {
    let classes = this._getClasses();
    classes = classes.filter(c => !names.includes(c));
    this._setClasses(classes);
  }
  contains(name) {
    return this._getClasses().includes(name);
  }
  toggle(name) {
    const classes = this._getClasses();
    const idx = classes.indexOf(name);
    if (idx === -1) classes.push(name);
    else classes.splice(idx, 1);
    this._setClasses(classes);
  }
  get length() { return this._getClasses().length; }
  item(idx) { return this._getClasses()[idx] || null; }
  toString() { return this._getClasses().join(" "); }
  [Symbol.iterator]() { return this._getClasses()[Symbol.iterator](); }
}

// ---------------------------------------------------------------------------
// DocumentFragment
// ---------------------------------------------------------------------------

class ShimDocumentFragment extends ShimNode {
  constructor() {
    super(NODE_TYPE.DOCUMENT_FRAGMENT, "#document-fragment");
    this._localName = "#document-fragment";
  }
  _cloneShallow() {
    const c = new ShimDocumentFragment();
    c._ownerDocument = this._ownerDocument;
    return c;
  }
  get outerHTML() { return this.innerHTML; }
  get innerHTML() { return this._childNodes.map(c => c.outerHTML).join(""); }
  normalize() {}
}

// ---------------------------------------------------------------------------
// HTMLTemplateElement (minimal — just needs .content)
// ---------------------------------------------------------------------------

class ShimTemplateElement extends ShimElement {
  constructor() {
    super("template");
    this._content = new ShimDocumentFragment();
    this._content._ownerDocument = this._ownerDocument;
  }
  get content() { return this._content; }
}

// ---------------------------------------------------------------------------
// Window shim — the object passed to DOMPurify's factory
// ---------------------------------------------------------------------------

function createShimWindow() {
  const doc = new ShimDocument();
  // Set up a basic document structure
  const htmlEl = doc.createElement("html");
  const headEl = doc.createElement("head");
  const bodyEl = doc.createElement("body");
  doc._documentElement = htmlEl;
  doc._head = headEl;
  doc._body = bodyEl;
  doc.appendChild(htmlEl);
  htmlEl.appendChild(headEl);
  htmlEl.appendChild(bodyEl);

  const win = {
    document: doc,
    Element: ShimElement,
    Node: ShimNode,
    NodeFilter: {
      SHOW_ELEMENT, SHOW_ATTRIBUTE, SHOW_TEXT, SHOW_CDATA_SECTION,
      SHOW_ENTITY_REFERENCE, SHOW_ENTITY, SHOW_PROCESSING_INSTRUCTION,
      SHOW_COMMENT, SHOW_DOCUMENT, SHOW_DOCUMENT_TYPE,
      SHOW_DOCUMENT_FRAGMENT, SHOW_NOTATION,
      FILTER_ACCEPT, FILTER_REJECT, FILTER_SKIP,
    },
    DOMParser: _utils().ShimDOMParser,
    MutationObserver: _utils().ShimMutationObserver,
    // Minimal Trusted Types: DOMPurify calls trustedTypes.createPolicy()
    // when no explicit TRUSTED_TYPES_POLICY option is given. A passthrough
    // policy keeps the default code path working without options.
    trustedTypes: {
      createPolicy(name, hooks) {
        return {
          name,
          createHTML(html) { return html; },
          createScriptURL(url) { return url; },
        };
      },
    },
    // DOMPurify checks `window.document.nodeType !== 9`
    // and `window.Element` — both are satisfied above.
  };
  // Self-reference: DOMPurify's factory resolves its window via
  // `typeof window > 'u' ? null : window`, so the shim window must be
  // reachable as the `window` global of whatever context it runs in.
  win.window = win;
  return win;
}

module.exports = {
  createShimWindow, ShimNode, ShimDocument, ShimElement,
  ShimText, ShimComment, ShimCDATASection, ShimProcessingInstruction,
  ShimAttr, ShimClassList, ShimDocumentFragment, ShimTemplateElement,
  ShimNodeIterator: _utils().ShimNodeIterator, ShimDOMParser: _utils().ShimDOMParser,
  ShimMutationObserver: _utils().ShimMutationObserver, ShimImplementation: _utils().ShimImplementation,
};

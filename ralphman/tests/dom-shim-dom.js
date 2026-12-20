"use strict";

// The DOM classes of the shim (elements, documents, iterators, observers
// and the parser-facing factories) plus the window factory, extracted from
// the dom-shim monolith. dom-shim.js re-exports createShimWindow and the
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

// Lazy seam for the HTML parser (see dom-shim-parser.js header): the
// monolith's ShimDocument._parseHTML called parseHTML, which was defined
// below it; by the time any document is parsed both modules are loaded.
function _parser() { return require("./dom-shim-parser.js"); }

// ---------------------------------------------------------------------------
// Text node
// ---------------------------------------------------------------------------

class ShimText extends ShimNode {
  constructor(data) {
    super(NODE_TYPE.TEXT, "#text");
    this._textContent = String(data);
    this._localName = "#text";
  }
  get data() { return this._textContent; }
  set data(val) { this._textContent = String(val); }
  get wholeText() { return this._textContent; }
  _cloneShallow() {
    const c = new ShimText(this._textContent);
    c._ownerDocument = this._ownerDocument;
    return c;
  }
  get outerHTML() { return escapeHTML(this._textContent); }
  get innerHTML() { return escapeHTML(this._textContent); }
}

// ---------------------------------------------------------------------------
// Comment node
// ---------------------------------------------------------------------------

class ShimComment extends ShimNode {
  constructor(data) {
    super(NODE_TYPE.COMMENT, "#comment");
    this._textContent = String(data);
    this._localName = "#comment";
  }
  get data() { return this._textContent; }
  set data(val) { this._textContent = String(val); }
  _cloneShallow() {
    const c = new ShimComment(this._textContent);
    c._ownerDocument = this._ownerDocument;
    return c;
  }
  get outerHTML() { return "<!--" + this._textContent + "-->"; }
  get innerHTML() { return this._textContent; }
}

// ---------------------------------------------------------------------------
// CDATA section node
// ---------------------------------------------------------------------------

class ShimCDATASection extends ShimNode {
  constructor(data) {
    super(NODE_TYPE.CDATA_SECTION, "#cdata-section");
    this._textContent = String(data);
    this._localName = "#cdata-section";
  }
  get data() { return this._textContent; }
  set data(val) { this._textContent = String(val); }
  _cloneShallow() {
    const c = new ShimCDATASection(this._textContent);
    c._ownerDocument = this._ownerDocument;
    return c;
  }
  get outerHTML() { return "<![CDATA[" + this._textContent + "]]>"; }
  get innerHTML() { return this._textContent; }
}

// ---------------------------------------------------------------------------
// Processing instruction node
// ---------------------------------------------------------------------------

class ShimProcessingInstruction extends ShimNode {
  constructor(target, data) {
    super(NODE_TYPE.PROCESSING_INSTRUCTION, target);
    this._target = target;
    this._textContent = data;
    this._localName = target;
  }
  get target() { return this._target; }
  get data() { return this._textContent; }
  set data(val) { this._textContent = String(val); }
  _cloneShallow() {
    const c = new ShimProcessingInstruction(this._target, this._textContent);
    c._ownerDocument = this._ownerDocument;
    return c;
  }
  get outerHTML() { return "<?" + this._target + " " + this._textContent + ">"; }
  get innerHTML() { return this._textContent; }
}

// ---------------------------------------------------------------------------
// Attribute node
// ---------------------------------------------------------------------------

class ShimAttr extends ShimNode {
  constructor(name, namespaceURI) {
    super(NODE_TYPE.ATTRIBUTE, name);
    this._name = name;
    this._value = "";
    this._namespaceURI = namespaceURI || XHTML_NS;
    this._localName = name;
  }
  get name() { return this._name; }
  get value() { return this._value; }
  set value(val) { this._value = String(val); }
  _cloneShallow() {
    const c = new ShimAttr(this._name, this._namespaceURI);
    c._value = this._value;
    c._ownerDocument = this._ownerDocument;
    return c;
  }
  get outerHTML() { return this._name + '="' + escapeAttr(this._value) + '"'; }
  get innerHTML() { return escapeAttr(this._value); }
}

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

  get children() {
    return this._childNodes.filter(c => c._nodeType === NODE_TYPE.ELEMENT);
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
    // Minimal: support tag name selectors and comma-separated lists
    const selectors = sel.split(",").map(s => s.trim().toLowerCase());
    const results = [];
    const walk = (node) => {
      for (const child of node._childNodes) {
        if (child._nodeType === NODE_TYPE.ELEMENT) {
          if (selectors.includes(child._localName)) results.push(child);
          walk(child);
        }
      }
    };
    walk(this);
    return results;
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
    return results;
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
    return results;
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
// Document
// ---------------------------------------------------------------------------

class ShimDocument extends ShimNode {
  constructor() {
    super(NODE_TYPE.DOCUMENT, "#document");
    this._localName = "#document";
    this._documentElement = null;
    this._body = null;
    this._head = null;
    this._implementation = new ShimImplementation(this);
    this._currentScript = null;
  }

  get documentElement() { return this._documentElement; }
  get body() { return this._body; }
  get head() { return this._head; }
  get implementation() { return this._implementation; }
  get currentScript() { return this._currentScript; }

  createElement(tagName) {
    if (tagName.toLowerCase() === "template") {
      const el = new ShimTemplateElement();
      el._ownerDocument = this;
      return el;
    }
    const el = new ShimElement(tagName);
    el._ownerDocument = this;
    return el;
  }
  createElementNS(ns, tagName) {
    const el = new ShimElement(tagName, ns);
    el._ownerDocument = this;
    return el;
  }
  createTextNode(data) {
    const t = new ShimText(data);
    t._ownerDocument = this;
    return t;
  }
  createComment(data) {
    const c = new ShimComment(data);
    c._ownerDocument = this;
    return c;
  }
  createDocumentFragment() {
    const f = new ShimDocumentFragment();
    f._ownerDocument = this;
    return f;
  }
  createCDATASection(data) {
    const c = new ShimCDATASection(data);
    c._ownerDocument = this;
    return c;
  }
  createProcessingInstruction(target, data) {
    const p = new ShimProcessingInstruction(target, data);
    p._ownerDocument = this;
    return p;
  }
  createAttribute(name) {
    const a = new ShimAttr(name.toLowerCase());
    a._ownerDocument = this;
    return a;
  }
  createAttributeNS(ns, name) {
    const a = new ShimAttr(name.toLowerCase(), ns);
    a._ownerDocument = this;
    return a;
  }
  createEvent() { return { initEvent() {} }; }
  createRange() {
    return {
      createContextualFragment() { return null; },
      selectNode() {}, selectNodeContents() {},
      setStart() {}, setEnd() {}, setStartBefore() {}, setEndBefore() {},
      cloneRange() { return this; }, detach() {}, expand() {}, collapse() {},
      collapseToPoint() {}, deleteContents() {}, extractContents() {},
      insertNode() {}, surroundContents() {},
      getBoundingClientRect() { return {}; }, getClientRects() { return []; },
      getStartPosition() { return {}; }, getEndPosition() { return {}; },
      isCollapsed() { return false; },
      commonAncestorContainer: null, startContainer: null, endContainer: null,
      startOffset: 0, endOffset: 0, cloneContents() { return null; },
    };
  }
  createTreeWalker() {
    return {
      currentNode: null, filter: null, root: null, whatToShow: 0,
      nextNode() { return null; }, previousNode() { return null; },
      nextAncestorNode() { return null; }, previousAncestorNode() { return null; },
      parentNode() { return null; }, firstChild() { return null; },
      lastChild() { return null; }, previousSibling() { return null; },
      nextSibling() { return null; },
    };
  }
  createNodeIterator(root, whatToShow, filter) {
    return new ShimNodeIterator(root, whatToShow, filter);
  }
  getElementById(id) { return null; }
  getElementsByTagName(name) {
    const results = [];
    const walk = (node) => {
      for (const child of node._childNodes) {
        if (child._nodeType === NODE_TYPE.ELEMENT) {
          if (name === "*" || child._localName === name.toLowerCase()) results.push(child);
          walk(child);
        }
      }
    };
    walk(this);
    return results;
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
    return results;
  }
  getElementsByName(name) { return []; }
  querySelector(sel) { return null; }
  querySelectorAll(sel) { return []; }
  normalize() {}
  hasFocus() { return false; }
  open() {}
  close() {}
  write() {}
  writeln() {}
  adoptNode(node) { return node; }
  importNode(node, deep) { return node.cloneNode(deep); }
  renameNode(node, ns, name) { return node; }
  elementFromPoint() { return null; }
  elementsFromPoint() { return []; }
  caretPositionFromPoint() { return null; }
  caretRangeFromPoint() { return null; }

  // Internal: parse an HTML string into a DocumentFragment.
  // This is a minimal HTML parser that handles the subset of HTML that
  // DOMPurify needs to sanitize (tags, attributes, text, comments).
  _parseHTML(html) {
    const frag = new ShimDocumentFragment();
    frag._ownerDocument = this;
    _parser().parseHTML(html, frag, this);
    return frag;
  }

  // Create a new document (for createHTMLDocument)
  _createNewDocument() {
    return new ShimDocument();
  }
}

// ---------------------------------------------------------------------------
// NodeIterator shim
// ---------------------------------------------------------------------------

class ShimNodeIterator {
  constructor(root, whatToShow, filter) {
    this._root = root;
    this._whatToShow = whatToShow || SHOW_ELEMENT;
    this._filter = filter || null;
    this._nodes = [];
    this._index = -1;
    this._collect(root);
  }

  get root() { return this._root; }
  get whatToShow() { return this._whatToShow; }
  get filter() { return this._filter; }
  get pointerBeforeReferenceNode() { return this._index === -1; }
  get referenceNode() { return this._index >= 0 ? this._nodes[this._index] : this._root; }

  _collect(node) {
    // Check if this node should be included
    if (this._shouldInclude(node)) {
      this._nodes.push(node);
    }
    for (const child of node._childNodes) {
      this._collect(child);
    }
  }

  _shouldInclude(node) {
    const type = node._nodeType;
    let show = false;
    if (type === NODE_TYPE.ELEMENT && (this._whatToShow & SHOW_ELEMENT)) show = true;
    if (type === NODE_TYPE.TEXT && (this._whatToShow & SHOW_TEXT)) show = true;
    if (type === NODE_TYPE.COMMENT && (this._whatToShow & SHOW_COMMENT)) show = true;
    if (type === NODE_TYPE.CDATA_SECTION && (this._whatToShow & SHOW_CDATA_SECTION)) show = true;
    if (type === NODE_TYPE.PROCESSING_INSTRUCTION && (this._whatToShow & SHOW_PROCESSING_INSTRUCTION)) show = true;
    if (!show) return false;
    if (this._filter) {
      if (typeof this._filter === "function") {
        const result = this._filter(node);
        if (result === FILTER_REJECT) return false;
        if (result === FILTER_ACCEPT) return true;
        // FILTER_SKIP: don't include this node but still traverse children
        return false;
      }
      if (typeof this._filter === "object" && typeof this._filter.acceptNode === "function") {
        const result = this._filter.acceptNode(node);
        if (result === FILTER_REJECT) return false;
        if (result === FILTER_ACCEPT) return true;
        return false;
      }
    }
    return true;
  }

  nextNode() {
    this._index++;
    return this._index < this._nodes.length ? this._nodes[this._index] : null;
  }

  previousNode() {
    this._index--;
    return this._index >= 0 ? this._nodes[this._index] : null;
  }
}

// ---------------------------------------------------------------------------
// DOMParser shim
// ---------------------------------------------------------------------------

class ShimDOMParser {
  parseFromString(str, type) {
    const doc = new ShimDocument();
    if (type === "text/html" || type === "text/xml" || type === "application/xml") {
      // Parse the HTML into the document
      const frag = doc._parseHTML(str);
      // Create a proper document structure
      const htmlEl = doc.createElement("html");
      const headEl = doc.createElement("head");
      const bodyEl = doc.createElement("body");
      htmlEl._ownerDocument = doc;
      headEl._ownerDocument = doc;
      bodyEl._ownerDocument = doc;
      doc._documentElement = htmlEl;
      doc._head = headEl;
      doc._body = bodyEl;
      // The document node itself must contain <html> so that tree walks
      // (getElementsByTagName, NodeIterator) can find body/head.
      doc.appendChild(htmlEl);
      htmlEl.appendChild(headEl);
      htmlEl.appendChild(bodyEl);
      // Move parsed content into body
      while (frag.firstChild) {
        bodyEl.appendChild(frag.firstChild);
      }
    }
    return doc;
  }
}

// ---------------------------------------------------------------------------
// MutationObserver shim (no-op)
// ---------------------------------------------------------------------------

class ShimMutationObserver {
  constructor(callback) {
    this._callback = callback;
  }
  observe(target, opts) {}
  disconnect() {}
  takeRecords() { return []; }
}

// ---------------------------------------------------------------------------
// Implementation shim
// ---------------------------------------------------------------------------

class ShimImplementation {
  constructor(doc) {
    this._doc = doc;
  }
  createHTMLDocument(title) {
    const doc = new ShimDocument();
    const htmlEl = doc.createElement("html");
    const headEl = doc.createElement("head");
    const bodyEl = doc.createElement("body");
    htmlEl._ownerDocument = doc;
    headEl._ownerDocument = doc;
    bodyEl._ownerDocument = doc;
    doc._documentElement = htmlEl;
    doc._head = headEl;
    doc._body = bodyEl;
    doc.appendChild(htmlEl);
    htmlEl.appendChild(headEl);
    htmlEl.appendChild(bodyEl);
    if (title) {
      const titleEl = doc.createElement("title");
      titleEl.textContent = title;
      headEl.appendChild(titleEl);
    }
    return doc;
  }
  hasFeature() { return true; }
  createDocument(ns, qn, dtype) {
    const doc = new ShimDocument();
    const htmlEl = doc.createElement(qn || "html");
    htmlEl._ownerDocument = doc;
    doc._documentElement = htmlEl;
    doc.appendChild(htmlEl);
    return doc;
  }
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
    DOMParser: ShimDOMParser,
    MutationObserver: ShimMutationObserver,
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
  ShimNodeIterator, ShimDOMParser, ShimMutationObserver, ShimImplementation,
};

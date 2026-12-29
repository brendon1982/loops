"use strict";

// The ShimDocument class of the DOM shim, extracted from dom-shim-dom.js
// (element and window code stayed there; the document had grown past the
// per-file line budget). dom-shim-dom.js requires this module and
// re-exports ShimDocument; dom-shim.js still re-exports it, so no
// consumer's require path changes.

const {
  NODE_TYPE,
  ShimNode,
} = require("./dom-shim-core.js");
const {
  ShimText, ShimComment, ShimCDATASection, ShimProcessingInstruction, ShimAttr,
} = require("./dom-shim-nodes.js");
const { makeNodeList } = require("./dom-shim-collections.js");
const { compileSelector } = require("./dom-shim-selectors.js");

// Lazy seams (see dom-shim-dom.js): the parser, utility shims, and the
// element-side classes resolve their circular references at call time,
// after every module has finished loading. Each seam is destructured
// into locals per call — `_dom().ShimElement` would read as a call on
// the class itself and throw "cannot be invoked without 'new'".
function _parser() { return require("./dom-shim-parser.js"); }
function _utils() { return require("./dom-shim-utils.js"); }
function _dom() { return require("./dom-shim-dom.js"); }

class ShimDocument extends ShimNode {
  constructor() {
    super(NODE_TYPE.DOCUMENT, "#document");
    this._localName = "#document";
    this._documentElement = null;
    this._body = null;
    this._head = null;
    this._implementation = new (_utils().ShimImplementation)(this);
    this._currentScript = null;
  }

  get documentElement() { return this._documentElement; }
  get body() { return this._body; }
  get head() { return this._head; }
  get implementation() { return this._implementation; }
  get currentScript() { return this._currentScript; }

  createElement(tagName) {
    if (tagName.toLowerCase() === "template") {
      const { ShimTemplateElement } = _dom();
      const el = new ShimTemplateElement();
      el._ownerDocument = this;
      return el;
    }
    const { ShimElement } = _dom();
    const el = new ShimElement(tagName);
    el._ownerDocument = this;
    return el;
  }
  createElementNS(ns, tagName) {
    const { ShimElement } = _dom();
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
    const { ShimDocumentFragment } = _dom();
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
    return new (_utils().ShimNodeIterator)(root, whatToShow, filter);
  }
  getElementById(id) {
    // Real traversal (a browser searches the whole document); the old
    // stub returned null unconditionally, which tests could mistake for
    // "element absent".
    const results = [];
    const walk = (node) => {
      for (const child of node._childNodes) {
        if (child._nodeType === NODE_TYPE.ELEMENT) {
          if (child.getAttribute("id") === id) return child;
          const found = walk(child);
          if (found) return found;
        }
      }
      return null;
    };
    return walk(this);
  }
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
  getElementsByName(name) {
    // Real traversal on the name attribute (a browser searches the
    // whole document); the old stub returned [] unconditionally.
    const results = [];
    const walk = (node) => {
      for (const child of node._childNodes) {
        if (child._nodeType === NODE_TYPE.ELEMENT) {
          if (child.getAttribute("name") === name) results.push(child);
          walk(child);
        }
      }
    };
    walk(this);
    return makeNodeList(results);
  }
  // Document-level queries route through the same selector engine as
  // element queries (the old stubs returned null/[] unconditionally).
  querySelector(sel) {
    return this.querySelectorAll(sel)[0] || null;
  }
  querySelectorAll(sel) {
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
    const { ShimDocumentFragment } = _dom();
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

module.exports = { ShimDocument };

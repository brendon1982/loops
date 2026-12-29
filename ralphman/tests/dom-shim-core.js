"use strict";

// Shared constants and the node base class of the DOM shim, extracted
// from the dom-shim monolith. dom-shim.js re-exports everything; the
// sibling modules (dom-shim-parser.js, dom-shim-dom.js) require this
// module for the constants and ShimNode.

const NODE_TYPE = {
  ELEMENT: 1,
  ATTRIBUTE: 2,
  TEXT: 3,
  CDATA_SECTION: 4,
  PROCESSING_INSTRUCTION: 7,
  COMMENT: 8,
  DOCUMENT: 9,
  DOCUMENT_FRAGMENT: 11,
};

const SHOW_ELEMENT = 1;
const SHOW_ATTRIBUTE = 2;
const SHOW_TEXT = 4;
const SHOW_CDATA_SECTION = 8;
const SHOW_ENTITY_REFERENCE = 16;
const SHOW_ENTITY = 32;
const SHOW_PROCESSING_INSTRUCTION = 64;
const SHOW_COMMENT = 128;
const SHOW_DOCUMENT = 256;
const SHOW_DOCUMENT_TYPE = 512;
const SHOW_DOCUMENT_FRAGMENT = 1024;
const SHOW_NOTATION = 2048;

const FILTER_ACCEPT = 1;
const FILTER_REJECT = 2;
const FILTER_SKIP = 3;

const XHTML_NS = "http://www.w3.org/1999/xhtml";

// ---------------------------------------------------------------------------
// Node base
// ---------------------------------------------------------------------------

class ShimNode {
  constructor(nodeType, nodeName) {
    this._nodeType = nodeType;
    this._nodeName = nodeName;
    this._childNodes = [];
    this._parentNode = null;
    this._ownerDocument = null;
    this._namespaceURI = XHTML_NS;
    this._prefix = null;
    this._localName = null;
    this._textContent = null; // for text/comment nodes
  }

  get nodeType() { return this._nodeType; }
  get nodeName() { return this._nodeName; }
  get parentNode() { return this._parentNode; }
  get childNodes() { return this._childNodes; }
  get firstChild() { return this._childNodes[0] || null; }
  get lastChild() { return this._childNodes[this._childNodes.length - 1] || null; }
  get nextSibling() {
    if (!this._parentNode) return null;
    const idx = this._parentNode._childNodes.indexOf(this);
    return this._parentNode._childNodes[idx + 1] || null;
  }
  get previousSibling() {
    if (!this._parentNode) return null;
    const idx = this._parentNode._childNodes.indexOf(this);
    return idx > 0 ? this._parentNode._childNodes[idx - 1] : null;
  }
  get ownerDocument() { return this._ownerDocument; }
  get namespaceURI() { return this._namespaceURI; }
  get prefix() { return this._prefix; }
  get localName() { return this._localName || this._nodeName.toLowerCase(); }

  get textContent() {
    if (this._nodeType === NODE_TYPE.TEXT || this._nodeType === NODE_TYPE.COMMENT ||
        this._nodeType === NODE_TYPE.CDATA_SECTION) {
      return this._textContent || "";
    }
    return this._childNodes.map(c => c.textContent).join("");
  }
  set textContent(val) {
    if (this._nodeType === NODE_TYPE.TEXT || this._nodeType === NODE_TYPE.COMMENT ||
        this._nodeType === NODE_TYPE.CDATA_SECTION) {
      this._textContent = String(val);
      return;
    }
    // Remove all children, then add a single text node
    this._childNodes = [];
    if (val !== "" && val !== null && val !== undefined) {
      const t = new ShimText(String(val));
      t._ownerDocument = this._ownerDocument;
      t._parentNode = this;
      this._childNodes.push(t);
    }
  }

  hasChildNodes() { return this._childNodes.length > 0; }

  appendChild(child) {
    if (child._parentNode) child._parentNode.removeChild(child);
    child._parentNode = this;
    child._ownerDocument = this._ownerDocument;
    this._childNodes.push(child);
    return child;
  }

  insertBefore(newNode, refNode) {
    if (!refNode) return this.appendChild(newNode);
    if (newNode._parentNode) newNode._parentNode.removeChild(newNode);
    newNode._parentNode = this;
    newNode._ownerDocument = this._ownerDocument;
    const idx = this._childNodes.indexOf(refNode);
    this._childNodes.splice(idx, 0, newNode);
    return newNode;
  }

  removeChild(child) {
    const idx = this._childNodes.indexOf(child);
    if (idx === -1) throw new Error("NotFoundError: node is not a child");
    this._childNodes.splice(idx, 1);
    child._parentNode = null;
    return child;
  }

  replaceChild(newChild, oldChild) {
    const idx = this._childNodes.indexOf(oldChild);
    if (idx === -1) throw new Error("NotFoundError: node is not a child");
    if (newChild._parentNode) newChild._parentNode.removeChild(newChild);
    newChild._parentNode = this;
    newChild._ownerDocument = this._ownerDocument;
    this._childNodes[idx] = newChild;
    oldChild._parentNode = null;
    return oldChild;
  }

  remove() {
    if (this._parentNode) this._parentNode.removeChild(this);
  }

  cloneNode(deep) {
    const clone = this._cloneShallow();
    if (deep) {
      for (const child of this._childNodes) {
        clone.appendChild(child.cloneNode(true));
      }
    }
    return clone;
  }

  _cloneShallow() {
    throw new Error("not implemented");
  }

  contains(other) {
    if (other === this) return true;
    for (const child of this._childNodes) {
      if (child.contains(other)) return true;
    }
    return false;
  }

  hasAttribute(name) {
    throw new Error("not implemented");
  }
  getAttribute(name) {
    throw new Error("not implemented");
  }
  setAttribute(name, value) {
    throw new Error("not implemented");
  }
  removeAttribute(name) {
    throw new Error("not implemented");
  }
  getAttributeNode(name) {
    throw new Error("not implemented");
  }
  removeAttributeNode(attr) {
    throw new Error("not implemented");
  }
  setAttributeNS(ns, name, value) {
    throw new Error("not implemented");
  }
  getAttributeNS(ns, name) {
    throw new Error("not implemented");
  }
  lookupPrefix(ns) { return null; }
  lookupNamespaceURI(prefix) { return null; }
  isSameNode(other) { return this === other; }
  isEqualNode(other) { return false; }
  compareDocumentPosition(other) { return 0; }
  getRootNode(opts) {
    let node = this;
    while (node._parentNode) node = node._parentNode;
    return node;
  }
  normalize() {
    // Merge adjacent text nodes
    const merged = [];
    for (const child of this._childNodes) {
      if (child._nodeType === NODE_TYPE.TEXT && merged.length > 0 &&
          merged[merged.length - 1]._nodeType === NODE_TYPE.TEXT) {
        merged[merged.length - 1]._textContent += child._textContent;
      } else {
        merged.push(child);
      }
    }
    this._childNodes = merged;
  }
  insertAdjacentElement(position, element) {
    // Minimal: only 'beforeend' and 'afterend'
    if (position === "beforeend") return this.appendChild(element);
    if (position === "afterend" && this._parentNode) {
      return this._parentNode.insertBefore(element, this.nextSibling);
    }
    return null;
  }
  insertAdjacentHTML(position, html) {
    // Minimal: parse and insert
    const frag = this._ownerDocument._parseHTML(html);
    if (position === "beforeend") {
      while (frag.firstChild) this.appendChild(frag.firstChild);
    } else if (position === "afterend" && this._parentNode) {
      let ref = this.nextSibling;
      while (frag.firstChild) this._parentNode.insertBefore(frag.firstChild, ref);
    }
  }
  insertAdjacentText(position, text) {
    const t = new ShimText(text);
    t._ownerDocument = this._ownerDocument;
    this.insertAdjacentElement(position === "afterbegin" ? "beforeend" : position, t);
  }
  // Query methods are NOT silently stubbed on the base class: a class
  // that does not implement them must fail loudly, not return null/[].
  // ShimElement and ShimDocument implement the real versions; a text
  // node or fragment reached by query-shaped code in a test throws here
  // (a browser has no querySelector on those either).
  querySelector(sel) {
    throw new Error(
      this.nodeName + " (nodeType " + this._nodeType +
      ") has no querySelector in the DOM shim — implement it on the class " +
      "or query from an element/document instead");
  }
  querySelectorAll(sel) {
    throw new Error(
      this.nodeName + " (nodeType " + this._nodeType +
      ") has no querySelectorAll in the DOM shim — implement it on the " +
      "class or query from an element/document instead");
  }
  getElementsByTagName(name) {
    throw new Error(
      this.nodeName + " (nodeType " + this._nodeType +
      ") has no getElementsByTagName in the DOM shim");
  }
  getElementsByClassName(name) {
    throw new Error(
      this.nodeName + " (nodeType " + this._nodeType +
      ") has no getElementsByClassName in the DOM shim");
  }
  normalize() {}
  attachShadow(opts) { return null; }
  get assignedSlot() { return null; }
  get part() { return null; }
  get shadowRoot() { return null; }
  get slot() { return null; }
}

module.exports = {
  NODE_TYPE, XHTML_NS,
  SHOW_ELEMENT, SHOW_ATTRIBUTE, SHOW_TEXT, SHOW_CDATA_SECTION,
  SHOW_ENTITY_REFERENCE, SHOW_ENTITY, SHOW_PROCESSING_INSTRUCTION,
  SHOW_COMMENT, SHOW_DOCUMENT, SHOW_DOCUMENT_TYPE,
  SHOW_DOCUMENT_FRAGMENT, SHOW_NOTATION,
  FILTER_ACCEPT, FILTER_REJECT, FILTER_SKIP,
  ShimNode,
};

"use strict";

// The leaf utility shims (NodeIterator, DOMParser, MutationObserver,
// Implementation) extracted from dom-shim-dom.js. ShimDocument and
// createShimWindow keep their lazy requires of this module (ShimDocument
// is fully defined by the time either constructs an instance), so the
// circular reference is never live at require time.

const {
  NODE_TYPE,
  SHOW_ELEMENT, SHOW_TEXT, SHOW_COMMENT,
  SHOW_CDATA_SECTION, SHOW_PROCESSING_INSTRUCTION,
  FILTER_ACCEPT, FILTER_REJECT,
} = require("./dom-shim-core.js");

function _document() { return require("./dom-shim-dom.js"); }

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
    const doc = new (_document().ShimDocument)();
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
    const doc = new (_document().ShimDocument)();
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
    const doc = new (_document().ShimDocument)();
    const htmlEl = doc.createElement(qn || "html");
    htmlEl._ownerDocument = doc;
    doc._documentElement = htmlEl;
    doc.appendChild(htmlEl);
    return doc;
  }
}


module.exports = {
  ShimNodeIterator, ShimDOMParser, ShimMutationObserver, ShimImplementation,
};
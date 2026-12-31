"use strict";

// The leaf shim node classes (text, comment, CDATA, processing
// instruction, attribute), extracted from dom-shim-dom.js. dom-shim-dom.js
// requires this module and re-exports these symbols; dom-shim-parser.js
// keeps its lazy require of dom-shim-dom.js (which forwards them).

const {
  NODE_TYPE, XHTML_NS,
  ShimNode,
} = require("./dom-shim-core.js");
const { escapeHTML, escapeAttr } = require("./dom-shim-parser.js");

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

module.exports = {
  ShimText, ShimComment, ShimCDATASection, ShimProcessingInstruction, ShimAttr,
};

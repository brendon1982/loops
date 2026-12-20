"use strict";

// Minimal DOM shim sufficient for DOMPurify 3.5.1 to run in a Node vm
// context without a real browser. This is NOT a general-purpose DOM —
// it implements only the subset of DOM APIs that DOMPurify's sanitize()
// path touches, with real tree semantics (childNodes, parentNode,
// attributes, serialization) so that parse → walk → mutate → serialize
// actually works.
//
// The shim is used by tests/load.js to provide a `window` for the
// vendored purify.min.js UMD build. It is NOT used by any client code.
//
// The implementation lives in sibling modules; this file is the stable
// entry point every consumer requires:
//
//   dom-shim-core.js    shared constants + the ShimNode base class
//   dom-shim-parser.js  minimal HTML parser + escaping helpers
//   dom-shim-dom.js     the DOM classes + createShimWindow

const core = require("./dom-shim-core.js");
const dom = require("./dom-shim-dom.js");

module.exports = {
  createShimWindow: dom.createShimWindow,
  ShimDocument: dom.ShimDocument,
  ShimElement: dom.ShimElement,
  ShimNode: core.ShimNode,
};

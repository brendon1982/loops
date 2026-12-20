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
//
// The implementation lives in sibling modules; this file is the stable
// entry point every test file requires:
//
//   harness-core.js    suite registry, expect DSL, runner
//   harness-dom.js     fake DOM elements (FakeElement/FakeNode, the
//                      HTML fragment parser)
//   harness-doc.js     fake document (buildDom, FakeResizeObserver,
//                      shared custom elements)
//   harness-network.js fake fetch (installFetch)

const core = require("./harness-core.js");
const dom = require("./harness-dom.js");
const doc = require("./harness-doc.js");
const network = require("./harness-network.js");

module.exports = {
  describe: core.describe, it: core.it,
  before: core.before, beforeEach: core.beforeEach,
  afterEach: core.afterEach, after: core.after,
  expect: core.expect, run: core.run, flush: core.flush,
  FakeElement: dom.FakeElement, FakeNode: dom.FakeNode,
  buildDom: doc.buildDom,
  sharedCustomElements: doc.sharedCustomElements,
  FakeResizeObserver: doc.FakeResizeObserver,
  installFetch: network.installFetch,
};

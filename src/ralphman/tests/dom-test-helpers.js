"use strict";

// Shared boot helper for the dom helper-layer test files
// (dom-elements, dom-lists, dom-messages, dom-toggles, dom-async).
// Extracted from the former monolithic dom.test.js so every split
// file boots the client module and the fake DOM the same way; the
// boot logic is identical to the original setup().

const { buildDom } = require("./harness.js");
const { loadClientModules } = require("./load.js");

// Boots static/js/dom.js against a fresh <body><div id="list"></div>
// fake DOM and returns the handles the per-area modules expose to
// their test bodies (dom, ctx, plus the commonly used helpers).
function setupDom() {
  const ctx = loadClientModules();
  const dom = buildDom('<body><div id="list"></div></body>');
  ctx.document = dom;
  return {
    dom,
    ctx,
    h: ctx.h,
    renderList: ctx.renderList,
    clear: ctx.clear,
    setTemplate: ctx.setTemplate,
  };
}

module.exports = { setupDom };

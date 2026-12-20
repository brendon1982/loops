"use strict";

// Tests for the tiny DOM helper layer (static/js/dom.js): message helpers and stream bookkeeping.
// Split from the former monolithic dom.test.js by area; shared boot
// fixtures live in dom-test-helpers.js. Every test moved verbatim.

const { describe, it, expect, run } = require("./harness.js");
const helpers = require("./dom-test-helpers.js");

// Per-boot handles; setup() fills them so the test bodies keep the
// exact names from the monolith.
let dom, ctx, h, renderList, clear, setTemplate;

function setup() {
  const got = helpers.setupDom();
  dom = got.dom; ctx = got.ctx; h = got.h;
  renderList = got.renderList; clear = got.clear; setTemplate = got.setTemplate;
}

describe("dom.js message helpers and stream bookkeeping", () => {
describe("isAtBottom() / scrollBottom()", () => {
  function scrollNode(scrollHeight, clientHeight, scrollTop) {
    const node = h("div");
    node.scrollHeight = scrollHeight;
    node.clientHeight = clientHeight;
    node.scrollTop = scrollTop;
    return node;
  }

  it("is true at the bottom and within the 40px threshold", () => {
    setup();
    expect(ctx.isAtBottom(scrollNode(1000, 500, 500))).toBeTruthy();
    expect(ctx.isAtBottom(scrollNode(1000, 500, 460))).toBeTruthy();
  });

  it("is false beyond the 40px threshold", () => {
    setup();
    expect(ctx.isAtBottom(scrollNode(1000, 500, 459))).toBeFalsy();
    expect(ctx.isAtBottom(scrollNode(1000, 500, 0))).toBeFalsy();
  });

  it("scrollBottom pins the container to the bottom", () => {
    setup();
    const node = scrollNode(1000, 500, 0);
    ctx.scrollBottom(node);
    expect(node.scrollTop).toBe(1000);
  });
});



describe("createSeqTracker()", () => {
  it("skips already-seen seqs and tracks the max", () => {
    setup();
    const tracker = ctx.createSeqTracker();
    expect(tracker.shouldProcess({ seq: 3 })).toBe(true);
    expect(tracker.shouldProcess({ seq: 3 })).toBe(false);
    expect(tracker.shouldProcess({ seq: 1 })).toBe(true);
    expect(tracker.lastSeq).toBe(3);
  });

  it("lets items without a seq through and resets", () => {
    setup();
    const tracker = ctx.createSeqTracker();
    expect(tracker.shouldProcess({})).toBe(true);
    tracker.shouldProcess({ seq: 7 });
    tracker.reset();
    expect(tracker.lastSeq).toBe(0);
    expect(tracker.shouldProcess({ seq: 7 })).toBe(true);
  });
});

});

run();

"use strict";

// Tests for the tiny DOM helper layer (static/js/dom.js): toggle and visibility helpers.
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

describe("dom.js toggle and visibility helpers", () => {
describe("makeToggle()", () => {
  it("starts collapsed and syncs aria-expanded on click", () => {
    setup();
    const trigger = h("button");
    const body = h("div");
    ctx.makeToggle(trigger, body);
    expect(body.hidden).toBe(true);
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
    trigger.click();
    expect(body.hidden).toBe(false);
    expect(trigger.getAttribute("aria-expanded")).toBe("true");
    trigger.click();
    expect(body.hidden).toBe(true);
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
  });

  it("honours the initial expanded state", () => {
    setup();
    const trigger = h("button");
    const body = h("div");
    ctx.makeToggle(trigger, body, { expanded: true });
    expect(body.hidden).toBe(false);
    expect(trigger.getAttribute("aria-expanded")).toBe("true");
  });

  it("calls onExpand only when the body becomes visible", () => {
    setup();
    let expands = 0;
    const trigger = h("button");
    const body = h("div");
    ctx.makeToggle(trigger, body, { onExpand: () => expands++ });
    trigger.click();
    expect(expands).toBe(1);
    trigger.click();
    expect(expands).toBe(1);
    trigger.click();
    expect(expands).toBe(2);
  });
});



describe("setHidden()", () => {
  it("shows and hides the node", () => {
    setup();
    const node = h("div");
    ctx.setHidden(node, true);
    expect(node.hidden).toBe(true);
    ctx.setHidden(node, false);
    expect(node.hidden).toBe(false);
  });

  it("coerces the argument to a boolean", () => {
    setup();
    const node = h("div");
    ctx.setHidden(node, undefined);
    expect(node.hidden).toBe(false);
    ctx.setHidden(node, 1);
    expect(node.hidden).toBe(true);
  });
});

});

run();

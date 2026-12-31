"use strict";

// Tests for the tiny DOM helper layer (static/js/dom.js): async load guarding.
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

describe("dom.js async load guarding", () => {
describe("loadGuarded()", () => {
  it("applies the fetched data when the selection is current", async () => {
    setup();
    const applied = [];
    const result = await ctx.loadGuarded(
      async () => ({ value: 42 }),
      (data) => applied.push(data),
      () => false);
    expect(result).toBe(true);
    expect(applied).toEqual([{ value: 42 }]);
  });

  it("skips the apply when the selection went stale", async () => {
    setup();
    const applied = [];
    const result = await ctx.loadGuarded(
      async () => ({ value: 42 }),
      (data) => applied.push(data),
      () => true);
    expect(result).toBe(false);
    expect(applied).toEqual([]);
  });

  it("applies null on failure (the fallback path)", async () => {
    setup();
    const applied = [];
    const result = await ctx.loadGuarded(
      async () => { throw new Error("boom"); },
      (data) => applied.push(data),
      () => false);
    expect(result).toBe(true);
    expect(applied).toEqual([null]);
  });

  it("routes failures to onError instead of the fallback apply", async () => {
    setup();
    const applied = [];
    const errors = [];
    const result = await ctx.loadGuarded(
      async () => { throw new Error("boom"); },
      (data) => applied.push(data),
      () => false,
      (err) => errors.push(err.message));
    expect(result).toBe(true);
    expect(applied).toEqual([]);
    expect(errors).toEqual(["boom"]);
  });

  it("skips both apply and onError when the failure is stale", async () => {
    setup();
    const applied = [];
    const errors = [];
    const result = await ctx.loadGuarded(
      async () => { throw new Error("boom"); },
      (data) => applied.push(data),
      () => true,
      (err) => errors.push(err.message));
    expect(result).toBe(false);
    expect(applied).toEqual([]);
    expect(errors).toEqual([]);
  });
});
});

run();

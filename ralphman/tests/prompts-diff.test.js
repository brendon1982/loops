"use strict";

// Tests for the Prompts screen's Diff tab: the word-level diff
// engine (splitWords, wordDiff, splitSections) and the DOM renderer
// (renderPromptsDiff). Shared boot/fixtures live in
// prompts-view-test-helpers.js.

const { describe, it, expect, run } = require("./harness.js");
const { buildDom } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");
const H = require("./prompts-view-test-helpers.js");

const INDEX_HTML = assembleIndexHtml();

// Helper to load modules with a document context set up.
function loadWithDom() {
  const dom = buildDom(INDEX_HTML);
  const ctx = loadClientModules();
  ctx.document = dom;
  return { dom, ctx };
}

// JSON round-trip to compare VM-context arrays with plain arrays
// (the VM's Array.prototype differs from this context's).
function plainJSON(arr) {
  return JSON.parse(JSON.stringify(arr));
}

describe("Prompts screen: diff engine (unit)", () => {

  it("splitWords tokenizes keeping trailing whitespace", () => {
    const { ctx } = loadWithDom();
    expect(plainJSON(ctx.splitWords("hello world")))
      .toEqual(["hello ", "world"]);
    expect(plainJSON(ctx.splitWords(""))).toEqual([]);
    expect(plainJSON(ctx.splitWords(null))).toEqual([]);
  });

  it("splitSections splits on blank-line boundaries", () => {
    const { ctx } = loadWithDom();
    expect(plainJSON(ctx.splitSections("a\n\nb\n\nc")))
      .toEqual(["a", "b", "c"]);
    expect(plainJSON(ctx.splitSections(""))).toEqual([""]);
    expect(plainJSON(ctx.splitSections(null))).toEqual([""]);
  });

  it("wordDiff of identical texts produces a single same part", () => {
    const { ctx } = loadWithDom();
    const parts = ctx.wordDiff("a b c", "a b c");
    expect(parts).toHaveLength(1);
    expect(parts[0].kind).toBe("same");
    expect(parts[0].text).toBe("a b c");
  });

  it("wordDiff of one word change yields same/del/ins parts", () => {
    const { ctx } = loadWithDom();
    const parts = ctx.wordDiff("a b c", "a x c");
    // Key invariant: rejoining same+del reproduces a, same+ins reproduces b.
    const fromA = parts.filter((p) => p.kind === "same" || p.kind === "del")
      .map((p) => p.text).join("");
    const fromB = parts.filter((p) => p.kind === "same" || p.kind === "ins")
      .map((p) => p.text).join("");
    expect(fromA).toBe("a b c");
    expect(fromB).toBe("a x c");
    // There must be both a del and an ins part for the changed word.
    expect(parts.some((p) => p.kind === "del")).toBeTruthy();
    expect(parts.some((p) => p.kind === "ins")).toBeTruthy();
  });

  it("wordDiff of completely different texts", () => {
    const { ctx } = loadWithDom();
    const parts = ctx.wordDiff("foo", "bar");
    const fromA = parts.filter((p) => p.kind === "same" || p.kind === "del")
      .map((p) => p.text).join("");
    const fromB = parts.filter((p) => p.kind === "same" || p.kind === "ins")
      .map((p) => p.text).join("");
    expect(fromA).toBe("foo");
    expect(fromB).toBe("bar");
    expect(parts.every((p) => p.kind !== "same")).toBeTruthy();
  });

  it("wordDiff of empty vs non-empty", () => {
    const { ctx } = loadWithDom();
    const parts = ctx.wordDiff("", "hello");
    expect(parts.every((p) => p.kind === "ins")).toBeTruthy();
    expect(parts.map((p) => p.text).join("")).toBe("hello");
  });
});

describe("Prompts screen: diff renderer (DOM)", () => {
  let dom, mod, fetchCalls, settle;

  async function boot() {
    const h = H.setup(null, { hash: "#prompts/chat" });
    dom = h.dom; mod = h.mod; fetchCalls = h.fetchCalls;
    settle = h.settle;
    await settle();
  }

  const body = () => dom.getElementById("prompts-tab-body");

  it("diff tab shows sections from the chat fixture", async () => {
    await boot();
    // Click the Diff tab.
    const tabs = [...dom.getElementById("prompts-tabs").children]
      .filter((b) => b.tagName === "BUTTON");
    const diffTab = tabs.find((b) => b.textContent === "Diff");
    diffTab.click();
    await settle();
    // The diff wraps the chat's 3 sections.
    const diffWrap = body().querySelector(".prompts-diff");
    expect(diffWrap).toBeTruthy();
    const messageHeads = body().querySelectorAll(".prompts-message-head");
    expect(messageHeads).toHaveLength(1);
    // 3 sections: section 1 (identity) unchanged, section 2 (workspace)
    // changed, section 3 (tool_specs) unchanged.
    const sections = body().querySelectorAll(".prompts-diff-section");
    expect(sections).toHaveLength(3);
    // Unchanged sections carry the collapsed marker.
    const unchanged = body().querySelectorAll(".prompts-diff-unchanged");
    expect(unchanged).toHaveLength(2);
    // Changed section: the workspace section.
    const changed = body().querySelectorAll(".prompts-diff-changed");
    expect(changed).toHaveLength(1);
  });

  it("changed section renders del/ins spans on expand", async () => {
    await boot();
    const tabs = [...dom.getElementById("prompts-tabs").children]
      .filter((b) => b.tagName === "BUTTON");
    tabs.find((b) => b.textContent === "Diff").click();
    await settle();
    // Find the changed section's toggle button and expand it.
    const changedSection = body().querySelector(".prompts-diff-changed");
    expect(changedSection).toBeTruthy();
    const toggle = changedSection.querySelector(".prompts-diff-toggle");
    expect(toggle).toBeTruthy();
    // Body should be hidden initially.
    const diffBody = changedSection.querySelector(".prompts-diff-body");
    expect(diffBody.hidden).toBeTruthy();
    // Expand it.
    toggle.click();
    await settle();
    expect(diffBody.hidden).toBeFalsy();
    // The body should contain del and ins spans.
    const delSpans = diffBody.querySelectorAll(".prompts-diff-del");
    const insSpans = diffBody.querySelectorAll(".prompts-diff-ins");
    expect(delSpans.length >= 1).toBeTruthy();
    expect(insSpans.length >= 1).toBeTruthy();
  });

  it("unchanged sections show char count and 'unchanged' label", async () => {
    await boot();
    const tabs = [...dom.getElementById("prompts-tabs").children]
      .filter((b) => b.tagName === "BUTTON");
    tabs.find((b) => b.textContent === "Diff").click();
    await settle();
    const unchangedSections = body().querySelectorAll(".prompts-diff-unchanged");
    // First unchanged section (identity): should contain "(unchanged, N chars)"
    const firstText = unchangedSections[0].querySelector(
      ".prompts-diff-toggle").textContent;
    expect(firstText).toMatch(/unchanged/);
    expect(firstText).toMatch(/chars/);
  });

  it("renderPromptsDiff with null renders 'Not loaded.'", () => {
    const { ctx } = loadWithDom();
    const result = ctx.renderPromptsDiff(null, null);
    expect(result.querySelector(".meta").textContent).toBe("Not loaded.");
  });

  it("renderPromptsDiff with error renders the error message", () => {
    const { ctx } = loadWithDom();
    const result = ctx.renderPromptsDiff(
      { error: "bad request" }, { error: "bad request" });
    expect(result.querySelector(".prompts-render-error").textContent)
      .toBe("bad request");
  });

  it("renderPromptsDiff with empty messages renders 'No renders'", () => {
    const { ctx } = loadWithDom();
    const result = ctx.renderPromptsDiff({ messages: [] }, { messages: [] });
    expect(result.querySelector(".meta").textContent)
      .toBe("No renders to compare.");
  });

  it("renderPromptsDiff compares sections word-by-word", () => {
    const { ctx } = loadWithDom();
    const current = {
      messages: [{ name: "system_prompt", text: "hello world\n\nfoo bar" }],
    };
    const fallback = {
      messages: [{ name: "system_prompt", text: "hello world\n\nfoo baz" }],
    };
    const result = ctx.renderPromptsDiff(current, fallback);
    const sections = result.querySelectorAll(".prompts-diff-section");
    expect(sections).toHaveLength(2);
    // First section (hello world) unchanged.
    expect(sections[0].hasClass("prompts-diff-unchanged")).toBeTruthy();
    // Second section (foo bar vs foo baz) changed.
    expect(sections[1].hasClass("prompts-diff-changed")).toBeTruthy();
  });
});

run();
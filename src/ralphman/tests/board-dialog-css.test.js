"use strict";

// Tests for the board view: dialog overflow bounds (CSS audit).
// Split from the former monolithic board-feature-dialog.test.js by
// area; every test moved verbatim. These read the stylesheets and the
// markup directly (the same approach as css.test.js) -- the fake DOM
// has no layout engine.

const { describe, it, expect, run } = require("./harness.js");
const fs = require("fs");
const path = require("path");

function readBoardCss() {
  // Dialog chrome lives in board-dialogs.css; the tab content
  // (events thread, description card, Goal-tab blocks) lives in
  // board-events.css. Both are part of the dialog contract.
  const dir = path.join(__dirname, "..", "static", "css");
  return fs.readFileSync(path.join(dir, "board-dialogs.css"), "utf-8") +
    "\n" + fs.readFileSync(path.join(dir, "board-events.css"), "utf-8");
}

function ruleBody(css, selector) {
  const re = new RegExp(
    "(?:^|[},])\\s*" + selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") +
    "\\s*\\{([^}]*)\\}", "m");
  const m = re.exec(css);
  return m ? m[1] : null;
}

function expectBounded(css, selector) {
  const body = ruleBody(css, selector);
  expect(body).toBeTruthy();
  // Grows into the dialog's leftover height but shrinks below its
  // content, so it never forces the dialog taller than max-height.
  expect(body).toMatch(/flex: (1|0 1)/);
  // min-height: 0 is what lets a flex child actually shrink below
  // its content box (the default min-height: auto would not).
  expect(body).toContain("min-height: 0");
  expect(body).toContain("overflow-y: auto");
}

describe("Board view: dialog overflow bounds (CSS audit)", () => {
  // -- dialog overflow bounds (CSS audit) ------------------------------------
  //
  // Every scrollable region of both dialogs must be BOUNDED (flex sizing
  // plus overflow) so long content scrolls inside its card instead of
  // growing the dialog and pushing the dialog chrome off-screen. The fake DOM
  // has no layout engine, so these assert on the stylesheets and the
  // markup directly (the same approach as css.test.js).
  
  const fs = require("fs");
  it("the feature dialog's tab sections are bounded, scrollable cards", () => {
    const css = readBoardCss();
    // Goals and history share .board-dialog-section.
    expectBounded(css, ".board-dialog-section");
    // The markup: each tab section carries the class.
    const html = fs.readFileSync(
      path.join(__dirname, "..", "static", "partials", "view-board.html"),
      "utf-8");
    for (const id of ["feature-goals", "feature-history"]) {
      const sectionRe = new RegExp(
        'id="' + id + '"[^>]*class="[^"]*board-dialog-section');
      expect(sectionRe.test(html)).toBe(true);
    }
  });
  
  it("the feature description is a bounded card under the tabs", () => {
    const css = readBoardCss();
    const body = ruleBody(css, ".board-feature-description");
    expect(body).toBeTruthy();
    // Card look comes from the shared .inset-card class (partial
    // class list; the chrome lives in components.css) — the surface
    // rule only owns its sizing deltas.
    const comps = fs.readFileSync(
      path.join(__dirname, "..", "static", "css", "components.css"), "utf-8");
    const chrome = ruleBody(comps, ".inset-card");
    expect(chrome).toContain("background: var(--bg)");
    expect(chrome).toContain("border: 1px solid var(--border)");
    expect(chrome).toContain("border-radius: 8px");
    // Bounded: capped height + internal scrolling, never the whole dialog.
    expect(body).toMatch(/max-height: /);
    expect(body).toContain("overflow-y: auto");
    // The section below it keeps flex: 1 and absorbs the rest.
    expectBounded(css, ".board-dialog-section");
  });
  
  it("the hidden description collapses fully, with no card or gap", () => {
    const css = readBoardCss();
    const collapsed = ruleBody(css, ".board-feature-description[hidden]");
    expect(collapsed).toBeTruthy();
    expect(collapsed).toContain("display: none");
    // No stray margin/padding/border when the block is hidden.
    expect(collapsed).toContain("margin: 0");
    expect(collapsed).toContain("padding: 0");
    expect(collapsed).toContain("border: 0");
    // And the shared [hidden] rule (base.css) is what actually wins.
    const base = fs.readFileSync(
      path.join(__dirname, "..", "static", "css", "base.css"), "utf-8");
    const hiddenRule = ruleBody(base, "[hidden]");
    expect(hiddenRule).toContain("display: none !important");
  });
  
  it("the goal dialog's tab sections are bounded, scrollable cards", () => {
    const css = readBoardCss();
    // Goal tab: the detail card.
    expectBounded(css, ".board-dialog-section");
    // Events tab: the wrapper is bounded so the thread inside scrolls
    // and the dialog chrome stays pinned.
    const wrap = ruleBody(css, ".board-events-wrap");
    expect(wrap).toBeTruthy();
    expect(wrap).toMatch(/flex: 1/);
    expect(wrap).toContain("min-height: 0");
    expect(wrap).toContain("overflow: hidden");
    expectBounded(css, ".board-events");
    // History tab.
    expectBounded(css, ".board-history");
  });
  
  it("the dialog chrome rows cannot be squeezed by a tall dialog", () => {
    const css = readBoardCss();
    // The dialog header is a flex row: default shrink would compress
    // it when the content overflows, so it is pinned with flex: none.
    // The tab row carries the shared .tab-row class (components.css),
    // which pins itself the same way.
    const header = ruleBody(css, ".board-dialog-header");
    expect(header).toBeTruthy();
    expect(header).toContain("flex: none");
    const comps = fs.readFileSync(
      path.join(__dirname, "..", "static", "css", "components.css"), "utf-8");
    const tabRow = ruleBody(comps, ".tab-row");
    expect(tabRow).toBeTruthy();
    expect(tabRow).toContain("flex: none");
  });
  
  it("the header action cluster is pinned top-right and never wraps", () => {
    const css = readBoardCss();
    // The header row never wraps: the cluster cannot drop below the
    // title; the title loses the leftover space instead (truncates with
    // an ellipsis in its own narrowed column).
    const header = ruleBody(css, ".board-dialog-header");
    expect(header).toBeTruthy();
    expect(header).toContain("flex-wrap: nowrap");
    const title = ruleBody(css, ".board-dialog-header .board-dialog-title");
    expect(title).toBeTruthy();
    expect(title).toContain("flex: 1");
    expect(title).toContain("min-width: 0");
    expect(title).toContain("text-overflow: ellipsis");
    // The cluster itself: fixed width, never wrapping, never shrinking.
    const cluster = ruleBody(css, ".board-dialog-header .btn-cluster");
    expect(cluster).toBeTruthy();
    expect(cluster).toContain("flex: 0 0 auto");
    expect(cluster).toContain("flex-wrap: nowrap");
  });
});

run();

"use strict";

// Tests for the board view: feature cards and drag-and-drop.
// Split from the former monolithic board test file by area; shared
// fixtures live in board-fixtures.js. Every test moved verbatim.

const { describe, it, expect, flush, run } = require("./harness.js");
const fs = require("fs");
const path = require("path");
const { feature, goal, FEATURES, FEATURE_HISTORY,
  SYSTEM_STOPPED, SYSTEM_RUNNING, SYSTEM_HALTED,
  INDEX_HTML, bootBoard, toastTexts } = require("./board-fixtures.js");

// Per-boot handles; setup() fills them so the test bodies keep the
// exact names from the monolith.
let dom, ctx, board, confirmDialog, fetchMock, streamStub;

function setup(routes) {
  ({ dom, ctx, board, confirmDialog, fetchMock, streamStub } =
    bootBoard(routes));
}

function calls(method, urlPart) {
  return fetchMock.calls.filter((c) => c.method === method
    && String(c.url).includes(urlPart));
}

function featureDiv(column, id) {
  return Array.from(dom.getElementById("board-col-" + column).children)
    .find((c) => c.dataset.featureId === id);
}

// The card's header row: the title plus the three-dots flyout
// trigger (the card's actions live in the flyout's menu).
function headerOf(card) {
  return Array.from(card.children)
    .find((c) => c.hasClass("board-card-header"));
}

describe("feature cards and drag-and-drop", () => {
  // -- rendering -------------------------------------------------------------
  
  it("renders one feature card per status column", async () => {
    setup();
    await board.refresh();
    expect(dom.getElementById("board-col-draft").children).toHaveLength(1);
    expect(dom.getElementById("board-col-running").children).toHaveLength(3);
    expect(dom.getElementById("board-col-complete").children).toHaveLength(1);
    expect(dom.getElementById("board-col-attention")).toBeNull();
    expect(featureDiv("draft", "f1").textContent).toContain("Draft feature");
  });
  
  it("renders features in server order within a column", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: { features: [
        feature("f1", "draft", "First", 1),
        feature("f2", "draft", "Second", 2),
      ] } },
    ]);
    await board.refresh();
    const draft = dom.getElementById("board-col-draft").children;
    expect(draft).toHaveLength(2);
    expect(draft[0].dataset.featureId).toBe("f1");
    expect(draft[1].dataset.featureId).toBe("f2");
  });
  
  it("shows a truncated description on the feature card", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: { features: [
        feature("f1", "draft", "T", 1, { description: "x".repeat(300) }),
      ] } },
    ]);
    await board.refresh();
    const desc = Array.from(featureDiv("draft", "f1").children)
      .find((c) => c.hasClass("board-card-desc"));
    expect(desc).toBeTruthy();
    expect(desc.textContent.length <= 160).toBeTruthy();
    expect(desc.textContent.endsWith("\u2026")).toBeTruthy();
  });
  
  it("shows the needs-attention indicator", async () => {
    setup();
    await board.refresh();
    const attention = Array.from(featureDiv("running", "f5").children)
      .find((c) => c.hasClass("board-feature-attention"));
    expect(attention).toBeTruthy();
    expect(attention.textContent).toContain("needs attention");
    // Keyed rendering keeps the node and hides it instead of removing it.
    const none = Array.from(featureDiv("draft", "f1").children)
      .find((c) => c.hasClass("board-feature-attention"));
    expect(none.hidden).toBe(true);
  });
  
  it("shows the goal count and per-column summary", async () => {
    setup();
    await board.refresh();
    const summary = Array.from(featureDiv("draft", "f1").children)
      .find((c) => c.hasClass("board-feature-summary"));
    expect(summary.textContent).toBe("2 goals: 1 backlog, 1 todo");
    const empty = featureDiv("complete", "f4");
    const emptySummary = Array.from(empty.children)
      .find((c) => c.hasClass("board-feature-summary"));
    expect(emptySummary.textContent).toBe("1 goal: 1 done");
  });
  
  it("shows 'No goals' for a feature without goals", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: { features: [
        feature("f1", "draft", "Empty", 1),
      ] } },
    ]);
    await board.refresh();
    const summary = Array.from(featureDiv("draft", "f1").children)
      .find((c) => c.hasClass("board-feature-summary"));
    expect(summary.textContent).toBe("No goals");
  });
  
  it("nests the feature's goals as compact rows with column state", async () => {
    setup();
    await board.refresh();
    const card = featureDiv("draft", "f1");
    const goals = Array.from(card.children).find((c) => c.hasClass("board-feature-goals"));
    expect(goals).toBeTruthy();
    expect(goals.children).toHaveLength(2);
    const row = goals.children[0];
    expect(row.dataset.goalId).toBe("g1");
    expect(row.textContent).toContain("Backlog goal");
    expect(row.textContent).toContain("backlog");
  });
  
  it("marks failed goals with a failed indicator", async () => {
    setup();
    await board.refresh();
    const goals = Array.from(featureDiv("running", "f5").children)
      .find((c) => c.hasClass("board-feature-goals"));
    const failed = Array.from(goals.children[0].children)
      .find((c) => c.hasClass("board-goal-failed"));
    expect(failed).toBeTruthy();
    expect(failed.textContent).toContain("failed");
  });
  
  it("every feature card is draggable", async () => {
    setup();
    await board.refresh();
    for (const column of ["draft", "running", "complete"]) {
      const card = dom.getElementById("board-col-" + column).children[0];
      expect(card.draggable).toBe(true);
    }
  });

  it("board cards keep the pointer cursor (dragging does not change it)", () => {
    // Structural CSS assertion (the css.test.js idiom): a card is a
    // clickable action target, so it shows the pointer cursor even
    // though it is also drag-reorderable -- the sheet must define no
    // grab cursor for .board-card, and the base .board-card rule must
    // carry cursor: pointer.
    const css = fs.readFileSync(
      path.join(__dirname, "..", "static", "css", "board-cards.css"), "utf-8");
    expect(css).not.toMatch(/\.board-card[^{]*\{[^}]*cursor:\s*grab/);
    const base = /\.board-card\s*\{([^}]*)\}/.exec(css);
    expect(base).toBeTruthy();
    expect(base[1]).toMatch(/cursor:\s*pointer/);
  });
  
  it("the feature card's header carries only the title and the flyout trigger", async () => {
    setup();
    await board.refresh();
    for (const [column, id] of [["running", "f2"], ["draft", "f1"]]) {
      const card = featureDiv(column, id);
      const header = headerOf(card);
      expect(header).toBeTruthy();
      // The header row carries the card title and the three-dots
      // trigger — and nothing else: the header's action buttons are
      // gone (the card's actions live in the flyout's menu).
      const title = Array.from(header.children)
        .find((c) => c.hasClass("board-card-title"));
      expect(title).toBeTruthy();
      const trigger = Array.from(header.children)
        .find((c) => c.hasClass("board-card-flyout-button"));
      expect(trigger).toBeTruthy();
      expect(header.children).toHaveLength(2);
    }
  });
  
  // Regression: icon() returns an HTML string. Passing it as a direct h()
  // child would make h() create a TEXT node, rendering the raw <svg>
  // markup as visible text. Icons must render via the html: prop (a real
  // element tree, no text leak).
  it("icon sites render real svg elements, never raw markup text", async () => {
    setup();
    await board.refresh();
    // Collect every icon-bearing site on the feature cards: the
    // flagged card's needs-attention indicator and nested
    // failed-goal indicator (built the same way), plus another
    // running card's flyout trigger (the header's other icon site).
    const stop = Array.from(headerOf(featureDiv("running", "f2")).children)
      .find((c) => c.hasClass("board-card-flyout-button"));
    const attention = Array.from(featureDiv("running", "f5").children)
      .find((c) => c.hasClass("board-feature-attention"));
    const goals = Array.from(featureDiv("running", "f5").children)
      .find((c) => c.hasClass("board-feature-goals"));
    const failed = Array.from(goals.children[0].children)
      .find((c) => c.hasClass("board-goal-failed"));
    for (const site of [stop, attention, failed]) {
      expect(site).toBeTruthy();
      // The icon position holds a real <svg> element (innerHTML-built),
      // not a text node of raw markup.
      const svg = site.find((node) => node.tagName === "SVG");
      expect(svg).toBeTruthy();
      expect(svg.hasClass("icon")).toBe(true);
      // The labeled sites (attention, failed) carry visible text, and
      // the icon-only Stop button carries none. Either way, no visible
      // text node may contain raw markup ("<svg" would be the leak;
      // "icon-" catches attribute fragments).
      const textNodes = site.findAll((node) => node.tagName === "#TEXT");
      if (site === stop) {
        expect(textNodes).toHaveLength(0);
        expect(stop.title).toContain("Feature actions");
      } else {
        expect(textNodes.length > 0).toBe(true);
      }
      for (const text of textNodes) {
        expect(text.textContent).not.toContain("<svg");
        expect(text.textContent).not.toContain("icon-");
      }
    }
  });
  
  // -- drag and drop ----------------------------------------------------------
  
  it("dragging a feature onto another column calls the move endpoint", async () => {
    setup();
    await board.refresh();
    const runningList = dom.getElementById("board-col-running");
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    featureDiv("draft", "f1").listeners.dragstart[0](dragEvent);
    runningList.listeners.dragover[0]({ dataTransfer: {}, preventDefault() {} });
    runningList.listeners.drop[0](dragEvent);
    await flush();
    const moveCalls = calls("POST", "/api/board/features/f1/move");
    expect(moveCalls).toHaveLength(1);
    // The position is past the last feature in the target column: f5
    // (position 5) is last now that f3 and f5 share the running
    // column, so f1 lands at 6.
    expect(JSON.parse(moveCalls[0].options.body)).toEqual({ status: "running", position: 6 });
  });
  
  it("dropping a feature in its own column does not call the move endpoint", async () => {
    setup();
    await board.refresh();
    const draftList = dom.getElementById("board-col-draft");
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    featureDiv("draft", "f1").listeners.dragstart[0](dragEvent);
    draftList.listeners.drop[0](dragEvent);
    await flush();
    expect(calls("POST", "/move")).toHaveLength(0);
  });
  
  it("a refused move (loop in flight) toasts the error and refreshes", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "POST", url: /\/move/, status: 409,
        body: { error: "Cannot move a feature out of running while one of its goal loops is in flight; stop the feature first." } },
    ]);
    await board.refresh();
    const draftList = dom.getElementById("board-col-draft");
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    // Simulate a drag that started from running but the drop lands on
    // draft: the server refuses the move while the loop is in flight.
    board.state.dragging = { id: "f2", from: "running" };
    draftList.listeners.drop[0](dragEvent);
    await flush();
    expect(toastTexts(dom).join("\n"))
      .toContain("Cannot move a feature out of running");
    // The refresh after the failed move keeps the control flow.
    expect(calls("GET", "/api/board/features")).toHaveLength(2);
  });
  
});

run();

"use strict";

// Tests for the board view: feature cards and drag-and-drop.
// Split from the former monolithic board test file by area; shared
// fixtures live in board-fixtures.js. Every test moved verbatim.

const { describe, it, expect, flush, run } = require("./harness.js");
const { feature, goal, FEATURES, FEATURE_HISTORY,
  SYSTEM_STOPPED, SYSTEM_RUNNING, SYSTEM_HALTED,
  INDEX_HTML, bootBoard } = require("./board-fixtures.js");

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

// The card's header row holds the title and the Stop control; look
// there for the stop button instead of flat-scanning card children.
function stopButton(card) {
  const header = Array.from(card.children)
    .find((c) => c.hasClass("board-card-header"));
  return Array.from(header.children)
    .find((c) => c.hasClass("board-card-stop"));
}

describe("feature cards and drag-and-drop", () => {
  // -- rendering -------------------------------------------------------------
  
  it("renders one feature card per status column", async () => {
    setup();
    await board.refresh();
    expect(dom.getElementById("board-col-draft").children).toHaveLength(1);
    expect(dom.getElementById("board-col-running").children).toHaveLength(1);
    expect(dom.getElementById("board-col-complete").children).toHaveLength(1);
    expect(dom.getElementById("board-col-attention").children).toHaveLength(2);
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
    const attention = Array.from(featureDiv("attention", "f5").children)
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
    const goals = Array.from(featureDiv("attention", "f5").children)
      .find((c) => c.hasClass("board-feature-goals"));
    const failed = Array.from(goals.children[0].children)
      .find((c) => c.hasClass("board-goal-failed"));
    expect(failed).toBeTruthy();
    expect(failed.textContent).toContain("failed");
  });
  
  it("every feature card is draggable", async () => {
    setup();
    await board.refresh();
    for (const column of ["draft", "running", "complete", "attention"]) {
      const card = dom.getElementById("board-col-" + column).children[0];
      expect(card.draggable).toBe(true);
    }
  });
  
  it("running features get a Stop button, other columns do not", async () => {
    setup();
    await board.refresh();
    const stop = stopButton(featureDiv("running", "f2"));
    expect(stop).toBeTruthy();
    // Keyed rendering keeps the node and hides it instead of removing it.
    const draftStop = stopButton(featureDiv("draft", "f1"));
    expect(draftStop.hidden).toBe(true);
  });
  
  it("the feature card's Stop button lives in the card's header row", async () => {
    setup();
    await board.refresh();
    for (const [column, id] of [["running", "f2"], ["draft", "f1"]]) {
      const card = featureDiv(column, id);
      const header = Array.from(card.children)
        .find((c) => c.hasClass("board-card-header"));
      expect(header).toBeTruthy();
      // The header row carries the card title and the Stop control;
      // the Stop button is no longer a card-level child.
      const title = Array.from(header.children)
        .find((c) => c.hasClass("board-card-title"));
      expect(title).toBeTruthy();
      const stop = Array.from(header.children)
        .find((c) => c.hasClass("board-card-stop"));
      expect(stop).toBeTruthy();
      expect(stop.hasClass("danger")).toBe(true);
      expect(stop.hasClass("icon-only")).toBe(true);
      expect(Array.from(card.children)
        .some((c) => c.hasClass("board-card-stop"))).toBe(false);
    }
  });
  
  // Regression: icon() returns an HTML string. Passing it as a direct h()
  // child would make h() create a TEXT node, rendering the raw <svg>
  // markup as visible text. Icons must render via the html: prop (a real
  // element tree, no text leak).
  it("icon sites render real svg elements, never raw markup text", async () => {
    setup();
    await board.refresh();
    // Collect every icon-bearing site on the running feature card: the
    // Stop button's icon span, plus the attention card's needs-attention
    // indicator and nested failed-goal indicator (the other sites built
    // the same way).
    const stop = stopButton(featureDiv("running", "f2"));
    const attention = Array.from(featureDiv("attention", "f5").children)
      .find((c) => c.hasClass("board-feature-attention"));
    const goals = Array.from(featureDiv("attention", "f5").children)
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
        expect(stop.title).toContain("Stop");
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
    expect(JSON.parse(moveCalls[0].options.body)).toEqual({ status: "running", position: 3 });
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
  
  it("a refused move (loop in flight) shows the error and refreshes", async () => {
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
    expect(dom.getElementById("board-message").textContent)
      .toContain("Cannot move a feature out of running");
    expect(dom.getElementById("board-message").hasClass("error")).toBeTruthy();
  });
  
});

run();

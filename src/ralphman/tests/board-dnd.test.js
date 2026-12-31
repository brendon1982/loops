"use strict";

// Tests for the board feature-card drag-and-drop: the drop-position
// placeholder and the computed move position. Split from
// board-render-cards.test.js by area (the rendering/cursor decisions
// stay there); shared fixtures live in board-fixtures.js.

const { describe, it, expect, flush, run } = require("./harness.js");
const { feature, FEATURES, bootBoard, layoutFeatureCards,
  toastTexts } = require("./board-fixtures.js");

// Per-boot handles; setup() fills them.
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

// The single drop placeholder currently parented to a column list
// (null when none is seated).
function placeholderIn(column) {
  return Array.from(dom.getElementById("board-col-" + column).children)
    .find((c) => c.hasClass && c.hasClass("board-drop-placeholder")) || null;
}

// The card ids of a column's list, in DOM order (the placeholder is
// not a card and never appears here).
function cardIds(column) {
  return Array.from(dom.getElementById("board-col-" + column).children)
    .filter((c) => c.dataset.featureId)
    .map((c) => c.dataset.featureId);
}

describe("feature card drag and drop", () => {

  it("dragging a feature onto another column calls the move endpoint", async () => {
    setup();
    await board.refresh();
    layoutFeatureCards(dom);
    const runningList = dom.getElementById("board-col-running");
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    featureDiv("draft", "f1").listeners.dragstart[0](dragEvent);
    // clientY 200 is below every running card's midpoint (the tallest
    // is 156), so the placeholder seats at the end: the drop lands
    // past f5 (position 5) at 6.
    runningList.listeners.dragover[0]({ dataTransfer: {}, preventDefault() {}, clientY: 200 });
    runningList.listeners.drop[0](dragEvent);
    await flush();
    const moveCalls = calls("POST", "/api/board/features/f1/move");
    expect(moveCalls).toHaveLength(1);
    expect(JSON.parse(moveCalls[0].options.body)).toEqual({ status: "running", position: 6 });
  });

  it("dragover seats the dashed placeholder at the pointer's insertion index", async () => {
    setup();
    await board.refresh();
    layoutFeatureCards(dom);
    const running = dom.getElementById("board-col-running");
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    featureDiv("draft", "f1").listeners.dragstart[0](dragEvent);
    expect(placeholderIn("running")).toBeNull();
    // Midpoints: f2 at 28, f3 at 84, f5 at 140 (50px cards, 6px gaps).
    // clientY 50 is below f2's midpoint and above f3's: index 1.
    running.listeners.dragover[0]({ dataTransfer: {}, preventDefault() {}, clientY: 50 });
    const placeholder = placeholderIn("running");
    expect(placeholder).toBeTruthy();
    // The placeholder's inline height matches the dragged card's
    // measured height, and it sits between f2 and f3.
    expect(placeholder.style.height).toBe("50px");
    expect(cardIds("running")).toEqual(["f2", "f3", "f5"]);
    const kids = Array.from(running.children);
    expect(kids.indexOf(placeholder)).toBe(1);
    // Moving the pointer re-seats the SAME node (one reusable
    // placeholder): clientY 10 is above every midpoint: index 0.
    running.listeners.dragover[0]({ dataTransfer: {}, preventDefault() {}, clientY: 10 });
    expect(placeholderIn("running")).toBe(placeholder);
    expect(Array.from(running.children).indexOf(placeholder)).toBe(0);
  });

  it("the dragging class is added on dragstart and removed on dragend", async () => {
    setup();
    await board.refresh();
    layoutFeatureCards(dom);
    const card = featureDiv("draft", "f1");
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    card.listeners.dragstart[0](dragEvent);
    expect(card.hasClass("dragging")).toBe(true);
    dom.getElementById("board-col-running").listeners.dragover[0](
      { dataTransfer: {}, preventDefault() {}, clientY: 50 });
    expect(placeholderIn("running")).toBeTruthy();
    // dragend (with the card node, as the real listener passes it)
    // removes the placeholder and clears the grabbing class.
    card.listeners.dragend[0](dragEvent);
    expect(card.hasClass("dragging")).toBe(false);
    expect(placeholderIn("running")).toBeNull();
  });

  it("dropping between neighbours sends the midpoint position", async () => {
    setup();
    await board.refresh();
    layoutFeatureCards(dom);
    const runningList = dom.getElementById("board-col-running");
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    featureDiv("draft", "f1").listeners.dragstart[0](dragEvent);
    // Below f2's midpoint (28), above f3's (84): the placeholder
    // seats at index 1, between f2 (position 2) and f3 (position 3):
    // the drop position is the midpoint, 2.5.
    runningList.listeners.dragover[0]({ dataTransfer: {}, preventDefault() {}, clientY: 50 });
    runningList.listeners.drop[0](dragEvent);
    await flush();
    const moveCalls = calls("POST", "/api/board/features/f1/move");
    expect(moveCalls).toHaveLength(1);
    expect(JSON.parse(moveCalls[0].options.body)).toEqual({ status: "running", position: 2.5 });
    // The drop clears the drag artifacts like dragend does.
    expect(placeholderIn("running")).toBeNull();
  });

  it("dropping a feature in its own column does not call the move endpoint", async () => {
    setup();
    await board.refresh();
    layoutFeatureCards(dom);
    const draftList = dom.getElementById("board-col-draft");
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    featureDiv("draft", "f1").listeners.dragstart[0](dragEvent);
    // No dragover (no placeholder): the drop index defaults to 0,
    // f1's own index in the column -- a no-op move.
    draftList.listeners.drop[0](dragEvent);
    await flush();
    expect(calls("POST", "/move")).toHaveLength(0);
  });

  it("a drop at the dragged card's own index makes no move call", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: { features: [
        feature("f1", "draft", "First", 1),
        feature("f2", "draft", "Second", 2),
      ] } },
    ]);
    await board.refresh();
    layoutFeatureCards(dom);
    const draftList = dom.getElementById("board-col-draft");
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    featureDiv("draft", "f1").listeners.dragstart[0](dragEvent);
    // f1 is dragged and excluded from the candidate space, so f2 is
    // the only candidate: clientY 10 is above f2's midpoint (81 in
    // the stacked layout), so the placeholder seats at candidate
    // index 0 -- before f2, i.e. right after f1's node. Candidate
    // index 0 is f1's own index: dropping there changes nothing.
    draftList.listeners.dragover[0]({ dataTransfer: {}, preventDefault() {}, clientY: 10 });
    const kids = Array.from(draftList.children);
    expect(kids.indexOf(placeholderIn("draft"))).toBe(1);
    expect(kids[2].dataset.featureId).toBe("f2");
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
    layoutFeatureCards(dom);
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

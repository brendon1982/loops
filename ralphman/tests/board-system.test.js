"use strict";

// Tests for the board view: system controls.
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

// The Stop action lives in the card's flyout: open the trigger's
// menu and pick the option by label (the header carries title +
// trigger only).
function flyoutOption(card, label) {
  const header = Array.from(card.children)
    .find((c) => c.hasClass("board-card-header"));
  const trigger = Array.from(header.children)
    .find((c) => c.hasClass("board-card-flyout-button"));
  trigger.click();
  const menu = dom.getElementById("board-panel")
    .querySelector(".board-card-flyout");
  return [...menu.querySelectorAll(".board-card-flyout-item")]
    .find((el) => el.textContent === label);
}

describe("system controls", () => {
  // -- system controls ---------------------------------------------------------
  
  it("start/stop buttons reflect the system status", async () => {
    setup();
    await board.refreshSystem();
    expect(dom.getElementById("btn-system-start").disabled).toBe(false);
    expect(dom.getElementById("btn-system-stop").disabled).toBe(true);
    // Show/hide contract: the Stop button is hidden while stopped ...
    expect(dom.getElementById("btn-system-stop").hidden).toBe(true);
    expect(dom.getElementById("system-status").textContent)
      .toContain("Stopped");
  });
  
  it("the stop button is visible (not hidden) while the system runs", async () => {
    setup([
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_RUNNING },
    ]);
    await board.refreshSystem();
    // ... and visible + enabled while running. Regression: the partial
    // ships the button with the `hidden` attribute and no render path
    // ever cleared it, so the square stop icon never appeared.
    expect(dom.getElementById("btn-system-stop").hidden).toBe(false);
    expect(dom.getElementById("btn-system-stop").disabled).toBe(false);
  });
  
  it("the start button calls POST /api/system/start", async () => {
    // installFetch returns the first matching route, so the status route
    // is stateful: flip the body after the start click.
    let status = SYSTEM_STOPPED;
    setup([
      { method: "GET", url: "/api/scheduler/status", body: () => status },
      { method: "POST", url: "/api/system/start", body: { ok: true } },
    ]);
    await board.refreshSystem();
    dom.getElementById("btn-system-start").click();
    status = SYSTEM_RUNNING;
    await flush();
    await flush();
    expect(calls("POST", "/api/system/start")).toHaveLength(1);
    expect(dom.getElementById("btn-system-start").disabled).toBe(true);
    expect(dom.getElementById("btn-system-stop").disabled).toBe(false);
    expect(dom.getElementById("system-status").textContent)
      .toContain("Working");
  });
  
  it("the stop button calls DELETE /api/system/stop", async () => {
    // Stateful status route (see the start test): flip after the stop click.
    let status = SYSTEM_RUNNING;
    setup([
      { method: "GET", url: "/api/scheduler/status", body: () => status },
      { method: "DELETE", url: "/api/system/stop", body: { ok: true } },
    ]);
    await board.refreshSystem();
    dom.getElementById("btn-system-stop").click();
    status = SYSTEM_STOPPED;
    await flush();
    await flush();
    expect(calls("DELETE", "/api/system/stop")).toHaveLength(1);
    expect(dom.getElementById("system-status").textContent)
      .toContain("Stopped");
  });
  
  // -- halted system-status line ---------------------------------------------
  
  it("a halted payload renders the halt wording instead of Working", async () => {
    setup([
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_HALTED },
    ]);
    await board.refreshSystem();
    // The halt outranks "Working" even though a loop is in flight
    // (currentCardId is set and the system is running).
    expect(dom.getElementById("system-status").textContent)
      .toBe('Halted: "Attention feature 3" needs attention');
  });
  
  it("Stopped wins over the halted wording when the system is not running", async () => {
    setup([
      { method: "GET", url: "/api/scheduler/status",
        body: Object.assign({}, SYSTEM_HALTED, { running: false }) },
    ]);
    await board.refreshSystem();
    expect(dom.getElementById("system-status").textContent)
      .toContain("Stopped");
  });
  
  it("a scheduler_status event carries the halted state live", async () => {
    setup();
    await board.refresh();
    streamStub.emit("board", { type: "scheduler_status",
      data: SYSTEM_HALTED });
    await flush();
    expect(dom.getElementById("system-status").textContent)
      .toBe('Halted: "Attention feature 3" needs attention');
  });
  
  it("the running feature's flyout Stop option calls the feature stop endpoint", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "POST", url: "/api/board/features/f2/stop",
        body: { ok: true, message: "Loop stop requested." } },
    ]);
    await board.refresh();
    flyoutOption(featureDiv("running", "f2"), "Stop").click();
    await flush();
    expect(calls("POST", "/api/board/features/f2/stop")).toHaveLength(1);
    expect(dom.getElementById("board-message").textContent)
      .toContain("Loop stop requested.");
  });
  
  // -- manual creation is gone ---------------------------------------------------
  
  it("the board has no manual creation controls", () => {
    setup();
    // No "new card"/"new feature" buttons or inputs anywhere in the view.
    expect(dom.getElementById("btn-new-card")).toBeNull();
    expect(dom.getElementById("board-new-title")).toBeNull();
    expect(dom.getElementById("board-new-description")).toBeNull();
    expect(dom.getElementById("board-new-goal")).toBeNull();
    expect(INDEX_HTML).not.toContain("btn-new-card");
    expect(INDEX_HTML).not.toContain("board-new-title");
    expect(INDEX_HTML).not.toContain("New Card");
    expect(INDEX_HTML).not.toContain("New Feature");
  });
  
});

run();

"use strict";

// The goal dialog's History tab: the history rows the dialog renders
// from /api/board/cards/<id>/history. Extracted from
// board-goal-detail.test.js during its size split (mechanical move,
// same boot harness and describe family as its siblings).

const assert = require("assert");
const { describe, it, expect, flush, run } = require("./harness.js");
const { feature, goal, FEATURES, CARD_G1, EVENTS, ITERATIONS, HISTORY,
  FEATURE_HISTORY, SYSTEM_STOPPED, SYSTEM_RUNNING, eventsPage, bootBoard } =
  require("./board-fixtures.js");
const helpers = require("./board-goal-dialog-test-helpers.js");

describe("Board view: goal dialog", () => {
  // Per-boot handles; setup()/setupTwoRuns() capture them so the test
  // bodies keep the exact names from the monolith.
  let dom, ctx, board, confirmDialog, fetchMock, streamStub;

  function capture(handles) {
    ({ dom, ctx, board, confirmDialog, fetchMock, streamStub } = handles);
  }

  function setup(routes) {
    capture(helpers.setup(routes));
  }

  function setupTwoRuns() {
    capture(helpers.setupTwoRuns());
  }

  const { calls, featureDiv, goalRow, railEntries, pagedEvents,
    RUN_EVENTS, RUN_ITERATIONS } = helpers;
it("the goal dialog's history tab renders transitions, reasons and timestamps", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/history", body: { history: HISTORY } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  dom.getElementById("goal-tab-history").click();
  await flush();
  expect(dom.getElementById("goal-history").hidden).toBeFalsy();
  expect(dom.getElementById("goal-events-wrap").hidden).toBeTruthy();
  const rows = dom.getElementById("goal-history").children;
  expect(rows).toHaveLength(3);
  // Newest at the bottom, chat-style: the create row is on top.
  expect(rows[0].textContent).toContain("created");
  expect(rows[0].textContent).toContain("\u2192");
  expect(rows[1].textContent).toContain("moved by user");
  expect(rows[2].textContent).toContain("scheduler");
  // Timestamps are rendered (locale-independent: just check a year).
  expect(/\d{4}/.test(rows[0].textContent)).toBeTruthy();
});
it("history rows label agent moves as moved by agent", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/history", body: { history: [
      { id: 1, card_id: "g3", from_column: "todo", to_column: "wip",
        reason: "agent", exit_status: null, error: null, created: 400 },
    ] } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  dom.getElementById("goal-tab-history").click();
  await flush();
  const rows = dom.getElementById("goal-history").children;
  expect(rows).toHaveLength(1);
  expect(rows[0].textContent).toContain("moved by agent");
});
it("history rows show exit status and error when present", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/history", body: { history: [
      { id: 1, card_id: "g3", from_column: "todo", to_column: "failed",
        reason: "scheduler", exit_status: "failed", error: "loop crashed",
        created: 400 },
    ] } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  dom.getElementById("goal-tab-history").click();
  await flush();
  const rows = dom.getElementById("goal-history").children;
  expect(rows).toHaveLength(1);
  expect(rows[0].textContent).toContain("failed");
  expect(rows[0].textContent).toContain("loop crashed");
});
it("an empty history shows a placeholder", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/history", body: { history: [] } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  dom.getElementById("goal-tab-history").click();
  await flush();
  expect(dom.getElementById("goal-history").textContent)
    .toContain("No history yet.");
});

});

run();

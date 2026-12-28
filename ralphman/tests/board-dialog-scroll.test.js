"use strict";

// Top pinning for the board dialogs' non-events scroll areas: every
// scroll area that is NOT the goal dialog's events thread starts
// scrolled to the TOP when its panel becomes visible.
//   - Goal dialog: #goal-detail (Goal tab) and #goal-history
//     (History tab) pin to the top on tab entry and at open. The
//     events thread's bottom pin is the sibling contract covered by
//     board-goal-events-scroll.test.js.
//   - Feature dialog: #feature-description (always visible),
//     #feature-goals and #feature-history (the tab panels) pin to the
//     top; the dialog also always opens on the goals tab — even when
//     a previous open left the tab state on history.
//
// Geometry model (modelScrollable): the fake DOM performs no layout,
// so the test models a scrollable area the way a real browser's does
// — each rendered row is 60px (scrollHeight grows on append), the
// visible viewport is 100px, and a scrollTop write while the area
// carries `hidden` is a silent no-op (a display:none subtree cannot
// scroll). The model is the exact timing trap the pins address: a
// pin applied while the panel is hidden never reaches the container.

const { describe, it, expect, flush, run } = require("./harness.js");
const { FEATURES, FEATURE_HISTORY } = require("./board-fixtures.js");
const goalHelpers = require("./board-goal-dialog-test-helpers.js");
const featureHelpers = require("./board-feature-dialog-test-helpers.js");

// Make `container` behave like a browser scroll container whose
// scrollability depends on the `hidden` attribute it carries itself
// (or, when `hiddenFrom` is given, on that node's hidden attribute —
// the events-wrap shape). Must be installed BEFORE content renders:
// the fake DOM grows scrollHeight per appended child only from the
// moment _childHeight is set. hidden -> scrollTop writes are
// discarded (no layout box); visible -> a 100px viewport, writes
// clamped to scrollHeight - clientHeight (floored at 0), exactly like
// a browser's scrollTop setter.
// The model viewport: 100px by default; callers pass a smaller one
// when the fixture's rendered content cannot overflow a full 100px.
function modelScrollable(container, viewportHeight, hiddenFrom) {
  const viewport = viewportHeight || 100;
  container._childHeight = 60;
  const hidden = () => (hiddenFrom || container)._hidden;
  let realScrollTop = 0;
  Object.defineProperty(container, "scrollTop", {
    configurable: true,
    get() { return hidden() ? 0 : realScrollTop; },
    set(v) {
      if (hidden()) return; // display:none cannot scroll.
      const max = container.scrollHeight
        - (hidden() ? 0 : viewport);
      realScrollTop = Math.max(0, Math.min(v, Math.max(0, max)));
    },
  });
  Object.defineProperty(container, "clientHeight", {
    configurable: true,
    get() { return hidden() ? 0 : viewport; },
    set() { /* the viewport is fixed by the model */ },
  });
}

// The f1 card with a body and a long description, so the Goal tab's
// scroll area (#goal-detail) holds enough 60px children in the model
// to overflow a small viewport.
const CARD_G1_TALL = Object.assign({}, FEATURES.features[0].cards[0], {
  description: "", goal_db: "goal-gdb.db",
  goal: { title: "Backlog goal", body: "Do the thing." },
});

describe("board dialogs: top pin on open and feature goals tab", () => {
  let dom, board;

  // -- goal dialog ------------------------------------------------------------

  function setupGoalDialog(card) {
    goalHelpers.setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g1", body: card },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
        body: goalHelpers.pagedEvents(0, 0) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/iterations/,
        body: { iterations: [] } },
      { method: "GET", url: "/api/board/cards/g1/history",
        body: { history: [] } },
    ]);
    ({ dom, board } = goalHelpers);
  }

  it("the goal tab's scroll area is at the top when the dialog opens", async () => {
    setupGoalDialog(CARD_G1_TALL);
    const detail = dom.getElementById("goal-detail");
    modelScrollable(detail, 20);
    // The rendered blocks nest inside their headings, so the model's
    // per-child accounting under-counts: grow the scrollHeight to a
    // fixed overflow so the range is real.
    detail.scrollHeight = 200;
    await board.refresh();
    await board.openGoal("g1");
    // The Goal tab is the opening tab: its scroll area is visible
    // with overflowing content, and open() pins it to the top.
    expect(detail.hidden).toBeFalsy();
    expect(detail.scrollHeight > detail.clientHeight).toBeTruthy();
    expect(detail.scrollTop).toBe(0);
  });

  it("entering the History tab pins its scroll area to the top", async () => {
    // The History tab's rows arrive from the history route; give the
    // area real rows so the stale position is a real scroll offset.
    goalHelpers.setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g1", body: CARD_G1_TALL },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
        body: goalHelpers.pagedEvents(0, 0) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/iterations/,
        body: { iterations: [] } },
      { method: "GET", url: "/api/board/cards/g1/history",
        body: { history: [
          { id: 1, card_id: "g1", from_column: null, to_column: "backlog",
            reason: "create", exit_status: null, error: null, created: 1 },
          { id: 2, card_id: "g1", from_column: "backlog", to_column: "todo",
            reason: "agent", exit_status: null, error: null, created: 2 },
          { id: 3, card_id: "g1", from_column: "todo", to_column: "todo",
            reason: "scheduler", exit_status: null, error: null,
            created: 3 },
          { id: 4, card_id: "g1", from_column: "todo", to_column: "wip",
            reason: "user", exit_status: null, error: null, created: 4 },
        ] } },
    ]);
    ({ dom, board } = goalHelpers);
    const history = dom.getElementById("goal-history");
    modelScrollable(history, 20);
    // Give the panel a real scroll range: four 60px rows.
    history.scrollHeight = 240;
    await board.refresh();
    await board.openGoal("g1");
    // The panel is hidden at open; any open-time write is a no-op.
    // Scroll it down after a first visible entry, then re-enter.
    dom.getElementById("goal-tab-history").click();
    expect(history.hidden).toBeFalsy();
    history.scrollTop = 999; // the user scrolls down to read old rows.
    // The setter clamps to the model's real bottom (240 - 20).
    expect(history.scrollTop).toBe(220);
    // Leave and re-enter: the re-entry must pin back to the top.
    dom.getElementById("goal-tab-goal").click();
    dom.getElementById("goal-tab-history").click();
    expect(history.scrollTop).toBe(0);
  });

  // -- feature dialog -----------------------------------------------------------

  function setupFeatureDialog() {
    featureHelpers.setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/features/f1",
        body: Object.assign({}, FEATURES.features[0],
          { description: "A long description.\n".repeat(10) }) },
      { method: "GET", url: "/api/board/features/f1/history",
        body: { history: FEATURE_HISTORY } },
    ]);
    ({ dom, board } = featureHelpers);
  }

  it("the feature dialog opens with the description and goals tab at the top", async () => {
    setupFeatureDialog();
    const description = dom.getElementById("feature-description");
    const goals = dom.getElementById("feature-goals");
    // The description renders as ONE text child and the goals list
    // as two rows: both overflow a 20px viewport in the model.
    modelScrollable(description, 20);
    modelScrollable(goals, 20);
    await board.refresh();
    await board.openFeature("f1");
    // The description is visible and overflowing; open() pins it.
    expect(description.hidden).toBeFalsy();
    expect(description.scrollHeight > description.clientHeight)
      .toBeTruthy();
    expect(description.scrollTop).toBe(0);
    // The goals tab is the opening tab, visible at the top.
    expect(goals.hidden).toBeFalsy();
    expect(goals.scrollTop).toBe(0);
  });

  it("entering the History tab pins its scroll area to the top", async () => {
    setupFeatureDialog();
    const history = dom.getElementById("feature-history");
    // Model the overflow explicitly: the panel rendered while the
    // model was not yet installed (its scrollHeight accounting is
    // off), so reset it and grow it by the fixture's two rows
    // (2 x 60px) to give a real scroll range.
    modelScrollable(history, 20);
    history.scrollHeight = 120;
    await board.refresh();
    await board.openFeature("f1");
    dom.getElementById("feature-tab-history").click();
    expect(history.hidden).toBeFalsy();
    history.scrollTop = 999;
    // The setter clamps to the model's real bottom (120 - 20).
    expect(history.scrollTop).toBe(100);
    // Leave and re-enter: the pin must land at the top again.
    dom.getElementById("feature-tab-goals").click();
    dom.getElementById("feature-tab-history").click();
    expect(history.scrollTop).toBe(0);
  });

  it("the feature dialog always opens on the goals tab", async () => {
    setupFeatureDialog();
    await board.refresh();
    await board.openFeature("f1");
    // The first open leaves the tab on goals...
    expect(dom.getElementById("feature-tab-history").classList
      .contains("active")).toBe(false);
    // ...and a second open that selects history mid-session, then
    // closes and reopens, must land on goals — the remembered tab
    // never survives into a fresh open.
    dom.getElementById("feature-tab-history").click();
    expect(dom.getElementById("feature-tab-history").classList
      .contains("active")).toBe(true);
    await flush();
    board.closeFeature();
    await board.openFeature("f1");
    await flush();
    const historyTab = dom.getElementById("feature-tab-history");
    const goalsTab = dom.getElementById("feature-tab-goals");
    expect(historyTab.classList.contains("active")).toBe(false);
    expect(goalsTab.classList.contains("active")).toBe(true);
    expect(dom.getElementById("feature-goals").hidden).toBeFalsy();
    expect(dom.getElementById("feature-history").hidden).toBeTruthy();
  });
});

run();

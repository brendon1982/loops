"use strict";

// Scroll behavior of the board dialogs' non-events scroll areas:
//   - Within one dialog open, switching tabs away and back restores
//     each panel's recorded position (the per-tab scroll memory in
//     board-dialog-scroll.js); the first entry of a panel pins to the
//     top, and every OPEN lands on the top-pinned opening tab.
//   - The memory is discarded at close: reopening (the same or a
//     different card) starts fresh at the top.
//   - Goal dialog: #goal-detail (Goal tab) and #goal-history
//     (History tab) participate in the memory; the events thread's
//     bottom pin is the sibling contract covered by
//     board-goal-events-scroll.test.js (its tab is exempt).
//   - Feature dialog: #feature-goals and #feature-history
//     participate; #feature-description is always visible (never
//     hidden by tabs) — no memory, only the open-time top-pin. The
//     dialog also always opens on the goals tab — even when a
//     previous open left the tab state on history.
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

// One timer tick: the deferred seam writes (the open-time top-pins,
// the memory restores — board-dialog-scroll.js defers them past the
// browser's post-unhide scroll restoration, which the shim models on
// its own deferred turn) land on a timer, not on flush()'s
// setImmediate turn. The deferral is TWO rAF turns (the shim's rAF is
// a setTimeout stand-in), so one settle helper drains three ticks:
// the restore pass, the first deferral frame, the second.
function tick() {
  return new Promise((resolve) => setTimeout(resolve, 0))
    .then(() => new Promise((resolve) => setTimeout(resolve, 0)))
    .then(() => new Promise((resolve) => setTimeout(resolve, 0)));
}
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
  // The restoration-model seam (harness-scroll-restore.js): the
  // shim's save-on-hide/restore-on-unhide model recognizes marked
  // elements and restores their saved position on a deferred turn,
  // clamped by this setter — the browser's async post-unhide layout
  // pass, faithfully raced by the production code's deferral.
  container._scrollModel = true;
}

// The f1 card with a body and a long description, so the Goal tab's
// scroll area (#goal-detail) holds enough 60px children in the model
// to overflow a small viewport.
const CARD_G1_TALL = Object.assign({}, FEATURES.features[0].cards[0], {
  description: "", goal_db: "goal-gdb.db",
  goal: { title: "Backlog goal", body: "Do the thing." },
});

describe("board dialogs: per-tab scroll memory and open-time top pin", () => {
  let dom, board;

  // -- goal dialog ------------------------------------------------------------

  // The real app runs nav.show("board") before a dialog can open,
  // so #board-view is visible whenever the dialog toggles; the
  // markup ships it hidden and bootBoard's nav stub only records
  // show() calls. Lift the attribute here (the dialog is a child of
  // #board-view, so a still-hidden ancestor would suppress the
  // restoration model's save walk — the model skips scrollables
  // under hidden ancestors) so the ancestor chain matches the
  // browser's.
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
    dom.getElementById("board-view").toggleAttribute("hidden", false);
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
    // with overflowing content, and open() pins it to the top. The
    // pin is deferred past the browser's post-unhide scroll
    // restoration (board-dialog-scroll.js), so it lands on the shim's
    // deferred turn — one timer tick after the open settles.
    expect(detail.hidden).toBeFalsy();
    expect(detail.scrollHeight > detail.clientHeight).toBeTruthy();
    await tick();
    expect(detail.scrollTop).toBe(0);
  });

  it("the History tab restores its scroll position on re-entry within one open", async () => {
    // The History tab's rows arrive from the history route; give the
    // area real rows so the recorded position is a real scroll offset.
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
    dom.getElementById("board-view").toggleAttribute("hidden", false);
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
    // Leave and re-enter WITHIN the same open: the recorded position
    // is restored (clamped to the extent), not pinned. The restore is
    // deferred past the browser's restoration (board-dialog-scroll.js).
    dom.getElementById("goal-tab-goal").click();
    dom.getElementById("goal-tab-history").click();
    await tick();
    expect(history.scrollTop).toBe(220);
  });

  it("the Goal tab restores its scroll position on re-entry within one open", async () => {
    setupGoalDialog(CARD_G1_TALL);
    const detail = dom.getElementById("goal-detail");
    modelScrollable(detail, 20);
    detail.scrollHeight = 200;
    await board.refresh();
    await board.openGoal("g1");
    // The user scrolls the Goal tab down, visits History, and comes
    // back: the position is restored (clamped to 200 - 20).
    detail.scrollTop = 150;
    expect(detail.scrollTop).toBe(150);
    dom.getElementById("goal-tab-history").click();
    await flush();
    dom.getElementById("goal-tab-goal").click();
    await tick(); // the deferred memory restore lands.
    expect(detail.scrollTop).toBe(150);
  });

  it("closing and reopening starts the tabs at the top", async () => {
    goalHelpers.setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: /\/api\/board\/cards\/[^/]+$/,
        body: CARD_G1_TALL },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
        body: goalHelpers.pagedEvents(0, 0) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/iterations/,
        body: { iterations: [] } },
      { method: "GET", url: /\/api\/board\/cards\/[^/]+\/history/,
        body: { history: [] } },
    ]);
    ({ dom, board } = goalHelpers);
    dom.getElementById("board-view").toggleAttribute("hidden", false);
    const history = dom.getElementById("goal-history");
    const detail = dom.getElementById("goal-detail");
    modelScrollable(history, 20);
    modelScrollable(detail, 20);
    history.scrollHeight = 240;
    detail.scrollHeight = 200;
    await board.refresh();
    await board.openGoal("g1");
    // Scroll both tabs within the open...
    dom.getElementById("goal-tab-history").click();
    history.scrollTop = 200;
    expect(history.scrollTop).toBe(200);
    dom.getElementById("goal-tab-goal").click();
    detail.scrollTop = 100;
    expect(detail.scrollTop).toBe(100);
    // ...close, then reopen a DIFFERENT card: nothing survives into
    // the new open. (close() clears the selection and sync()'s reset
    // path runs there; open()'s own reset covers a reopen that skips
    // close — same invariant, both paths covered here and below.)
    board.closeGoal();
    await board.openGoal("g2");
    await flush();
    await tick(); // the deferred open-time top-pins land.
    expect(detail.hidden).toBeFalsy();
    expect(detail.scrollTop).toBe(0);
    // History has never been entered in the fresh open: its first
    // entry pins to the top, never to the previous open's offset.
    dom.getElementById("goal-tab-history").click();
    await tick(); // the deferred first-entry pin lands.
    expect(history.scrollTop).toBe(0);
  });

  it("a reopen that never closed still starts at the top", async () => {
    // Direct open() over an open dialog: the close path never ran, so
    // open()'s own memory reset is the only defense.
    goalHelpers.setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: /\/api\/board\/cards\/[^/]+$/,
        body: CARD_G1_TALL },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
        body: goalHelpers.pagedEvents(0, 0) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/iterations/,
        body: { iterations: [] } },
      { method: "GET", url: /\/api\/board\/cards\/[^/]+\/history/,
        body: { history: [] } },
    ]);
    ({ dom, board } = goalHelpers);
    dom.getElementById("board-view").toggleAttribute("hidden", false);
    const history = dom.getElementById("goal-history");
    const detail = dom.getElementById("goal-detail");
    modelScrollable(history, 20);
    modelScrollable(detail, 20);
    history.scrollHeight = 240;
    detail.scrollHeight = 200;
    await board.refresh();
    await board.openGoal("g1");
    dom.getElementById("goal-tab-history").click();
    history.scrollTop = 150;
    expect(history.scrollTop).toBe(150);
    // Reopen WITHOUT closing: the fresh open discards the memory.
    await board.openGoal("g2");
    await flush();
    await tick(); // the deferred open-time top-pins land.
    expect(detail.scrollTop).toBe(0);
    dom.getElementById("goal-tab-history").click();
    await tick(); // the deferred first-entry pin lands.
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
    dom.getElementById("board-view").toggleAttribute("hidden", false);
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
    // The open-time pins are deferred past the browser's post-unhide
    // scroll restoration (board-dialog-scroll.js): they land on the
    // shim's deferred turn.
    await tick();
    expect(description.scrollTop).toBe(0);
    // The goals tab is the opening tab, visible at the top.
    expect(goals.hidden).toBeFalsy();
    expect(goals.scrollTop).toBe(0);
  });

  it("the History tab restores its scroll position on re-entry within one open", async () => {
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
    // Leave and re-enter WITHIN the same open: the recorded position
    // is restored, not pinned. The restore is deferred past the
    // browser's restoration (board-dialog-scroll.js).
    dom.getElementById("feature-tab-goals").click();
    dom.getElementById("feature-tab-history").click();
    await tick();
    expect(history.scrollTop).toBe(100);
  });

  it("the Goals tab restores its scroll position on re-entry", async () => {
    setupFeatureDialog();
    const goals = dom.getElementById("feature-goals");
    modelScrollable(goals, 20);
    // The panel rendered before the model existed: fix the extent
    // (2 fixture rows x 60px).
    goals.scrollHeight = 120;
    await board.refresh();
    await board.openFeature("f1");
    // Scroll the Goals tab down, visit History, and come back.
    goals.scrollTop = 80;
    expect(goals.scrollTop).toBe(80);
    dom.getElementById("feature-tab-history").click();
    await flush();
    dom.getElementById("feature-tab-goals").click();
    await tick(); // the deferred memory restore lands.
    expect(goals.scrollTop).toBe(80);
  });

  it("closing and reopening a feature starts its tabs at the top", async () => {
    featureHelpers.setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: /\/api\/board\/features\/[^/]+$/,
        body: (url) => {
          const id = /features\/([^/?]+)/.exec(String(url))[1];
          const base = id === "f1" ? FEATURES.features[0]
            : FEATURES.features[1];
          return Object.assign({}, base,
            { description: "A long description.\n".repeat(10) });
        } },
      { method: "GET", url: /\/api\/board\/features\/[^/]+\/history/,
        body: { history: FEATURE_HISTORY } },
    ]);
    ({ dom, board } = featureHelpers);
    dom.getElementById("board-view").toggleAttribute("hidden", false);
    const goals = dom.getElementById("feature-goals");
    const history = dom.getElementById("feature-history");
    modelScrollable(goals, 20);
    modelScrollable(history, 20);
    goals.scrollHeight = 120;
    history.scrollHeight = 120;
    await board.refresh();
    await board.openFeature("f1");
    // Scroll the Goals tab within the open, then close...
    goals.scrollTop = 90;
    expect(goals.scrollTop).toBe(90);
    board.closeFeature();
    // ...and reopen a DIFFERENT feature: the Goals tab is the opening
    // tab and must land at the top — the memory never survives.
    await board.openFeature("f2");
    await flush();
    await tick(); // the deferred open-time top-pins land.
    expect(goals.hidden).toBeFalsy();
    expect(goals.scrollTop).toBe(0);
    // History was never entered in the fresh open: first entry pins.
    dom.getElementById("feature-tab-history").click();
    await tick(); // the deferred first-entry pin lands.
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

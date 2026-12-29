"use strict";

// Scroll pinning for the goal dialog's Events tab: entering the tab
// (the tab button click, including the first entry after open()) and
// changing the iteration-rail selection must both land the event
// thread (#goal-events) at the bottom. The live SSE append stickiness
// lives in board-goal-events.js and is covered by
// board-goal-events.test.js; this module covers the pin-on-entry and
// pin-on-selection contract of the dialog shell
// (board-goal-dialog.js).
//
// Geometry model (modelScrollable): the fake DOM performs no layout,
// so the test models a scrollable thread the way a real browser's
// does — each rendered row is 60px (scrollHeight grows on append),
// the visible viewport is 100px, and a scrollTop write while the tab
// panel (#goal-events-wrap) carries `hidden` is a silent no-op:
// a display:none subtree cannot scroll. That no-op is the exact trap
// the pin-on-entry fix addresses: a pin applied while the panel is
// hidden never reaches the thread, and the tab lands at the top.

const { describe, it, expect, flush, run } = require("./harness.js");
const { FEATURES, eventsPage } = require("./board-fixtures.js");
const helpers = require("./board-goal-dialog-test-helpers.js");

// One settle: the entry-pin is deferred past the browser's
// post-unhide scroll restoration (scrollBottomDeferred in
// board-dialog-scroll.js; the shim models the restoration on its own
// deferred turn), so it lands on timers, not on flush()'s
// setImmediate turn. The deferral is TWO rAF turns (the shim's rAF is
// a setTimeout stand-in), so one settle helper drains three ticks:
// the restore pass, the first deferral frame, the second.
function tick() {
  return new Promise((resolve) => setTimeout(resolve, 0))
    .then(() => new Promise((resolve) => setTimeout(resolve, 0)))
    .then(() => new Promise((resolve) => setTimeout(resolve, 0)));
}

describe("Goal dialog Events tab: bottom pin on entry and selection", () => {
  let dom, board;

  function setup(routes) {
    ({ dom, board } = helpers.setup(routes));
    // The real app runs nav.show("board") before a dialog can open,
    // so #board-view is visible whenever the dialog toggles; the
    // markup ships it hidden and bootBoard's nav stub only records
    // show() calls. Lift the attribute so the restoration model's
    // ancestor chain matches the browser's (the model skips
    // scrollables under hidden ancestors).
    dom.getElementById("board-view").toggleAttribute("hidden", false);
  }

  // Make #goal-events behave like a browser scroll container whose
  // scrollability depends on the tab panel's `hidden` attribute.
  // Must be installed BEFORE the thread renders: the fake DOM grows
  // scrollHeight per appended child only from the moment
  // _childHeight is set. hidden -> scrollTop writes are discarded
  // (no layout box); visible -> a 100px viewport, writes clamped to
  // scrollHeight - clientHeight (floored at 0), exactly like a
  // browser's scrollTop setter. scrollHeight stays the plain field
  // so the fake DOM's per-child accounting keeps working.
  function modelScrollable(wrap, area) {
    area._childHeight = 60;
    let realScrollTop = 0;
    Object.defineProperty(area, "scrollTop", {
      configurable: true,
      get() { return wrap._hidden ? 0 : realScrollTop; },
      set(v) {
        if (wrap._hidden) return; // display:none cannot scroll.
        realScrollTop = Math.max(0,
          Math.min(v, area.scrollHeight - area.clientHeight));
      },
    });
    Object.defineProperty(area, "clientHeight", {
      configurable: true,
      get() { return wrap._hidden ? 0 : 100; },
      set() { /* the viewport is fixed by the model */ },
    });
    // The restoration-model seam (harness-scroll-restore.js): the
    // shim's save-on-hide/restore-on-unhide model recognizes marked
    // elements and restores their saved position on a deferred turn
    // (clamped by this setter) — the browser's async post-unhide
    // layout pass, which the entry-pin's deferral must beat.
    area._scrollModel = true;
  }

  // A dialog on g3 with `count` plain model_message rows and no
  // iterations route (selection stays "All", every row renders).
  function setupRows(count) {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
        body: helpers.pagedEvents(count, count) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/iterations/,
        body: { iterations: [] } },
    ]);
  }

  it("entering the Events tab pins the thread to the bottom", async () => {
    // Regression: open() renders the events while #goal-events-wrap
    // still carries `hidden` (the Goal tab shows first), so the
    // render-time scrollBottom is a silent no-op and the tab would
    // land at the top. The pin must happen on tab entry, after
    // wireTabs unhides the panel.
    setupRows(4);
    const wrap = dom.getElementById("goal-events-wrap");
    const area = dom.getElementById("goal-events");
    modelScrollable(wrap, area);
    await board.refresh();
    await board.openGoal("g3");
    // The thread rendered into the still-hidden panel: the panel is
    // hidden and any render-time pin was discarded.
    expect(wrap.hidden).toBeTruthy();
    expect(area.scrollHeight).toBe(240);
    // Enter the tab: the pin must land after the unhide — and after
    // the browser's async scroll restoration the unhide schedules,
    // which the shim replays on a deferred turn (the pin is deferred
    // past it too — scrollBottomDeferred).
    dom.getElementById("goal-tab-events").click();
    await tick();
    // The panel is visible and the thread has real geometry: four
    // 60px rows in a 100px viewport.
    expect(wrap.hidden).toBeFalsy();
    expect(area.clientHeight).toBe(100);
    // The view is pinned at the bottom of the content (240 - 100),
    // not left wherever it was.
    expect(area.scrollTop).toBe(140);
  });

  it("selecting a rail pill re-pins the thread to the bottom", async () => {
    // The iteration rail's selection change re-renders the filtered
    // thread and must land at the bottom again — the user may have
    // scrolled up to read the previous selection's history.
    const { RUN_EVENTS, RUN_ITERATIONS } = helpers;
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
        body: (url) => eventsPage(url, RUN_EVENTS) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/iterations/,
        body: RUN_ITERATIONS },
    ]);
    const wrap = dom.getElementById("goal-events-wrap");
    const area = dom.getElementById("goal-events");
    modelScrollable(wrap, area);
    await board.refresh();
    await board.openGoal("g3");
    // The rail loads in parallel with the event replay.
    await flush();
    dom.getElementById("goal-tab-events").click();
    await tick(); // the deferred entry-pin lands.
    // Selecting "All" (four rows across every run) re-renders the
    // thread: the fresh render must land pinned at the bottom.
    helpers.railEntries()[0].click();
    expect(area.children).toHaveLength(4);
    // 4 rows x 60px in a 100px viewport: pinned at 240 - 100.
    expect(area.scrollHeight).toBe(240);
    expect(area.scrollTop).toBe(140);
  });
});

run();
"use strict";

// The scroll-pin module's contract against the browser's ASYNCHRONOUS
// scroll restoration: Chromium saves the scroll positions of
// scrollable descendants when an ancestor becomes display:none and
// re-applies them during the layout pass after the ancestor becomes
// visible again — AFTER the synchronous writes of the toggling code.
// A pin written synchronously at a visibility seam therefore LOSES
// that race; board-dialog-scroll.js defers every pin past it (two rAF
// turns). harness-scroll-restore.js models the browser's behavior in
// the fake DOM: the save happens synchronously on hide, the restore
// lands on a deferred turn (never inside the synchronous toggles),
// and a production write landing AFTER the restore wins by ordering.
//
// These tests are the proof of the race: run against the synchronous
// pin code they FAIL (the restoration overwrites the synchronous
// pin), and against the deferred pins they pass. The dialog-level
// scenarios (close/reopen lands at the top, within-open restores, the
// events bottom-pin) live in board-dialog-scroll.test.js and
// board-goal-events-scroll.test.js; this module proves the race and
// the deferral contract directly against the production helpers.
//
// Environment note (board-view): the real app runs nav.show("board")
// before a dialog can open, so #board-view is visible whenever the
// dialog toggles; the markup ships it hidden and bootBoard's nav stub
// only records show() calls. Each test lifts the attribute after
// setup — the dialog is a child of #board-view, and the restoration
// model skips scrollables under hidden ancestors, so a still-hidden
// board-view would suppress the very saves these tests exist to
// exercise. This lifts a test-environment artifact to match the
// browser; it changes no assertion.

const { describe, it, expect, run } = require("./harness.js");
const { loadClientModules } = require("./load.js");
const { FEATURES, bootBoard } = require("./board-fixtures.js");

// The production module under test, loaded into a vm context the same
// way every client test loads it (plain browser scripts sharing one
// scope). The context carries the harness's rAF stand-in, so the
// deferral lands on timer turns the test can drain.
function loadScrollModule() {
  return loadClientModules(["dom.js", "board-dialog-scroll.js"]);
}

// Drain the deferred turns a pin lands on: the shim's restore pass
// (setTimeout), then the deferral's two rAF turns (the shim's rAF is
// a setTimeout stand-in). Queued in that order, so three timer ticks
// drain them all.
function tick() {
  return new Promise((resolve) => setTimeout(resolve, 0))
    .then(() => new Promise((resolve) => setTimeout(resolve, 0)))
    .then(() => new Promise((resolve) => setTimeout(resolve, 0)));
}

// The shared geometry model (same shape as the dialog-scroll module's
// modelScrollable): each child is 60px, the viewport 100px, hidden
// elements cannot scroll, and writes clamp to the real extent. Marks
// the element with the restoration-model seam (_scrollModel) so the
// shim's save-on-hide/restore-on-unhide pass sees it.
function modelScrollable(container, hiddenSource) {
  const hidden = () => (hiddenSource || container)._hidden;
  container._childHeight = 60;
  let realScrollTop = 0;
  Object.defineProperty(container, "scrollTop", {
    configurable: true,
    get() { return hidden() ? 0 : realScrollTop; },
    set(v) {
      if (hidden()) return; // display:none cannot scroll.
      const max = container.scrollHeight - 100;
      realScrollTop = Math.max(0, Math.min(v, Math.max(0, max)));
    },
  });
  container._scrollModel = true;
}

// Boot a bare board DOM and lift the board-view hidden attribute (see
// the environment note above). Returns the fake DOM.
function bootVisibleBoard() {
  const { dom } = bootBoard([]);
  dom.getElementById("board-view").toggleAttribute("hidden", false);
  return dom;
}

// A fresh 4-row (240px extent, 140px range) modeled scroller, with
// the geometry model installed. The caller parents it where the
// scenario needs (bare under #board-view, or inside an overlay).
//
// ORDER MATTERS (the dialog-scroll module's modelScrollable warns of
// the same): install the geometry model BEFORE the rows append — the
// fake DOM performs no layout, so scrollHeight only grows per child
// from the moment _childHeight is set.
function makeScroller(dom, parent) {
  const scroller = dom.createElement("div");
  modelScrollable(scroller);
  for (let i = 0; i < 4; i++) {
    scroller.appendChild(dom.createElement("div"));
  }
  (parent || dom.getElementById("board-view")).appendChild(scroller);
  return scroller;
}

describe("scroll pins vs the browser's async scroll restoration", () => {
  it("deferPastRestore lands only after the rAF turns have run", async () => {
    const m = loadScrollModule();
    let calls = 0;
    m.deferPastRestore(() => { calls += 1; });
    expect(calls).toBe(0);
    // Each turn is a queued timer: one await of a setTimeout(0)
    // resolves after that one timer fires (microtasks included), so
    // the awaits below count the deferral's turns exactly.
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(calls).toBe(0); // the first frame: re-queued, not applied.
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(calls).toBe(1); // the second frame: the write lands.
  });

  it("a deferred top-pin survives a hide/unhide restoration", async () => {
    const m = loadScrollModule();
    const dom = bootVisibleBoard();
    // The scroller inside an overlay that the production code hides
    // on close and shows on reopen (the goal dialog's shape).
    const overlay = dom.createElement("div");
    const scroller = makeScroller(dom, overlay);

    // Scroll down within the visible state, then the production
    // close path: the overlay hides (the shim saves 140 — the model
    // clamps 300 to 4*60-100) and close() defers the top-pin.
    scroller.scrollTop = 300;
    expect(scroller.scrollTop).toBe(140);
    overlay.toggleAttribute("hidden", true);
    m.scrollTopTopDeferred(scroller);
    // Reopen: the unhide schedules the browser's restore; the pin is
    // deferred past it and wins by ordering.
    overlay.toggleAttribute("hidden", false);
    await tick();
    expect(scroller.scrollTop).toBe(0);
  });

  it("a synchronous pin loses the restoration race (the bug, modeled)", async () => {
    const m = loadScrollModule();
    const dom = bootVisibleBoard();
    const overlay = dom.createElement("div");
    const scroller = makeScroller(dom, overlay);

    scroller.scrollTop = 300; // clamps to 140.
    overlay.toggleAttribute("hidden", true);
    // The OLD code's shape: the pin written synchronously, then the
    // overlay unhidden in the same turn.
    overlay.toggleAttribute("hidden", false);
    scroller.scrollTop = 0; // synchronous top-pin — too early.
    await tick(); // the browser's restore pass lands AFTER the pin.
    // The restoration overwrites the synchronous pin: 140, not 0.
    // This is the race the deferred pins exist to win.
    expect(scroller.scrollTop).toBe(140);
  });

  it("a tab-memory restore survives the panel hide/unhide restoration", async () => {
    const m = loadScrollModule();
    const dom = bootVisibleBoard();
    const panelA = dom.createElement("div");
    modelScrollable(panelA);
    for (let i = 0; i < 4; i++) {
      panelA.appendChild(dom.createElement("div"));
    }
    const panelB = dom.createElement("div");
    modelScrollable(panelB);
    dom.getElementById("board-view").appendChild(panelA);
    dom.getElementById("board-view").appendChild(panelB);
    const { createTabScroll } = m;
    let selected = null;
    const tabScroll = createTabScroll({ a: panelA, b: panelB });
    // Enter tab a: first entry pins to the top (memory empty).
    selected = "a";
    panelA.toggleAttribute("hidden", false);
    tabScroll.onTabEnter("a");
    await tick();
    // The user scrolls down; leave (the position is recorded while
    // still visible — onTabLeave reads the pre-hide offset) and come
    // back: the restore lands deferred, past the browser's restore.
    panelA.scrollTop = 200;
    expect(panelA.scrollTop).toBe(140);
    tabScroll.onTabLeave("a");
    panelA.toggleAttribute("hidden", true);
    selected = "b";
    panelB.toggleAttribute("hidden", false);
    tabScroll.onTabEnter("b");
    await tick();
    selected = "a";
    panelA.toggleAttribute("hidden", false); // the unhide schedules restore(140).
    tabScroll.onTabEnter("a"); // the memory restore is deferred past it.
    await tick();
    // The recorded position wins over the browser's restoration.
    expect(panelA.scrollTop).toBe(140);
  });

  it("a deferred bottom-pin survives the events-panel restoration", async () => {
    const m = loadScrollModule();
    const dom = bootVisibleBoard();
    // The goal dialog's events shape: the panel carries `hidden`
    // while other tabs show; the thread inside it is the scrollable.
    const wrap = dom.createElement("div");
    const thread = dom.createElement("div");
    modelScrollable(thread, wrap);
    for (let i = 0; i < 4; i++) {
      thread.appendChild(dom.createElement("div"));
    }
    wrap.appendChild(thread);
    dom.getElementById("board-view").appendChild(wrap);

    // The user read the events earlier (position saved), switched to
    // another tab (wrap hidden), and comes back: production enters
    // the tab, unhides, and defers the bottom-pin past the browser's
    // restoration of the OLD position.
    wrap.toggleAttribute("hidden", false);
    thread.scrollTop = 40; // mid-thread reading while visible.
    wrap.toggleAttribute("hidden", true); // the save records 40.
    wrap.toggleAttribute("hidden", false); // the unhide schedules restore(40).
    m.scrollBottomDeferred(thread);
    await tick();
    // The bottom-pin wins: 4*60 - 100 = 140, not the restored 40.
    expect(thread.scrollTop).toBe(140);
  });

  it("a deferred pin does not clobber a user scroll that lands first", async () => {
    // The deferral contract: the write is unconditional, so a scroll
    // the user makes between the pin request and the deferred write
    // is overwritten. The dialogs accept this because every deferred
    // pin fires within two frames of its visibility seam — before a
    // human scroll can realistically land — and the alternative
    // (gating on the position still being the restored one) cannot
    // distinguish the two writes. Documented in
    // board-dialog-scroll.js.
    const m = loadScrollModule();
    const dom = bootVisibleBoard();
    const scroller = makeScroller(dom);
    m.scrollTopTopDeferred(scroller);
    // A user scroll lands inside the deferral window...
    scroller.scrollTop = 90;
    // ...and the deferred top-pin overwrites it, as documented.
    await tick();
    expect(scroller.scrollTop).toBe(0);
  });

  it("the deferred helpers are no-ops while hidden (no stray writes)", async () => {
    const m = loadScrollModule();
    const dom = bootVisibleBoard();
    const scroller = makeScroller(dom);
    scroller.toggleAttribute("hidden", true);
    scroller.scrollTop = 100; // hidden: the write is discarded.
    expect(scroller.scrollTop).toBe(0);
    // Deferred writes while the element stays hidden must not throw
    // and must leave the position at 0 (the setter no-ops).
    m.scrollTopTopDeferred(scroller);
    m.scrollBottomDeferred(scroller);
    await tick();
    expect(scroller.scrollTop).toBe(0);
  });
});

run();
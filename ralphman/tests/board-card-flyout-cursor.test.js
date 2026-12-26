"use strict";

// Cursor-anchored feature-card flyout tests (board-cards.js,
// board-archive.js, board-card-flyout.js's point anchor): a
// right-click anywhere on a live card opens the SAME flyout the
// three-dots trigger opens, anchored AT THE CURSOR (the point seat —
// the menu's top-left corner at the cursor, viewport-edge flips); a
// right-click on a nested goal row does NOT open it (goal-row context
// menus are reserved for future work); an archive card's right-click
// opens the Unarchive flyout; a second right-click replaces the open
// panel (points never toggle); the node anchor keeps its toggle; the
// native menu is not suppressed on goal rows; and an outside click
// still closes a point-anchored panel. The fake-event discipline
// mirrors chat-status-flyout-cursor.test.js (plain-object events with
// hand-set clientX/clientY, dispatched through the harness's bubbling
// dispatchEvent).

const { describe, it, expect, flush, run, FakeElement } =
  require("./harness.js");
const { feature, FEATURES, SYSTEM_RUNNING, bootBoard } = require("./board-fixtures.js");

let dom, ctx, board, fetchMock, streamStub;

function setup(routes) {
  ({ dom, ctx, board, fetchMock, streamStub } = bootBoard(routes));
}

async function drain() {
  for (let i = 0; i < 8; i++) await flush();
}

function featureCard(column, id) {
  return Array.from(dom.getElementById("board-col-" + column).children)
    .find((c) => c.dataset.featureId === id);
}

function goalRowOf(card, goalId) {
  return card.find((node) => node.hasClass("board-goal-row")
    && node.dataset.goalId === goalId);
}

// The board panel is the flyout's host (the positioned ancestor the
// module appends the open panel to).
function panel() {
  return dom.getElementById("board-panel");
}

function openMenu() {
  return panel().querySelector(".board-card-flyout");
}

function optionLabels() {
  const menu = openMenu();
  if (!menu) return null;
  return [...menu.querySelectorAll(".board-card-flyout-item")]
    .map((el) => el.textContent);
}

// Right-click with an explicit cursor point (the shim's events are
// plain objects, so the coordinates are set by hand; production
// contextmenu events carry them natively).
function contextmenuAt(el, x, y) {
  const event = { type: "contextmenu", defaultPrevented: false,
                  clientX: x, clientY: y,
                  preventDefault() { this.defaultPrevented = true; } };
  el.dispatchEvent(event);
  return event;
}

// Fire the document-level click handlers directly: the harness's
// element click() bubbles ancestors but never dispatches to the
// document, so an outside click is simulated by invoking the doc
// listeners the way a real document-level click would.
function docClick(target) {
  for (const fn of dom.listeners.click || []) fn({ target });
}

// Fake layout for the point seat: a 900x600 viewport, the panel at
// the origin, and every .board-card-flyout menu measuring as a real
// box (140x80) at its inline offsets — a detached menu reports a zero
// rect (the helper's no-layout skip). Returns a restore function.
function fakeLayout() {
  const win = ctx.window;
  const saved = { w: win.innerWidth, h: win.innerHeight,
                  rect: FakeElement.prototype.getBoundingClientRect };
  win.innerWidth = 900;
  win.innerHeight = 600;
  FakeElement.prototype.getBoundingClientRect = function () {
    if (this === panel()) {
      return { left: 0, top: 0, width: 900, height: 600,
               right: 900, bottom: 600 };
    }
    if (!this.hasClass || !this.hasClass("board-card-flyout"))
      return undefined;
    if (!this.parentNode) {
      return { left: 0, top: 0, width: 0, height: 0,
               right: 0, bottom: 0 };
    }
    const left = parseFloat(this.style.left) || 0;
    const top = parseFloat(this.style.top) || 0;
    return { left, top, width: 140, height: 80,
             right: left + 140, bottom: top + 80 };
  };
  return () => {
    win.innerWidth = saved.w;
    win.innerHeight = saved.h;
    FakeElement.prototype.getBoundingClientRect = saved.rect;
  };
}

const ARCHIVE_ROUTE = {
  method: "GET", url: "/api/board/features", body: FEATURES,
};

describe("right-click on a feature card", () => {
  // -- the live card's point seat ---------------------------------------------

  it("right-clicking a card opens the flyout anchored at the cursor", async () => {
    setup([ARCHIVE_ROUTE]);
    await board.refresh();
    const restore = fakeLayout();
    try {
      const event = contextmenuAt(featureCard("draft", "f1"), 150, 200);
      await drain();
      // The native context menu is suppressed on the card.
      expect(event.defaultPrevented).toBe(true);
      const menu = openMenu();
      expect(menu).toBeTruthy();
      expect(menu.hasClass("popover")).toBe(true);
      // A non-running card's menu carries Archive only (no Stop) —
      // the point path resolves the running flag like the trigger.
      expect(optionLabels()).toEqual(["Archive"]);
      // The point seat: with 200 + 80 and 150 + 140 both fitting the
      // viewport, the menu's top-left corner lands exactly at the
      // point (host at the origin).
      expect(menu.style.left).toBe("150px");
      expect(menu.style.top).toBe("200px");
    } finally {
      restore();
    }
  });

  it("right-clicking a running card's body offers Archive plus Stop", async () => {
    setup([ARCHIVE_ROUTE]);
    await board.refresh();
    const restore = fakeLayout();
    try {
      contextmenuAt(featureCard("running", "f2"), 100, 100);
      await drain();
      expect(optionLabels()).toEqual(["Archive", "Stop"]);
    } finally {
      restore();
    }
  });

  it("a right-click near the viewport bottom flips the menu upward", async () => {
    setup([ARCHIVE_ROUTE]);
    await board.refresh();
    const restore = fakeLayout();
    try {
      // 550 + 80 (menu height) passes the 600 bottom (the point seat
      // carries no gap): the menu's BOTTOM edge goes at the point —
      // top = 550 - 80 = 470.
      contextmenuAt(featureCard("draft", "f1"), 100, 550);
      await drain();
      const menu = openMenu();
      expect(menu.style.top).toBe("470px");
      expect(menu.style.left).toBe("100px");
    } finally {
      restore();
    }
  });

  // -- the goal-row exclusion ---------------------------------------------------

  it("right-clicking a goal row does not open the feature flyout", async () => {
    setup([ARCHIVE_ROUTE]);
    await board.refresh();
    const row = goalRowOf(featureCard("draft", "f1"), "g1");
    expect(row).toBeTruthy();
    const event = contextmenuAt(row, 120, 150);
    await drain();
    expect(openMenu()).toBe(null);
    // The native menu stands on goal rows: no preventDefault, and the
    // row swallows the event before the card's handler sees it.
    expect(event.defaultPrevented).toBe(false);
  });

  // -- replacement and dismissal -------------------------------------------------

  it("a second right-click replaces the open panel (no toggle)", async () => {
    setup([ARCHIVE_ROUTE]);
    await board.refresh();
    const restore = fakeLayout();
    try {
      contextmenuAt(featureCard("draft", "f1"), 100, 100);
      await drain();
      expect(openMenu()).toBeTruthy();
      // A point anchor carries no identity: even the same card's
      // second right-click opens fresh (one panel, re-seated).
      contextmenuAt(featureCard("draft", "f1"), 300, 250);
      await drain();
      expect([...panel().children].filter(
        (c) => c.hasClass("board-card-flyout"))).toHaveLength(1);
      expect(openMenu().style.left).toBe("300px");
      expect(openMenu().style.top).toBe("250px");
    } finally {
      restore();
    }
  });

  it("an outside click closes a point-anchored flyout", async () => {
    setup([ARCHIVE_ROUTE]);
    await board.refresh();
    const restore = fakeLayout();
    try {
      contextmenuAt(featureCard("draft", "f1"), 100, 100);
      await drain();
      expect(openMenu()).toBeTruthy();
      // A click on the board panel itself is outside the menu (the
      // panel is the menu's host, but not the menu's node).
      docClick(panel());
      expect(openMenu()).toBe(null);
    } finally {
      restore();
    }
  });

  it("an open point-anchored flyout does not toggle against the trigger", async () => {
    setup([ARCHIVE_ROUTE]);
    await board.refresh();
    const restore = fakeLayout();
    try {
      contextmenuAt(featureCard("draft", "f1"), 100, 100);
      await drain();
      expect(openMenu()).toBeTruthy();
      // The three-dots trigger's node anchor is a different seat: the
      // click closes the point panel and opens the node-anchored one.
      const card = featureCard("draft", "f1");
      Array.from(card.querySelector(".board-card-header").children)
        .find((c) => c.hasClass("board-card-flyout-button")).click();
      await drain();
      expect([...panel().children].filter(
        (c) => c.hasClass("board-card-flyout"))).toHaveLength(1);
      expect(openMenu()).toBeTruthy();
      expect(optionLabels()).toEqual(["Archive"]);
    } finally {
      restore();
    }
  });

  // -- the archive card ------------------------------------------------------------

  it("right-clicking an archive card opens the Unarchive flyout at the cursor", async () => {
    setup([
      ARCHIVE_ROUTE,
      { method: "GET", url: /\/api\/board\/features\/archived/,
        body: { features: [feature("a0", "archived", "Archived 0", 1)],
                limit: 50, offset: 0 } },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_RUNNING },
    ]);
    await board.refresh();
    await board.refreshSystem();
    dom.getElementById("btn-board-archive").click();
    await drain();
    expect(board.state.viewMode).toBe("archive");
    const restore = fakeLayout();
    try {
      const card = Array.from(dom.getElementById("board-archive-list").children)[0];
      expect(card.dataset.featureId).toBe("a0");
      const event = contextmenuAt(card, 80, 90);
      await drain();
      expect(event.defaultPrevented).toBe(true);
      const menu = openMenu();
      expect(menu).toBeTruthy();
      // The archived card's menu carries Unarchive alone.
      expect(optionLabels()).toEqual(["Unarchive"]);
      expect(menu.style.left).toBe("80px");
      expect(menu.style.top).toBe("90px");
    } finally {
      restore();
    }
  });
});

run();
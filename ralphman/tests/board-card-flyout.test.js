"use strict";

// Tests for the feature-card three-dots flyout (board-card-flyout.js):
// the header trigger's shape (icon via html, accessible name, no
// direct archive-box button), the flyout's open/anchor/option path
// (Archive always; Stop only while the feature's loop runs), the
// Archive and Stop options' routing to their endpoints, the
// exclusivity rules (one flyout at a time; opening closes an open
// ask-agent menu through the shared popover registry) and the
// outside-click / Escape dismissal. Shared fixtures live in
// board-fixtures.js.

const { describe, it, expect, flush, run, FakeElement } =
  require("./harness.js");
const { feature, FEATURES, SYSTEM_STOPPED, bootBoard, toastTexts } =
  require("./board-fixtures.js");
const fs = require("fs");
const path = require("path");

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

function headerOf(card) {
  return Array.from(card.children)
    .find((c) => c.hasClass("board-card-header"));
}

function triggerOf(card) {
  return Array.from(headerOf(card).children)
    .find((c) => c.hasClass("board-card-flyout-button"));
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

// Fire the document-level click handlers directly: the harness's
// element click() bubbles ancestors but never dispatches to the
// document, so an outside click is simulated by invoking the doc
// listeners the way a real document-level click would.
function docClick(target) {
  for (const fn of dom.listeners.click || []) fn({ target });
}

const ARCHIVE_ROUTE = {
  method: "GET", url: "/api/board/features", body: FEATURES,
};

describe("feature card flyout", () => {
  // -- the trigger ------------------------------------------------------------

  it("a live card's header carries the three-dots trigger, not an archive button", async () => {
    setup([ARCHIVE_ROUTE]);
    await board.refresh();
    const card = featureCard("draft", "f1");
    const header = headerOf(card);
    const trigger = triggerOf(card);
    expect(trigger).toBeTruthy();
    expect(trigger.hasClass("icon-only")).toBe(true);
    // Icon-only buttons carry the accessible name (title +
    // aria-label; aria-label via setAttribute — h()'s plain-property
    // path cannot set the hyphenated key).
    expect(trigger.getAttribute("aria-label")).toBe("Feature actions");
    expect(trigger.getAttribute("title")).toBe("Feature actions");
    // The glyph renders through the html prop: a real <svg> element
    // referencing the VERTICAL three-dots sprite symbol, never raw
    // markup text.
    const svg = trigger.find((node) => node.tagName === "SVG");
    expect(svg).toBeTruthy();
    expect(trigger.innerHTML).toContain("outline-ellipsis-vertical");
    for (const text of trigger.findAll((node) => node.tagName === "#TEXT")) {
      expect(text.textContent).not.toContain("<svg");
    }
    // The direct archive-box button is gone, and so is the former
    // header Stop button: the header carries title + trigger only
    // (every action lives in the flyout's menu).
    expect(Array.from(header.children)
      .some((c) => c.hasClass("board-card-archive"))).toBe(false);
    expect(Array.from(header.children)
      .some((c) => c.hasClass("board-card-stop"))).toBe(false);
    // Every live card carries one (all four columns render cards).
    for (const column of ["draft", "running", "complete", "attention"]) {
      expect(triggerOf(dom.getElementById("board-col-" + column)
        .children[0])).toBeTruthy();
    }
  });

  it("clicking the trigger does not open the feature dialog", async () => {
    setup([ARCHIVE_ROUTE]);
    await board.refresh();
    triggerOf(featureCard("draft", "f1")).click();
    await drain();
    // The trigger's click stops propagation: the card's open-dialog
    // click never fires and no dialog fetch happens.
    expect(board.state.selectedFeature).toBe(null);
    expect(dom.getElementById("feature-dialog").hidden).toBeTruthy();
    expect(fetchMock.calls.some(
      (c) => c.url === "/api/board/features/f1")).toBeFalsy();
  });

  // -- the flyout ----------------------------------------------------------------

  it("the trigger click opens the flyout with the Archive option", async () => {
    setup([ARCHIVE_ROUTE]);
    await board.refresh();
    expect(openMenu()).toBe(null);
    triggerOf(featureCard("draft", "f1")).click();
    await drain();
    const menu = openMenu();
    expect(menu).toBeTruthy();
    expect(menu.hasClass("popover")).toBe(true);
    // A non-running card's menu carries Archive only (no Stop).
    expect(optionLabels()).toEqual(["Archive"]);
    // The trigger's click stopped propagation: the card's click did
    // not fire either (no dialog opened).
    expect(board.state.selectedFeature).toBe(null);
  });

  it("a running feature's flyout offers Archive plus Stop", async () => {
    setup([ARCHIVE_ROUTE]);
    await board.refresh();
    triggerOf(featureCard("running", "f2")).click();
    await drain();
    expect(optionLabels()).toEqual(["Archive", "Stop"]);
  });

  it("the Archive option posts the archive endpoint and drops the card", async () => {
    setup([
      ARCHIVE_ROUTE,
      { method: "POST", url: "/api/board/features/f1/archive",
        body: feature("f1", "archived", "Draft feature", 1) },
    ]);
    await board.refresh();
    triggerOf(featureCard("draft", "f1")).click();
    await drain();
    const option = openMenu().querySelector(".board-card-flyout-item");
    option.click();
    await drain();
    const posts = fetchMock.calls.filter(
      (c) => c.method === "POST"
        && String(c.url).indexOf("/api/board/features/") === 0);
    expect(posts).toHaveLength(1);
    expect(posts[0].url).toBe("/api/board/features/f1/archive");
    // The optimistic local drop: the card leaves the live columns.
    const ids = Array.from(dom.getElementById("board-col-draft").children)
      .map((c) => c.dataset.featureId);
    expect(ids).toEqual([]);
    // Selecting the option closes the flyout.
    expect(openMenu()).toBe(null);
  });

  it("a failed archive (409: loop in flight) surfaces an error toast", async () => {
    // The user-reported path: archiving a running feature whose goal
    // loop is in flight hits the server's in-flight guard (409). The
    // error must surface as a toast, not on a board message line (the
    // line is gone), and the card must stay put.
    setup([
      ARCHIVE_ROUTE,
      { method: "POST", url: "/api/board/features/f2/archive", status: 409,
        body: { error: "Cannot archive a feature while one of its goal loops is in flight." } },
    ]);
    await board.refresh();
    triggerOf(featureCard("running", "f2")).click();
    await drain();
    const option = [...openMenu().querySelectorAll(".board-card-flyout-item")]
      .find((el) => el.textContent === "Archive");
    option.click();
    await drain();
    expect(fetchMock.calls.filter(
      (c) => c.method === "POST"
        && String(c.url).indexOf("/archive") !== -1)).toHaveLength(1);
    expect(toastTexts(dom).join("\n"))
      .toContain("Cannot archive a feature while one of its goal loops is in flight.");
    // No optimistic drop on failure: the card stays in its column.
    expect(featureCard("running", "f2")).toBeTruthy();
  });

  it("the Stop option posts the stop endpoint and closes the flyout", async () => {
    setup([
      ARCHIVE_ROUTE,
      { method: "POST", url: "/api/board/features/f2/stop",
        body: { ok: true, message: "Loop stop requested." } },
    ]);
    await board.refresh();
    triggerOf(featureCard("running", "f2")).click();
    await drain();
    const option = [...openMenu().querySelectorAll(".board-card-flyout-item")]
      .find((el) => el.textContent === "Stop");
    option.click();
    await drain();
    // The same seam the former header Stop button used.
    const posts = fetchMock.calls.filter(
      (c) => c.method === "POST"
        && String(c.url).indexOf("/api/board/features/") === 0);
    expect(posts).toHaveLength(1);
    expect(posts[0].url).toBe("/api/board/features/f2/stop");
    // Selecting the option closes the flyout.
    expect(openMenu()).toBe(null);
  });

  // -- exclusivity -----------------------------------------------------------------

  it("opening a second card's flyout closes the first", async () => {
    setup([ARCHIVE_ROUTE]);
    await board.refresh();
    triggerOf(featureCard("draft", "f1")).click();
    await drain();
    expect(openMenu()).toBeTruthy();
    triggerOf(featureCard("running", "f2")).click();
    await drain();
    // One panel at a time, re-anchored to the newest trigger.
    expect([...panel().children].filter(
      (c) => c.hasClass("board-card-flyout"))).toHaveLength(1);
    expect(openMenu()).toBeTruthy();
    // The re-anchored menu is f2's (running): Archive + Stop.
    expect(optionLabels()).toEqual(["Archive", "Stop"]);
  });

  it("clicking the same trigger again closes the flyout", async () => {
    setup([ARCHIVE_ROUTE]);
    await board.refresh();
    const trigger = triggerOf(featureCard("draft", "f1"));
    trigger.click();
    await drain();
    expect(openMenu()).toBeTruthy();
    trigger.click();
    await drain();
    expect(openMenu()).toBe(null);
  });

  it("an outside click closes the open flyout", async () => {
    setup([ARCHIVE_ROUTE]);
    await board.refresh();
    triggerOf(featureCard("draft", "f1")).click();
    await drain();
    expect(openMenu()).toBeTruthy();
    // A click on the board panel itself is outside the menu (the
    // panel is the menu's host, but not the menu's node).
    docClick(panel());
    expect(openMenu()).toBe(null);
    // A click inside the menu does not close it (the option's click
    // stops propagation; a panel click must not count as outside).
    const trigger = triggerOf(featureCard("draft", "f1"));
    trigger.click();
    await drain();
    const menu = openMenu();
    docClick(menu);
    expect(openMenu()).toBeTruthy();
  });

  // Simulate layout: fake viewport + the trigger's and board panel's
  // rects + every .board-card-flyout menu measuring as a real box at
  // its inline offsets (a detached menu reports a zero rect — the
  // helper's no-layout skip).
  function fakeLayout(trigger, panelEl, menuW, menuH) {
    const win = ctx.window;
    const saved = {
      w: win.innerWidth, h: win.innerHeight,
      rect: FakeElement.prototype.getBoundingClientRect,
      tRect: trigger.getBoundingClientRect,
      pRect: panelEl.getBoundingClientRect,
    };
    FakeElement.prototype.getBoundingClientRect = function () {
      if (!this.hasClass || !this.hasClass("board-card-flyout"))
        return undefined;
    // A detached menu reports a zero rect (the helper's no-layout
    // skip); once appended it measures as a real box at its inline
    // offsets.
    if (!this.parentNode) {
      return { left: 0, top: 0, width: 0, height: 0,
               right: 0, bottom: 0 };
    }
      const left = parseFloat(this.style.left) || 0;
      const top = parseFloat(this.style.top) || 0;
      return { left, top, width: menuW, height: menuH,
               right: left + menuW, bottom: top + menuH };
    };
    return {
      win,
      restore() {
        win.innerWidth = saved.w;
        win.innerHeight = saved.h;
        FakeElement.prototype.getBoundingClientRect = saved.rect;
        trigger.getBoundingClientRect = saved.tRect;
        panelEl.getBoundingClientRect = saved.pRect;
      },
    };
  }

  it("the flyout flips above the trigger near the viewport bottom", async () => {
    setup([ARCHIVE_ROUTE]);
    await board.refresh();
    const trigger = triggerOf(featureCard("draft", "f1"));
    const panelEl = panel();
    // The trigger sits low in a short viewport: the below seat
    // (trigger bottom 560 + 4 + menu height 80 = 644) clips the 600
    // bottom, so the helper flips the menu above the trigger — its
    // bottom edge lands 4px over the trigger's top edge
    // (500 - 80 - 4 = 416 viewport; host at 0, so 416 host-relative).
    trigger.getBoundingClientRect =
      () => ({ left: 300, top: 500, right: 316, bottom: 560 });
    panelEl.getBoundingClientRect =
      () => ({ left: 0, top: 0, right: 900, bottom: 900 });

    const layout = fakeLayout(trigger, panelEl, 140, 80);
    layout.win.innerHeight = 600;
    layout.win.innerWidth = 900;
    try {
      trigger.click();
      await drain();
      const menu = openMenu();
      expect(menu).toBeTruthy();
      expect(menu.style.top).toBe("416px");
      // The left edge stays aligned with the trigger (no shift needed).
      expect(menu.style.left).toBe("300px");
    } finally {
      layout.restore();
    }
  });

  it("the flyout shifts left near the viewport's right edge", async () => {
    setup([ARCHIVE_ROUTE]);
    await board.refresh();
    const trigger = triggerOf(featureCard("draft", "f1"));
    const panelEl = panel();
    // The trigger hugs the viewport's right edge: left 780 + menu
    // width 140 = 920 > 900, so the helper shifts the menu left until
    // its right edge lands at the viewport edge (left 760).
    trigger.getBoundingClientRect =
      () => ({ left: 780, top: 100, right: 796, bottom: 130 });
    panelEl.getBoundingClientRect =
      () => ({ left: 0, top: 0, right: 900, bottom: 900 });

    const layout = fakeLayout(trigger, panelEl, 140, 80);
    layout.win.innerHeight = 900;
    layout.win.innerWidth = 900;
    try {
      trigger.click();
      await drain();
      const menu = openMenu();
      expect(menu).toBeTruthy();
      expect(menu.style.left).toBe("760px");
      expect(menu.style.top).toBe("134px");
    } finally {
      layout.restore();
    }
  });

  it("Escape closes the open flyout", async () => {
    setup([ARCHIVE_ROUTE]);
    await board.refresh();
    triggerOf(featureCard("draft", "f1")).click();
    await drain();
    expect(openMenu()).toBeTruthy();
    dom.getElementById("board-panel").keydown("Escape");
    expect(openMenu()).toBe(null);
  });

  it("opening the flyout closes an open edit popover (shared registry)", async () => {
    // The shared popover registry (board-action-wiring.js) enforces
    // cross-surface exclusivity: the flyout's onBeforeOpen closes any
    // other open popover — here, the feature dialog's edit form.
    setup([
      ARCHIVE_ROUTE,
      { method: "GET", url: "/api/board/features/f1",
        body: FEATURES.features[0] },
      { method: "GET", url: "/api/board/features/f1/history",
        body: { history: [] } },
    ]);
    await board.refresh();
    await board.openFeature("f1");
    dom.getElementById("btn-feature-edit").click();
    expect(dom.getElementById("feature-edit-form").hidden).toBeFalsy();
    triggerOf(featureCard("draft", "f1")).click();
    await drain();
    // The flyout opens; the edit popover it displaced is closed.
    expect(openMenu()).toBeTruthy();
    expect(dom.getElementById("feature-edit-form").hidden).toBeTruthy();
  });

  it("opening an ask-agent menu closes an open flyout (shared registry)", async () => {
    setup([
      ARCHIVE_ROUTE,
      { method: "GET", url: "/api/board/features/f1",
        body: FEATURES.features[0] },
      { method: "GET", url: "/api/board/features/f1/history",
        body: { history: [] } },
      { method: "GET", url: "/api/chats/ask-agent/options",
        body: { feature: { draft: [
          { id: "start-feature", label: "Start and manage feature" }] } } },
    ]);
    await board.refresh();
    triggerOf(featureCard("draft", "f1")).click();
    await drain();
    expect(openMenu()).toBeTruthy();
    await board.openFeature("f1");
    dom.getElementById("btn-feature-ask-agent").click();
    await drain();
    // The menu opens; the card flyout it displaced is closed.
    expect(dom.getElementById("feature-dialog")
      .querySelectorAll(".board-action-menu")).toHaveLength(1);
    expect(openMenu()).toBe(null);
  });

  it("the flyout's registry entry leaves the active set on close", async () => {
    // The deregistration half of the wiring: after a close, the next
    // open re-registers cleanly (a fresh panel, no stale-entry error).
    setup([ARCHIVE_ROUTE]);
    await board.refresh();
    const trigger = triggerOf(featureCard("draft", "f1"));
    trigger.click();
    await drain();
    expect(openMenu()).toBeTruthy();
    trigger.click();
    await drain();
    expect(openMenu()).toBe(null);
    trigger.click();
    await drain();
    expect(openMenu()).toBeTruthy();
    expect(optionLabels()).toEqual(["Archive"]);
  });

  it("board-cards.css gives the flyout an explicit max-content width", () => {
    // The CSS half of the width contract, asserted structurally (the
    // fake DOM has no layout engine, the chat-status-flyout-cursor idiom):
    // the rule must carry `width: max-content` so the panel hugs its
    // widest option label instead of stretching toward the positioned
    // ancestor -- the same contract as .chat-row-menu in chat.css.
    const css = fs.readFileSync(
      path.join(__dirname, "..", "static", "css", "board-cards.css"), "utf-8");
    const rule = /\.board-card-flyout\s*\{([^}]*)\}/.exec(css);
    expect(rule).toBeTruthy();
    expect(rule[1]).toMatch(/width:\s*max-content/);
    // min-width keeps the compact floor shared with the chat row menu.
    expect(rule[1]).toMatch(/min-width:\s*140px/);
  });
});

run();
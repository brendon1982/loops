"use strict";

// Tests for the board's archive view mode (board-archive.js): the
// header toggle flips the view (columns + system switch hide, the
// search strip + wrapping archive column show), the back-button label,
// the archive card render (title, description, attention indicator,
// Unarchive action via the three-dots flyout), the card's
// feature-dialog click path and the board card's Archive action.
// Shared fixtures live in
// board-fixtures.js; the paging/search coverage lives in
// board-archive-list.test.js.

const fs = require("fs");
const path = require("path");

const { describe, it, expect, flush, run } = require("./harness.js");
const { feature, FEATURES, SYSTEM_RUNNING, bootBoard } = require("./board-fixtures.js");

let dom, ctx, board, fetchMock, streamStub;

function setup(routes) {
  ({ dom, ctx, board, fetchMock, streamStub } = bootBoard(routes));
}

// Drain the promise chain behind the toggle click (it drives a fetch,
// a render and the paint across several microtask turns).
async function drain() {
  for (let i = 0; i < 8; i++) await flush();
}

function archivedRows(count, extra) {
  const features = [];
  for (let i = 0; i < count; i++) {
    features.push(feature("a" + i, "archived", "Archived " + i, i + 1, extra));
  }
  return { features, limit: 50, offset: 0 };
}

// The archive card's header, as a live card's: the title first, then
// the three-dots flyout trigger.
function archiveCardHeader(card) {
  return Array.from(card.children)
    .find((c) => c.hasClass("board-card-header"));
}

function archiveTrigger(card) {
  return Array.from(archiveCardHeader(card).children)
    .find((c) => c.hasClass("board-card-flyout-button"));
}

function archiveCalls() {
  return fetchMock.calls.filter(
    (c) => String(c.url).indexOf("/api/board/features/archived") === 0
      || /\/(un)?archive$/.test(String(c.url)));
}

function toggleButton() {
  return dom.getElementById("btn-board-archive");
}

// Boot the board with the routes (board mode, first page fetched).
// The caller owns the toggle click: enterArchive is NOT a helper here
// because the tests assert different points on either side of the
// flip (board-mode labels vs the archive listing).
async function setupArchive(routes) {
  setup(routes);
  await board.refresh();
  await board.refreshSystem();
}

// Board mode -> click -> archive view showing.
async function enterArchive(routes) {
  await setupArchive(routes);
  toggleButton().click();
  await drain();
}

describe("board archive view mode", () => {
  // -- the view flip -----------------------------------------------------------

  it("toggling swaps the columns and system switch for the archive view", async () => {
    await setupArchive([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: /\/api\/board\/features\/archived/,
        body: archivedRows(2) },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_RUNNING },
    ]);
    // Board mode first: the live view shows, the archive view does not.
    expect(dom.getElementById("board-columns").hidden).toBeFalsy();
    expect(dom.getElementById("system-status").hidden).toBeFalsy();
    expect(dom.getElementById("btn-system-start").hidden).toBeFalsy();
    expect(dom.getElementById("board-archive-view").hidden).toBeTruthy();
    expect(dom.getElementById("board-archive-search").hidden).toBeTruthy();
    toggleButton().click();
    await drain();
    // Archive mode: the columns and the whole system switch give way
    // to the search strip and the archive column.
    expect(board.state.viewMode).toBe("archive");
    expect(dom.getElementById("board-columns").hidden).toBeTruthy();
    expect(dom.getElementById("system-status").hidden).toBeTruthy();
    expect(dom.getElementById("btn-system-start").hidden).toBeTruthy();
    expect(dom.getElementById("btn-system-stop").hidden).toBeTruthy();
    expect(dom.getElementById("board-archive-view").hidden).toBeFalsy();
    expect(dom.getElementById("board-archive-search").hidden).toBeFalsy();
  });

  it("toggling back restores the board and re-shows the system switch", async () => {
    await setupArchive([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: /\/api\/board\/features\/archived/,
        body: archivedRows(1) },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_RUNNING },
    ]);
    // Into the archive view, then back: the system switch returns.
    toggleButton().click();
    await drain();
    expect(board.state.viewMode).toBe("archive");
    toggleButton().click();
    await drain();
    expect(board.state.viewMode).toBe("board");
    expect(dom.getElementById("board-columns").hidden).toBeFalsy();
    expect(dom.getElementById("system-status").hidden).toBeFalsy();
    expect(dom.getElementById("btn-system-start").hidden).toBeFalsy();
    expect(dom.getElementById("btn-system-stop").hidden).toBeFalsy();
    expect(dom.getElementById("board-archive-view").hidden).toBeTruthy();
    expect(dom.getElementById("board-archive-search").hidden).toBeTruthy();
  });

  it("the toggle is the back button while the archive view shows", async () => {
    await setupArchive([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: /\/api\/board\/features\/archived/,
        body: archivedRows(1) },
    ]);
    expect(toggleButton().getAttribute("aria-label"))
      .toBe("Show archived features");
    expect(toggleButton().getAttribute("title"))
      .toBe("Show archived features");
    // The glyph shows the archive box while the board shows.
    expect(toggleButton().innerHTML).toContain("archive-box");
    toggleButton().click();
    await drain();
    expect(toggleButton().getAttribute("aria-label")).toBe("Back to board");
    expect(toggleButton().getAttribute("title")).toBe("Back to board");
    // The glyph flips too (icon-only: the markup is the whole label).
    expect(toggleButton().innerHTML).toContain("arrow-left");
  });

  // -- the archive listing render ------------------------------------------------

  it("renders one wrapping card per archived feature", async () => {
    await enterArchive([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: /\/api\/board\/features\/archived/,
        body: archivedRows(3) },
    ]);
    const list = dom.getElementById("board-archive-list");
    const cards = Array.from(list.children);
    expect(cards).toHaveLength(3);
    expect(cards[0].hasClass("board-card")).toBeTruthy();
    // The fixed-width class (board.css pins .board-feature-archived to
    // 400px — see the CSS-audit block below).
    expect(cards[0].hasClass("board-feature-archived")).toBeTruthy();
    expect(cards.map((c) => c.dataset.featureId))
      .toEqual(["a0", "a1", "a2"]);
  });

  it("an archive card shows title, description and attention indicator", async () => {
    await enterArchive([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: /\/api\/board\/features\/archived/,
        body: archivedRows(2, {
          description: "An archived description.",
          needs_attention: 1,
        }) },
    ]);
    const card = Array.from(dom.getElementById("board-archive-list").children)
      .find((c) => c.dataset.featureId === "a0");
    expect(card.textContent).toContain("Archived 0");
    expect(card.textContent).toContain("An archived description.");
    const attention = Array.from(card.children)
      .find((c) => c.hasClass("board-feature-attention"));
    expect(attention).toBeTruthy();
    expect(attention.hidden).toBeFalsy();
    expect(attention.textContent).toContain("needs attention");
  });

  it("clicking an archive card opens the feature dialog", async () => {
    await enterArchive([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: /\/api\/board\/features\/archived/,
        body: archivedRows(1) },
      { method: "GET", url: "/api/board/features/a0",
        body: feature("a0", "archived", "Archived 0", 1) },
      { method: "GET", url: "/api/board/features/a0/history",
        body: { history: [] } },
    ]);
    const card = Array.from(dom.getElementById("board-archive-list").children)[0];
    card.click();
    await drain();
    expect(board.state.selectedFeature).toBe("a0");
    expect(dom.getElementById("feature-dialog").hidden).toBeFalsy();
    expect(fetchMock.calls.some(
      (c) => c.url === "/api/board/features/a0")).toBeTruthy();
  });

  // -- the actions ----------------------------------------------------------------

  it("the flyout's Unarchive option posts the unarchive endpoint and drops the row", async () => {
    await enterArchive([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: /\/api\/board\/features\/archived/,
        body: archivedRows(2) },
      { method: "POST", url: "/api/board/features/a1/unarchive",
        body: feature("a1", "attention", "Archived 1", 1) },
    ]);
    const card = Array.from(dom.getElementById("board-archive-list").children)
      .find((c) => c.dataset.featureId === "a1");
    archiveTrigger(card).click();
    await drain();
    // The archive card's flyout carries Unarchive alone.
    const option = Array.from(dom.getElementById("board-panel")
      .querySelectorAll(".board-card-flyout-item"))
      .find((el) => el.textContent === "Unarchive");
    expect(option).toBeTruthy();
    option.click();
    await drain();
    const posts = fetchMock.calls.filter(
      (c) => c.method === "POST"
        && String(c.url).indexOf("/api/board/features/") === 0);
    expect(posts).toHaveLength(1);
    expect(posts[0].url).toBe("/api/board/features/a1/unarchive");
    // The optimistic local drop: the row leaves the listing.
    const ids = Array.from(dom.getElementById("board-archive-list").children)
      .map((c) => c.dataset.featureId);
    expect(ids).toEqual(["a0"]);
  });

  it("the header cluster puts the archive toggle left of the system buttons", () => {
    // DOM order is the placement: the toggle (a view-mode switch) sits
    // LEFT of the system Start/Stop switch — the chat sidebar's
    // arrangement, primary actions rightmost.
    const html = fs.readFileSync(
      path.join(__dirname, "..", "static", "partials", "view-board.html"),
      "utf-8");
    const cluster = /<div class="btn-cluster">([\s\S]*?)<\/div>/.exec(html);
    expect(cluster).toBeTruthy();
    const ids = (cluster[1].match(/id="([^"]+)"/g) || [])
      .map((m) => m.slice(4, -1));
    expect(ids).toEqual(["btn-board-archive", "btn-system-start",
      "btn-system-stop"]);
  });

  it("the archive card's top row carries the three-dots trigger, not an unarchive button", async () => {
    await enterArchive([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: /\/api\/board\/features\/archived/,
        body: archivedRows(1) },
    ]);
    const card = Array.from(dom.getElementById("board-archive-list").children)[0];
    const header = archiveCardHeader(card);
    expect(header).toBeTruthy();
    // The header's FIRST child is the title; the three-dots trigger is
    // its right-side sibling (the live card's DOM order).
    const kids = Array.from(header.children);
    expect(kids[0].hasClass("board-card-title")).toBeTruthy();
    const trigger = kids[1];
    expect(trigger.hasClass("board-card-flyout-button")).toBeTruthy();
    expect(trigger.hasClass("icon-only")).toBeTruthy();
    expect(trigger.getAttribute("aria-label")).toBe("Feature actions");
    expect(trigger.getAttribute("title")).toBe("Feature actions");
    // The VERTICAL three-dots glyph, via the html prop (never a text
    // node holding raw markup).
    expect(trigger.find((node) => node.tagName === "SVG")).toBeTruthy();
    expect(trigger.innerHTML).toContain("outline-ellipsis-vertical");
    // The direct unarchive icon button is gone from the header.
    expect(kids.some((c) => c.hasClass("board-card-unarchive-button")))
      .toBe(false);
    // No bottom-row text button: the card body holds only the header,
    // the attention indicator and the description — never a button.
    expect(Array.from(card.children)
      .every((c) => c.tagName !== "BUTTON")).toBeTruthy();
  });

  it("clicking the archive card's trigger does not open the dialog", async () => {
    await enterArchive([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: /\/api\/board\/features\/archived/,
        body: archivedRows(1) },
    ]);
    const card = Array.from(dom.getElementById("board-archive-list").children)[0];
    archiveTrigger(card).click();
    await drain();
    // The trigger stops propagation: the card's click path never runs;
    // the flyout opened instead, offering Unarchive.
    expect(board.state.selectedFeature).toBe(null);
    expect(dom.getElementById("feature-dialog").hidden).toBeTruthy();
    expect(Array.from(dom.getElementById("board-panel")
      .querySelectorAll(".board-card-flyout-item"))
      .map((el) => el.textContent)).toEqual(["Unarchive"]);
    expect(fetchMock.calls.some(
      (c) => c.url === "/api/board/features/a0")).toBeFalsy();
  });

  it("the archive card's flyout offers Unarchive alone", async () => {
    await enterArchive([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: /\/api\/board\/features\/archived/,
        body: archivedRows(2) },
    ]);
    const card = Array.from(dom.getElementById("board-archive-list").children)[0];
    archiveTrigger(card).click();
    await drain();
    // No Archive (nothing left to archive) and no Stop (an archived
    // feature runs no loop) — the archived trigger's menu is Unarchive
    // only.
    expect(Array.from(dom.getElementById("board-panel")
      .querySelectorAll(".board-card-flyout-item"))
      .map((el) => el.textContent)).toEqual(["Unarchive"]);
  });

  it("an Archive action on a live card posts the archive endpoint", async () => {
    // The flyout path on a live card lives in
    // board-card-flyout.test.js; this one keeps the view-mode coverage
    // (setupArchive drives the board-mode boot the action needs).
    await setupArchive([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "POST", url: "/api/board/features/f1/archive",
        body: feature("f1", "archived", "Draft feature", 1) },
      { method: "GET", url: /\/api\/board\/features\/archived/,
        body: archivedRows(1) },
    ]);
    // Board mode, live card: the header's three-dots trigger opens
    // the flyout and its Archive option runs the archive path.
    const card = dom.getElementById("board-col-draft").children[0];
    expect(card.dataset.featureId).toBe("f1");
    const header = Array.from(card.children)
      .find((c) => c.hasClass("board-card-header"));
    const trigger = Array.from(header.children)
      .find((c) => c.hasClass("board-card-flyout-button"));
    trigger.click();
    await drain();
    const option = dom.getElementById("board-panel")
      .querySelector(".board-card-flyout-item");
    expect(option.textContent).toBe("Archive");
    option.click();
    await drain();
    const posts = fetchMock.calls.filter(
      (c) => c.method === "POST"
        && String(c.url).indexOf("/api/board/features/") === 0);
    expect(posts).toHaveLength(1);
    expect(posts[0].url).toBe("/api/board/features/f1/archive");
  });

  it("feature_archived for the open feature closes the dialog", async () => {
    await setupArchive([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: /\/api\/board\/features\/archived/,
        body: archivedRows(1) },
      { method: "GET", url: "/api/board/features/f1",
        body: FEATURES.features[0] },
      { method: "GET", url: "/api/board/features/f1/history",
        body: { history: [] } },
    ]);
    toggleButton().click(); // into the archive view
    await drain();
    toggleButton().click(); // back to the board
    await drain();
    board.openFeature("f1");
    await drain();
    expect(board.state.selectedFeature).toBe("f1");
    // Board-channel shape: {channel?, type, data} under "board".
    streamStub.emit("board", { type: "feature_archived",
      data: { featureId: "f1" } });
    expect(board.state.selectedFeature).toBe(null);
    expect(dom.getElementById("feature-dialog").hidden).toBeTruthy();
  });

  // -- the archive view's stylesheet contract (structural CSS audit) ---------
  //
  // The fake DOM has no layout engine, so the two board.css rules the
  // archive view's chrome depends on are asserted on the sheet
  // directly (the chat-sidebar-css.test.js / css.test.js approach).

  it("the archived card carries the fixed 400px width rule", () => {
    const css = fs.readFileSync(
      path.join(__dirname, "..", "static", "css", "board.css"), "utf-8");
    const rule = /\.board-feature-archived\s*\{([^}]*)\}/.exec(css);
    expect(rule).toBeTruthy();
    expect(rule[1]).toContain("width: 400px");
    // flex-shrink 0: the width is a hard minimum in the wrapping
    // listing, never squeezed below 400px by a long description.
    expect(rule[1]).toMatch(/flex: 0 0 400px/);
  });

  it("the search strip keeps a bottom gap above the listing well", () => {
    const css = fs.readFileSync(
      path.join(__dirname, "..", "static", "css", "board.css"), "utf-8");
    const rule = /\.board-archive-search\s*\{([^}]*)\}/.exec(css);
    expect(rule).toBeTruthy();
    // A non-zero bottom padding: the well's dark surface starts below
    // the strip, not flush against the input.
    expect(rule[1]).toMatch(/padding: 8px 0 6px/);
    expect(rule[1]).not.toMatch(/padding: 8px 0 0\b/);
  });
});

run();

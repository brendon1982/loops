"use strict";

// Tests for the board view's feature-card rendering (the keyed column
// reconcile, the card builder, the goal summary) and the drag-and-drop
// cursor decision. Split from the former monolithic board test file by
// area; the drag-and-drop placeholder/move tests live in the sibling
// board-dnd.test.js. Shared fixtures live in board-fixtures.js.

const { describe, it, expect, flush, run } = require("./harness.js");
const fs = require("fs");
const path = require("path");
const { feature, goal, FEATURES, FEATURE_HISTORY,
  SYSTEM_STOPPED, SYSTEM_RUNNING, SYSTEM_HALTED,
  INDEX_HTML, bootBoard, toastTexts } = require("./board-fixtures.js");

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

// The card's header row: the title plus the three-dots flyout
// trigger (the card's actions live in the flyout's menu).
function headerOf(card) {
  return Array.from(card.children)
    .find((c) => c.hasClass("board-card-header"));
}

describe("feature cards", () => {
  // -- rendering -------------------------------------------------------------
  
  it("renders one feature card per status column", async () => {
    setup();
    await board.refresh();
    expect(dom.getElementById("board-col-draft").children).toHaveLength(1);
    expect(dom.getElementById("board-col-running").children).toHaveLength(3);
    expect(dom.getElementById("board-col-complete").children).toHaveLength(1);
    expect(dom.getElementById("board-col-attention")).toBeNull();
    expect(featureDiv("draft", "f1").textContent).toContain("Draft feature");
  });
  
  it("renders features in server order within a column", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: { features: [
        feature("f1", "draft", "First", 1),
        feature("f2", "draft", "Second", 2),
      ] } },
    ]);
    await board.refresh();
    const draft = dom.getElementById("board-col-draft").children;
    expect(draft).toHaveLength(2);
    expect(draft[0].dataset.featureId).toBe("f1");
    expect(draft[1].dataset.featureId).toBe("f2");
  });
  
  it("shows a truncated description on the feature card", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: { features: [
        feature("f1", "draft", "T", 1, { description: "x".repeat(300) }),
      ] } },
    ]);
    await board.refresh();
    const desc = Array.from(featureDiv("draft", "f1").children)
      .find((c) => c.hasClass("board-card-desc"));
    expect(desc).toBeTruthy();
    expect(desc.textContent.length <= 160).toBeTruthy();
    expect(desc.textContent.endsWith("\u2026")).toBeTruthy();
  });
  
  it("shows the needs-attention indicator", async () => {
    setup();
    await board.refresh();
    const attention = Array.from(featureDiv("running", "f5").children)
      .find((c) => c.hasClass("board-feature-attention"));
    expect(attention).toBeTruthy();
    expect(attention.textContent).toContain("needs attention");
    // Keyed rendering keeps the node and hides it instead of removing it.
    const none = Array.from(featureDiv("draft", "f1").children)
      .find((c) => c.hasClass("board-feature-attention"));
    expect(none.hidden).toBe(true);
  });
  
  it("shows the goal count and per-column summary", async () => {
    setup();
    await board.refresh();
    const summary = Array.from(featureDiv("draft", "f1").children)
      .find((c) => c.hasClass("board-feature-summary"));
    expect(summary.textContent).toBe("2 goals: 1 backlog, 1 todo");
    const empty = featureDiv("complete", "f4");
    const emptySummary = Array.from(empty.children)
      .find((c) => c.hasClass("board-feature-summary"));
    expect(emptySummary.textContent).toBe("1 goal: 1 done");
  });
  
  it("shows 'No goals' for a feature without goals", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: { features: [
        feature("f1", "draft", "Empty", 1),
      ] } },
    ]);
    await board.refresh();
    const summary = Array.from(featureDiv("draft", "f1").children)
      .find((c) => c.hasClass("board-feature-summary"));
    expect(summary.textContent).toBe("No goals");
  });
  
  it("nests the feature's goals as compact rows with column state", async () => {
    setup();
    await board.refresh();
    const card = featureDiv("draft", "f1");
    const goals = Array.from(card.children).find((c) => c.hasClass("board-feature-goals"));
    expect(goals).toBeTruthy();
    expect(goals.children).toHaveLength(2);
    const row = goals.children[0];
    expect(row.dataset.goalId).toBe("g1");
    expect(row.textContent).toContain("Backlog goal");
    expect(row.textContent).toContain("backlog");
  });
  
  it("marks failed goals with a failed indicator", async () => {
    setup();
    await board.refresh();
    const goals = Array.from(featureDiv("running", "f5").children)
      .find((c) => c.hasClass("board-feature-goals"));
    const failed = Array.from(goals.children[0].children)
      .find((c) => c.hasClass("board-goal-failed"));
    expect(failed).toBeTruthy();
    expect(failed.textContent).toContain("failed");
  });
  
  // The server delivers the nested list in predicted run order (the
  // store's run_order_for_feature) and the client renders it verbatim:
  // a fixture whose card order does not match column order proves the
  // nested list follows the payload, not a local sort.
  it("renders nested goals in payload order, not column order", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: { features: [
        feature("f1", "running", "Order feature", 1, {
          cards: [
            { id: "g2", title: "Todo first", column: "todo", blocked: true },
            { id: "g1", title: "Wip first", column: "wip", blocked: false },
            { id: "g3", title: "Done last", column: "done", blocked: false },
          ],
        }),
      ] } },
    ]);
    await board.refresh();
    const goals = Array.from(featureDiv("running", "f1").children)
      .find((c) => c.hasClass("board-feature-goals"));
    expect(goals.children).toHaveLength(3);
    expect(Array.from(goals.children).map((row) => row.dataset.goalId))
      .toEqual(["g2", "g1", "g3"]);
  });

  it("marks a queued todo goal with a queued indicator left of the status", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: { features: [
        feature("f1", "running", "Blocked feature", 1, {
          cards: [
            { id: "g1", title: "Blocked todo", column: "todo", blocked: true },
            { id: "g2", title: "Free todo", column: "todo", blocked: false },
            { id: "g3", title: "Done goal", column: "done", blocked: false },
          ],
        }),
      ] } },
    ]);
    await board.refresh();
    const goals = Array.from(featureDiv("running", "f1").children)
      .find((c) => c.hasClass("board-feature-goals"));
    const [queuedRow, freeRow, doneRow] = goals.children;
    const queuedIndicator = Array.from(queuedRow.children)
      .find((c) => c.hasClass("board-goal-queued"));
    expect(queuedIndicator).toBeTruthy();
    // The display label is "queued" (the payload flag stays `blocked`).
    expect(queuedIndicator.textContent).toContain("queued");
    // The indicator group sits LEFT of the status label: the queued
    // indicator precedes the column-status span in the row's children.
    const status = Array.from(queuedRow.children)
      .find((c) => c.hasClass("board-goal-column"));
    const kids = Array.from(queuedRow.children);
    expect(kids.indexOf(queuedIndicator) < kids.indexOf(status)).toBe(true);
    // Keyed rendering keeps the node and hides it instead of removing
    // it: the free todo, the done goal and a reused node's stale flag
    // all carry a hidden indicator.
    const freeIndicator = Array.from(freeRow.children)
      .find((c) => c.hasClass("board-goal-queued"));
    expect(freeIndicator.hidden).toBe(true);
    const doneIndicator = Array.from(doneRow.children)
      .find((c) => c.hasClass("board-goal-queued"));
    expect(doneIndicator.hidden).toBe(true);
  });

  // The fake DOM has no layout engine, so the right-alignment rule is
  // asserted on the sheet directly (the board-card-flyout width-audit
  // idiom): the status label carries margin-left: auto and
  // text-align: right so the status labels line up across rows.
  it("board-cards.css right-aligns the goal status label", () => {
    const css = fs.readFileSync(
      path.join(__dirname, "..", "static", "css", "board-cards.css"), "utf-8");
    const rule = /\.board-goal-column\s*\{([^}]*)\}/.exec(css);
    expect(rule).toBeTruthy();
    expect(rule[1]).toMatch(/margin-left:\s*auto/);
    expect(rule[1]).toMatch(/text-align:\s*right/);
  });

  // The flag only means something on a todo goal: a reused keyed row
  // moved off todo must drop both the indicator and the row treatment
  // even while the payload still carries blocked: true.
  it("hides the queued indicator when a queued todo moves to wip", async () => {
    // installFetch matches the first matching route, so the list
    // route is stateful: flip the payload after the first refresh.
    let column = "todo";
    setup([
      { method: "GET", url: "/api/board/features", body: () => ({
        features: [
          feature("f1", "running", "Blocked feature", 1, {
            cards: [
              { id: "g1", title: "Blocked todo", column, blocked: true },
            ],
          }),
        ],
      }) },
    ]);
    await board.refresh();
    let goals = Array.from(featureDiv("running", "f1").children)
      .find((c) => c.hasClass("board-feature-goals"));
    const row = goals.children[0];
    expect(row.hasClass("board-goal-queued-row")).toBe(true);
    // Keyed reuse: the same node is updated for the next payload.
    const indicator = Array.from(row.children)
      .find((c) => c.hasClass("board-goal-queued"));
    expect(indicator.hidden).toBe(false);
    column = "wip";
    await board.refresh();
    goals = Array.from(featureDiv("running", "f1").children)
      .find((c) => c.hasClass("board-feature-goals"));
    expect(goals.children[0]).toBe(row);
    expect(indicator.hidden).toBe(true);
    expect(row.hasClass("board-goal-queued-row")).toBe(false);
  });

  it("every feature card is draggable", async () => {
    setup();
    await board.refresh();
    for (const column of ["draft", "running", "complete"]) {
      const card = dom.getElementById("board-col-" + column).children[0];
      expect(card.draggable).toBe(true);
    }
  });

  // The card's draggability is the stronger affordance than its
  // clickability (deliberate product decision, superseding the old
  // pointer-cursor rule): the sheet's base .board-card rule carries
  // cursor: grab, the in-flight .dragging state carries grabbing, and
  // the drop-position placeholder (.board-drop-placeholder) is a
  // dashed, borderless slot (board-cards.css; the drag handlers in
  // board-cards.js toggle the classes and seat the placeholder).
  it("board cards show the grab cursor, grabbing while dragging", () => {
    const css = fs.readFileSync(
      path.join(__dirname, "..", "static", "css", "board-cards.css"), "utf-8");
    const base = /\.board-card\s*\{([^}]*)\}/.exec(css);
    expect(base).toBeTruthy();
    expect(base[1]).toMatch(/cursor:\s*grab/);
    const dragging = /\.board-card\.dragging\s*\{([^}]*)\}/.exec(css);
    expect(dragging).toBeTruthy();
    expect(dragging[1]).toMatch(/cursor:\s*grabbing/);
    const placeholder = /\.board-drop-placeholder\s*\{([^}]*)\}/.exec(css);
    expect(placeholder).toBeTruthy();
    expect(placeholder[1]).toMatch(/border:\s*1px\s+dashed/);
    expect(placeholder[1]).not.toMatch(/background/);
  });
  
  it("the feature card's header carries only the title and the flyout trigger", async () => {
    setup();
    await board.refresh();
    for (const [column, id] of [["running", "f2"], ["draft", "f1"]]) {
      const card = featureDiv(column, id);
      const header = headerOf(card);
      expect(header).toBeTruthy();
      // The header row carries the card title and the three-dots
      // trigger — and nothing else: the header's action buttons are
      // gone (the card's actions live in the flyout's menu).
      const title = Array.from(header.children)
        .find((c) => c.hasClass("board-card-title"));
      expect(title).toBeTruthy();
      const trigger = Array.from(header.children)
        .find((c) => c.hasClass("board-card-flyout-button"));
      expect(trigger).toBeTruthy();
      expect(header.children).toHaveLength(2);
    }
  });
  
  // Regression: icon() returns an HTML string. Passing it as a direct h()
  // child would make h() create a TEXT node, rendering the raw <svg>
  // markup as visible text. Icons must render via the html: prop (a real
  // element tree, no text leak).
  it("icon sites render real svg elements, never raw markup text", async () => {
    setup();
    await board.refresh();
    // Collect every icon-bearing site on the feature cards: the
    // flagged card's needs-attention indicator and nested
    // failed-goal indicator (built the same way), plus another
    // running card's flyout trigger (the header's other icon site).
    const stop = Array.from(headerOf(featureDiv("running", "f2")).children)
      .find((c) => c.hasClass("board-card-flyout-button"));
    const attention = Array.from(featureDiv("running", "f5").children)
      .find((c) => c.hasClass("board-feature-attention"));
    const goals = Array.from(featureDiv("running", "f5").children)
      .find((c) => c.hasClass("board-feature-goals"));
    const failed = Array.from(goals.children[0].children)
      .find((c) => c.hasClass("board-goal-failed"));
    // The queued indicator site (built the same way as failed):
    // the fixture's todo goal is queued, so the indicator is visible.
    const draftGoals = Array.from(featureDiv("draft", "f1").children)
      .find((c) => c.hasClass("board-feature-goals"));
    const queued = Array.from(draftGoals.children[1].children)
      .find((c) => c.hasClass("board-goal-queued"));
    for (const site of [stop, attention, failed, queued]) {
      expect(site).toBeTruthy();
      // The icon position holds a real <svg> element (innerHTML-built),
      // not a text node of raw markup.
      const svg = site.find((node) => node.tagName === "SVG");
      expect(svg).toBeTruthy();
      expect(svg.hasClass("icon")).toBe(true);
      // The labeled sites (attention, failed, queued) carry visible
      // text, and the icon-only Stop button carries none. Either way,
      // no visible text node may contain raw markup ("<svg" would be
      // the leak; "icon-" catches attribute fragments).
      const textNodes = site.findAll((node) => node.tagName === "#TEXT");
      if (site === stop) {
        expect(textNodes).toHaveLength(0);
        expect(stop.title).toContain("Feature actions");
      } else {
        expect(textNodes.length > 0).toBe(true);
      }
      for (const text of textNodes) {
        expect(text.textContent).not.toContain("<svg");
        expect(text.textContent).not.toContain("icon-");
      }
    }
  });
  
});

run();

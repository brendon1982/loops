"use strict";

// Tests for the board view's feature dialog (static/js/board-feature-dialog.js):
// the goal list with open/move actions, the edit form, the full
// description, the attention block, the history tab, and the Stop
// button. Split out of board.test.js.

const { describe, it, expect, flush, run } = require("./harness.js");
const { feature, goal, FEATURES, CARD_G1, EVENTS, HISTORY,
  FEATURE_HISTORY, FEATURE_HISTORY_ATTENTION, SYSTEM_STOPPED,
  SYSTEM_RUNNING, INDEX_HTML, bootBoard } =
  require("./board-fixtures.js");

describe("Board view: feature dialog", () => {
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

  function goalRow(container, id) {
    return Array.from(container.children).find((c) => c.dataset.goalId === id);
  }

// -- dialog overflow bounds (CSS audit) ------------------------------------
//
// Every scrollable region of both dialogs must be BOUNDED (flex sizing
// plus overflow) so long content scrolls inside its card instead of
// growing the dialog and pushing the dialog chrome off-screen. The fake DOM
// has no layout engine, so these assert on the stylesheets and the
// markup directly (the same approach as css.test.js).

const fs = require("fs");
const path = require("path");

function readBoardCss() {
  // Dialog chrome and sections live in board-dialogs.css after the
  // board stylesheet split (board.css keeps only the board message line).
  return fs.readFileSync(
    path.join(__dirname, "..", "static", "css", "board-dialogs.css"), "utf-8");
}

function ruleBody(css, selector) {
  const re = new RegExp(
    "(?:^|[},])\\s*" + selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") +
    "\\s*\\{([^}]*)\\}", "m");
  const m = re.exec(css);
  return m ? m[1] : null;
}

function expectBounded(css, selector) {
  const body = ruleBody(css, selector);
  expect(body).toBeTruthy();
  // Grows into the dialog's leftover height but shrinks below its
  // content, so it never forces the dialog taller than max-height.
  expect(body).toMatch(/flex: (1|0 1)/);
  // min-height: 0 is what lets a flex child actually shrink below
  // its content box (the default min-height: auto would not).
  expect(body).toContain("min-height: 0");
  expect(body).toContain("overflow-y: auto");
}

it("the feature dialog's tab sections are bounded, scrollable cards", () => {
  const css = readBoardCss();
  // Goals and history share .board-dialog-section.
  expectBounded(css, ".board-dialog-section");
  // The markup: each tab section carries the class.
  const html = fs.readFileSync(
    path.join(__dirname, "..", "static", "partials", "view-board.html"),
    "utf-8");
  for (const id of ["feature-goals", "feature-history"]) {
    const sectionRe = new RegExp(
      'id="' + id + '"[^>]*class="[^"]*board-dialog-section');
    expect(sectionRe.test(html)).toBe(true);
  }
});

it("the feature description is a bounded card under the tabs", () => {
  const css = readBoardCss();
  const body = ruleBody(css, ".board-feature-description");
  expect(body).toBeTruthy();
  // Card look, same pattern as .board-dialog-section.
  expect(body).toContain("background: var(--bg)");
  expect(body).toContain("border: 1px solid var(--border)");
  expect(body).toContain("border-radius: 8px");
  // Bounded: capped height + internal scrolling, never the whole dialog.
  expect(body).toMatch(/max-height: /);
  expect(body).toContain("overflow-y: auto");
  // The section below it keeps flex: 1 and absorbs the rest.
  expectBounded(css, ".board-dialog-section");
});

it("the hidden description collapses fully, with no card or gap", () => {
  const css = readBoardCss();
  const collapsed = ruleBody(css, ".board-feature-description[hidden]");
  expect(collapsed).toBeTruthy();
  expect(collapsed).toContain("display: none");
  // No stray margin/padding/border when the block is hidden.
  expect(collapsed).toContain("margin: 0");
  expect(collapsed).toContain("padding: 0");
  expect(collapsed).toContain("border: 0");
  // And the shared [hidden] rule (base.css) is what actually wins.
  const base = fs.readFileSync(
    path.join(__dirname, "..", "static", "css", "base.css"), "utf-8");
  const hiddenRule = ruleBody(base, "[hidden]");
  expect(hiddenRule).toContain("display: none !important");
});

it("the goal dialog's tab sections are bounded, scrollable cards", () => {
  const css = readBoardCss();
  // Goal tab: the detail card.
  expectBounded(css, ".board-dialog-section");
  // Events tab: the wrapper is bounded so the thread inside scrolls
  // and the dialog chrome stays pinned.
  const wrap = ruleBody(css, ".board-events-wrap");
  expect(wrap).toBeTruthy();
  expect(wrap).toMatch(/flex: 1/);
  expect(wrap).toContain("min-height: 0");
  expect(wrap).toContain("overflow: hidden");
  expectBounded(css, ".board-events");
  // History tab.
  expectBounded(css, ".board-history");
});

it("the dialog chrome rows cannot be squeezed by a tall dialog", () => {
  const css = readBoardCss();
  // Tabs and the dialog header are flex rows: default shrink would
  // compress them when the content overflows, so both are pinned with
  // flex: none.
  for (const selector of [".board-tabs", ".board-dialog-header"]) {
    const body = ruleBody(css, selector);
    expect(body).toBeTruthy();
    expect(body).toContain("flex: none");
  }
});

it("the header action cluster is pinned top-right and never wraps", () => {
  const css = readBoardCss();
  // The header row never wraps: the cluster cannot drop below the
  // title; the title loses the leftover space instead (truncates with
  // an ellipsis in its own narrowed column).
  const header = ruleBody(css, ".board-dialog-header");
  expect(header).toBeTruthy();
  expect(header).toContain("flex-wrap: nowrap");
  const title = ruleBody(css, ".board-dialog-header .board-dialog-title");
  expect(title).toBeTruthy();
  expect(title).toContain("flex: 1");
  expect(title).toContain("min-width: 0");
  expect(title).toContain("text-overflow: ellipsis");
  // The cluster itself: fixed width, never wrapping, never shrinking.
  const cluster = ruleBody(css, ".board-dialog-header .btn-cluster");
  expect(cluster).toBeTruthy();
  expect(cluster).toContain("flex: 0 0 auto");
  expect(cluster).toContain("flex-wrap: nowrap");
});

// -- feature dialog ---------------------------------------------------------

it("clicking a feature card opens the feature dialog", async () => {
  setup();
  await board.refresh();
  featureDiv("draft", "f1").click();
  await flush();
  expect(board.state.selectedFeature).toBe("f1");
  expect(dom.getElementById("feature-dialog").hidden).toBeFalsy();
  expect(dom.getElementById("feature-dialog-title").textContent)
    .toBe("Draft feature");
});

it("the feature dialog lists the goals with move actions only", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f1");
  const rows = dom.getElementById("feature-goals").children;
  expect(rows).toHaveLength(2);
  expect(rows[0].textContent).toContain("Backlog goal");
  // The Open button is gone: the row itself opens the dialog.
  const openButton = Array.from(rows[0].children)
    .find((c) => c.hasClass("board-goal-open"));
  expect(openButton).toBeFalsy();
  const moveButton = Array.from(rows[0].children)
    .find((c) => c.hasClass("board-goal-move"));
  expect(moveButton).toBeTruthy();
  // A wip goal has no move button (only backlog-equivalent states).
  // Keyed rendering keeps the node and hides it instead of removing it.
  await board.openFeature("f2");
  const wipRow = goalRow(dom.getElementById("feature-goals"), "g3");
  expect(Array.from(wipRow.children).find((c) => c.hasClass("board-goal-move")).hidden)
    .toBe(true);
});

it("clicking a feature dialog goal row opens the goal dialog", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f1");
  goalRow(dom.getElementById("feature-goals"), "g1").click();
  await flush();
  expect(board.state.selectedGoal).toBe("g1");
  expect(dom.getElementById("goal-dialog").hidden).toBeFalsy();
  expect(dom.getElementById("goal-dialog-title").textContent)
    .toBe("Backlog goal");
});

it("the feature dialog's Move button does not also open the goal dialog", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/features/f1", body: FEATURES.features[0] },
    { method: "GET", url: "/api/board/features/f1/history",
      body: { history: FEATURE_HISTORY } },
    { method: "POST", url: "/api/board/cards/g1/move",
      body: FEATURES.features[0] },
  ]);
  await board.refresh();
  await board.openFeature("f1");
  const moveButton = Array.from(goalRow(dom.getElementById("feature-goals"), "g1").children)
    .find((c) => c.hasClass("board-goal-move"));
  moveButton.click();
  await flush();
  expect(calls("POST", "/api/board/cards/g1/move")).toHaveLength(1);
  // The Move click stopped propagation before the row handler: no goal
  // dialog opened.
  expect(board.state.selectedGoal).toBe(null);
  expect(dom.getElementById("goal-dialog").hidden).toBeTruthy();
});

it("the goal row's Move button moves the goal via the card move endpoint", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/features/f1", body: FEATURES.features[0] },
    { method: "GET", url: "/api/board/features/f1/history",
      body: { history: FEATURE_HISTORY } },
    { method: "POST", url: "/api/board/cards/g1/move",
      body: FEATURES.features[0] },
  ]);
  await board.refresh();
  await board.openFeature("f1");
  const moveButton = Array.from(goalRow(dom.getElementById("feature-goals"), "g1").children)
    .find((c) => c.hasClass("board-goal-move"));
  moveButton.click();
  await flush();
  const moveCalls = calls("POST", "/api/board/cards/g1/move");
  expect(moveCalls).toHaveLength(1);
  expect(JSON.parse(moveCalls[0].options.body)).toEqual({ column: "todo" });
});

it("editing the feature title and saving calls PUT", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/features/f1", body: FEATURES.features[0] },
    { method: "GET", url: "/api/board/features/f1/history",
      body: { history: FEATURE_HISTORY } },
    { method: "PUT", url: "/api/board/features/f1",
      body: Object.assign({}, FEATURES.features[0], { title: "Renamed" }) },
  ]);
  await board.refresh();
  await board.openFeature("f1");
  dom.getElementById("btn-feature-edit").click();
  expect(dom.getElementById("feature-edit-form").hidden).toBeFalsy();
  expect(dom.getElementById("feature-edit-title").value).toBe("Draft feature");
  dom.getElementById("feature-edit-title").value = "Renamed";
  dom.getElementById("feature-edit-description").value = "New desc";
  dom.getElementById("btn-feature-save").click();
  await flush();
  const putCalls = calls("PUT", "/api/board/features/f1");
  expect(putCalls).toHaveLength(1);
  expect(JSON.parse(putCalls[0].options.body)).toEqual({
    title: "Renamed", description: "New desc",
  });
});

it("the feature dialog shows the full description under the title", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/features/f1", body: FEATURES.features[0] },
    { method: "GET", url: "/api/board/features/f1/history",
      body: { history: FEATURE_HISTORY } },
  ]);
  await board.refresh();
  await board.openFeature("f1");
  const block = dom.getElementById("feature-description");
  expect(block.hidden).toBeFalsy();
  // Full text, not the card's 160-char truncation.
  expect(block.textContent).toBe("A draft feature.");
});

it("the feature description block is hidden when the description is empty", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/features/f3", body: FEATURES.features[2] },
    { method: "GET", url: "/api/board/features/f3/history",
      body: { history: [] } },
  ]);
  await board.refresh();
  await board.openFeature("f3");
  expect(dom.getElementById("feature-description").hidden).toBeTruthy();
});

it("the feature edit description is a multi-line textarea", () => {
  setup();
  const field = dom.getElementById("feature-edit-description");
  expect(field.tagName).toBe("TEXTAREA");
  expect(field.attributes.rows).toBe("4");
});

it("saving an empty feature title shows a client-side error", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f1");
  dom.getElementById("btn-feature-edit").click();
  dom.getElementById("feature-edit-title").value = "   ";
  dom.getElementById("btn-feature-save").click();
  await flush();
  expect(calls("PUT", "/api/board/features/f1")).toHaveLength(0);
  expect(dom.getElementById("board-message").textContent)
    .toContain("title must not be empty");
});

it("clicking Edit on a feature flips the label to Cancel and back", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f1");
  // The Edit button is icon-only (pencil): its state is carried by the
  // tooltip + accessible name, not visible text.
  expect(dom.getElementById("btn-feature-edit").hasClass("icon-only")).toBe(true);
  expect(dom.getElementById("btn-feature-edit").title)
    .toBe("Edit this feature");
  dom.getElementById("btn-feature-edit").click();
  expect(dom.getElementById("feature-edit-form").hidden).toBeFalsy();
  // While editing, the label flips to "Cancel" (mirrors the goal dialog).
  expect(dom.getElementById("btn-feature-edit").title)
    .toBe("Cancel editing this feature");
  expect(dom.getElementById("btn-feature-edit").attributes["aria-label"])
    .toBe("Cancel editing this feature");
  // Cancel closes the form and restores the label.
  dom.getElementById("btn-feature-edit").click();
  expect(dom.getElementById("feature-edit-form").hidden).toBeTruthy();
  expect(dom.getElementById("btn-feature-edit").title)
    .toBe("Edit this feature");
});

it("clicking Edit seats the feature edit form below the Edit button", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f1");
  // The shim DOM has no layout engine; fake measured rects so the
  // anchoring helper computes its inline top offset. The overlay
  // spans the whole viewport while the inner .board-dialog (the form's
  // positioned ancestor) does not, so the two rects differ: the helper
  // must measure the INNER dialog, matching the ancestor that resolves
  // the inline `top`.
  dom.getElementById("feature-dialog").getBoundingClientRect =
    () => ({ left: 0, top: 0, right: 1200, bottom: 900 });
  const dialogPanel = dom.getElementById("feature-dialog")
    .querySelectorAll("div").find((d) => d.hasClass("board-dialog"));
  dialogPanel.getBoundingClientRect =
    () => ({ left: 100, top: 200, right: 720, bottom: 700 });
  dom.getElementById("btn-feature-edit").getBoundingClientRect =
    () => ({ left: 400, top: 210, right: 450, bottom: 238 });
  dom.getElementById("btn-feature-edit").click();
  expect(dom.getElementById("feature-edit-form").hidden).toBeFalsy();
  // Hanging against the button, with the same anchoring convention as
  // the ask-agent menu: the top edge sits 4px below the button's
  // bottom edge (button bottom 238 - host top 200 + 4 = 42) and the
  // left edge aligns with the button's left edge (button left 400 -
  // host left 100 = 300), both resolved against the inner dialog's
  // rect. Measuring the viewport-spanning overlay instead would seat
  // the form far below the dialog or detached at the left edge.
  expect(dom.getElementById("feature-edit-form").style.top).toBe("42px");
  expect(dom.getElementById("feature-edit-form").style.left).toBe("300px");
});

it("the attention block explains why and Resolve moves the feature back", async () => {
  const attentionFeature = feature("f6", "attention", "Attention feature", 6, {
    needs_attention: 1,
    description: "[attention] The review round failed twice.",
    cards: [goal("g7", "Failed goal", "failed")],
  });
  const runningFeature = feature("f6", "running", "Attention feature", 6, {
    cards: [goal("g7", "Failed goal", "failed")],
  });
  let listBody = { features: [attentionFeature] };
  setup([
    { method: "GET", url: "/api/board/features",
      body: () => listBody },
    { method: "GET", url: "/api/board/features/f6",
      body: () => listBody.features[0] },
    { method: "GET", url: "/api/board/features/f6/history",
      body: { history: [] } },
    { method: "POST", url: /\/api\/board\/features\/f6\/move/,
      body: { id: "f6", status: "running", position: 1 } },
    { method: "GET", url: "/api/scheduler/status", body: SYSTEM_STOPPED },
  ]);
  await board.refresh();
  await board.openFeature("f6");
  const attention = Array.from(dom.getElementById("feature-goals").children)
    .find((c) => c.hasClass("board-attention"));
  expect(attention).toBeTruthy();
  // Regression: the why line's icon renders via html: into a real
  // <svg> element; the text stays its own sibling node. Neither piece
  // may leak as visible raw markup.
  const whyLine = Array.from(attention.children)
    .find((c) => c.hasClass("board-attention-why"));
  expect(whyLine.find((node) => node.tagName === "SVG")).toBeTruthy();
  expect(whyLine.textContent).toContain("The review round failed twice.");
  for (const text of whyLine.findAll((node) => node.tagName === "#TEXT")) {
    expect(text.textContent).not.toContain("<svg");
    expect(text.textContent).not.toContain("icon-");
  }
  const resolve = Array.from(attention.children)
    .find((c) => c.hasClass("board-attention-resolve"));
  expect(resolve).toBeTruthy();
  // The server moved the feature: the board re-rendered it as running.
  // Flip the list body before the click so the refresh inside
  // resolveAttention's await chain sees the new state.
  listBody = { features: [runningFeature] };
  resolve.click();
  await flush();
  expect(calls("POST", "/api/board/features/f6/move")).toHaveLength(1);
  expect(featureDiv("running", "f6")).toBeTruthy();
  expect(featureDiv("attention", "f6")).toBeFalsy();
});

it("the feature dialog's history tab renders status transitions", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f1");
  dom.getElementById("feature-tab-history").click();
  await flush();
  expect(dom.getElementById("feature-history").hidden).toBeFalsy();
  const rows = dom.getElementById("feature-history").children;
  expect(rows).toHaveLength(2);
  expect(rows[0].textContent).toContain("created");
  expect(rows[1].textContent).toContain("Draft");
  expect(rows[1].textContent).toContain("Running");
});

it("feature history rows render attention set/cleared labels", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/features/f1", body: FEATURES.features[0] },
    { method: "GET", url: "/api/board/features/f1/history",
      body: { history: FEATURE_HISTORY_ATTENTION } },
  ]);
  await board.refresh();
  await board.openFeature("f1");
  dom.getElementById("feature-tab-history").click();
  await flush();
  const rows = dom.getElementById("feature-history").children;
  expect(rows).toHaveLength(4);
  expect(rows[2].textContent).toContain("needs attention");
  expect(rows[3].textContent).toContain("attention cleared");
});

it("feature history rows show exit status and error like goal history", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/features/f1", body: FEATURES.features[0] },
    { method: "GET", url: "/api/board/features/f1/history",
      body: { history: FEATURE_HISTORY.concat([
        { id: 3, card_id: "f1", from_column: "running", to_column: "attention",
          reason: "scheduler", exit_status: "failed", error: "loop crashed",
          created: 300 },
      ]) } },
  ]);
  await board.refresh();
  await board.openFeature("f1");
  dom.getElementById("feature-tab-history").click();
  await flush();
  const rows = dom.getElementById("feature-history").children;
  expect(rows).toHaveLength(3);
  expect(rows[2].textContent).toContain("Running");
  expect(rows[2].textContent).toContain("Attention");
  expect(rows[2].textContent).toContain("failed");
  expect(rows[2].textContent).toContain("loop crashed");
});

it("the feature dialog's Stop button shows while the loop is in flight", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/features/f2", body: FEATURES.features[1] },
    { method: "GET", url: "/api/board/features/f2/history",
      body: { history: [] } },
    { method: "GET", url: "/api/scheduler/status", body: SYSTEM_RUNNING },
  ]);
  await board.refreshSystem();
  await board.refresh();
  await board.openFeature("f2");
  expect(dom.getElementById("btn-feature-stop").hidden).toBeFalsy();
  dom.getElementById("btn-feature-stop").click();
  await flush();
  expect(calls("POST", "/api/board/features/f2/stop")).toHaveLength(1);
});

it("the feature dialog's action cluster sits in the top row, right-aligned", async () => {
  setup();
  const cluster = dom.getElementById("feature-dialog-cluster");
  expect(cluster).toBeTruthy();
  // The cluster is a direct child of the header row, after the title:
  // the CSS pins it to the row's right edge (flex: 0 0 auto) so a long
  // title loses space instead of pushing the buttons.
  const header = dom.getElementById("feature-dialog")
    .querySelectorAll("div").find((d) => d.hasClass("board-dialog-header"));
  expect(header).toBeTruthy();
  expect(cluster.parentNode).toBe(header);
  expect(header.children[0].hasClass("board-dialog-title")).toBe(true);
  expect(header.children[1]).toBe(cluster);
  // No footer row remains: the cluster left it entirely.
  const footer = dom.getElementById("feature-dialog")
    .querySelectorAll("div").find((d) => d.hasClass("board-dialog-footer"));
  expect(footer).toBeFalsy();
});

it("closing the feature dialog hides it", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f1");
  dom.getElementById("btn-feature-close").click();
  expect(board.state.selectedFeature).toBeNull();
  expect(dom.getElementById("feature-dialog").hidden).toBeTruthy();
});

});

run();

"use strict";

// Tests for the board view: feature dialog.
// Split from the former monolithic board test file by area; shared
// fixtures and the per-boot helpers live in
// board-feature-dialog-test-helpers.js. Every test moved verbatim.

const { describe, it, expect, flush, run } = require("./harness.js");
const helpers = require("./board-feature-dialog-test-helpers.js");
const { feature, goal, FEATURES, FEATURE_HISTORY,
  FEATURE_HISTORY_ATTENTION, SYSTEM_STOPPED,
  SYSTEM_RUNNING, calls, featureDiv, goalRow, dialogLine,
  toastCards, toastTexts } = helpers;

// Per-boot handles; setup() captures them so the test bodies keep the
// exact names from the monolith (the same capture pattern as the
// goal-dialog test modules).
let dom, ctx, board, confirmDialog, fetchMock, streamStub;

function setup(routes) {
  ({ dom, ctx, board, confirmDialog, fetchMock, streamStub } =
    helpers.setup(routes));
}

describe("feature dialog", () => {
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

  // The goals tab renders the payload verbatim: the server delivers
  // predicted run order (the store's run_order_for_feature) and the
  // dialog never sorts locally.
  it("the goals tab renders goals in payload order", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: { features: [
        feature("f1", "draft", "Order feature", 1, {
          cards: [
            { id: "g2", title: "Todo first", column: "todo", blocked: true },
            { id: "g1", title: "Backlog last", column: "backlog",
              blocked: false },
          ],
        }),
      ] } },
      { method: "GET", url: "/api/board/features/f1",
        body: feature("f1", "draft", "Order feature", 1, {
          cards: [
            { id: "g2", title: "Todo first", column: "todo", blocked: true },
            { id: "g1", title: "Backlog last", column: "backlog",
              blocked: false },
          ],
        }) },
      { method: "GET", url: "/api/board/features/f1/history",
        body: { history: [] } },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_STOPPED },
    ]);
    await board.refresh();
    await board.openFeature("f1");
    const rows = dom.getElementById("feature-goals").children;
    expect(rows).toHaveLength(2);
    expect(rows[0].dataset.goalId).toBe("g2");
    expect(rows[1].dataset.goalId).toBe("g1");
  });

  it("the goals tab shows the blocked indicator on a blocked todo", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: { features: [
        feature("f1", "draft", "Blocked feature", 1, {
          cards: [
            { id: "g1", title: "Blocked todo", column: "todo", blocked: true },
            { id: "g2", title: "Backlog goal", column: "backlog",
              blocked: false },
          ],
        }),
      ] } },
      { method: "GET", url: "/api/board/features/f1",
        body: feature("f1", "draft", "Blocked feature", 1, {
          cards: [
            { id: "g1", title: "Blocked todo", column: "todo", blocked: true },
            { id: "g2", title: "Backlog goal", column: "backlog",
              blocked: false },
          ],
        }) },
      { method: "GET", url: "/api/board/features/f1/history",
        body: { history: [] } },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_STOPPED },
    ]);
    await board.refresh();
    await board.openFeature("f1");
    const goals = dom.getElementById("feature-goals");
    const blocked = Array.from(goalRow(goals, "g1").children)
      .find((c) => c.hasClass("board-goal-blocked"));
    expect(blocked).toBeTruthy();
    expect(blocked.textContent).toContain("blocked");
    expect(blocked.hidden).toBe(false);
    // A backlog goal never shows it, even with the flag on the payload.
    const free = Array.from(goalRow(goals, "g2").children)
      .find((c) => c.hasClass("board-goal-blocked"));
    expect(free.hidden).toBe(true);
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
    // The message lands on the dialog's own line (visible above the
    // overlay), not the board line the overlay hides.
    expect(dialogLine().textContent)
      .toContain("title must not be empty");
    expect(dialogLine().hasClass("error")).toBeTruthy();
    // An error toast fires alongside it, and the title input is focused.
    expect(toastTexts()).toEqual(["Feature title must not be empty."]);
    expect(toastCards()[0].hasClass("error")).toBeTruthy();
    expect(dom.getElementById("feature-edit-title").focused).toBeTruthy();
  });

  it("a successful feature save clears the dialog line and fires no toast", async () => {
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
    // A previous failure left the line marked; the successful save clears it.
    dom.getElementById("feature-edit-title").value = "   ";
    dom.getElementById("btn-feature-save").click();
    await flush();
    expect(dialogLine().hasClass("error")).toBeTruthy();
    dom.getElementById("feature-edit-title").value = "Renamed";
    dom.getElementById("btn-feature-save").click();
    await flush();
    expect(calls("PUT", "/api/board/features/f1")).toHaveLength(1);
    expect(dialogLine().hidden).toBeTruthy();
    expect(dialogLine().hasClass("error")).toBeFalsy();
    // The only toast is the empty-title failure above; the save itself is silent.
    expect(toastCards()).toHaveLength(1);
  });

  it("a failing feature save toasts the server's message on the dialog line", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/features/f1", body: FEATURES.features[0] },
      { method: "GET", url: "/api/board/features/f1/history",
        body: { history: FEATURE_HISTORY } },
      { method: "PUT", url: "/api/board/features/f1", status: 500,
        body: { error: "store is read-only" } },
    ]);
    await board.refresh();
    await board.openFeature("f1");
    dom.getElementById("btn-feature-edit").click();
    dom.getElementById("btn-feature-save").click();
    await flush();
    expect(calls("PUT", "/api/board/features/f1")).toHaveLength(1);
    expect(toastTexts()).toContain("store is read-only");
    expect(dialogLine().textContent).toContain("store is read-only");
    expect(dialogLine().hasClass("error")).toBeTruthy();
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


  it("the attention block explains why and Resolve moves the feature back", async () => {
    // A flagged RUNNING feature (the status retired with the attention
    // column): the block and Resolve key off the flag alone.
    const attentionFeature = feature("f6", "running", "Attention feature", 6, {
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
    // The attention column is gone: the retired-status list renders
    // nothing, so f6 must not appear under any legacy container.
    expect(dom.getElementById("board-col-attention")).toBeNull();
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

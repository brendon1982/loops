"use strict";

// Tests for the board view's feature dialog (static/js/board-feature-dialog.js):
// the goal list with open/move actions, the edit form, the full
// description, the pipeline tab summary, the attention block, the
// history tab, and the Stop button. Split out of board.test.js.

const { describe, it, expect, flush, run } = require("./harness.js");
const { feature, goal, FEATURES, CARD_G1, EVENTS, HISTORY,
  FEATURE_HISTORY, SYSTEM_STOPPED, SYSTEM_RUNNING, INDEX_HTML, bootBoard } =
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

  function pipelineSection() {
    return dom.getElementById("feature-pipeline");
  }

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

it("the feature dialog lists the goals with open and move actions", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f1");
  const rows = dom.getElementById("feature-goals").children;
  expect(rows).toHaveLength(2);
  expect(rows[0].textContent).toContain("Backlog goal");
  const openButton = Array.from(rows[0].children)
    .find((c) => c.hasClass("board-goal-open"));
  const moveButton = Array.from(rows[0].children)
    .find((c) => c.hasClass("board-goal-move"));
  expect(openButton).toBeTruthy();
  expect(moveButton).toBeTruthy();
  // A wip goal has no move button (only backlog-equivalent states).
  // Keyed rendering keeps the node and hides it instead of removing it.
  await board.openFeature("f2");
  const wipRow = goalRow(dom.getElementById("feature-goals"), "g3");
  expect(Array.from(wipRow.children).find((c) => c.hasClass("board-goal-move")).hidden)
    .toBe(true);
});

it("the goal row's Open button opens the goal dialog", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f1");
  const openButton = Array.from(goalRow(dom.getElementById("feature-goals"), "g1").children)
    .find((c) => c.hasClass("board-goal-open"));
  openButton.click();
  await flush();
  expect(board.state.selectedGoal).toBe("g1");
  expect(dom.getElementById("goal-dialog").hidden).toBeFalsy();
  expect(dom.getElementById("goal-dialog-title").textContent)
    .toBe("Backlog goal");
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
  expect(dom.getElementById("btn-feature-edit").textContent).toBe("Edit");
  dom.getElementById("btn-feature-edit").click();
  expect(dom.getElementById("feature-edit-form").hidden).toBeFalsy();
  // While editing, the button reads "Cancel" (mirrors the goal dialog).
  expect(dom.getElementById("btn-feature-edit").textContent).toBe("Cancel");
  // Cancel closes the form and restores the label.
  dom.getElementById("btn-feature-edit").click();
  expect(dom.getElementById("feature-edit-form").hidden).toBeTruthy();
  expect(dom.getElementById("btn-feature-edit").textContent).toBe("Edit");
});

it("clicking Edit seats the feature edit form upward from the Edit button", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f1");
  // The shim DOM has no layout engine; fake measured rects so the
  // anchoring helper computes its inline bottom offset. The overlay
  // spans the whole viewport while the inner .board-dialog (the form's
  // positioned ancestor) does not, so the two rects differ: the helper
  // must measure the INNER dialog, matching the ancestor that resolves
  // the inline `bottom`.
  dom.getElementById("feature-dialog").getBoundingClientRect =
    () => ({ left: 0, top: 0, right: 1200, bottom: 900 });
  const dialogPanel = dom.getElementById("feature-dialog")
    .querySelectorAll("div").find((d) => d.hasClass("board-dialog"));
  dialogPanel.getBoundingClientRect =
    () => ({ left: 100, top: 200, right: 720, bottom: 700 });
  dom.getElementById("btn-feature-edit").getBoundingClientRect =
    () => ({ left: 400, top: 500, right: 450, bottom: 528 });
  dom.getElementById("btn-feature-edit").click();
  expect(dom.getElementById("feature-edit-form").hidden).toBeFalsy();
  // Floating upward: the form's bottom edge sits 4px above the button's
  // top edge, with `bottom` resolved against the inner dialog's bottom
  // edge (host bottom 700 - button top 500 + 4 = 204). Measuring the
  // viewport-spanning overlay instead would yield 404px and seat the
  // form far above the dialog.
  expect(dom.getElementById("feature-edit-form").style.bottom).toBe("204px");
});

it("the feature dialog's pipeline tab lists runs and proposals", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/features/f3", body: FEATURES.features[2] },
    { method: "GET", url: "/api/board/features/f3/history",
      body: { history: [] } },
  ]);
  await board.refresh();
  await board.openFeature("f3");
  dom.getElementById("feature-tab-pipeline").click();
  expect(dom.getElementById("feature-pipeline").hidden).toBeFalsy();
  expect(dom.getElementById("feature-goals").hidden).toBeTruthy();
  const text = dom.getElementById("feature-pipeline").textContent;
  expect(text).toContain("Round 2");
  expect(text).toContain("running");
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
  const attention = Array.from(pipelineSection().children)
    .find((c) => c.hasClass("board-pipeline-attention"));
  expect(attention).toBeTruthy();
  expect(attention.textContent).toContain("The review round failed twice.");
  const resolve = Array.from(attention.children)
    .find((c) => c.hasClass("board-pipeline-resolve"));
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

it("the feature dialog's action cluster sits in the footer, not the header", async () => {
  setup();
  const footer = dom.getElementById("feature-dialog")
    .querySelectorAll("div").find((d) => d.hasClass("board-dialog-footer"));
  expect(footer).toBeTruthy();
  const cluster = dom.getElementById("feature-dialog-cluster");
  expect(cluster).toBeTruthy();
  // The cluster is a direct child of the footer row: the footer holds
  // nothing but the cluster, right-aligned by CSS.
  expect(cluster.parentNode).toBe(footer);
  // The header keeps only the title: no buttons or clusters there.
  const header = dom.getElementById("feature-dialog")
    .querySelectorAll("div").find((d) => d.hasClass("panel-header"));
  expect(header).toBeTruthy();
  expect(Array.from(header.children).some((c) => c.hasClass("btn-cluster")))
    .toBe(false);
  expect(header.querySelectorAll("button")).toHaveLength(0);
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

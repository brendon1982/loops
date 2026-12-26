"use strict";

const assert = require("assert");
const { describe, it, expect, flush, run, FakeElement } = require("./harness.js");
const { feature, goal, FEATURES, CARD_G1, EVENTS, ITERATIONS, HISTORY,
  FEATURE_HISTORY, SYSTEM_STOPPED, SYSTEM_RUNNING, eventsPage, bootBoard } =
  require("./board-fixtures.js");
const helpers = require("./board-goal-dialog-test-helpers.js");
const { toastCards, toastTexts } = helpers;

describe("Board view: goal dialog", () => {
  // Per-boot handles; setup()/setupTwoRuns() capture them so the test
  // bodies keep the exact names from the monolith.
  let dom, ctx, board, confirmDialog, fetchMock, streamStub;

  function capture(handles) {
    ({ dom, ctx, board, confirmDialog, fetchMock, streamStub } = handles);
  }

  function setup(routes) {
    capture(helpers.setup(routes));
  }

  // The dialog's own status line (the board-wide #board-message sits
  // under the overlay the dialog covers, so it is invisible here).
  function dialogLine() {
    return dom.getElementById("goal-message");
  }

  function setupTwoRuns() {
    capture(helpers.setupTwoRuns());
  }

  const { calls, featureDiv, goalRow, railEntries, pagedEvents,
    RUN_EVENTS, RUN_ITERATIONS } = helpers;
it("clicking a nested goal row opens the goal dialog", async () => {
  setup();
  await board.refresh();
  const goals = Array.from(featureDiv("draft", "f1").children)
    .find((c) => c.hasClass("board-feature-goals"));
  goals.children[0].click();
  await flush();
  expect(board.state.selectedGoal).toBe("g1");
  expect(dom.getElementById("goal-dialog").hidden).toBeFalsy();
  // The feature card's own click handler must not have fired.
  expect(board.state.selectedFeature).toBeNull();
});
it("opening a backlog goal shows the read-only view, not the edit form", async () => {
  setup();
  await board.refresh();
  await board.openGoal("g1");
  expect(dom.getElementById("goal-dialog").hidden).toBeFalsy();
  expect(dom.getElementById("goal-dialog-title").textContent)
    .toBe("Backlog goal");
  // Every goal opens read-only; the edit form stays hidden
  // until Edit is clicked.
  expect(dom.getElementById("goal-edit-form").hidden).toBeTruthy();
  // The Edit button is visible for backlog cards; as an icon-only
  // control its state lives in the tooltip + accessible name.
  expect(dom.getElementById("btn-goal-edit").hidden).toBeFalsy();
  expect(dom.getElementById("btn-goal-edit").hasClass("icon-only")).toBe(true);
  expect(dom.getElementById("btn-goal-edit").title).toBe("Edit this goal");
  // The read-only view renders the card's values.
  expect(dom.getElementById("goal-detail-title").textContent)
    .toContain("Backlog goal");
  expect(dom.getElementById("goal-detail-body").textContent)
    .toContain("Do the thing.");
});
it("the goal dialog's action cluster sits in the top row, right-aligned", async () => {
  setup();
  const cluster = dom.getElementById("goal-dialog-cluster");
  expect(cluster).toBeTruthy();
  // The cluster is a direct child of the header row, after the title:
  // the CSS pins it to the row's right edge (flex: 0 0 auto) so a long
  // title loses space instead of pushing the buttons.
  const header = dom.getElementById("goal-dialog")
    .querySelectorAll("div").find((d) => d.hasClass("board-dialog-header"));
  expect(header).toBeTruthy();
  expect(cluster.parentNode).toBe(header);
  expect(header.children[0].hasClass("board-dialog-title")).toBe(true);
  expect(header.children[1]).toBe(cluster);
  // No footer row remains: the cluster left it entirely.
  const footer = dom.getElementById("goal-dialog")
    .querySelectorAll("div").find((d) => d.hasClass("board-dialog-footer"));
  expect(footer).toBeFalsy();
});
it("clicking Edit seats the goal edit form below the Edit button", async () => {
  setup();
  await board.refresh();
  await board.openGoal("g1");
  // The shim DOM has no layout engine; fake measured rects and a
  // viewport so the shared positioning helper computes the form's
  // inline offsets. The overlay spans the whole viewport while the
  // inner .board-dialog (the form's positioned ancestor) does not, so
  // the two rects differ: the helper must measure the INNER dialog,
  // matching the ancestor that resolves the inline `top`.
  const win = ctx.window;
  const savedH = win.innerHeight;
  win.innerHeight = 900;
  dom.getElementById("goal-dialog").getBoundingClientRect =
    () => ({ left: 0, top: 0, right: 1200, bottom: 900 });
  const dialogPanel = dom.getElementById("goal-dialog")
    .querySelectorAll("div").find((d) => d.hasClass("board-dialog"));
  dialogPanel.getBoundingClientRect =
    () => ({ left: 100, top: 200, right: 720, bottom: 700 });
  dom.getElementById("btn-goal-edit").getBoundingClientRect =
    () => ({ left: 400, top: 210, right: 450, bottom: 238 });
  // The form measures as a real box (the helper's no-layout skip reads
  // a zero-size rect) at whatever offsets it writes.
  const savedRect = FakeElement.prototype.getBoundingClientRect;
  FakeElement.prototype.getBoundingClientRect = function () {
    if (this !== dom.getElementById("goal-edit-form")) return undefined;
    const left = parseFloat(this.style.left) || 0;
    const top = parseFloat(this.style.top) || 0;
    return { left, top, width: 360, height: 300,
             right: left + 360, bottom: top + 300 };
  };
  try {
    dom.getElementById("btn-goal-edit").click();
    expect(dom.getElementById("goal-edit-form").hidden).toBeFalsy();
    // Hanging against the button, with the same anchoring convention
    // as the ask-agent menu: the top edge sits 4px below the button's
    // bottom edge (button bottom 238 - host top 200 + 4 = 42) and the
    // left edge aligns with the button's left edge (button left 400 -
    // host left 100 = 300), both resolved against the inner dialog's
    // rect. Measuring the viewport-spanning overlay instead would seat
    // the form far below the dialog or detached at the left edge.
    expect(dom.getElementById("goal-edit-form").style.top).toBe("42px");
    expect(dom.getElementById("goal-edit-form").style.left).toBe("300px");
  } finally {
    FakeElement.prototype.getBoundingClientRect = savedRect;
    win.innerHeight = savedH;
  }
});

it("a tall form near the viewport bottom flips above the Edit button", async () => {
  setup();
  await board.refresh();
  await board.openGoal("g1");
  // A low button in a short viewport: the below seat (button bottom
  // 660 + 4 + form height 300 = 964) clips the 700 bottom, so the
  // shared helper flips the form above the button — its bottom edge
  // lands 4px over the button's top edge (600 - 300 - 4 = 296).
  const win = ctx.window;
  const savedH = win.innerHeight;
  win.innerHeight = 700;
  const dialogPanel = dom.getElementById("goal-dialog")
    .querySelectorAll("div").find((d) => d.hasClass("board-dialog"));
  dialogPanel.getBoundingClientRect =
    () => ({ left: 100, top: 200, right: 720, bottom: 700 });
  dom.getElementById("btn-goal-edit").getBoundingClientRect =
    () => ({ left: 400, top: 600, right: 450, bottom: 660 });
  const savedRect = FakeElement.prototype.getBoundingClientRect;
  FakeElement.prototype.getBoundingClientRect = function () {
    if (this !== dom.getElementById("goal-edit-form")) return undefined;
    const left = parseFloat(this.style.left) || 0;
    const top = parseFloat(this.style.top) || 0;
    return { left, top, width: 360, height: 300,
             right: left + 360, bottom: top + 300 };
  };
  try {
    dom.getElementById("btn-goal-edit").click();
    expect(dom.getElementById("goal-edit-form").hidden).toBeFalsy();
    // Viewport 296 - host top 200 = 96 host-relative.
    expect(dom.getElementById("goal-edit-form").style.top).toBe("96px");
    expect(dom.getElementById("goal-edit-form").style.left).toBe("300px");
  } finally {
    FakeElement.prototype.getBoundingClientRect = savedRect;
    win.innerHeight = savedH;
  }
});
it("clicking Edit on a backlog goal shows the populated form; Cancel hides it", async () => {
  setup();
  await board.refresh();
  await board.openGoal("g1");
  dom.getElementById("btn-goal-edit").click();
  expect(dom.getElementById("goal-edit-form").hidden).toBeFalsy();
  expect(dom.getElementById("goal-edit-title").value).toBe("Backlog goal");
  expect(dom.getElementById("goal-edit-description").value).toBe("");
  // The textarea holds the goal body alone: one field per
  // DB column, no title line merged in.
  expect(dom.getElementById("goal-edit-goal").value)
    .toBe("Do the thing.");
  // While editing, the button's label flips to "Cancel".
  expect(dom.getElementById("btn-goal-edit").title)
    .toBe("Cancel editing this goal");
  expect(dom.getElementById("btn-goal-edit").attributes["aria-label"])
    .toBe("Cancel editing this goal");
  // Cancel closes the form and discards unsaved changes.
  dom.getElementById("goal-edit-title").value = "Discarded";
  dom.getElementById("btn-goal-edit").click();
  expect(dom.getElementById("goal-edit-form").hidden).toBeTruthy();
  expect(dom.getElementById("btn-goal-edit").title).toBe("Edit this goal");
  dom.getElementById("btn-goal-edit").click();
  expect(dom.getElementById("goal-edit-title").value).toBe("Backlog goal");
});
it("re-opening the edit form keeps the full goal body", async () => {
  setup();
  await board.refresh();
  await board.openGoal("g1");
  // Open the form, cancel it, then re-open it: the form must render
  // from the full card open() fetched, not the board list card (which
  // has no goal text), so the body survives the round trip.
  dom.getElementById("btn-goal-edit").click();
  expect(dom.getElementById("goal-edit-form").hidden).toBeFalsy();
  dom.getElementById("btn-goal-edit").click();
  expect(dom.getElementById("goal-edit-form").hidden).toBeTruthy();
  dom.getElementById("btn-goal-edit").click();
  expect(dom.getElementById("goal-edit-form").hidden).toBeFalsy();
  expect(dom.getElementById("goal-edit-title").value).toBe("Backlog goal");
  expect(dom.getElementById("goal-edit-goal").value)
    .toBe("Do the thing.");
});
it("opening a non-backlog goal hides the edit form", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  expect(dom.getElementById("goal-edit-form").hidden).toBeTruthy();
  // The Edit button is hidden for non-backlog columns.
  expect(dom.getElementById("btn-goal-edit").hidden).toBeTruthy();
});
it("saving the goal edit form calls PUT with the form values", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g1", body: CARD_G1 },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "PUT", url: "/api/board/cards/g1", body: CARD_G1 },
  ]);
  await board.refresh();
  await board.openGoal("g1");
  // The dialog opens read-only, so open the form first.
  dom.getElementById("btn-goal-edit").click();
  dom.getElementById("goal-edit-title").value = "Renamed";
  dom.getElementById("goal-edit-description").value = "New desc";
  dom.getElementById("btn-goal-save").click();
  await flush();
  const putCalls = calls("PUT", "/api/board/cards/g1");
  expect(putCalls).toHaveLength(1);
  // The goal textarea carries the body alone; the title is
  // the Title input's value.
  expect(JSON.parse(putCalls[0].options.body)).toEqual({
    title: "Renamed", description: "New desc",
    goal: "Do the thing.",
  });
});
it("saving an empty goal title shows a client-side error", async () => {
  setup();
  await board.refresh();
  await board.openGoal("g1");
  dom.getElementById("btn-goal-edit").click();
  dom.getElementById("goal-edit-title").value = "   ";
  dom.getElementById("btn-goal-save").click();
  await flush();
  expect(calls("PUT", "/api/board/cards/g1")).toHaveLength(0);
  // The message lands on the dialog's own line (visible above the
  // overlay), not the board line the overlay hides.
  expect(dialogLine().textContent)
    .toContain("title must not be empty");
  expect(dialogLine().hasClass("error")).toBeTruthy();
  // An error toast fires alongside it, and the title input is focused.
  expect(toastTexts()).toEqual(["Goal title must not be empty."]);
  expect(toastCards()[0].hasClass("error")).toBeTruthy();
  expect(dom.getElementById("goal-edit-title").focused).toBeTruthy();
});

it("a successful goal save clears the dialog line and fires no toast", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g1", body: CARD_G1 },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "PUT", url: "/api/board/cards/g1", body: CARD_G1 },
  ]);
  await board.refresh();
  await board.openGoal("g1");
  dom.getElementById("btn-goal-edit").click();
  // A previous failure left the line marked; the successful save clears it.
  dom.getElementById("goal-edit-title").value = "   ";
  dom.getElementById("btn-goal-save").click();
  await flush();
  expect(dialogLine().hasClass("error")).toBeTruthy();
  dom.getElementById("goal-edit-title").value = "Renamed";
  dom.getElementById("btn-goal-save").click();
  await flush();
  expect(calls("PUT", "/api/board/cards/g1")).toHaveLength(1);
  expect(dialogLine().hidden).toBeTruthy();
  expect(dialogLine().hasClass("error")).toBeFalsy();
  // The only toast is the empty-title failure above; the save itself is silent.
  expect(toastCards()).toHaveLength(1);
});

it("a failing goal save toasts the server's message on the dialog line", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g1", body: CARD_G1 },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "PUT", url: "/api/board/cards/g1", status: 500,
      body: { error: "store is read-only" } },
  ]);
  await board.refresh();
  await board.openGoal("g1");
  dom.getElementById("btn-goal-edit").click();
  dom.getElementById("btn-goal-save").click();
  await flush();
  expect(calls("PUT", "/api/board/cards/g1")).toHaveLength(1);
  expect(toastTexts()).toContain("store is read-only");
  expect(dialogLine().textContent).toContain("store is read-only");
  expect(dialogLine().hasClass("error")).toBeTruthy();
});

});

run();

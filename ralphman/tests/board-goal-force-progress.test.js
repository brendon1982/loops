"use strict";

// The goal dialog's force-progress control: an icon-only button next
// to ask-agent, shown only for a wip goal (the server answers 409
// otherwise). Clicking it POSTs the force-progress endpoint; the
// outcome lands on the dialog's own message line.

const assert = require("assert");
const { describe, it, expect, flush, run } = require("./harness.js");
const { feature, goal, FEATURES, CARD_G1, EVENTS, HISTORY, eventsPage,
  bootBoard } = require("./board-fixtures.js");
const helpers = require("./board-goal-dialog-test-helpers.js");
const { toastTexts } = helpers;

describe("Board view: goal dialog force-progress button", () => {
  let dom, ctx, board, confirmDialog, fetchMock, streamStub;

  function capture(handles) {
    ({ dom, ctx, board, confirmDialog, fetchMock, streamStub } = handles);
  }

  function setup(routes) {
    capture(helpers.setup(routes));
  }

  const { calls } = helpers;

  const FORCE_PROGRESS_LABEL =
    "End this iteration's work now and request a progress report";

  function forceProgressButton() {
    return dom.getElementById("btn-goal-force-progress");
  }

  function dialogLine() {
    return dom.getElementById("goal-message");
  }

  function wipGoalRoutes(extra) {
    return [
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
        body: (url) => eventsPage(url, EVENTS) },
      { method: "GET", url: "/api/board/cards/g3/history",
        body: { history: HISTORY } },
    ].concat(extra || []);
  }

  it("the button renders in the cluster with title, aria-label and icon", async () => {
    setup(wipGoalRoutes());
    await board.refresh();
    await board.openGoal("g3");
    const button = forceProgressButton();
    // board.js paints the icon once the module constructs.
    expect(button.find((c) => c.tagName === "SVG")).toBeTruthy();
    assert.ok(button, "btn-goal-force-progress is missing from the partial");
    expect(button.hasClass("icon-only")).toBe(true);
    // The accessible name describes what the click does.
    expect(button.title).toBe(FORCE_PROGRESS_LABEL);
    expect(button.attributes["aria-label"]).toBe(FORCE_PROGRESS_LABEL);
    // Sits next to the ask-agent button in the dialog's cluster.
    const cluster = dom.getElementById("goal-dialog-cluster");
    // The fake DOM exposes element ids via the attribute table.
    const ids = Array.from(cluster.children)
      .map((c) => c.attributes && c.attributes.id);
    const askIndex = ids.indexOf("btn-goal-ask-agent");
    const forceIndex = ids.indexOf("btn-goal-force-progress");
    assert.ok(askIndex >= 0 && forceIndex === askIndex + 1,
      "the force-progress button must sit right next to ask-agent");
  });

  it("the button is hidden for a non-wip goal", async () => {
    setup();
    await board.refresh();
    await board.openGoal("g1");
    expect(forceProgressButton().hidden).toBeTruthy();
  });

  it("the button shows for a wip goal and re-hides when the dialog closes", async () => {
    setup(wipGoalRoutes());
    await board.refresh();
    await board.openGoal("g3");
    expect(forceProgressButton().hidden).toBeFalsy();
    dom.getElementById("btn-goal-close").click();
    expect(forceProgressButton().hidden).toBeTruthy();
  });

  it("clicking it POSTs force-progress and confirms on the dialog line", async () => {
    setup(wipGoalRoutes([
      { method: "POST", url: "/api/board/cards/g3/force-progress",
        body: { ok: true, message: "Progress signal sent." } },
    ]));
    await board.refresh();
    await board.openGoal("g3");
    forceProgressButton().click();
    await flush();
    const postCalls = calls("POST", "/api/board/cards/g3/force-progress");
    expect(postCalls).toHaveLength(1);
    expect(JSON.parse(postCalls[0].options.body)).toEqual({});
    expect(dialogLine().textContent).toContain("Progress report requested.");
    expect(dialogLine().hasClass("error")).toBeFalsy();
  });

  it("a 409 response toasts the server's message on the dialog line, not the board line", async () => {
    setup(wipGoalRoutes([
      { method: "POST", url: "/api/board/cards/g3/force-progress",
        status: 409, body: { error: "No running loop for this goal" } },
    ]));
    await board.refresh();
    await board.openGoal("g3");
    forceProgressButton().click();
    await flush();
    expect(calls("POST", "/api/board/cards/g3/force-progress"))
      .toHaveLength(1);
    // The error toast fires alongside the dialog line (same pattern as
    // the sibling catches), and the board line the overlay hides is
    // left untouched.
    expect(toastTexts()).toContain("No running loop for this goal");
    expect(dialogLine().textContent).toContain("No running loop for this goal");
    expect(dialogLine().hasClass("error")).toBeTruthy();
    expect(dom.getElementById("board-message").textContent).toBe("");
  });
});

run();

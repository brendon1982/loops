"use strict";

// The ask-agent action menu's popover lifecycle on the board dialogs
// (static/js/board-action-menu.js): exclusivity with the inline edit
// popovers (one popover open at a time), dialog-close cleanup, and
// Escape dismissal. Split from board-action-menu.test.js (the menu's
// rendering, anchoring, and option-choice behavior); shared fixtures
// live in board-fixtures.js.

const { describe, it, expect, flush, run } = require("./harness.js");
const { FEATURES, SYSTEM_STOPPED, bootBoard } = require("./board-fixtures.js");

// Minimal stand-ins for the server's OPTION_MAPS: enough states to
// exercise filtering without importing the whole template list.
const OPTION_MAPS = {
  goal: {
    backlog: [
      { id: "start-work", label: "Start work" },
      { id: "delete", label: "Delete" },
      { id: "ask-question", label: "Ask a custom question" },
    ],
    failed: [
      { id: "remediate", label: "Remediate" },
      { id: "ask-question", label: "Ask a custom question" },
    ],
  },
  feature: {
    draft: [
      { id: "start-feature", label: "Start and manage feature" },
      { id: "start-feature-no-merge", label: "Start feature, do not manage" },
      { id: "delete", label: "Delete" },
      { id: "ask-question", label: "Ask a custom question" },
    ],
    attention: [
      { id: "remediate", label: "Remediate" },
      { id: "ask-question", label: "Ask a custom question" },
    ],
  },
};

// The default fixture routes plus the ask-agent routes. The POST body
// is captured so assertions can inspect the payload the menu sent.
function routes(postBody) {
  return [
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/features/f1", body: FEATURES.features[0] },
    { method: "GET", url: "/api/board/features/f1/history",
      body: { history: [] } },
    { method: "GET", url: "/api/board/features/f5", body: FEATURES.features[4] },
    { method: "GET", url: "/api/board/features/f5/history",
      body: { history: [] } },
    { method: "GET", url: "/api/board/cards/g6", body: {
        id: "g6", title: "Failed goal", column: "failed",
        description: "", goal_db: null,
        goal: { title: "Failed goal", body: "" } } },
    { method: "GET", url: "/api/board/cards/g1", body: {
        id: "g1", title: "Backlog goal", column: "backlog",
        description: "", goal_db: null,
        goal: { title: "Backlog goal", body: "Do the thing." } } },
    { method: "GET", url: "/api/board/cards/g1/history", body: { history: [] } },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
      body: { cardId: "g6", afterSeq: 0, lastSeq: 0, events: [] } },
    { method: "GET", url: "/api/board/cards/g6/history", body: { history: [] } },
    { method: "GET", url: "/api/scheduler/status", body: SYSTEM_STOPPED },
    { method: "GET", url: "/api/chats/ask-agent/options", body: OPTION_MAPS },
    { method: "POST", url: "/api/chats/ask-agent",
      body: () => { postBody.value = null; return { chat_id: "c9" }; } },
  ];
}

describe("Board view: ask-agent menu popover lifecycle", () => {
  let dom, ctx, board, fetchMock, streamStub, navStub;
  const postBody = { value: null };

  function setup() {
    postBody.value = null;
    ({ dom, ctx, board, fetchMock, streamStub, navStub } =
      bootBoard(routes(postBody)));
  }

  // Awaiting a chain of fetch promises takes several macrotask turns in
  // the harness (fetch -> response.json -> handler continuation), so one
  // flush() is not enough; drain the microtask queue a few times.
  async function settle() {
    for (let i = 0; i < 6; i++) await flush();
  }

  // The panel is appended to the dialog (absolutely positioned below
  // the trigger button in the header cluster), not to the button
  // cluster itself.
  function menuPanel() {
    return dom.getElementById("feature-dialog")
      .querySelectorAll(".board-action-menu")[0] || null;
  }

  function goalMenuPanel() {
    return dom.getElementById("goal-dialog")
      .querySelectorAll(".board-action-menu")[0] || null;
  }

  // -- exclusivity (one popover open at a time) --------------------------------

  it("opening ask-agent closes an open edit popover", async () => {
    setup();
    await board.refresh();
    await board.openFeature("f1");
    dom.getElementById("btn-feature-edit").click();
    expect(dom.getElementById("feature-edit-form").hidden).toBeFalsy();
    // Opening the ask-agent menu must close the edit popover: only one
    // board popover is open at a time.
    dom.getElementById("btn-feature-ask-agent").click();
    await settle();
    expect(menuPanel()).toBeTruthy();
    expect(dom.getElementById("feature-edit-form").hidden).toBeTruthy();
    // The Edit button's label reset with the editing state: no stale
    // "Cancel" after the external close.
    expect(dom.getElementById("btn-feature-edit").title)
      .toBe("Edit this feature");
  });

  it("opening the edit popover closes an open ask-agent menu", async () => {
    setup();
    await board.refresh();
    await board.openGoal("g1");
    dom.getElementById("btn-goal-ask-agent").click();
    await settle();
    expect(goalMenuPanel()).toBeTruthy();
    // Opening Edit while the ask-agent menu is open: the menu closes
    // and the edit popover opens.
    dom.getElementById("btn-goal-edit").click();
    expect(goalMenuPanel()).toBeFalsy();
    expect(dom.getElementById("goal-edit-form").hidden).toBeFalsy();
  });

  it("opening one dialog's ask-agent menu closes the other dialog's edit popover", async () => {
    setup();
    await board.refresh();
    await board.openFeature("f1");
    dom.getElementById("btn-feature-edit").click();
    expect(dom.getElementById("feature-edit-form").hidden).toBeFalsy();
    // The exclusivity scope spans dialogs (the popovers are created
    // once per page): opening the goal dialog's ask-agent menu closes
    // the feature dialog's edit popover.
    await board.openGoal("g1");
    dom.getElementById("btn-goal-ask-agent").click();
    await settle();
    expect(goalMenuPanel()).toBeTruthy();
    expect(dom.getElementById("feature-edit-form").hidden).toBeTruthy();
  });

  // -- closing --------------------------------------------------------------------

  it("closing the feature dialog closes the menu (reopened dialog shows no popover)", async () => {
    setup();
    await board.refresh();
    await board.openFeature("f1");
    dom.getElementById("btn-feature-ask-agent").click();
    await settle();
    expect(menuPanel()).toBeTruthy();
    // Type into the ask-question textarea so any surviving panel
    // content would be visible in the next open too.
    menuPanel().querySelector("textarea.board-action-menu-question")
      .value = "leftover text";
    dom.getElementById("btn-feature-close").click();
    expect(menuPanel()).toBeNull();
    // Reopen: the dialog itself is back, but the menu must be closed.
    await board.openFeature("f1");
    expect(menuPanel()).toBeNull();
    // Opening again builds a fresh panel: empty question textarea.
    dom.getElementById("btn-feature-ask-agent").click();
    await settle();
    const panel = menuPanel();
    expect(panel).toBeTruthy();
    expect(panel.querySelector("textarea.board-action-menu-question").value)
      .toBe("");
  });

  it("closing the goal dialog closes the menu (reopened dialog shows no popover)", async () => {
    setup();
    await board.refresh();
    await board.openGoal("g1");
    dom.getElementById("btn-goal-ask-agent").click();
    await settle();
    expect(goalMenuPanel()).toBeTruthy();
    dom.getElementById("btn-goal-close").click();
    expect(goalMenuPanel()).toBeNull();
    await board.openGoal("g1");
    expect(goalMenuPanel()).toBeNull();
    dom.getElementById("btn-goal-ask-agent").click();
    await settle();
    const panel = goalMenuPanel();
    expect(panel).toBeTruthy();
    expect(panel.querySelector("textarea.board-action-menu-question").value)
      .toBe("");
  });

  it("an in-flight ask cleared by a dialog close does not stay busy", async () => {
    // Close the dialog while the ask-agent POST is in flight: the menu
    // module's busy flag must reset, so the next open is interactive.
    const gated = [];
    const gatedRoutes = routes(postBody).map((r) => {
      if (r.method === "POST" && r.url === "/api/chats/ask-agent") {
        return { method: "POST", url: r.url,
          body: (opts) => new Promise((resolve) => {
            gated.push(() => resolve({ chat_id: "c9" }));
            opts && opts.body && (postBody.value = opts.body);
          }) };
      }
      return r;
    });
    ({ dom, ctx, board, fetchMock, streamStub, navStub } =
      bootBoard(gatedRoutes));
    await board.refresh();
    await board.openFeature("f1");
    dom.getElementById("btn-feature-ask-agent").click();
    await settle();
    menuPanel().querySelectorAll("button")
      .find((b) => b.dataset.optionId === "start-feature").click();
    await settle();
    // The POST is pending; close the dialog mid-flight.
    dom.getElementById("btn-feature-close").click();
    // Let the request settle (navigation may fire; the board view is
    // what the assertions care about).
    for (const done of gated) done();
    await settle();
    // Reopen and use the menu: buttons must be enabled (not stuck busy).
    await board.openFeature("f1");
    dom.getElementById("btn-feature-ask-agent").click();
    await settle();
    const panel = menuPanel();
    expect(panel).toBeTruthy();
    for (const button of panel.querySelectorAll("button")) {
      expect(button.disabled).toBe(false);
    }
  });

  it("Escape closes the menu", async () => {
    setup();
    await board.refresh();
    await board.openFeature("f1");
    dom.getElementById("btn-feature-ask-agent").click();
    await settle();
    expect(menuPanel()).toBeTruthy();
    for (const handler of dom.listeners.keydown || []) {
      handler({ key: "Escape", target: dom.body });
    }
    expect(menuPanel()).toBeNull();
  });
});

run();

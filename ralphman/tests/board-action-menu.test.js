"use strict";

// Tests for the ask-agent action menu (static/js/board-action-menu.js):
// the "Ask agent…" popover on the board dialogs. The menu renders the
// server's declarative option maps (GET /api/chats/ask-agent/options),
// filters them by the open card's kind + state, sends the chosen option
// through the ask-agent endpoint, and collects free text for the
// "ask-question" option. Booted through the full board (board-fixtures)
// so the wiring from the dialog buttons is covered too.

const { describe, it, expect, flush, run } = require("./harness.js");
const { FEATURES, SYSTEM_STOPPED, bootBoard, createNavStub } =
  require("./board-fixtures.js");

// Minimal stand-ins for the server's OPTION_MAPS: enough states to
// exercise filtering without importing the whole template list.
const OPTION_MAPS = {
  goal: {
    backlog: [
      { id: "refine", label: "Refine write-up" },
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
      { id: "decompose", label: "Decompose into goals" },
      { id: "start-feature", label: "Start feature" },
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

describe("Board view: ask-agent action menu", () => {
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

  // The menu's option buttons, in render order. The ask-question row's
  // Ask button carries no optionId (it sends the question text), so it
  // is matched by its label instead.
  function optionButtons(panel) {
    return panel.querySelectorAll("button").filter((b) =>
      b.dataset.optionId || b.textContent === "Ask");
  }

  function optionIds(panel) {
    return optionButtons(panel)
      .map((b) => b.dataset.optionId || "ask-question");
  }

  function askPosts() {
    return fetchMock.calls.filter((c) => c.method === "POST"
      && c.url === "/api/chats/ask-agent");
  }

// -- rendering ---------------------------------------------------------------

it("clicking Ask agent… opens the menu filtered by the feature's status", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f1");
  dom.getElementById("btn-feature-ask-agent").click();
  await settle();
  const panel = menuPanel();
  expect(panel).toBeTruthy();
  expect(optionIds(panel)).toEqual(
    ["decompose", "start-feature", "delete", "ask-question"]);
  // The subdued section header sits above every option row.
  const header = panel.querySelectorAll(".board-action-menu-section");
  expect(header).toHaveLength(1);
  expect(header[0].textContent).toBe("Ask agent to:");
  expect(panel.firstChild).toBe(header[0]);
});

it("the menu shows the attention options on an attention feature", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f5");
  dom.getElementById("btn-feature-ask-agent").click();
  await settle();
  expect(optionIds(menuPanel())).toEqual(["remediate", "ask-question"]);
});

it("the panel is appended to the dialog and anchored below the trigger", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f1");
  // The shim DOM has no layout engine; fake measured rects so the
  // module's positioning step computes offsets from button vs dialog.
  dom.getElementById("btn-feature-ask-agent").getBoundingClientRect =
    () => ({ left: 120, top: 30, right: 210, bottom: 58 });
  // The positioned ancestor is the inner .board-dialog panel, not the
  // fixed backdrop overlay.
  const dialogPanel = dom.getElementById("feature-dialog")
    .querySelectorAll("div").find((d) => d.hasClass("board-dialog"));
  dialogPanel.getBoundingClientRect =
    () => ({ left: 100, top: 20, right: 720, bottom: 700 });
  dom.getElementById("btn-feature-ask-agent").click();
  await settle();
  const panel = menuPanel();
  expect(panel).toBeTruthy();
  // Appended to the dialog itself, not the button cluster: the dialog
  // content never flows around the popover.
  expect(panel.parentNode).toBe(dialogPanel);
  // Anchored below the button, floating downward from the header
  // cluster: the panel's top edge sits 4px below the button's bottom
  // edge (button bottom 58 - host top 20 + 4), left-aligned with the
  // button (button left 120 - host left 100).
  expect(panel.style.left).toBe("20px");
  expect(panel.style.top).toBe("42px");
  expect(panel.style.bottom).toBe(undefined);
});

it("clicking the trigger again closes the menu", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f1");
  dom.getElementById("btn-feature-ask-agent").click();
  await settle();
  expect(menuPanel()).toBeTruthy();
  dom.getElementById("btn-feature-ask-agent").click();
  expect(menuPanel()).toBeNull();
});

it("a state with no options reports on the message line", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f3");
  dom.getElementById("btn-feature-ask-agent").click();
  await settle();
  expect(menuPanel()).toBeNull();
  expect(dom.getElementById("board-message").textContent)
    .toContain("No agent actions available");
});

// -- choosing an option --------------------------------------------------------

it("clicking an option posts the ask-agent request and navigates to the chat", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f1");
  dom.getElementById("btn-feature-ask-agent").click();
  await settle();
  const button = menuPanel().querySelectorAll("button")
    .find((b) => b.dataset.optionId === "decompose");
  button.click();
  await settle();
  const posts = askPosts();
  expect(posts).toHaveLength(1);
  expect(JSON.parse(posts[0].options.body)).toEqual({
    card_id: "f1", card_kind: "feature", option: "decompose",
  });
  // The menu closed, the feature dialog closed, and the nav seam was
  // handed the chat view + the returned chat id (open before show would
  // land the user back on the board).
  expect(menuPanel()).toBeNull();
  expect(board.state.selectedFeature).toBe(null);
  expect(navStub.shownViews).toEqual(["chat"]);
  expect(navStub.openedChats).toEqual(["c9"]);
});

it("the goal dialog navigates to the chat the same way", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f1");
  await board.openGoal("g1");
  dom.getElementById("btn-goal-ask-agent").click();
  await settle();
  goalMenuPanel().querySelectorAll("button")
    .find((b) => b.dataset.optionId === "start-work").click();
  await settle();
  expect(board.state.selectedGoal).toBe(null);
  expect(navStub.shownViews).toEqual(["chat"]);
  expect(navStub.openedChats).toEqual(["c9"]);
});

it("an ask failure shows the error on the message line and stays put", async () => {
  // Boot without the ask-agent POST route: the fetch stub answers with
  // 404 {error}; the menu must report it and must NOT navigate.
  const bare = routes(postBody)
    .filter((r) => !(r.method === "POST"));
  ({ dom, ctx, board, fetchMock, streamStub, navStub } =
    bootBoard(bare));
  await board.refresh();
  await board.openFeature("f1");
  dom.getElementById("btn-feature-ask-agent").click();
  await settle();
  menuPanel().querySelectorAll("button")
    .find((b) => b.dataset.optionId === "decompose").click();
  await settle();
  expect(navStub.shownViews).toEqual([]);
  expect(navStub.openedChats).toEqual([]);
  expect(dom.getElementById("board-message").textContent)
    .toContain("Not found");
});

it("the ask-question option collects free text as question_text", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f1");
  dom.getElementById("btn-feature-ask-agent").click();
  await settle();
  const panel = menuPanel();
  // The question row's label comes from the server's option maps.
  expect(panel.querySelector(".board-action-menu-label").textContent)
    .toBe("Ask a custom question");
  const textarea = panel.querySelector("textarea.board-action-menu-question");
  expect(textarea).toBeTruthy();
  textarea.value = "  Why did this fail?  ";
  // The Ask button rides along in the question row (no optionId of its
  // own); it is the last button in the panel.
  const buttons = panel.querySelectorAll("button");
  buttons[buttons.length - 1].click();
  await settle();
  const posts = askPosts();
  expect(posts).toHaveLength(1);
  expect(JSON.parse(posts[0].options.body)).toEqual({
    card_id: "f1", card_kind: "feature", option: "ask-question",
    question_text: "Why did this fail?",
  });
});

it("the option maps are fetched once per page load", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f1");
  dom.getElementById("btn-feature-ask-agent").click();
  await settle();
  dom.getElementById("btn-feature-ask-agent").click();
  dom.getElementById("btn-feature-ask-agent").click();
  await settle();
  const optionGets = fetchMock.calls.filter((c) => c.method === "GET"
    && c.url === "/api/chats/ask-agent/options");
  expect(optionGets).toHaveLength(1);
});

it("an options fetch failure surfaces the error on the message line", async () => {
  // Boot without the options route: the fetch stub answers unmatched
  // URLs with 404 {error}, which the menu must report, not swallow.
  const bare = routes(postBody)
    .filter((r) => r.url !== "/api/chats/ask-agent/options");
  ({ dom, ctx, board, fetchMock, streamStub } = bootBoard(bare));
  await board.refresh();
  await board.openFeature("f1");
  dom.getElementById("btn-feature-ask-agent").click();
  await settle();
  expect(menuPanel()).toBeNull();
  expect(dom.getElementById("board-message").textContent)
    .toContain("Not found");
});

// -- the goal dialog -----------------------------------------------------------

it("the goal dialog's menu renders the goal column's options", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f1");
  await board.openGoal("g1");
  dom.getElementById("btn-goal-ask-agent").click();
  await settle();
  const panel = goalMenuPanel();
  expect(panel).toBeTruthy();
  expect(optionIds(panel)).toEqual(
    ["refine", "start-work", "delete", "ask-question"]);
});

it("a failed goal offers remediate (goal kind in the payload)", async () => {
  setup();
  await board.refresh();
  await board.openFeature("f5");
  await board.openGoal("g6");
  dom.getElementById("btn-goal-ask-agent").click();
  await settle();
  expect(optionIds(goalMenuPanel())).toEqual(["remediate", "ask-question"]);
  goalMenuPanel().querySelectorAll("button")
    .find((b) => b.dataset.optionId === "remediate").click();
  await settle();
  const posts = askPosts();
  expect(posts).toHaveLength(1);
  expect(JSON.parse(posts[0].options.body)).toEqual({
    card_id: "g6", card_kind: "goal", option: "remediate",
  });
});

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
      .find((b) => b.dataset.optionId === "decompose").click();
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
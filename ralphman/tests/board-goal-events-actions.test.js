"use strict";

// The board goal dialog's per-call tool-action affordance tests,
// split out of board-goal-events.test.js (thread replay, rail, and
// paging stay there): the affordance the runs/subagent views draw on
// every tool-call bubble — the dots gating, the dots-click menu, and
// the right-click-at-cursor menu — exercised against the goal dialog's
// events thread (replay and live SSE append paths).

const { describe, it, expect, flush, run } = require("./harness.js");
const { FEATURES, EVENTS, eventsPage } = require("./board-fixtures.js");
const helpers = require("./board-goal-dialog-test-helpers.js");

describe("Board view: goal dialog per-call actions", () => {
  // Per-boot handles; setup() captures them so the test bodies keep
  // the exact names from the monolith.
  let dom, board, fetchMock, streamStub;

  function setup(routes) {
    ({ dom, board, fetchMock, streamStub } = helpers.setup(routes));
  }

  // The routes every test here boots against: the board fixture, the
  // g3 card, and the events thread carrying ONE run_command call and
  // its correlated result. A test that needs a late/failed explain
  // answer installs its own settle-by-hand fetch override on top.
  function explainRouteSetup() {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
        body: (url) => eventsPage(url, { cardId: "g3", afterSeq: 0,
          lastSeq: 2, events: [
            { seq: 1, iteration: 1, kind: "model_message", step: 1,
              payload: { content: "", tool_calls: [
                { name: "run_command",
                  arguments: '{"command": "ls"}' }] },
              created: 100 },
            { seq: 2, iteration: 1, kind: "tool_result", step: 1,
              payload: { command: "ls", exit_code: 0,
                result: "alpha\nbeta" },
              created: 101 },
          ] }) },
    ]);
  }

  // Override the vm context's fetch so the generic explain endpoint
  // never settles until the test says so: `resolveWith(body)` /
  // `rejectWith(msg)` decide the request's fate by hand, and the
  // original fetch is restored by `restore()` (setup() also replaces
  // the context each boot, so a stray override never leaks).
  function deferExplainFetch() {
    const saved = helpers.ctx.fetch;
    const deferred = { calls: [] };
    let settle = null;
    helpers.ctx.fetch = async function (url, options) {
      if (String(url).indexOf("/api/explain-command") === -1) {
        return saved(url, options);
      }
      deferred.calls.push({ url, options });
      return new Promise((resolve, reject) => {
        settle = { resolve, reject };
      });
    };
    deferred.resolveWith = (body) => {
      settle.resolve({ ok: true, status: 200, json: async () => body });
    };
    deferred.rejectWith = (error) => {
      settle.reject(new Error(error));
    };
    deferred.restore = () => { helpers.ctx.fetch = saved; };
    return deferred;
  }

  // Boot the shared thread and open the Explain menu on the single
  // run_command call's bubble; returns the bubble so the tests can
  // assert on the card seated after it.
  async function openExplainMenu() {
    await board.refresh();
    await board.openGoal("g3");
    const events = dom.getElementById("goal-events");
    const bubble = events.querySelector(".log-event-collapsible");
    bubble.querySelector(".log-call-dots").click();
    const items = events.querySelector(".log-call-menu")
      .querySelectorAll(".log-call-menu-item");
    items[0].click();
    return bubble;
  }

it("the run_command call's menu explains with the correlated result", async () => {
  // The board goal dialog gained the per-call affordance the runs view
  // has: the run_command bubble carries the dots, the menu's Explain
  // row POSTs the generic explain shape with the command plus the
  // correlated tool_result text, and the readout lands under the
  // explained bubble's node.
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
      body: (url) => eventsPage(url, { cardId: "g3", afterSeq: 0,
        lastSeq: 2, events: [
          { seq: 1, iteration: 1, kind: "model_message", step: 1,
            payload: { content: "", tool_calls: [
              { name: "run_command",
                arguments: '{"command": "ls"}' }] },
            created: 100 },
          { seq: 2, iteration: 1, kind: "tool_result", step: 1,
            payload: { command: "ls", exit_code: 0,
              result: "alpha\nbeta" },
            created: 101 },
        ] }) },
    { method: "POST", url: "/api/explain-command",
      body: { explanation: "Lists the directory." } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  const events = dom.getElementById("goal-events");
  const bubble = events.querySelector(".log-event-collapsible");
  const dots = bubble.querySelector(".log-call-dots");
  expect(dots).toBeTruthy();
  // The dots open the menu seated in the events thread; the run_command
  // bubble's only row is Explain.
  dots.click();
  const items = events.querySelector(".log-call-menu")
    .querySelectorAll(".log-call-menu-item");
  expect(items).toHaveLength(1);
  expect(items[0].text()).toBe("Explain");
  items[0].click();
  await flush();
  const post = fetchMock.calls
    .filter((c) => c.url === "/api/explain-command");
  expect(post).toHaveLength(1);
  // The generic shape: command + the correlated result text (the
  // call and its result share no id; the command is the key).
  expect(JSON.parse(post[0].options.body)).toEqual({
    command: "ls", result: "alpha\nbeta",
  });
  // The readout is seated after the explained bubble's node.
  const readout = bubble.nextSibling;
  expect(readout).toBeTruthy();
  expect(readout.hasClass("log-event-explanation")).toBeTruthy();
  expect(readout.querySelector(".log-event-explanation-label").textContent)
    .toBe("Explaining ls");
  expect(readout.querySelector(".log-event-explanation-body").innerHTML)
    .toContain("Lists the directory.");
});

it("the read_image call's menu offers View image through the image route", async () => {
  // The parallel affordance: a read_image call with a usable path
  // renders the dots, and the menu's View image row fetches the
  // guarded image route with the call's path. The route is unmatched
  // here (installFetch answers 404), so the row's failure toast is the
  // observable outcome -- the route call itself is what this pins.
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
      body: (url) => eventsPage(url, { cardId: "g3", afterSeq: 0,
        lastSeq: 1, events: [
          { seq: 1, iteration: 1, kind: "model_message", step: 1,
            payload: { content: "", tool_calls: [
              { name: "read_image",
                arguments: '{"path": "shots/a.png"}' }] },
            created: 100 },
        ] }) },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  const events = dom.getElementById("goal-events");
  const bubble = events.querySelector(".log-event-collapsible");
  const dots = bubble.querySelector(".log-call-dots");
  expect(dots).toBeTruthy();
  dots.click();
  const items = events.querySelector(".log-call-menu")
    .querySelectorAll(".log-call-menu-item");
  expect(items).toHaveLength(1);
  expect(items[0].text()).toBe("View image");
  items[0].click();
  await flush();
  const calls = fetchMock.calls
    .filter((c) => c.url.indexOf("/api/chat-image?path=") === 0);
  expect(calls).toHaveLength(1);
  expect(calls[0].url).toBe(
    "/api/chat-image?path=" + encodeURIComponent("shots/a.png"));
});

it("a live card_event's run_command call carries the affordance too", async () => {
  // The append path (not just the replay): a run_command row arriving
  // over the SSE channel renders with the same dots affordance --
  // appendEvent feeds the same hooks and menu seam.
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
      body: (url) => eventsPage(url, EVENTS) },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  streamStub.emit("card_event", { seq: 3, iteration: 1, kind: "model_message",
    step: 3, payload: { content: "", tool_calls: [
      { name: "run_command", arguments: '{"command": "pwd"}' }] },
    created: 102 });
  const events = dom.getElementById("goal-events");
  const appended = events.children[1];
  expect(appended.querySelector(".log-call-dots")).toBeTruthy();
});

// -- the in-flight "Analyzing..." placeholder (log surfaces) ------------------
// The same pending behavior the chat view has (chat-message-
// explanation.js), on the shared log renderer's Explain hook: the
// click seats the placeholder card immediately, a resolved answer
// replaces it with one card, and a failed request removes it.

it("clicking Explain seats the Analyzing... placeholder under the call's bubble", async () => {
  explainRouteSetup();
  const deferred = deferExplainFetch();
  try {
    const bubble = await openExplainMenu();
    await flush();
    // The card lands right after the explained collapsible bubble.
    const card = bubble.nextSibling;
    expect(card.hasClass("log-event-explanation")).toBeTruthy();
    expect(card.querySelector(".log-event-explanation-label").textContent)
      .toBe("Explaining ls");
    const body = card.querySelector(".log-event-explanation-body");
    expect(body.textContent).toBe("Analyzing\u2026");
    expect(body.hasClass("pending")).toBeTruthy();
    // The request went to the generic explain endpoint.
    const post = deferred.calls
      .filter((c) => c.url === "/api/explain-command");
    expect(post).toHaveLength(1);
    expect(JSON.parse(post[0].options.body)).toEqual({
      command: "ls", result: "alpha\nbeta",
    });
  } finally {
    deferred.resolveWith({ explanation: "ignored" });
    deferred.restore();
  }
});

it("the resolved answer replaces the placeholder with one card (log surfaces)", async () => {
  explainRouteSetup();
  const deferred = deferExplainFetch();
  try {
    const bubble = await openExplainMenu();
    await flush();
    const pendingBody = bubble.nextSibling
      .querySelector(".log-event-explanation-body");
    expect(pendingBody.hasClass("pending")).toBeTruthy();
    deferred.resolveWith({ explanation: "Lists the directory." });
    await flush();
    // One card only: the readout took the placeholder's seat.
    const card = bubble.nextSibling;
    expect(card.hasClass("log-event-explanation")).toBeTruthy();
    expect(card.querySelector(".log-event-explanation-label").textContent)
      .toBe("Explaining ls");
    const body = card.querySelector(".log-event-explanation-body");
    expect(body.hasClass("pending")).toBeFalsy();
    expect(body.innerHTML).toContain("Lists the directory.");
    const after = bubble.nextSibling.nextSibling;
    expect(after === null || !after.hasClass("log-event-explanation")).toBe(true);
  } finally {
    deferred.restore();
  }
});

it("a failed explain removes the placeholder and toasts the server's message (log surfaces)", async () => {
  explainRouteSetup();
  const deferred = deferExplainFetch();
  try {
    const bubble = await openExplainMenu();
    await flush();
    const pendingBody = bubble.nextSibling
      .querySelector(".log-event-explanation-body");
    expect(pendingBody.hasClass("pending")).toBeTruthy();
    deferred.rejectWith("model is down");
    await flush();
    // The placeholder is gone; the failure signal is the toast.
    const freshSibling = bubble.nextSibling;
    expect(freshSibling
      && freshSibling.hasClass("log-event-explanation")).toBeFalsy();
    expect(helpers.toastTexts()).toContain("model is down");
    const errorCard = Array.from(helpers.toastCards())
      .find((c) => c.hasClass("error"));
    expect(errorCard).toBeTruthy();
  } finally {
    deferred.restore();
  }
});

it("the shared explain feeder caps at 100 entries and skips non-tool_result events", () => {
  // One implementation backs every log surface (goal dialog, runs
  // view, subagents dialog): the correlation entry shape and the
  // 100-entry cap are asserted here once, directly on the shared
  // factory the three surfaces import.
  const pendingResults = [];
  const mod = helpers.ctx.createLogExplainModule({
    api: {}, pendingResults,
  });
  // A non-tool_result event and a tool_result without a command are
  // skipped without touching the feed.
  mod.feedPendingResult(null);
  mod.feedPendingResult({ kind: "model_message", payload: {} });
  mod.feedPendingResult({ kind: "tool_result", payload: { result: "x" } });
  expect(pendingResults).toHaveLength(0);
  // The entry shape: command, result text, and the exit-status line
  // from exit_code (empty string when absent). Field-by-field: the
  // entries are vm-realm objects, so a plain-literal deep equality
  // would compare across realms.
  mod.feedPendingResult({ kind: "tool_result",
    payload: { command: "ls", exit_code: 0, result: "alpha" } });
  mod.feedPendingResult({ kind: "tool_result",
    payload: { command: "pwd" } });
  expect(pendingResults).toHaveLength(2);
  expect(pendingResults[0].command).toBe("pwd");
  expect(pendingResults[0].result).toBe("");
  expect(pendingResults[0].exit).toBe("");
  expect(pendingResults[1].command).toBe("ls");
  expect(pendingResults[1].result).toBe("alpha");
  expect(pendingResults[1].exit).toBe("exit 0");
  // The cap: newest first (unshift), never more than 100 entries.
  for (let i = 0; i < 120; i++) {
    mod.feedPendingResult({ kind: "tool_result",
      payload: { command: "cmd" + i, result: "r" + i } });
  }
  expect(pendingResults).toHaveLength(100);
  expect(pendingResults[0].command).toBe("cmd119");
  // The oldest survivor: cmd20 — the 21st feed pushed `pwd` off the
  // 100-entry cap.
  expect(pendingResults[99].command).toBe("cmd20");
});

});

run();
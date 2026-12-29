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

});

run();
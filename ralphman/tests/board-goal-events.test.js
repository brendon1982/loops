"use strict";

const assert = require("assert");
const { describe, it, expect, flush, run } = require("./harness.js");
const { feature, goal, FEATURES, CARD_G1, EVENTS, ITERATIONS, HISTORY,
  FEATURE_HISTORY, SYSTEM_STOPPED, SYSTEM_RUNNING, eventsPage, bootBoard } =
  require("./board-fixtures.js");
const helpers = require("./board-goal-dialog-test-helpers.js");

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

  function setupTwoRuns() {
    capture(helpers.setupTwoRuns());
  }

  const { calls, featureDiv, goalRow, railEntries, pagedEvents,
    RUN_EVENTS, RUN_ITERATIONS } = helpers;
it("opening a goal replays its events into the thread", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  // The default selection is the latest iteration (1 here), so the
  // thread shows iteration 1's rows. Only the model_message wrapper
  // renders: the standalone tool_call row renders no bubble of its own
  // (its call is already embedded in the model_message above).
  const events = dom.getElementById("goal-events").children;
  expect(events).toHaveLength(1);
  expect(events[0].textContent).toContain("Let me look.");
  expect(events[0].textContent).toContain("run_command");
});
it("the iteration rail groups entries by run", async () => {
  setupTwoRuns();
  await board.refresh();
  await board.openGoal("g3");
  // The rail loads in parallel with the event replay; flush lets the
  // iterations fetch resolve before asserting.
  await flush();
  // "All" plus one composite entry per iteration, grouped by run in
  // API order (legacy first, then run 1, then run 2).
  const entries = railEntries();
  expect(entries).toHaveLength(5);
  expect(entries[0].textContent).toBe("All");
  expect(entries[1].textContent).toContain("earlier runs \u00b7 iter 1");
  expect(entries[2].textContent).toContain("run 1 \u00b7 iter 1");
  expect(entries[3].textContent).toContain("run 2 \u00b7 iter 1");
  expect(entries[4].textContent).toContain("run 2 \u00b7 iter 2");
  // Default selection: the latest run's latest iteration.
  expect(entries[4].hasClass("selected")).toBe(true);
  // Events filter to that run + iteration only.
  const events = dom.getElementById("goal-events").children;
  expect(events).toHaveLength(1);
  expect(events[0].textContent).toContain("run-b second try");
});
it("selecting a run's iteration filters the thread to that run and iteration", async () => {
  setupTwoRuns();
  await board.refresh();
  await board.openGoal("g3");
  await flush();
  // The retried goal's iteration 1 exists in two runs: selecting
  // "run 1 · iter 1" must show only run-a's row, never run-b's.
  railEntries()[2].click();
  const events = dom.getElementById("goal-events").children;
  expect(events).toHaveLength(1);
  expect(events[0].textContent).toContain("run-a first try");
  // The rail re-renders on selection, so re-read it for the classes.
  const afterClick = railEntries();
  expect(afterClick[2].hasClass("selected")).toBe(true);
  expect(afterClick[3].hasClass("selected")).toBe(false);
  // "All" shows every run's rows, as before.
  afterClick[0].click();
  expect(dom.getElementById("goal-events").children).toHaveLength(4);
  expect(railEntries()[0].hasClass("selected")).toBe(true);
});
it("legacy iterations with a NULL run_id render as an earlier-runs group", async () => {
  setupTwoRuns();
  await board.refresh();
  await board.openGoal("g3");
  await flush();
  // The NULL-run_id group gets its own entry labeled "earlier runs"
  // (never merged into a numbered run) and does not crash on NULL.
  const entries = railEntries();
  expect(entries[1].textContent).toContain("earlier runs");
  entries[1].click();
  const events = dom.getElementById("goal-events").children;
  expect(events).toHaveLength(1);
  expect(events[0].textContent).toContain("legacy note");
});
it("a single legacy run's rail matches the pre-grouping shape", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
      body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/iterations/,
      body: ITERATIONS },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  await flush();
  // The fixture is one NULL-run_id group with iteration 1:
  // "All" + one entry, auto-selected, thread filtered to iteration 1.
  const entries = railEntries();
  expect(entries).toHaveLength(2);
  expect(entries[1].textContent).toContain("earlier runs \u00b7 iter 1");
  expect(entries[1].hasClass("selected")).toBe(true);
  expect(dom.getElementById("goal-events").children).toHaveLength(1);
});
it("tool calls render as collapsed bubbles that expand on click", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  // The embedded call bubble lives inside the model_message node:
  // [label line, content body, collapsible bubble]. The thread's first
  // row is the step-group wrapper; the event node sits inside it.
  const wrapper = dom.getElementById("goal-events")
    .querySelector(".log-event-group").children[0];
  const bubble = wrapper.children[2];
  // The bubble is [label, toggle, detail]: the shared renderer
  // prepends a stable iter/step label line.
  const toggle = bubble.children[1];
  const detail = bubble.children[2];
  expect(toggle.hasClass("log-event-summary")).toBeTruthy();
  expect(detail.hidden).toBe(true);
  toggle.click();
  expect(detail.hidden).toBe(false);
  expect(toggle.getAttribute("aria-expanded")).toBe("true");
  toggle.click();
  expect(detail.hidden).toBe(true);
});
it("renders each tool call exactly once when embedded and standalone rows coexist", async () => {
  // The production log keeps both shapes for the same call: one
  // model_message with N embedded tool_calls, then N standalone
  // tool_call rows. The thread must show N bubbles total, not 2N --
  // the standalone rows render no bubble of their own.
  const calls = [
    { id: "call_1_0", type: "function",
      function: { name: "run_command",
        arguments: '{"command": "ls"}' } },
    { id: "call_1_1", type: "function",
      function: { name: "read_file",
        arguments: '{"path": "a.py"}' } },
  ];
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
      body: (url) => eventsPage(url, { cardId: "g3", afterSeq: 0,
        lastSeq: 3, events: [
          { seq: 1, iteration: 1, kind: "model_message", step: 1,
            payload: { content: "Let me look.", tool_calls: calls },
            created: 100 },
          { seq: 2, iteration: 1, kind: "tool_call", step: 2,
            payload: { name: "run_command",
              arguments: { command: "ls" } }, created: 101 },
          { seq: 3, iteration: 1, kind: "tool_call", step: 2,
            payload: { name: "read_file", arguments: { path: "a.py" } },
            created: 102 },
        ] }) },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  // One wrapper row, and exactly one collapsible bubble per call.
  expect(dom.getElementById("goal-events").children).toHaveLength(1);
  const bubbles = dom.getElementById("goal-events")
    .querySelectorAll(".log-event-collapsible");
  expect(bubbles).toHaveLength(2);
  expect(bubbles[0].children[1].textContent).toContain("run_command");
  expect(bubbles[1].children[1].textContent).toContain("read_file");
});
it("model_message bubbles show a token usage readout when usage is present", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
      body: (url) => eventsPage(url, {
        cardId: "g3", afterSeq: 0, lastSeq: 1,
        events: [
          { seq: 1, iteration: 1, kind: "model_message", step: 1,
            payload: { content: "Let me look.", tool_calls: [],
              usage: { prompt_tokens: 5800, completion_tokens: 67,
                prompt_tokens_details: { cached_tokens: 5000 } } },
            created: 100 },
        ] }) },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  const bubble = dom.getElementById("goal-events")
    .querySelector(".log-event-group").children[0];
  const label = bubble.children[0];
  const usage = Array.from(label.children)
    .find((c) => c.hasClass("log-event-usage"));
  // The readout joins the iter/step label line, chat-style formatting
  // including the cached suffix.
  expect(usage).toBeTruthy();
  expect(usage.textContent).toBe("5.8k in / 67 out \u00b7 5k cached");
  expect(label.textContent).toContain("iter 1 \u00b7 step 1");
});
it("model_message bubbles without usage show no token readout", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  // The EVENTS fixture's model_message carries no usage key (older
  // runs): the label line renders as before, no readout.
  const bubble = dom.getElementById("goal-events")
    .querySelector(".log-event-group").children[0];
  const label = bubble.children[0];
  expect(label.textContent).toBe("iter 1 \u00b7 step 1");
  expect(Array.from(label.children)
    .find((c) => c.hasClass("log-event-usage"))).toBeFalsy();
});
it("appends live SSE card events and dedupes by seq", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  // The default selection is the latest iteration (1 here), so the
  // thread shows iteration 1's rows: only the model_message wrapper
  // (the fixture's standalone tool_call row renders no bubble).
  expect(dom.getElementById("goal-events").children).toHaveLength(1);
  // A live event with a new seq is appended.
  streamStub.emit("card_event", { seq: 3, iteration: 1, kind: "tool_result",
    step: 3, payload: { name: "run_command", exit_code: 0, result: "ok" },
    created: 102 });
  expect(dom.getElementById("goal-events").children).toHaveLength(2);
  // A duplicate seq (overlap between the SSE channel and the replay)
  // is skipped.
  streamStub.emit("card_event", { seq: 2, iteration: 1, kind: "tool_call",
    step: 2, payload: { name: "run_command" }, created: 101 });
  expect(dom.getElementById("goal-events").children).toHaveLength(2);
  // A live standalone tool_call row joins the cached event list but
  // renders no bubble of its own (its call comes from the embedded
  // model_message at the same step).
  streamStub.emit("card_event", { seq: 4, iteration: 1, kind: "tool_call",
    step: 4, payload: { name: "read_file", arguments: { path: "a.py" } },
    created: 104 });
  expect(dom.getElementById("goal-events").children).toHaveLength(2);
});
it("card_event rows still append to the dialog while board events keep arriving", async () => {
  // The card channel is no longer exclusive: the server multiplexes the
  // board base layer onto it, so board events and card_event rows share
  // one stream. Both must work while the goal dialog is open.
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  expect(dom.getElementById("goal-events").children).toHaveLength(1);
  // A board base-layer event on the same stream triggers a board
  // refresh and does not disturb the dialog's event list.
  const before = fetchMock.calls.filter((c) => c.method === "GET"
    && String(c.url).includes("/api/board/features")).length;
  streamStub.emit("board", { type: "card_moved",
    data: { card: Object.assign({}, FEATURES.features[1].cards[0],
      { column: "todo" }) } });
  await flush();
  const after = fetchMock.calls.filter((c) => c.method === "GET"
    && String(c.url).includes("/api/board/features")).length;
  expect(after).toBe(before + 1);
  expect(board.state.selectedGoal).toBe("g3");
  // The default selection is the latest iteration (1 here), so the
  // thread shows iteration 1's rows.
  // A card_event row still appends to the dialog (dedupe by seq keeps
  // the overlap with the paged replay out).
  streamStub.emit("card_event", { seq: 3, iteration: 1, kind: "tool_result",
    step: 3, payload: { name: "run_command", exit_code: 0, result: "ok" },
    created: 102 });
  expect(dom.getElementById("goal-events").children).toHaveLength(2);
  streamStub.emit("card_event", { seq: 2, iteration: 1, kind: "tool_call",
    step: 2, payload: { name: "run_command" }, created: 101 });
  expect(dom.getElementById("goal-events").children).toHaveLength(2);
  // A live standalone tool_call row caches without rendering a
  // duplicate bubble.
  streamStub.emit("card_event", { seq: 4, iteration: 1, kind: "tool_call",
    step: 4, payload: { name: "read_file", arguments: { path: "a.py" } },
    created: 104 });
  expect(dom.getElementById("goal-events").children).toHaveLength(2);
});
it("skips and logs a live card_event whose builder returns a non-Node", async () => {
  // A builder that returns a non-node on an unexpected payload shape
  // must not throw a DOMException mid-render: the append guard logs
  // and skips the one bad event; the rest of the thread still renders.
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  expect(dom.getElementById("goal-events").children).toHaveLength(1);
  // Force the bad shape: the builder returns a plain object instead of
  // a node for this one event.
  const realBuilder = ctx.buildLogEventNode;
  const errors = [];
  const realError = console.error;
  ctx.buildLogEventNode = () => ({ not: "a node" });
  console.error = (...args) => { errors.push(args); };
  try {
    streamStub.emit("card_event", { seq: 3, iteration: 1,
      kind: "model_message", step: 3,
      payload: { content: "Bad shape.", tool_calls: [] }, created: 102 });
  } finally {
    ctx.buildLogEventNode = realBuilder;
    console.error = realError;
  }
  // No DOMException, no append, one logged failure naming the context.
  // (The thread shows iteration 1's rows: the default selection is the
  // latest iteration, and the standalone tool_call row renders nothing.)
  expect(dom.getElementById("goal-events").children).toHaveLength(1);
  expect(errors).toHaveLength(1);
  expect(String(errors[0][0])).toContain("[board] goal dialog event append");
  // A well-formed event afterwards still appends: one bad event did
  // not kill the dialog render.
  streamStub.emit("card_event", { seq: 4, iteration: 1, kind: "model_message",
    step: 4, payload: { content: "Good shape.", tool_calls: [] },
    created: 103 });
  expect(dom.getElementById("goal-events").children).toHaveLength(2);
  expect(dom.getElementById("goal-events").children[1].textContent)
    .toContain("Good shape.");
});
it("the board channel stays live while the goal dialog adds a card overlay", async () => {
  // Simultaneous live streams: the board channel is attached once and
  // kept live permanently; the goal dialog adds a separate card-<id>
  // overlay stream, and closing the dialog drops only that overlay key.
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
  ]);
  await board.refresh();
  expect(streamStub.channels).toContain("board");
  await board.openGoal("g3");
  // The overlay joins the board channel: both live at once.
  expect(streamStub.channels).toContain("board");
  expect(streamStub.channels).toContain("card-g3");
  board.closeGoal();
  // Closing the dialog drops only the overlay (per-key close); the
  // board channel stream survives.
  expect(streamStub.closedChannels).toContain("card-g3");
  expect(streamStub.channels).toContain("board");
  expect(streamStub.channels).not.toContain("card-g3");
});
it("shows the thinking indicator for running kinds and clears it on terminal kinds", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  expect(dom.getElementById("goal-thinking").hidden).toBeTruthy();
  streamStub.emit("card_event", { seq: 3, iteration: 1, kind: "tool_call",
    step: 3, payload: { name: "run_command" }, created: 102 });
  expect(dom.getElementById("goal-thinking").hidden).toBeFalsy();
  streamStub.emit("card_event", { seq: 4, iteration: 1, kind: "complete",
    step: 4, payload: { content: "done" }, created: 103 });
  expect(dom.getElementById("goal-thinking").hidden).toBeTruthy();
});
it("the Events and History tabs still work from the Goal tab", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/history", body: { history: HISTORY } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  dom.getElementById("goal-tab-events").click();
  expect(dom.getElementById("goal-detail").hidden).toBeTruthy();
  expect(dom.getElementById("goal-events-wrap").hidden).toBeFalsy();
  // The default selection is the latest iteration (1 here), so the
  // thread shows iteration 1's rows: only the model_message wrapper
  // (the standalone tool_call row renders no bubble).
  expect(dom.getElementById("goal-events").children).toHaveLength(1);
  dom.getElementById("goal-tab-history").click();
  await flush();
  expect(dom.getElementById("goal-history").hidden).toBeFalsy();
  expect(dom.getElementById("goal-history").children).toHaveLength(3);
  dom.getElementById("goal-tab-goal").click();
  expect(dom.getElementById("goal-detail").hidden).toBeFalsy();
});
it("pages through the whole event history when the server caps pages", async () => {
  // 432 events, server pages of 200: the dialog must render all of
  // them, not just the first page.
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
      body: pagedEvents(432, 200) },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  expect(dom.getElementById("goal-events").children).toHaveLength(432);
  // Four fetches: seq 1-200, 201-400, 401-432, then the empty tail
  // page at after_seq=432 that terminates the loop.
  const eventCalls = fetchMock.calls.filter((c) => c.method === "GET"
    && String(c.url).includes("/events"));
  expect(eventCalls).toHaveLength(4);
  expect(String(eventCalls[0].url)).toContain("after_seq=0");
  expect(String(eventCalls[1].url)).toContain("after_seq=200");
  expect(String(eventCalls[2].url)).toContain("after_seq=400");
  expect(String(eventCalls[3].url)).toContain("after_seq=432");
});
it("stops paging when the server returns an empty page", async () => {
  // A single page of 2 events, then an empty page: the loop must stop
  // at the empty page instead of fetching forever.
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
      body: pagedEvents(2, 2) },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  expect(dom.getElementById("goal-events").children).toHaveLength(2);
  expect(fetchMock.calls.filter((c) => c.method === "GET"
    && String(c.url).includes("/events"))).toHaveLength(2);
});
it("stops paging when the server keeps returning the same lastSeq", async () => {
  // A pathological server that always reports lastSeq 2 regardless of
  // after_seq: the loop must break instead of spinning. The first page
  // (after_seq=0) legitimately advances to after_seq=2; the second
  // probe returns the same page with lastSeq 2 <= afterSeq 2, which
  // trips the guard. The replay keeps every event it fetched (the
  // seq tracker only guards the live SSE append path), so the
  // duplicated page renders twice.
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
      body: { cardId: "g3", afterSeq: 0, lastSeq: 2,
        events: EVENTS.events } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  const eventCalls = fetchMock.calls.filter((c) => c.method === "GET"
    && String(c.url).includes("/events"));
  expect(eventCalls).toHaveLength(2);
  expect(String(eventCalls[0].url)).toContain("after_seq=0");
  expect(String(eventCalls[1].url)).toContain("after_seq=2");
  // Two duplicated pages of the fixture, one rendered row each (the
  // standalone tool_call rows in the fixture render no bubble).
  expect(dom.getElementById("goal-events").children).toHaveLength(2);
});

});

run();

"use strict";

// Tests for the board view's goal dialog (static/js/board-goal-dialog.js):
// events, the iteration rail, history, editing, and the Goal tab
// with tags, links and comments. Split out of board.test.js.

const assert = require("assert");
const { describe, it, expect, flush, run } = require("./harness.js");
const { feature, goal, FEATURES, CARD_G1, EVENTS, ITERATIONS, HISTORY,
  FEATURE_HISTORY, SYSTEM_STOPPED, SYSTEM_RUNNING, eventsPage, bootBoard } =
  require("./board-fixtures.js");

// A goal with two engine runs: iteration 1 exists in both, stamped
// with distinct run ids (the retried-goal history the rail must keep
// readable run by run), plus a legacy pre-identity group. The API
// returns groups oldest-first; the events fixture mirrors the groups.
const RUN_EVENTS = {
  cardId: "g3", afterSeq: 0, lastSeq: 4,
  events: [
    { seq: 1, run_id: null, iteration: 1, kind: "model_message", step: null,
      payload: { content: "legacy note" }, created: 10 },
    { seq: 2, run_id: "run-a", iteration: 1, kind: "model_message", step: null,
      payload: { content: "run-a first try" }, created: 20 },
    { seq: 3, run_id: "run-b", iteration: 1, kind: "model_message", step: null,
      payload: { content: "run-b retry first" }, created: 30 },
    { seq: 4, run_id: "run-b", iteration: 2, kind: "model_message", step: null,
      payload: { content: "run-b second try" }, created: 40 },
  ],
};
const RUN_ITERATIONS = { iterations: [
  { run_id: null, first_event: null,
    iterations: [{ number: 1, status: "complete", started: 5,
      finished: 10, steps: 1, tokens: null }] },
  { run_id: "run-a", first_event: 20,
    iterations: [{ number: 1, status: "failed", started: 20,
      finished: 25, steps: 1, tokens: null }] },
  { run_id: "run-b", first_event: 30,
    iterations: [
      { number: 1, status: "complete", started: 30, finished: 35,
        steps: 1, tokens: null },
      { number: 2, status: "running", started: 40, finished: null,
        steps: 1, tokens: null },
    ] },
] };

describe("Board view: goal dialog", () => {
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

  // Boot the board against the two-run fixture (g3's dialog).
  function setupTwoRuns() {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
        body: (url) => eventsPage(url, RUN_EVENTS) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/iterations/,
        body: RUN_ITERATIONS },
    ]);
  }

  function railEntries() {
    return Array.from(dom.getElementById("goal-events-rail").children);
  }

// -- goal dialog ---------------------------------------------------------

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
  // The shim DOM has no layout engine; fake measured rects so the
  // anchoring helper computes its inline top offset. The overlay
  // spans the whole viewport while the inner .board-dialog (the form's
  // positioned ancestor) does not, so the two rects differ: the helper
  // must measure the INNER dialog, matching the ancestor that resolves
  // the inline `top`.
  dom.getElementById("goal-dialog").getBoundingClientRect =
    () => ({ left: 0, top: 0, right: 1200, bottom: 900 });
  const dialogPanel = dom.getElementById("goal-dialog")
    .querySelectorAll("div").find((d) => d.hasClass("board-dialog"));
  dialogPanel.getBoundingClientRect =
    () => ({ left: 100, top: 200, right: 720, bottom: 700 });
  dom.getElementById("btn-goal-edit").getBoundingClientRect =
    () => ({ left: 400, top: 210, right: 450, bottom: 238 });
  dom.getElementById("btn-goal-edit").click();
  expect(dom.getElementById("goal-edit-form").hidden).toBeFalsy();
  // Hanging against the button, with the same anchoring convention as
  // the ask-agent menu: the top edge sits 4px below the button's
  // bottom edge (button bottom 238 - host top 200 + 4 = 42) and the
  // left edge aligns with the button's left edge (button left 400 -
  // host left 100 = 300), both resolved against the inner dialog's
  // rect. Measuring the viewport-spanning overlay instead would seat
  // the form far below the dialog or detached at the left edge.
  expect(dom.getElementById("goal-edit-form").style.top).toBe("42px");
  expect(dom.getElementById("goal-edit-form").style.left).toBe("300px");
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
  expect(dom.getElementById("board-message").textContent)
    .toContain("title must not be empty");
});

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

it("the goal dialog's history tab renders transitions, reasons and timestamps", async () => {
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
  dom.getElementById("goal-tab-history").click();
  await flush();
  expect(dom.getElementById("goal-history").hidden).toBeFalsy();
  expect(dom.getElementById("goal-events-wrap").hidden).toBeTruthy();
  const rows = dom.getElementById("goal-history").children;
  expect(rows).toHaveLength(3);
  // Newest at the bottom, chat-style: the create row is on top.
  expect(rows[0].textContent).toContain("created");
  expect(rows[0].textContent).toContain("\u2192");
  expect(rows[1].textContent).toContain("moved by user");
  expect(rows[2].textContent).toContain("scheduler");
  // Timestamps are rendered (locale-independent: just check a year).
  expect(/\d{4}/.test(rows[0].textContent)).toBeTruthy();
});

it("history rows label agent moves as moved by agent", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/history", body: { history: [
      { id: 1, card_id: "g3", from_column: "todo", to_column: "wip",
        reason: "agent", exit_status: null, error: null, created: 400 },
    ] } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  dom.getElementById("goal-tab-history").click();
  await flush();
  const rows = dom.getElementById("goal-history").children;
  expect(rows).toHaveLength(1);
  expect(rows[0].textContent).toContain("moved by agent");
});

it("history rows show exit status and error when present", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/history", body: { history: [
      { id: 1, card_id: "g3", from_column: "todo", to_column: "failed",
        reason: "scheduler", exit_status: "failed", error: "loop crashed",
        created: 400 },
    ] } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  dom.getElementById("goal-tab-history").click();
  await flush();
  const rows = dom.getElementById("goal-history").children;
  expect(rows).toHaveLength(1);
  expect(rows[0].textContent).toContain("failed");
  expect(rows[0].textContent).toContain("loop crashed");
});

it("an empty history shows a placeholder", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/history", body: { history: [] } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  dom.getElementById("goal-tab-history").click();
  await flush();
  expect(dom.getElementById("goal-history").textContent)
    .toContain("No history yet.");
});

it("closing the goal dialog hides it", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  dom.getElementById("btn-goal-close").click();
  expect(board.state.selectedGoal).toBeNull();
  expect(dom.getElementById("goal-dialog").hidden).toBeTruthy();
});

// -- the goal dialog's "Goal" tab ------------------------------------------

it("opening a goal shows the Goal tab by default with the full body", async () => {
  setup();
  await board.refresh();
  await board.openGoal("g1");
  expect(dom.getElementById("goal-detail").hidden).toBeFalsy();
  expect(dom.getElementById("goal-events-wrap").hidden).toBeTruthy();
  expect(dom.getElementById("goal-history").hidden).toBeTruthy();
  expect(dom.getElementById("goal-tab-goal").hasClass("active")).toBe(true);
  expect(dom.getElementById("goal-tab-events").hasClass("active")).toBe(false);
  const body = dom.getElementById("goal-detail-body");
  expect(body.textContent).toContain("Do the thing.");
  // Every card field gets a labelled block. The Goal text
  // heading sits above the body; the Description block renders with
  // its heading and the empty-state message (CARD_G1 has no
  // description).
  expect(body.textContent).toContain("Goal text");
  const description = dom.getElementById("goal-detail-description");
  expect(description.textContent).toContain("Description");
  expect(description.textContent).toContain("No description.");
  const title = dom.getElementById("goal-detail-title");
  expect(title.textContent).toContain("Title");
  expect(title.textContent).toContain("Backlog goal");
});

it("the Goal tab renders the progress record and its timestamp", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" },
          progress: { text: "Halfway there.", updated: 500 } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  const progress = dom.getElementById("goal-detail-progress");
  expect(progress.textContent).toContain("Latest progress");
  expect(progress.textContent).toContain("Halfway there.");
  expect(/\d{4}/.test(progress.textContent)).toBeTruthy();
});

it("an empty progress record shows the empty state", async () => {
  setup();
  await board.refresh();
  await board.openGoal("g1");
  expect(dom.getElementById("goal-detail-progress").textContent)
    .toContain("No progress recorded yet.");
});

it("the Goal tab loads tags, links and comments on activation", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/tags", body: { tags: ["ui", "bug"] } },
    { method: "GET", url: "/api/board/cards/g3/links", body: { links: [
      { id: 1, from_id: "g3", to_id: "g1", kind: "depends_on",
        created: 100, direction: "out",
        card: { id: "g1", title: "Backlog goal", column: "backlog" } },
    ] } },
    { method: "GET", url: "/api/board/cards/g3/comments", body: { comments: [
      { id: 1, card_id: "g3", author: "user", text: "First note.", created: 100 },
    ] } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  // Not fetched yet: the tab is the default, but the extras load on
  // activation (setGoalTab("goal") on open triggers the load).
  await flush();
  const tags = dom.getElementById("goal-detail-tags");
  expect(tags.textContent).toContain("ui");
  expect(tags.textContent).toContain("bug");
  const links = dom.getElementById("goal-detail-links");
  expect(links.textContent).toContain("depends on");
  expect(links.textContent).toContain("Backlog goal");
  const comments = dom.getElementById("goal-detail-comments");
  expect(comments.textContent).toContain("user");
  expect(comments.textContent).toContain("First note.");
});

it("backlog cards get editable tag chips; other columns are read-only", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g1", body: CARD_G1 },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g1/tags", body: { tags: ["ui"] } },
    { method: "GET", url: "/api/board/cards/g1/links", body: { links: [] } },
    { method: "GET", url: "/api/board/cards/g1/comments", body: { comments: [] } },
    { method: "POST", url: "/api/board/cards/g1/tags",
      body: (url) => ({ cardId: "g1", tags: ["ui", "new"] }) },
  ]);
  await board.refresh();
  await board.openGoal("g1");
  await flush();
  const tags = dom.getElementById("goal-detail-tags");
  const chip = tags.children[1].children[0];
  expect(chip.hasClass("board-goal-tag-chip")).toBe(true);
  const remove = Array.from(chip.children).find((c) => c.hasClass("board-goal-tag-remove"));
  expect(remove).toBeTruthy();
  const input = Array.from(tags.children[1].children)
    .find((c) => c.hasClass("board-goal-tag-input"));
  expect(input).toBeTruthy();
  // The Add control is an icon-only plus button: no text, an svg
  // glyph, and a title + aria-label carrying the accessible name.
  const addButton = Array.from(tags.children[1].children)
    .find((c) => c.hasClass("board-goal-tag-add"));
  expect(addButton).toBeTruthy();
  expect(addButton.hasClass("icon-only")).toBe(true);
  expect(addButton.title).toBe("Add this tag");
  expect(addButton.attributes["aria-label"]).toBe("Add this tag");
  expect(addButton.find((c) => c.tagName === "SVG")).toBeTruthy();
  expect(addButton.textContent).toBe("");
  // Adding via the input calls the tags endpoint with the new name.
  input.value = "new";
  input.click(); // no-op; the Add button above is the real trigger
  addButton.click();
  await flush();
  const postCalls = calls("POST", "/api/board/cards/g1/tags");
  expect(postCalls).toHaveLength(1);
  expect(JSON.parse(postCalls[0].options.body)).toEqual({ add: ["new"] });
  expect(dom.getElementById("goal-detail-tags").textContent).toContain("new");
});

it("removing a tag chip calls the tags endpoint with remove", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g1", body: CARD_G1 },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g1/tags", body: { tags: ["ui"] } },
    { method: "GET", url: "/api/board/cards/g1/links", body: { links: [] } },
    { method: "GET", url: "/api/board/cards/g1/comments", body: { comments: [] } },
    { method: "POST", url: "/api/board/cards/g1/tags",
      body: () => ({ cardId: "g1", tags: [] }) },
  ]);
  await board.refresh();
  await board.openGoal("g1");
  await flush();
  const chip = dom.getElementById("goal-detail-tags").children[1].children[0];
  Array.from(chip.children).find((c) => c.hasClass("board-goal-tag-remove")).click();
  await flush();
  const postCalls = calls("POST", "/api/board/cards/g1/tags");
  expect(postCalls).toHaveLength(1);
  expect(JSON.parse(postCalls[0].options.body)).toEqual({ remove: ["ui"] });
});

it("inbound link rows flip their label: depended on by, not depends on", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/tags", body: { tags: [] } },
    { method: "GET", url: "/api/board/cards/g3/links", body: { links: [
      // g1 depends_on g3: seen from g3's card this row is INBOUND —
      // the label must read "depended on by", never "depends on".
      { id: 1, from_id: "g1", to_id: "g3", kind: "depends_on",
        created: 100, direction: "in",
        card: { id: "g1", title: "Backlog goal", column: "backlog" } },
      // The same kind, outbound, keeps the original label.
      { id: 2, from_id: "g3", to_id: "g2", kind: "depends_on",
        created: 101, direction: "out",
        card: { id: "g2", title: "Todo goal", column: "todo" } },
    ] } },
    { method: "GET", url: "/api/board/cards/g3/comments", body: { comments: [] } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  await flush();
  const rows = Array.from(dom.getElementById("goal-detail-links").children)
    .filter((c) => c.hasClass("board-goal-link-row"));
  expect(rows).toHaveLength(2);
  expect(rows[0].textContent).toContain("\u2190 depended on by Backlog goal");
  expect(rows[0].textContent).not.toContain("depends on");
  expect(rows[1].textContent).toContain("depends on \u2192 Todo goal");
});

it("clicking a link row opens the linked goal's dialog", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/tags", body: { tags: [] } },
    { method: "GET", url: "/api/board/cards/g3/links", body: { links: [
      { id: 1, from_id: "g3", to_id: "g1", kind: "depends_on",
        created: 100, direction: "out",
        card: { id: "g1", title: "Backlog goal", column: "backlog" } },
    ] } },
    { method: "GET", url: "/api/board/cards/g3/comments", body: { comments: [] } },
    { method: "GET", url: "/api/board/cards/g1", body: CARD_G1 },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  await flush();
  const row = dom.getElementById("goal-detail-links").children[1].children[0];
  row.click();
  await flush();
  expect(board.state.selectedGoal).toBe("g1");
  expect(dom.getElementById("goal-dialog-title").textContent)
    .toBe("Backlog goal");
});

it("adding a comment posts to the comments endpoint and refreshes the thread", async () => {
  let commentRows = [
    { id: 1, card_id: "g3", author: "user", text: "First note.", created: 100 },
  ];
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/tags", body: { tags: [] } },
    { method: "GET", url: "/api/board/cards/g3/links", body: { links: [] } },
    { method: "GET", url: "/api/board/cards/g3/comments",
      body: () => ({ comments: commentRows }) },
    { method: "POST", url: "/api/board/cards/g3/comments",
      // The harness passes only (url) to body functions, so read the
      // posted text from the recorded fetch calls instead.
      body: () => {
        const post = fetchMock.calls.filter((c) => c.method === "POST"
          && c.url === "/api/board/cards/g3/comments");
        const text = JSON.parse(post[post.length - 1].options.body).text;
        commentRows = commentRows.concat([
          { id: 2, card_id: "g3", author: "user", text, created: 200 },
        ]);
        return { id: 2, card_id: "g3", author: "user", text, created: 200 };
      } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  await flush();
  const comments = dom.getElementById("goal-detail-comments");
  const box = comments.children[comments.children.length - 1];
  const textarea = box.children[0];
  // The submit control: a small icon-only plus button, no full-width
  // text button.
  const submit = box.children[1];
  expect(submit.hasClass("icon-only")).toBe(true);
  expect(submit.title).toBe("Add comment");
  expect(submit.attributes["aria-label"]).toBe("Add comment");
  expect(submit.find((c) => c.tagName === "SVG")).toBeTruthy();
  expect(submit.textContent).toBe("");
  textarea.value = "Second note.";
  submit.click();
  await flush();
  const postCalls = calls("POST", "/api/board/cards/g3/comments");
  expect(postCalls).toHaveLength(1);
  expect(JSON.parse(postCalls[0].options.body)).toEqual({ text: "Second note." });
  // The thread refreshed: both comments render, oldest first.
  const text = dom.getElementById("goal-detail-comments").textContent;
  assert.ok(text.indexOf("First note.") < text.indexOf("Second note."),
    "expected the older comment to render before the newer one");
  expect(textarea.value).toBe("");
});

it("the send-to-loop checkbox renders checked and posts the toggle", async () => {
  let commentRows = [
    { id: 7, card_id: "g3", author: "user", text: "Steer left.",
      created: 100, send_to_loop: 1 },
  ];
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g3/tags", body: { tags: [] } },
    { method: "GET", url: "/api/board/cards/g3/links", body: { links: [] } },
    { method: "GET", url: "/api/board/cards/g3/comments",
      body: () => ({ comments: commentRows }) },
    { method: "POST", url: "/api/board/cards/g3/comments/7/send-to-loop",
      body: () => {
        const post = fetchMock.calls.filter((c) => c.method === "POST"
          && c.url === "/api/board/cards/g3/comments/7/send-to-loop");
        const send = JSON.parse(post[post.length - 1].options.body).send;
        commentRows = commentRows.map((c) => Object.assign({}, c,
          { send_to_loop: send ? 1 : 0 }));
        return commentRows[0];
      } },
  ]);
  await board.refresh();
  await board.openGoal("g3");
  await flush();
  const row = dom.getElementById("goal-detail-comments").children[1];
  const label = row.children[2];
  expect(label.hasClass("board-goal-comment-send")).toBe(true);
  const checkbox = label.children[0];
  expect(checkbox.checked).toBe(true);
  expect(checkbox.disabled).toBeFalsy();
  // Unchecking posts send=false and refreshes the thread.
  checkbox.checked = false;
  checkbox.dispatchEvent({ type: "change" });
  await flush();
  const postCalls = calls("POST", "/api/board/cards/g3/comments/7/send-to-loop");
  expect(postCalls).toHaveLength(1);
  expect(JSON.parse(postCalls[0].options.body)).toEqual({ send: false });
  // The refetch re-rendered the row with the box unchecked.
  const rerendered = dom.getElementById("goal-detail-comments").children[1];
  expect(rerendered.children[2].children[0].checked).toBe(false);
});

it("the send-to-loop checkbox is disabled outside wip", async () => {
  setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g1", body: CARD_G1 },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/board/cards/g1/tags", body: { tags: [] } },
    { method: "GET", url: "/api/board/cards/g1/links", body: { links: [] } },
    { method: "GET", url: "/api/board/cards/g1/comments", body: { comments: [
      { id: 3, card_id: "g1", author: "user", text: "Old note.",
        created: 100, send_to_loop: 0 },
    ] } },
  ]);
  await board.refresh();
  await board.openGoal("g1");
  await flush();
  const row = dom.getElementById("goal-detail-comments").children[1];
  const checkbox = row.children[2].children[0];
  expect(checkbox.disabled).toBe(true);
  expect(checkbox.checked).toBe(false);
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

// -- paged event replay ------------------------------------------------------

// Builds a paged events fixture: `total` events split into pages of
// `pageSize`, mirroring the server's after_seq paging (events with
// seq > afterSeq, lastSeq = max seq on the page).
function pagedEvents(total, pageSize) {
  const events = [];
  for (let seq = 1; seq <= total; seq++) {
    events.push({ seq, iteration: 1, kind: "model_message", step: seq,
      payload: { content: "Event " + seq, tool_calls: [] }, created: seq });
  }
  return (url) => {
    const m = /after_seq=(\d+)/.exec(String(url));
    const afterSeq = m ? Number(m[1]) : 0;
    const page = events.filter((e) => e.seq > afterSeq).slice(0, pageSize);
    const lastSeq = page.length ? page[page.length - 1].seq : afterSeq;
    return { cardId: "g3", afterSeq, lastSeq, events: page };
  };
}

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

it("the comment textarea resizes vertically only and the plus button tracks the box", () => {
  // The fake DOM has no layout engine, so assert the stylesheet
  // contract directly (the same approach as the CSS assertions in
  // board-feature-dialog.test.js).
  const fs = require("fs");
  const path = require("path");
  // Comment-box rules live in board-dialogs.css after the board split.
  const css = fs.readFileSync(
    path.join(__dirname, "..", "static", "css", "board-dialogs.css"), "utf-8");
  const ruleBody = (selector) => {
    const re = new RegExp(
      "(?:^|[},])\\s*" + selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") +
      "\\s*\\{([^}]*)\\}", "m");
    const m = re.exec(css);
    return m ? m[1] : null;
  };
  // Vertical resize only: a horizontal drag would collide with the
  // floating plus button anchored over the textarea's right edge.
  const textarea = ruleBody(".board-goal-comment-box textarea");
  expect(textarea).toBeTruthy();
  expect(textarea).toContain("resize: vertical");
  // The plus button anchors to the box container (position: relative)
  // and centers on its height, so it tracks a vertical resize of the
  // textarea inside the box.
  const box = ruleBody(".board-goal-comment-box");
  expect(box).toBeTruthy();
  expect(box).toContain("position: relative");
  const submit = ruleBody(".board-goal-comment-submit");
  expect(submit).toBeTruthy();
  expect(submit).toContain("position: absolute");
  expect(submit).toContain("top: 50%");
});
});

run();

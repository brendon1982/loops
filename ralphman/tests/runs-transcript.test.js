"use strict";

// Tests for the runs (logs panel) run-open detail view: opening a run
// and its config header, the iteration rail, event-transcript rendering
// (commands, exit codes, tool bubbles, system prompt, usage readouts),
// the event filter (contains search, case-insensitivity, empty state,
// reset on iteration switch, input-event wiring), and the severity and
// message styling contracts.
//
// Split from the former monolithic runs.test.js by surface area; shared
// boot/fixtures live in runs-test-helpers.js. Every test moved verbatim.

const { describe, it, expect, afterEach, flush, run } = require("./harness.js");
const helpers = require("./runs-test-helpers.js");
const { SAMPLE_RUN, SAMPLE_ITERATION } = helpers;

describe("Logs panel (loop history): run detail", () => {
  // Per-boot handles; setup() returns them, captured here so the test
  // bodies keep the exact names from the monolith.
  let ctx, dom, fetchMock, runs;
  afterEach(helpers.afterEachHook);

  function setup(routes) {
    ({ ctx, dom, fetchMock, runs } = helpers.setup(routes));
  }

it("opens a run showing its config and iteration rail", async () => {
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/1",
      body: SAMPLE_ITERATION },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  expect(dom.getElementById("run-detail").hidden).toBeFalsy();
  expect(dom.getElementById("run-title").text()).toContain("2026-12-07 18:16:19");
  expect(dom.getElementById("run-config").text()).toContain("test-model");
  expect(dom.getElementById("iteration-rail").children).toHaveLength(2);
});

it("renders iteration events with command and exit code", async () => {
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/1",
      body: SAMPLE_ITERATION },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  const events = dom.getElementById("iteration-events").children;
  expect(events).toHaveLength(3);
  expect(events[1].text()).toContain("Let me inspect the workspace.");
  // The tool result is a collapsible log-event bubble whose detail
  // body carries the command and exit code.
  expect(events[2].hasClass("log-event-tool_result")).toBeTruthy();
  expect(events[2].fullText).toContain("$ ls -la");
  expect(events[2].fullText).toContain("exit_code: 0");
});

it("shows assistant tool call details", async () => {
  const iteration = Object.assign({}, SAMPLE_ITERATION, {
    events: [
      { seq: null, iteration: 1, kind: "model_message", step: 1,
        payload: { content: "", tool_calls: [
          { name: "run_command", arguments: '{"command": "ls -la"}' }] },
        created: null },
    ],
  });
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/1",
      body: iteration },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  const events = dom.getElementById("iteration-events").children;
  // One node for the message: the tool call renders exactly once,
  // inside the model_message node as a collapsed bubble. The node
  // sits in a step-group wrapper (spacing rhythm).
  expect(events).toHaveLength(1);
  // One top-level node: the step-group wrapper. Its single child is
  // the model_message node (the fake DOM querySelector matches
  // descendants only, never the element itself).
  const wrapper = events[0];
  expect(wrapper.hasClass("log-event-group")).toBeTruthy();
  const row = wrapper.children[0];
  expect(row.hasClass("log-event")).toBeTruthy();
  expect(row.hasClass("log-event-model")).toBeTruthy();
  const summary = row.querySelector(".log-event-summary");
  expect(summary).toBeTruthy();
  expect(summary.text()).toContain("\ud83d\udd27 run_command \u2014 ls -la");
  // The detail body starts hidden; fullText covers it.
  expect(row.fullText).toContain("tool_call: run_command");
  expect(row.fullText).toContain('"command": "ls -la"');
});

it("renders tool bubbles collapsed by default", async () => {
  // The shared renderer marks collapsible bubbles with the
  // log-event-collapsible class and hides the detail body.
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/1",
      body: SAMPLE_ITERATION },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  const events = dom.getElementById("iteration-events").children;
  // The tool result is a collapsible bubble: collapsed by default
  // (detail body hidden, summary button not aria-expanded).
  const tool = events[2];
  expect(tool.hasClass("log-event-collapsible")).toBeTruthy();
  const detail = tool.querySelector(".log-event-detail");
  expect(detail).toBeTruthy();
  expect(detail.hidden).toBeTruthy();
  expect(tool.querySelector(".log-event-summary")
    .getAttribute("aria-expanded")).toBe("false");
  // The model message is a plain bubble: never collapsed.
  expect(events[1].hasClass("log-event-collapsible")).toBeFalsy();
});

it("expands and collapses a tool bubble via its summary button", async () => {
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/1",
      body: SAMPLE_ITERATION },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  const li = dom.getElementById("iteration-events").children[2];
  const detail = li.querySelector(".log-event-detail");
  const summary = li.querySelector(".log-event-summary");
  // One click on the summary button expands the bubble ...
  summary.click();
  expect(detail.hidden).toBeFalsy();
  expect(summary.getAttribute("aria-expanded")).toBe("true");
  // ... a second click collapses it again.
  summary.click();
  expect(detail.hidden).toBeTruthy();
  expect(summary.getAttribute("aria-expanded")).toBe("false");
});

it("shows the system prompt for the selected iteration", async () => {
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/1",
      body: SAMPLE_ITERATION },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  expect(dom.getElementById("system-prompt").text())
    .toContain("You are Ralph, an autonomous coding agent.");
});

it("switches iterations when an iteration is clicked", async () => {
  const iteration2 = Object.assign({}, SAMPLE_ITERATION, {
    iteration: 2,
    events: [{ seq: null, iteration: 2, kind: "iteration_start",
      step: null, payload: { model: "test-model" }, created: null }],
    system_prompt: "prompt two",
  });
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/1",
      body: SAMPLE_ITERATION },
    { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/2",
      body: iteration2 },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  dom.getElementById("iteration-rail").children[1].click();
  await flush();
  expect(runs.state.selectedIteration).toBe(2);
  expect(dom.getElementById("system-prompt").text()).toContain("prompt two");
});

it("closes the run detail view", async () => {
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/1",
      body: SAMPLE_ITERATION },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  dom.getElementById("btn-close-run").click();
  expect(dom.getElementById("run-detail").hidden).toBeTruthy();
});

it("surfaces API errors when a run cannot be loaded", async () => {
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", status: 404,
      body: { error: "Run not found" } },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  expect(dom.getElementById("run-config").text()).toContain("Run not found");
});
it("filters events with a contains search", async () => {
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/1",
      body: SAMPLE_ITERATION },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  const filter = dom.getElementById("event-filter");
  filter.value = "ls -la";
  filter.click();
  runs.setEventFilter(filter.value);
  const events = dom.getElementById("iteration-events").children;
  expect(events).toHaveLength(1);
  expect(events[0].fullText).toContain("$ ls -la");
  expect(dom.getElementById("event-filter-count").text())
    .toContain("1 of 3 events");
});

it("counts events skipped by the renderer (standalone tool_call)", async () => {
  // The wire model keeps standalone tool_call rows (event plumbing
  // keys on them), but the renderer skips them — the filter count
  // counts rendered events, so they never appear in "N of M".
  const iteration = Object.assign({}, SAMPLE_ITERATION, {
    events: SAMPLE_ITERATION.events.concat([
      // The same call again as the executed standalone row: the wire
      // model keeps it (event plumbing keys on it), the renderer
      // skips it (the call already renders inside the message).
      { seq: null, iteration: 1, kind: "model_message", step: 1,
        payload: { tool_calls: [
          { name: "run_command", arguments: '{"command": "ls -la"}' }] },
        created: null },
      { seq: null, iteration: 1, kind: "tool_call", step: 1,
        payload: { name: "run_command", command: "ls -la" },
        created: null },
    ]),
  });
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/1",
      body: iteration },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  runs.setEventFilter("ls");
  const events = dom.getElementById("iteration-events").children;
  // model + tool_result match "ls"; the second model_message's call
  // arguments are JSON-quoted ("command") and do not match the bare
  // token, and the standalone tool_call row renders nothing (dedupe:
  // the call already renders inside the model message node).
  expect(events).toHaveLength(2);
  expect(dom.getElementById("event-filter-count").text())
    .toContain("2 of 5 events");
});

it("event filter search is case-insensitive", async () => {
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/1",
      body: SAMPLE_ITERATION },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  runs.setEventFilter("INSPECT");
  const events = dom.getElementById("iteration-events").children;
  expect(events).toHaveLength(1);
  expect(events[0].text()).toContain("Let me inspect the workspace.");
  runs.setEventFilter("iteration_start");
  expect(dom.getElementById("iteration-events").children).toHaveLength(1);
  // The kind token is searchable; the rendered text keeps the shared
  // note phrasing.
  expect(dom.getElementById("event-filter-count").text())
    .toContain("1 of 3 events");
  expect(dom.getElementById("iteration-events").children[0].text())
    .toContain("Iteration 1 started");
});

it("shows an empty state when no event matches the filter", async () => {
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/1",
      body: SAMPLE_ITERATION },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  runs.setEventFilter("zzz-no-match");
  const events = dom.getElementById("iteration-events").children;
  expect(events).toHaveLength(1);
  expect(events[0].text()).toContain("No events match");
});

it("clearing the filter restores every event", async () => {
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/1",
      body: SAMPLE_ITERATION },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  runs.setEventFilter("exit_code");
  expect(dom.getElementById("iteration-events").children).toHaveLength(1);
  runs.setEventFilter("");
  expect(dom.getElementById("iteration-events").children).toHaveLength(3);
  expect(dom.getElementById("event-filter-count").text()).toBe("");
});

it("resets the event filter when a different iteration is opened", async () => {
  const iteration2 = Object.assign({}, SAMPLE_ITERATION, {
    iteration: 2,
    events: [{ seq: null, iteration: 2, kind: "iteration_start",
      step: null, payload: { model: "test-model" }, created: null }],
    system_prompt: "prompt two",
  });
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/1",
      body: SAMPLE_ITERATION },
    { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/2",
      body: iteration2 },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  runs.setEventFilter("ls -la");
  dom.getElementById("iteration-rail").children[1].click();
  await flush();
  expect(runs.state.eventFilter).toBe("");
  expect(dom.getElementById("event-filter").value).toBe("");
  expect(dom.getElementById("iteration-events").children).toHaveLength(1);
});

it("styles model messages, tool bubbles and severities distinctly", async () => {
  const iteration = Object.assign({}, SAMPLE_ITERATION, {
    events: [
      { seq: null, iteration: 1, kind: "model_message", step: 1,
        payload: { content: "Checking." }, created: null },
      { seq: null, iteration: 1, kind: "model_message", step: 2,
        payload: { content: "", tool_calls: [
          { name: "run_command",
            arguments: '{"command": "ls -la"}' }] },
        created: null },
      { seq: null, iteration: 1, kind: "tool_result", step: 2,
        payload: { name: "run_command", command: "ls -la",
          exit_code: 0, result: "file.txt" },
        created: null },
      { seq: null, iteration: 1, kind: "duplicate_warning", step: 3,
        payload: { command: "ls -la", count: 2 }, created: null },
      { seq: null, iteration: 1, kind: "duplicate_blocked", step: 4,
        payload: { command: "ls -la" }, created: null },
      { seq: null, iteration: 1, kind: "complete", step: 5,
        payload: { content: "All done." }, created: null },
      { seq: null, iteration: 1, kind: "progress_phase", step: 6,
        payload: {}, created: null },
    ],
  });
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/1",
      body: iteration },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  const events = dom.getElementById("iteration-events").children;
  // model(content) + model(tool call, bubble inside) + tool_result
  // + warning + blocked + complete + progress note = 7 rows. Steps
  // 1,2,3,4,5,6 each get a step-group wrapper; the tool_result
  // shares step 2 with the preceding model message, so its row sits
  // bare right after the wrapper (tight spacing within the step).
  expect(events).toHaveLength(7);
  const wrapperCount = Array.from(events)
    .filter((c) => c.hasClass("log-event-group")).length;
  expect(wrapperCount).toBe(6);
  // Each row is either the wrapper (whose single child is the event
  // node) or the bare event node itself (the fake DOM querySelector
  // matches descendants only, never the element itself).
  const rows = Array.from(events).map((c) => (
    c.hasClass("log-event-group") ? c.children[0] : c));
  expect(rows[0].hasClass("log-event")).toBeTruthy();
  expect(rows[0].hasClass("log-event-model")).toBeTruthy();
  expect(rows[1].hasClass("log-event-model")).toBeTruthy();
  // The tool call is one collapsed bubble inside the message node.
  const bubble = rows[1].querySelector(".log-event-collapsible");
  expect(bubble).toBeTruthy();
  expect(bubble.hasClass("log-event-tool")).toBeTruthy();
  expect(rows[1].fullText).toContain("\ud83d\udd27 run_command \u2014 ls -la");
  expect(rows[2].hasClass("log-event-collapsible")).toBeTruthy();
  expect(rows[2].fullText).toContain("\u2713 $ ls -la");
  expect(rows[2].fullText).toContain("\u2192 exit 0");
  expect(rows[3].hasClass("log-event-warning")).toBeTruthy();
  expect(rows[3].text()).toContain("Repeated tool call: ls -la (\u00d72)");
  expect(rows[4].hasClass("log-event-error")).toBeTruthy();
  expect(rows[4].text()).toContain("Duplicate tool call blocked: ls -la");
  expect(rows[5].hasClass("log-event-ok")).toBeTruthy();
  expect(rows[5].text()).toContain("Complete. All done.");
  expect(rows[6].hasClass("log-event-note")).toBeTruthy();
  expect(rows[6].text()).toContain("Progress phase");
});

it("renders completion, blocked, error and stopped events with severities", async () => {
  const iteration = Object.assign({}, SAMPLE_ITERATION, {
    events: [
      { seq: null, iteration: 1, kind: "blocked", step: 1,
        payload: { reason: "missing API key" }, created: null },
      { seq: null, iteration: 0, kind: "error", step: null,
        payload: { error: "ValueError: boom" }, created: null },
      { seq: null, iteration: 1, kind: "stopped", step: null,
        payload: { reason: "cancel requested" }, created: null },
    ],
  });
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/1",
      body: iteration },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  const events = dom.getElementById("iteration-events").children;
  // Three rows, each wrapped in its step-group container: the
  // error carries a step, the stopped event has none (null step
  // never groups) and renders unwrapped.
  expect(events).toHaveLength(3);
  const rows = Array.from(events).map((c) => c.querySelector(".log-event") || c);
  expect(rows[0].hasClass("log-event-error")).toBeTruthy();
  expect(rows[0].text()).toContain("Blocked. missing API key");
  expect(rows[1].hasClass("log-event-error")).toBeTruthy();
  expect(rows[1].text()).toContain("ValueError: boom");
  expect(rows[2].hasClass("log-event-note")).toBeTruthy();
  expect(rows[2].text()).toContain("Loop stopped (cancel requested).");
});

it("renders the rail as one number-only pill per iteration", async () => {
  // The pill label is deliberately number-only (product decision):
  // token totals, duration and step counts are never rendered on the
  // pills — even when the run detail records usage.
  const runWithTokens = Object.assign({}, SAMPLE_RUN, {
    iteration_tokens: { "1": 48200, "2": null },
  });
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: runWithTokens },
    { method: "GET", url: /\/iterations\/1$/,
      body: SAMPLE_ITERATION },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  const pills = dom.getElementById("iteration-rail").children;
  expect(pills).toHaveLength(2);
  expect(pills[0].tagName).toBe("BUTTON");
  expect(pills[0].hasClass("iter-pill")).toBeTruthy();
  expect(pills[0].text()).toBe("1");
  expect(pills[1].text()).toBe("2");
  expect(dom.getElementById("iteration-rail").text()).not.toContain("tokens");
});

it("marks the active pill with the selected class and aria-pressed", async () => {
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: /\/iterations\/1$/, body: SAMPLE_ITERATION },
    { method: "GET", url: /\/iterations\/2$/,
      body: Object.assign({}, SAMPLE_ITERATION, { iteration: 2 }) },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  const pills = dom.getElementById("iteration-rail").children;
  // Auto-open selects the first iteration: its pill is pressed and
  // marked; the other pill is not.
  expect(pills[0].hasClass("selected")).toBeTruthy();
  expect(pills[0].getAttribute("aria-pressed")).toBe("true");
  expect(pills[1].hasClass("selected")).toBeFalsy();
  expect(pills[1].getAttribute("aria-pressed")).toBe("false");
  // Selecting the second pill moves the selection.
  pills[1].click();
  await flush();
  expect(pills[0].hasClass("selected")).toBeFalsy();
  expect(pills[0].getAttribute("aria-pressed")).toBe("false");
  expect(pills[1].hasClass("selected")).toBeTruthy();
  expect(pills[1].getAttribute("aria-pressed")).toBe("true");
});

it("auto-opens the first iteration when a run is opened", async () => {
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: /\/iterations\/1$/, body: SAMPLE_ITERATION },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  // The module state tracks the auto-opened iteration and its events
  // are rendered without any pill click.
  expect(runs.state.selectedIteration).toBe(1);
  expect(dom.getElementById("iteration-events").children.length).toBe(3);
});

it("shows per-message usage on assistant bubbles when present", async () => {
  const iteration = Object.assign({}, SAMPLE_ITERATION, {
    events: [
      { seq: null, iteration: 1, kind: "model_message", step: 1,
        payload: { content: "Inspecting.",
          usage: { prompt_tokens: 12400, completion_tokens: 512,
                   total_tokens: 12912 } },
        created: null },
      { seq: null, iteration: 1, kind: "model_message", step: 2,
        payload: { content: "Done.", usage: null }, created: null },
    ],
  });
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: /\/iterations\/1$/,
      body: iteration },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  const events = dom.getElementById("iteration-events").children;
  // Usage present: the canonical readout string in the bubble head
  // (shared with the chat and goal dialog readouts).
  expect(events[0].text()).toContain("12.4k in / 512 out");
  expect(events[0].querySelector(".log-event-usage")).toBeTruthy();
  // Usage null (older runs): no usage line at all.
  expect(events[1].text()).not.toContain("tokens");
  expect(events[1].querySelector(".log-event-usage")).toBeFalsy();
});

it("shows usage on tool-call-only assistant bubbles", async () => {
  const iteration = Object.assign({}, SAMPLE_ITERATION, {
    events: [
      { seq: null, iteration: 1, kind: "model_message", step: 1,
        payload: { content: "", tool_calls: [
          { name: "run_command", arguments: '{"command": "ls -la"}' }],
          usage: { prompt_tokens: 900, completion_tokens: 40,
                   total_tokens: 940 } },
        created: null },
    ],
  });
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: /\/iterations\/1$/,
      body: iteration },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  const events = dom.getElementById("iteration-events").children;
  expect(events).toHaveLength(1);
  expect(events[0].text()).toContain("900 in / 40 out");
});

it("filters events from the input element via the input event", async () => {
  setup([
    { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
    { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
    { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/1",
      body: SAMPLE_ITERATION },
  ]);
  await runs.refresh();
  dom.getElementById("run-list").children[0].children[0].click();
  await flush();
  const filter = dom.getElementById("event-filter");
  filter.value = "run_command";
  for (const handler of filter.listeners.input || []) handler({ target: filter });
  const events = dom.getElementById("iteration-events").children;
  expect(events).toHaveLength(1);
  expect(events[0].fullText).toContain("$ ls -la");
  filter.value = "exit_code";
  for (const handler of filter.listeners.input || []) handler({ target: filter });
  expect(dom.getElementById("iteration-events").children).toHaveLength(1);
});
});

run();

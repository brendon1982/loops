"use strict";

// Tests for the runs (logs panel) run detail styling and rail:
// severity/model/tool-bubble styling contracts, the iteration rail
// pills (one number-only pill, active-pill selection, auto-open), and
// per-message usage readouts. Split from the former monolithic
// runs.test.js by surface area; shared boot/fixtures live in
// runs-test-helpers.js. Every test moved verbatim.

const { describe, it, expect, afterEach, flush, run } = require("./harness.js");
const helpers = require("./runs-test-helpers.js");
const { SAMPLE_RUN, SAMPLE_ITERATION } = helpers;

describe("Logs panel (loop history): run detail styling and rail", () => {
  let ctx, dom, fetchMock, runs;
  afterEach(helpers.afterEachHook);

  function setup(routes) {
    ({ ctx, dom, fetchMock, runs } = helpers.setup(routes));
  }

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
  // The boot catalog maps run_command; the shared summary must render
  // the mapped icon, not the wrench fallback.
  ctx.setToolIconCatalog({ run_command: "\ud83d\udcbb" });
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
  expect(rows[1].fullText).toContain("\ud83d\udcbb run_command \u2014 ls -la");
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
  expect(pills[0].hasClass("rail-pill")).toBeTruthy();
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

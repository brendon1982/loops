"use strict";

// Tests for the runs (logs panel) run-open detail view: opening a run
// and its config header, event-transcript rendering (commands, exit
// codes, tool bubbles, system prompt), and the event filter (contains
// search, case-insensitivity, empty state, reset on iteration switch,
// input-event wiring). Styling contracts and the iteration rail live
// in runs-detail-style.test.js.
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
  // The boot catalog maps run_command; the shared summary must render
  // the mapped icon, not the wrench fallback.
  ctx.setToolIconCatalog({ run_command: "\ud83d\udcbb" });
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
  expect(summary.text()).toContain("\ud83d\udcbb run_command \u2014 ls -la");
  // The detail body starts hidden; fullText covers it.
  expect(row.fullText).toContain("tool_call: run_command");
  expect(row.fullText).toContain('"command": "ls -la"');
});

it("offers View image on a read_image call through the image route", async () => {
  // The wiring contract: runs.js feeds buildLogEventNode the onViewImage
  // hook (log-image.js) and the per-call menu seam (log-call-menu.js),
  // so a read_image tool call with a usable path renders the dots
  // affordance, its menu carries "View image", and running that row
  // fetches the guarded image route with the call's path.
  const iteration = Object.assign({}, SAMPLE_ITERATION, {
    events: [
      { seq: null, iteration: 1, kind: "model_message", step: 1,
        payload: { content: "", tool_calls: [
          { name: "read_image", arguments: '{"path": "shots/a.png"}' }] },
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
  const row = dom.getElementById("iteration-events").children[0]
    .children[0];
  const bubble = row.querySelector(".log-event-collapsible");
  const dots = bubble.querySelector(".log-call-dots");
  expect(dots).toBeTruthy();
  // The dots open the surface's per-call menu inside the event list;
  // its only row is the call's type action.
  dots.click();
  const menu = dom.getElementById("iteration-events")
    .querySelector(".log-call-menu");
  expect(menu).toBeTruthy();
  const items = menu.querySelectorAll(".log-call-menu-item");
  expect(items).toHaveLength(1);
  expect(items[0].text()).toBe("View image");
  // The blob hand-off seam: the vm context has no URL global, so the
  // click path needs the stub the module's own suite installs (the
  // affordance and the route call are what this test pins).
  ctx.URL = { createObjectURL: () => "blob:stub-image",
    revokeObjectURL: () => {} };
  items[0].click();
  await flush();
  const calls = fetchMock.calls
    .filter((c) => c.url.indexOf("/api/chat-image?path=") === 0);
  expect(calls).toHaveLength(1);
  expect(calls[0].url).toBe(
    "/api/chat-image?path=" + encodeURIComponent("shots/a.png"));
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

});

run();

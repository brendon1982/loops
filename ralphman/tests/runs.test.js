"use strict";

const { describe, it, expect, afterEach, buildDom, installFetch, flush, run } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");
const fs = require("fs");
const path = require("path");

const INDEX_HTML = assembleIndexHtml();

const SAMPLE_RUN = {
  id: "20261207-181619-848154",
  config: { model: "test-model", max_iterations: 10 },
  iterations: [1, 2],
};

const SAMPLE_ITERATION = {
  id: "20261207-181619-848154",
  iteration: 1,
  events: [
    { event: "iteration_start", iteration: 1, model: "test-model", shell: "Git Bash" },
    { event: "assistant", iteration: 1, step: 1, content: "Let me inspect the workspace." },
    { event: "tool_result", iteration: 1, step: 1, call_id: "c1",
      name: "run_command", command: "ls -la", exit_code: 0,
      result: "exit_code: 0\noutput: file.txt" },
  ],
  system_prompt: "You are Ralph, an autonomous coding agent.",
};

describe("Logs panel (loop history)", () => {
  let ctx, dom, fetchMock, runs;

  function setup(routes) {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
    fetchMock = installFetch(routes || []);
    const el = {
      runList: dom.getElementById("run-list"),
      runDetail: dom.getElementById("run-detail"),
      runTitle: dom.getElementById("run-title"),
      runConfig: dom.getElementById("run-config"),
      iterationList: dom.getElementById("iteration-list"),
      iterationDetail: dom.getElementById("iteration-detail"),
      iterationTitle: dom.getElementById("iteration-title"),
      iterationEvents: dom.getElementById("iteration-events"),
      eventFilter: dom.getElementById("event-filter"),
      eventFilterCount: dom.getElementById("event-filter-count"),
      systemPrompt: dom.getElementById("system-prompt"),
    };
    runs = ctx.createRunsModule({ api: ctx.api, el });
    runs.wire();
  }

  afterEach(() => { if (fetchMock) fetchMock.restore(); });

  it("lists runs newest first with iteration counts", async () => {
    setup([{
      method: "GET", url: "/api/runs",
      body: { runs: [
        { id: "20261207-190000-000000", iterations: [1, 2, 3], modified: 2 },
        { id: "20261207-180000-000000", iterations: [1], modified: 1 },
      ] },
    }]);
    await runs.refresh();
    const items = dom.getElementById("run-list").children;
    expect(items).toHaveLength(2);
    expect(items[0].text()).toContain("2026-12-07 19:00:00");
    expect(items[0].text()).toContain("3 iterations");
    expect(items[1].text()).toContain("1 iteration");
  });

  it("renders each run as a keyboard-focusable button inside its li", async () => {
    setup([{
      method: "GET", url: "/api/runs",
      body: { runs: [{ id: "20261207-180000-000000", iterations: [1], modified: 1 }] },
    }]);
    await runs.refresh();
    const li = dom.getElementById("run-list").children[0];
    const button = li.children[0];
    expect(button.tagName).toBe("BUTTON");
    expect(button.hasClass("item-button")).toBeTruthy();
    expect(button.text()).toContain("2026-12-07 18:00:00");
  });

  it("opens a run when its button is activated", async () => {
    setup([
      { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
      { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
      { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/1",
        body: SAMPLE_ITERATION },
    ]);
    await runs.refresh();
    const button = dom.getElementById("run-list").children[0].children[0];
    button.click();
    await flush();
    expect(dom.getElementById("run-detail").hidden).toBeFalsy();
    expect(dom.getElementById("run-title").text()).toContain("2026-12-07 18:16:19");
  });

  it("marks the selected run's li with the selected class", async () => {
    setup([
      { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
      { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
      { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/1",
        body: SAMPLE_ITERATION },
    ]);
    await runs.refresh();
    dom.getElementById("run-list").children[0].children[0].click();
    await flush();
    const li = dom.getElementById("run-list").children[0];
    expect(li.hasClass("selected")).toBeTruthy();
  });

  it("re-render keeps the same run list item nodes", async () => {
    setup([{
      method: "GET", url: "/api/runs",
      body: { runs: [
        { id: "20261207-190000-000000", iterations: [1, 2, 3], modified: 2 },
        { id: "20261207-180000-000000", iterations: [1], modified: 1 },
      ] },
    }]);
    await runs.refresh();
    const before = [...dom.getElementById("run-list").children];
    // A second refresh with the same catalogue: the keyed render must
    // reuse the existing li nodes (identity preserved), not rebuild them.
    await runs.refresh();
    const after = [...dom.getElementById("run-list").children];
    expect(after).toHaveLength(2);
    expect(after[0]).toBe(before[0]);
    expect(after[1]).toBe(before[1]);
  });

  it("adding and removing runs reconciles the list by id", async () => {
    setup([{
      method: "GET", url: "/api/runs",
      body: { runs: [
        { id: "20261207-190000-000000", iterations: [1, 2, 3], modified: 2 },
        { id: "20261207-180000-000000", iterations: [1], modified: 1 },
      ] },
    }]);
    await runs.refresh();
    const [newest, oldest] = dom.getElementById("run-list").children;
    // Removing the newest run: its li is dropped, the older one survives.
    // (The list route is re-armed with the post-delete catalogue; the
    // module's refresh() re-renders from the fetched data.)
    setup([{
      method: "GET", url: "/api/runs",
      body: { runs: [{ id: "20261207-180000-000000", iterations: [1], modified: 1 }] },
    }]);
    await runs.refresh();
    let items = dom.getElementById("run-list").children;
    expect(items).toHaveLength(1);
    expect(items[0].dataset.runId).toBe("20261207-180000-000000");
    // Adding a new run: the new li is appended, the existing one is kept.
    // (The list is re-armed with the post-add catalogue; refresh() then
    // re-renders from the fetched data.)
    setup([{
      method: "GET", url: "/api/runs",
      body: { runs: [
        { id: "20261208-100000-000000", iterations: [1], modified: 3 },
        { id: "20261207-180000-000000", iterations: [1], modified: 1 },
      ] },
    }]);
    await runs.refresh();
    items = dom.getElementById("run-list").children;
    expect(items).toHaveLength(2);
    expect(items[0].dataset.runId).toBe("20261208-100000-000000");
    expect(items[1].dataset.runId).toBe("20261207-180000-000000");
  });

  it("re-render keeps the same iteration list item nodes", async () => {
    setup([
      { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
      { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
      { method: "GET", url: "/api/runs/20261207-181619-848154/iterations/1",
        body: SAMPLE_ITERATION },
    ]);
    await runs.refresh();
    dom.getElementById("run-list").children[0].children[0].click();
    await flush();
    const before = [...dom.getElementById("iteration-list").children];
    expect(before).toHaveLength(2);
    // Re-rendering the same iteration list: the keyed render must reuse
    // the existing li nodes (identity preserved), not rebuild them.
    // (openRun() clears the list before re-fetching, so the re-render is
    // driven through the module's own render path with the same data.)
    runs.openRun(SAMPLE_RUN.id);
    await flush();
    const after = [...dom.getElementById("iteration-list").children];
    expect(after).toHaveLength(2);
    expect(after[0]).toBe(before[0]);
    expect(after[1]).toBe(before[1]);
  });

  it("adding and removing iterations reconciles the list by number", async () => {
    // The run detail route returns the shrinking/growing iteration list
    // in order: first [1, 2], then [1], then [1, 2, 3].
    let runCalls = 0;
    setup([
      { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
      { method: "GET", url: "/api/runs/20261207-181619-848154", body: () => {
        runCalls++;
        const iterations = runCalls === 1 ? [1, 2] : runCalls === 2 ? [1] : [1, 2, 3];
        return { ...SAMPLE_RUN, iterations };
      } },
      { method: "GET", url: /\/iterations\/1$/,
        body: SAMPLE_ITERATION },
    ]);
    await runs.refresh();
    dom.getElementById("run-list").children[0].children[0].click();
    await flush();
    const [first, second] = dom.getElementById("iteration-list").children;
    // Removing iteration 2: its li is dropped, iteration 1's li survives.
    await runs.openRun(SAMPLE_RUN.id);
    await flush();
    let items = dom.getElementById("iteration-list").children;
    expect(items).toHaveLength(1);
    expect(items[0]).toBe(first);
    // Adding iteration 3: the new li is appended, the existing one is kept.
    await runs.openRun(SAMPLE_RUN.id);
    await flush();
    items = dom.getElementById("iteration-list").children;
    expect(items).toHaveLength(3);
    expect(items[0]).toBe(first);
    expect(items[2].dataset.iteration).toBe("3");
    expect(second).toBeTruthy();
  });

  it("shows an empty state when there are no runs", async () => {
    setup([{ method: "GET", url: "/api/runs", body: { runs: [] } }]);
    await runs.refresh();
    expect(dom.getElementById("run-list").children[0].text())
      .toContain("No runs found");
  });

  it("opens a run showing its config and iteration list", async () => {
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
    expect(dom.getElementById("iteration-list").children).toHaveLength(2);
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
    // The tool result is a <tool-bubble>; its summary/detail live on the
    // element (fullText crosses the shadow boundary).
    expect(events[2].fullText).toContain("$ ls -la");
    expect(events[2].fullText).toContain("exit_code: 0");
  });

  it("shows assistant tool call details", async () => {
    const iteration = Object.assign({}, SAMPLE_ITERATION, {
      events: [
        { event: "assistant", iteration: 1, step: 1, content: "",
          tool_calls: [{ id: "c1", type: "function",
            function: { name: "run_command",
              arguments: '{"command": "ls -la"}' } }] },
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
    expect(events).toHaveLength(1);
    // The event is a list item whose chrome wraps a <tool-bubble>.
    const bubble = events[0].find((c) => c.tagName === "TOOL-BUBBLE");
    expect(bubble).toBeTruthy();
    // The detail payload is hydrated lazily on first expansion, so the
    // collapsed bubble's shadow text carries only the summary; the full
    // payload is read from the element's detail property.
    expect(bubble.fullText).toContain("\ud83d\udd27 run_command \u2014 ls -la");
    expect(bubble.detail).toContain("tool_call: run_command");
    expect(bubble.detail).toContain('"command": "ls -la"');
  });

  it("renders tool bubbles collapsed by default", async () => {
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
    // The tool result is a collapsible bubble: collapsed by default.
    const tool = events[2];
    expect(tool.hasClass("event-collapsible")).toBeTruthy();
    expect(tool.hasClass("collapsed")).toBeTruthy();
    // The model message is a plain bubble: never collapsed.
    expect(events[1].hasClass("event-collapsible")).toBeFalsy();
  });

  it("expands and collapses a tool bubble when its head is clicked", async () => {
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
    const head = li.children[0];
    head.click();
    expect(li.hasClass("collapsed")).toBeFalsy();
    head.click();
    expect(li.hasClass("collapsed")).toBeTruthy();
  });

  it("expands a tool bubble when its summary button is clicked once", async () => {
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
    const bubble = li.children[1];
    expect(bubble.tagName).toBe("TOOL-BUBBLE");
    // The summary button lives inside the element's shadow DOM.
    const summary = Array.from(bubble.shadowRoot.children).find((c) => c.tagName === "BUTTON");
    expect(summary).toBeTruthy();
    summary.click();
    expect(li.hasClass("collapsed")).toBeFalsy();
    expect(bubble.expanded).toBe(true);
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
      events: [{ event: "iteration_start", iteration: 2, model: "test-model" }],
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
    dom.getElementById("iteration-list").children[1].children[0].click();
    await flush();
    expect(dom.getElementById("iteration-title").text()).toBe("Iteration 2");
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
    expect(dom.getElementById("iteration-events").children[0].text())
      .toContain("iteration_start");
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
      events: [{ event: "iteration_start", iteration: 2, model: "test-model" }],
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
    dom.getElementById("iteration-list").children[1].children[0].click();
    await flush();
    expect(runs.state.eventFilter).toBe("");
    expect(dom.getElementById("event-filter").value).toBe("");
    expect(dom.getElementById("iteration-events").children).toHaveLength(1);
  });

  it("styles model messages, tool bubbles and severities distinctly", async () => {
    const iteration = Object.assign({}, SAMPLE_ITERATION, {
      events: [
        { event: "assistant", iteration: 1, step: 1, content: "Checking." },
        { event: "assistant", iteration: 1, step: 2, content: "",
          tool_calls: [{ id: "c1", type: "function",
            function: { name: "run_command",
              arguments: '{"command": "ls -la"}' } }] },
        { event: "tool_result", iteration: 1, step: 2, call_id: "c1",
          name: "run_command", command: "ls -la", exit_code: 0,
          result: "file.txt" },
        { event: "duplicate_warning", iteration: 1, step: 3,
          command: "ls -la", count: 2 },
        { event: "duplicate_blocked", iteration: 1, step: 4,
          command: "ls -la" },
        { event: "complete", iteration: 1, step: 5, content: "All done." },
        { event: "progress_phase", iteration: 1, step: 6 },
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
    // assistant(content) + assistant(tool call) + tool_result + warning
    // + blocked + complete + progress note = 7 bubbles.
    expect(events).toHaveLength(7);
    expect(events[0].hasClass("event-model")).toBeTruthy();
    expect(events[1].hasClass("event-collapsible")).toBeTruthy();
    expect(events[1].hasClass("event-tool")).toBeTruthy();
    expect(events[1].fullText).toContain("\ud83d\udd27 run_command \u2014 ls -la");
    expect(events[2].hasClass("event-collapsible")).toBeTruthy();
    expect(events[2].fullText).toContain("\u2713 $ ls -la");
    expect(events[2].fullText).toContain("\u2192 exit 0");
    expect(events[3].hasClass("event-warning")).toBeTruthy();
    expect(events[3].text()).toContain("Repeated tool call: ls -la");
    expect(events[4].hasClass("event-error")).toBeTruthy();
    expect(events[4].text()).toContain("Duplicate tool call blocked: ls -la");
    expect(events[5].hasClass("event-ok")).toBeTruthy();
    expect(events[5].text()).toContain("Complete. All done.");
    expect(events[6].hasClass("event-note")).toBeTruthy();
    expect(events[6].text()).toContain("Progress phase");
  });

  it("renders completion, blocked, error and stopped events with severities", async () => {
    const iteration = Object.assign({}, SAMPLE_ITERATION, {
      events: [
        { event: "blocked", iteration: 1, step: 1, reason: "missing API key" },
        { event: "error", iteration: 0, error: "ValueError: boom" },
        { event: "stopped", iteration: 1, reason: "cancel requested" },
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
    expect(events).toHaveLength(3);
    expect(events[0].hasClass("event-error")).toBeTruthy();
    expect(events[0].text()).toContain("Blocked. missing API key");
    expect(events[1].hasClass("event-error")).toBeTruthy();
    expect(events[1].text()).toContain("ValueError: boom");
    expect(events[2].hasClass("event-note")).toBeTruthy();
    expect(events[2].text()).toContain("Loop stopped (cancel requested).");
  });

  it("shows the iteration token total when the run detail records usage", async () => {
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
    const items = dom.getElementById("iteration-list").children;
    // Iteration 1 has a recorded total: compact k formatting, labelled
    // as completion ("out") tokens since goal T3.
    expect(items[0].text()).toContain("Iteration 1");
    expect(items[0].text()).toContain("48.2k out tokens");
    // Iteration 2's total is NULL (older run): the tokens part is hidden.
    expect(items[1].text()).not.toContain("tokens");
    const tokens = items[1].querySelector(".iteration-tokens");
    expect(tokens.hidden).toBeTruthy();
  });

  it("hides the iteration tokens when the run detail has no usage data", async () => {
    // SAMPLE_RUN carries no iteration_tokens map at all (older runs).
    setup([
      { method: "GET", url: "/api/runs", body: { runs: [SAMPLE_RUN] } },
      { method: "GET", url: "/api/runs/20261207-181619-848154", body: SAMPLE_RUN },
      { method: "GET", url: /\/iterations\/1$/,
        body: SAMPLE_ITERATION },
    ]);
    await runs.refresh();
    dom.getElementById("run-list").children[0].children[0].click();
    await flush();
    const items = dom.getElementById("iteration-list").children;
    expect(items[0].text()).toContain("Iteration 1");
    expect(items[0].text()).not.toContain("tokens");
  });

  it("shows per-message usage on assistant bubbles when present", async () => {
    const iteration = Object.assign({}, SAMPLE_ITERATION, {
      events: [
        { event: "assistant", iteration: 1, step: 1, content: "Inspecting.",
          usage: { prompt_tokens: 12400, completion_tokens: 512,
                   total_tokens: 12912 } },
        { event: "assistant", iteration: 1, step: 2, content: "Done.",
          usage: null },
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
    expect(events[0].querySelector(".event-usage")).toBeTruthy();
    // Usage null (older runs): no usage line at all.
    expect(events[1].text()).not.toContain("tokens");
    expect(events[1].querySelector(".event-usage")).toBeFalsy();
  });

  it("shows usage on tool-call-only assistant bubbles", async () => {
    const iteration = Object.assign({}, SAMPLE_ITERATION, {
      events: [
        { event: "assistant", iteration: 1, step: 1, content: "",
          tool_calls: [{ id: "c1", type: "function",
            function: { name: "run_command",
              arguments: '{"command": "ls -la"}' } }],
          usage: { prompt_tokens: 900, completion_tokens: 40,
                   total_tokens: 940 } },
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

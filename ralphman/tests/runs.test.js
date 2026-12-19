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
    { seq: null, iteration: 1, kind: "iteration_start", step: null,
      payload: { model: "test-model", shell: "Git Bash" }, created: null },
    { seq: null, iteration: 1, kind: "model_message", step: 1,
      payload: { content: "Let me inspect the workspace." }, created: null },
    { seq: null, iteration: 1, kind: "tool_result", step: 1,
      payload: { name: "run_command", command: "ls -la", exit_code: 0,
        result: "exit_code: 0\noutput: file.txt" },
      created: null },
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
      iterationRail: dom.getElementById("iteration-rail"),
      iterationEvents: dom.getElementById("iteration-events"),
      eventFilter: dom.getElementById("event-filter"),
      eventFilterCount: dom.getElementById("event-filter-count"),
      systemPrompt: dom.getElementById("system-prompt"),
    };
    runs = ctx.createRunsModule({ api: ctx.api, el });
    runs.wire();
  }

  afterEach(() => { if (fetchMock) fetchMock.restore(); });

  // The rendered run rows, skipping the transient infinite-scroll
  // sentinel (class "run-sentinel") that runs.js shows at the bottom of
  // the list while an older chunk is loading.
  function runRows() {
    return [...dom.getElementById("run-list").children]
      .filter((li) => !li.hasClass("run-sentinel"));
  }

  // Fires a scroll event on the run list and lets the rAF-throttled
  // handler and the chunk append run (the vm context's
  // requestAnimationFrame is a setTimeout stand-in, so a real timer tick
  // must elapse per frame).
  async function scrollRunList() {
    dom.getElementById("run-list").dispatchEvent({ type: "scroll" });
    await new Promise((resolve) => setTimeout(resolve, 0));
  }

  // A catalogue of `count` runs, newest first (the API's order).
  function runCatalogue(count) {
    const runs = [];
    for (let i = count - 1; i >= 0; i--) {
      runs.push({
        id: "20261207-" + String(180000 + i).padStart(6, "0") + "-000000",
        iterations: [1],
        modified: i,
      });
    }
    return runs;
  }

  it("lists runs newest first with iteration counts", async () => {
    setup([{
      method: "GET", url: "/api/runs",
      body: { runs: [
        { id: "20261207-190000-000000", iterations: [1, 2, 3], modified: 2 },
        { id: "20261207-180000-000000", iterations: [1], modified: 1 },
      ] },
    }]);
    await runs.refresh();
    const items = runRows();
    expect(items).toHaveLength(2);
    expect(items[0].text()).toContain("2026-12-07 19:00:00");
    expect(items[0].text()).toContain("3 iterations");
    expect(items[1].text()).toContain("1 iteration");
  });

  it("shows the run_id suffix for run-suffixed folders", async () => {
    // Exported folders carry the run identity after the "--"
    // separator (mirrors the exporter's RUN_FOLDER_SEPARATOR).
    setup([{
      method: "GET", url: "/api/runs",
      body: { runs: [{
        id: "20261207-180000-000000--abc123def456", iterations: [1],
        modified: 1,
      }] },
      },
      { method: "GET", url: "/api/runs/20261207-180000-000000--abc123def456",
        body: { id: "20261207-180000-000000--abc123def456",
                config: {}, iterations: [1] } },
      { method: "GET",
        url: /\/api\/runs\/20261207-180000-000000--abc123def456\/iterations\/1$/,
        body: { id: "20261207-180000-000000--abc123def456", iteration: 1,
                events: [], system_prompt: "" } },
    ]);
    await runs.refresh();
    const li = runRows()[0];
    // The list item shows the formatted timestamp AND the run id.
    expect(li.text()).toContain("2026-12-07 18:00:00");
    const suffix = li.querySelector(".run-suffix");
    expect(suffix).toBeTruthy();
    expect(suffix.textContent).toBe("abc123def456");
    // Opening the run: the header carries the run id after the
    // formatted timestamp.
    li.children[0].click();
    await flush();
    const title = dom.getElementById("run-title").text();
    expect(title).toContain("2026-12-07 18:00:00");
    expect(title).toContain("abc123def456");
  });

  it("renders a legacy folder (no run_id suffix) without one", async () => {
    // Legacy exports predate run identity: the bare-timestamp folder
    // renders with an empty suffix span and a plain header — no crash,
    // no placeholder text that looks like data.
    setup([{
      method: "GET", url: "/api/runs",
      body: { runs: [{ id: "20261207-180000-000000", iterations: [1],
                       modified: 1 }] },
      },
      { method: "GET", url: "/api/runs/20261207-180000-000000",
        body: { id: "20261207-180000-000000", config: {},
                iterations: [1] } },
      { method: "GET", url: /\/api\/runs\/20261207-180000-000000\/iterations\/1$/,
        body: { id: "20261207-180000-000000", iteration: 1,
                events: [], system_prompt: "" } },
    ]);
    await runs.refresh();
    const li = runRows()[0];
    const suffix = li.querySelector(".run-suffix");
    expect(suffix).toBeTruthy();
    expect(suffix.textContent).toBe("");
    li.children[0].click();
    await flush();
    const title = dom.getElementById("run-title").text();
    expect(title).toBe("Run 2026-12-07 18:00:00");
  });

  it("renders each run as a keyboard-focusable button inside its li", async () => {
    setup([{
      method: "GET", url: "/api/runs",
      body: { runs: [{ id: "20261207-180000-000000", iterations: [1], modified: 1 }] },
    }]);
    await runs.refresh();
    const li = runRows()[0];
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
    const button = runRows()[0].children[0];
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
    runRows()[0].children[0].click();
    await flush();
    expect(runRows()[0].hasClass("selected")).toBeTruthy();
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
    const before = [...runRows()];
    // A second refresh with the same catalogue: the keyed render must
    // reuse the existing li nodes (identity preserved), not rebuild them.
    await runs.refresh();
    const after = [...runRows()];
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
    const [newest, oldest] = runRows();
    // Removing the newest run: its li is dropped, the older one survives.
    // (The list route is re-armed with the post-delete catalogue; the
    // module's refresh() re-renders from the fetched data.)
    setup([{
      method: "GET", url: "/api/runs",
      body: { runs: [{ id: "20261207-180000-000000", iterations: [1], modified: 1 }] },
    }]);
    await runs.refresh();
    let items = runRows();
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
    items = runRows();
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
    const before = [...dom.getElementById("iteration-rail").children];
    expect(before).toHaveLength(2);
    // Re-rendering the same rail: the keyed render must reuse the
    // existing pill nodes (identity preserved), not rebuild them.
    // (The re-render is driven through the module's own render path
    // with the same data.)
    runs.openRun(SAMPLE_RUN.id);
    await flush();
    const after = [...dom.getElementById("iteration-rail").children];
    expect(after).toHaveLength(2);
    expect(after[0]).toBe(before[0]);
    expect(after[1]).toBe(before[1]);
  });

  it("adding and removing iterations reconciles the rail by number", async () => {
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
    const [first, second] = dom.getElementById("iteration-rail").children;
    // Removing iteration 2: its pill is dropped, iteration 1's pill survives.
    await runs.openRun(SAMPLE_RUN.id);
    await flush();
    let items = dom.getElementById("iteration-rail").children;
    expect(items).toHaveLength(1);
    expect(items[0]).toBe(first);
    // Adding iteration 3: the new pill is appended, the existing one is kept.
    await runs.openRun(SAMPLE_RUN.id);
    await flush();
    items = dom.getElementById("iteration-rail").children;
    expect(items).toHaveLength(3);
    expect(items[0]).toBe(first);
    expect(items[2].dataset.iteration).toBe("3");
    expect(second).toBeTruthy();
  });

  it("selecting a run preserves the run list's scroll position", async () => {
    setup([
      { method: "GET", url: "/api/runs", body: { runs: [
        { id: "20261207-181619-848154", config: {}, iterations: [1] },
        { id: "20261207-181000-000000", config: {}, iterations: [1] },
        { id: "20261207-180000-000000", config: {}, iterations: [1] },
      ] } },
      { method: "GET", url: /\/api\/runs\/[^/]+$/, body: () => SAMPLE_RUN },
      { method: "GET", url: /\/iterations\/1$/, body: SAMPLE_ITERATION },
    ]);
    await runs.refresh();
    const list = dom.getElementById("run-list");
    // A scrolled list, like a browser mid-scroll through many runs.
    // Each row is 40px; the fake DOM grew scrollHeight by _childHeight
    // per append at render time, so with _childHeight unset then, set
    // it now and recompute scrollHeight to match a real browser.
    // _clampScroll models the real browser's detach-time clamping: if
    // the reconcile detaches the rows, the shrunken content collapses
    // and scrollTop resets to 0 mid-render.
    list._childHeight = 40;
    list.scrollHeight = 3 * 40;
    list.clientHeight = 80;
    list._clampScroll = true;
    list.scrollTop = 120;
    await runs.openRun("20261207-180000-000000");
    // The keyed reconcile must not detach the surviving rows: detaching
    // them collapses the container's scrollable content and a real
    // browser clamps scrollTop to 0 mid-reconcile.
    expect(list.scrollTop).toBe(120);
    expect(runRows()).toHaveLength(3);
  });

  it("shows an empty state when there are no runs", async () => {
    setup([{ method: "GET", url: "/api/runs", body: { runs: [] } }]);
    await runs.refresh();
    expect(dom.getElementById("run-list").children[0].text())
      .toContain("No runs found");
  });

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

  // -- live SSE: subscribe-when-screen-open ----------------------------------

  // A fake EventSource that records instances and lets tests fire events
  // on them, mirroring the browser API's surface used by events.js (the
  // pattern from health-view.test.js). Installed per-test before any
  // stream is created.
  function installFakeEventSource() {
    const sources = [];
    ctx.EventSource = class FakeEventSource {
      constructor(url) {
        this.url = url;
        this.listeners = {};
        this.closed = false;
        sources.push(this);
      }
      addEventListener(type, handler) {
        (this.listeners[type] = this.listeners[type] || []).push(handler);
      }
      close() { this.closed = true; }
      fire(type, payload) {
        const event = { data: JSON.stringify(payload) };
        for (const fn of (this.listeners[type] || []).slice()) fn(event);
      }
    };
    return sources;
  }

  // A setup variant with a fake EventSource and the event stream, so the
  // module gets its ``stream`` dep and the channel attaches for real.
  function setupLive(routes) {
    fetchMock = installFetch(routes || []);
    const sources = installFakeEventSource();
    const stream = ctx.createEventStream({ api: ctx.api });
    runs = ctx.createRunsModule({ api: ctx.api, stream });
    runs.wire();
    return { sources, stream };
  }

  it("the registration has no polling interval and carries the lifecycle hooks", () => {
    setup();
    const entry = ctx.getViewRegistry().find((e) => e.name === "logs");
    expect(entry).toBeTruthy();
    expect(entry.meta.viewId).toBe("logs-view");
    // Live contract: the runs_updated signal replaces the 10s poll,
    // and the registration carries the subscribe-when-open hooks.
    expect(entry.meta.intervals).toBeUndefined();
    expect(typeof entry.meta.refresh).toBe("function");
    expect(typeof entry.meta.onShow).toBe("function");
    expect(typeof entry.meta.onLeave).toBe("function");
  });

  it("onShow attaches the runs channel stream; a second show is a no-op", () => {
    setup();
    const { sources } = setupLive([{ method: "GET", url: "/api/runs",
      body: { runs: [] } }]);
    const entry = ctx.getViewRegistry().find((e) => e.name === "logs");
    entry.meta.onShow(runs);
    entry.meta.onShow(runs);
    expect(sources).toHaveLength(1);
    expect(sources[0].url).toContain("channel=runs");
  });

  it("onLeave closes the runs channel stream per-key", () => {
    setup();
    const { sources, stream } = setupLive([]);
    const entry = ctx.getViewRegistry().find((e) => e.name === "logs");
    entry.meta.onShow(runs);
    const source = sources[0];
    // Leave drops the stream; a later show opens a fresh one.
    entry.meta.onLeave(runs);
    expect(source.closed).toBeTruthy();
    expect(stream.state.streams.has("channel:runs")).toBeFalsy();
  });

  // One timer tick: the vm context's requestAnimationFrame is a
  // setTimeout stand-in, so each rAF callback needs one real tick.
  function tick() {
    return new Promise((resolve) => setTimeout(resolve, 0));
  }

  it("the initial render is capped at the window size, newest first", async () => {
    setup([{ method: "GET", url: "/api/runs",
      body: { runs: runCatalogue(150) } }]);
    await runs.refresh();
    // Only the newest RUNS_WINDOW_SIZE (100) rows render initially; the
    // older 50 wait for a scroll-down trigger.
    expect(runRows()).toHaveLength(100);
    // Newest at the top: index 0 of the API's newest-first catalogue.
    expect(runRows()[0].dataset.runId).toBe("20261207-180149-000000");
    expect(runRows()[99].dataset.runId).toBe("20261207-180050-000000");
    expect(runs.state.renderedStart).toBe(0);
    expect(runs.state.renderedCount).toBe(100);
  });

  it("scrolling near the bottom appends the older chunk with a loading indicator", async () => {
    setup([{ method: "GET", url: "/api/runs",
      body: { runs: runCatalogue(150) } }]);
    await runs.refresh();
    const list = dom.getElementById("run-list");
    // Simulate a scrollable list: each row is 40px tall, 100px viewport.
    list._childHeight = 40;
    list.clientHeight = 100;
    list.scrollHeight = 100 * 40;
    // Scrolled deep down, inside the 600px append margin of the loaded
    // window's bottom (4000 - 3400 - 100 = 500 <= 600).
    list.scrollTop = 3400;
    const scrollTopBefore = list.scrollTop;

    // Frame 1: the scroll handler arms the trigger — the sentinel row
    // appears at the bottom while the chunk load is "in flight".
    list.dispatchEvent({ type: "scroll" });
    await tick();
    expect(list.querySelectorAll("li.run-sentinel")).toHaveLength(1);
    expect(runRows()).toHaveLength(100);

    // Frame 2: the remaining 50 older rows are appended after the last
    // rendered row; history is exhausted, so the sentinel is gone.
    await tick();
    expect(list.querySelectorAll("li.run-sentinel")).toHaveLength(0);
    expect(runRows()).toHaveLength(150);
    // Still newest-first: the appended chunk extends the OLDER end.
    expect(runRows()[0].dataset.runId).toBe("20261207-180149-000000");
    expect(runRows()[149].dataset.runId).toBe("20261207-180000-000000");
    expect(runs.state.renderedCount).toBe(150);
    // Appending grows content BELOW the viewport, so the scroll offset
    // is untouched — the user's view does not move.
    expect(list.scrollTop).toBe(scrollTopBefore);

    // The trigger is disarmed once history is exhausted: a further
    // scroll renders nothing new.
    list.dispatchEvent({ type: "scroll" });
    await tick();
    await tick();
    expect(runRows()).toHaveLength(150);
  });

  it("scrolling near the top of the loaded window does not append", async () => {
    setup([{ method: "GET", url: "/api/runs",
      body: { runs: runCatalogue(150) } }]);
    await runs.refresh();
    const list = dom.getElementById("run-list");
    list._childHeight = 40;
    list.clientHeight = 100;
    list.scrollHeight = 100 * 40;
    // At the top: far outside the append margin at the BOTTOM.
    list.scrollTop = 0;
    list.dispatchEvent({ type: "scroll" });
    await tick();
    await tick();
    expect(runRows()).toHaveLength(100);
    expect(list.querySelectorAll("li.run-sentinel")).toHaveLength(0);
  });

  it("a live refetch preserves the run list's scroll offset and selection", async () => {
    // A new run's export fires runs_updated; a refetch must not move the
    // user's viewport or drop the selection. Three 40px rows in an 80px
    // viewport, scrolled to the oldest row (offset 120, clamped max 40);
    // the refetch prepends a new newest-first run, shifting content down
    // by one row height.
    let listCalls = 0;
    setup();
    const { sources } = setupLive([
      { method: "GET", url: "/api/runs", body: () => listCalls++ === 0
        ? { runs: [
            { id: "20261207-181619-848154", iterations: [1], modified: 2 },
            { id: "20261207-181000-000000", iterations: [1], modified: 1 },
            { id: "20261207-180000-000000", iterations: [1], modified: 1 },
          ] }
        // The refetch sees the freshly exported catalogue: a new run
        // prepended (newest-first sort).
        : { runs: [
            { id: "20261207-190000-000000", iterations: [1], modified: 3 },
            { id: "20261207-181619-848154", iterations: [1], modified: 2 },
            { id: "20261207-181000-000000", iterations: [1], modified: 1 },
            { id: "20261207-180000-000000", iterations: [1], modified: 1 },
          ] } },
      { method: "GET", url: /\/api\/runs\/[^/]+$/, body: () => SAMPLE_RUN },
      { method: "GET", url: /\/iterations\/1$/, body: SAMPLE_ITERATION },
    ]);
    const entry = ctx.getViewRegistry().find((e) => e.name === "logs");
    entry.meta.onShow(runs);
    await flush();
    const list = dom.getElementById("run-list");
    list._childHeight = 40;
    list.scrollHeight = 3 * 40;
    list.clientHeight = 80;
    list._clampScroll = true;
    list.scrollTop = 120;
    // Select the oldest run so the selection has to survive the refetch.
    await runs.openRun("20261207-180000-000000");
    expect(runs.state.selectedRun).toBe("20261207-180000-000000");
    // A new run is exported while the user reads the list.
    sources[0].fire("runs_updated", { runId: "20261207-190000-000000" });
    await flush();
    // The viewport did not move: the new run arrives newest-first ABOVE
    // the rendered window, so the windowed refetch leaves the DOM (and
    // the offset) untouched — the window keeps the rows the user is
    // reading instead of re-rendering the whole window.
    expect(list.scrollTop).toBe(120);
    // The selection survived the refetch.
    expect(runs.state.selectedRun).toBe("20261207-180000-000000");
    // The window did not change: the same three rows, still newest
    // first, with the surviving rows keeping their node identity
    // (keyed reconcile).
    expect(runRows()).toHaveLength(3);
    expect(runRows()[0].dataset.runId).toBe("20261207-181619-848154");
    expect(runRows()[0].hasClass("selected")).toBeFalsy();
    expect(runRows()[2].hasClass("selected")).toBeTruthy();
  });

  it("the manual Refresh button keeps its existing scroll behavior", async () => {
    // User-initiated refreshes go through the plain (non-preserving)
    // path. The keyed reconcile never detaches surviving rows, so the
    // offset stays where the user left it — the pre-live behavior, kept
    // intact (no regression from the live-preserving path).
    setup();
    const { sources } = setupLive([{ method: "GET", url: "/api/runs",
      body: { runs: [
        { id: "20261207-181619-848154", iterations: [1], modified: 2 },
        { id: "20261207-180000-000000", iterations: [1], modified: 1 },
      ] } }]);
    await runs.refresh();
    const list = dom.getElementById("run-list");
    list._childHeight = 40;
    list.scrollHeight = 2 * 40;
    list.clientHeight = 40;
    list.scrollTop = 40;
    dom.getElementById("btn-refresh-runs").click();
    await flush();
    // The behavior changed with the windowed list: a manual Refresh is
    // user-initiated, so it RESETS the window to the newest runs and
    // rebuilds the rows. The same two rows still render (the keyed
    // reconcile survives the reset within one render pass) and the
    // offset is left untouched — the pre-live behavior, kept intact
    // (no regression from the live-preserving path).
    expect(list.scrollTop).toBe(40);
    expect(runRows()).toHaveLength(2);
    expect(runRows()[0].dataset.runId).toBe("20261207-181619-848154");
  });

  it("a runs_updated signal triggers a refetch of the runs list", async () => {
    setup();
    const { sources } = setupLive([{ method: "GET", url: "/api/runs",
      body: { runs: [
        { id: "20261207-180000-000000", iterations: [1], modified: 1 },
      ] } }]);
    const entry = ctx.getViewRegistry().find((e) => e.name === "logs");
    entry.meta.onShow(runs);
    await flush();
    expect(fetchMock.calls.filter((c) => c.url === "/api/runs")).toHaveLength(1);
    sources[0].fire("runs_updated", { runId: null, lastSeq: 2 });
    await flush();
    expect(fetchMock.calls.filter((c) => c.url === "/api/runs")).toHaveLength(2);
  });
});

run();

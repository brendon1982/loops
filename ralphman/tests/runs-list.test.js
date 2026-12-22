"use strict";

// Tests for the runs (logs panel) list screen: run row rendering
// (newest-first order, the two-line item layout, iteration counts, run_id
// suffix, legacy folders), run-list interaction and reconciliation
// (selection, open on activate, id-based reconcile, iteration-rail
// reconcile), and the empty state.
// Live SSE, infinite scroll, and scroll preservation live in
// runs-list-live.test.js.
// scroll, scroll preservation across refetch and refresh, and the
// runs_updated signal).
//
// Split from the former monolithic runs.test.js by surface area; shared
// boot/fixtures live in runs-test-helpers.js. Every test moved verbatim.

const { describe, it, expect, afterEach, flush, run } = require("./harness.js");
const helpers = require("./runs-test-helpers.js");
const { SAMPLE_RUN, SAMPLE_ITERATION, runRows } = helpers;

describe("Logs panel (loop history): run list", () => {
  // Per-boot handles; the local setup()/setupLive() wrappers capture
  // them so the test bodies keep the exact names from the monolith.
  let ctx, dom, fetchMock, runs;
  afterEach(helpers.afterEachHook);

  function capture(handles) {
    ({ ctx, dom, fetchMock, runs } = handles);
  }

  function setup(routes) {
    capture(helpers.setup(routes));
  }

  // One timer tick: the vm context's requestAnimationFrame is a
  // setTimeout stand-in, so each rAF callback needs one real tick.
  function tick() {
    return new Promise((resolve) => setTimeout(resolve, 0));
  }

it("stacks the timestamp and the subtext as two lines in the item", async () => {
  setup([{
    method: "GET", url: "/api/runs",
    body: { runs: [{
      id: "20261207-180000-000000--abc123def456", iterations: [1, 2, 3],
      modified: 1,
    }] },
  }]);
  await runs.refresh();
  const li = runRows()[0];
  const button = li.children[0];
  // The two-line layout (the chat-list pattern): the item button holds
  // a single shared two-line stack (lists.css .item-stack) — line 1 is
  // the formatted timestamp, line 2 the muted subtext line.
  const stack = button.find((c) => c.hasClass("item-stack"));
  expect(stack).toBeTruthy();
  const name = stack.find((c) => c.hasClass("run-name"));
  const subtext = stack.find((c) => c.hasClass("item-subtext"));
  expect(name).toBeTruthy();
  expect(subtext).toBeTruthy();
  // Line 1 first, line 2 second (the two-line order).
  expect(stack.children[0]).toBe(name);
  expect(stack.children[1]).toBe(subtext);
  // Line 1: the formatted timestamp alone — no crowding on one row.
  expect(name.textContent).toBe("2026-12-07 18:00:00");
  // Line 2: the run ID and the iteration count, separated by " · ".
  expect(subtext.find((c) => c.hasClass("run-suffix")))
    .toBeTruthy();
  expect(subtext.find((c) => c.hasClass("meta")))
    .toBeTruthy();
  expect(subtext.textContent).toBe("abc123def456 \u00b7 3 iterations");
  // The button is the li's only child; the stack is the button's.
  expect(li.children).toHaveLength(1);
  expect(button.children).toHaveLength(1);
});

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
  // Line 2 carries only the iteration count: the separator is hidden
  // (textContent still includes hidden children, like a real DOM), so
  // the visible children are checked individually.
  const subtext = li.querySelector(".item-subtext");
  expect(subtext).toBeTruthy();
  const sep = Array.from(subtext.children)
    .find((c) => !c.hasClass("run-suffix") && !c.hasClass("meta"));
  expect(sep.hidden).toBe(true);
  expect(subtext.find((c) => c.hasClass("meta")).textContent)
    .toBe("1 iteration");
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

});

run();

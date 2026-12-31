"use strict";

// Tests for the runs (logs panel) live surface: the subscribe-when-open
// stream lifecycle, the capped infinite-scroll window with append-on-scroll,
// scroll preservation across refetch/refresh, and the runs_updated signal.
// Split from the former monolithic runs.test.js by surface area; shared
// boot/fixtures live in runs-test-helpers.js. Every test moved verbatim.

const { describe, it, expect, afterEach, flush, run } = require("./harness.js");
const helpers = require("./runs-test-helpers.js");
const { SAMPLE_ITERATION, runRows, runCatalogue } = helpers;

describe("Logs panel (loop history): live list behavior", () => {
  let ctx, dom, fetchMock, runs;
  afterEach(helpers.afterEachHook);

  function capture(handles) {
    ({ ctx, dom, fetchMock, runs } = handles);
  }

  function setup(routes) {
    capture(helpers.setup(routes));
  }

  function setupLive(routes) {
    const handles = helpers.setupLive(routes);
    capture(handles);
    return { sources: handles.sources, stream: handles.stream };
  }

  // One timer tick: the vm context's requestAnimationFrame is a
  // setTimeout stand-in, so each rAF callback needs one real tick.
  function tick() {
    return new Promise((resolve) => setTimeout(resolve, 0));
  }

// -- live SSE: subscribe-when-screen-open ----------------------------------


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

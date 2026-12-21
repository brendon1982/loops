"use strict";

// Logs panel: browse Ralph loop history from the .ralph folder.
// Each run folder contains config.json, iter-NN.system.txt and iter-NN.jsonl.
//
// The run list is a classic infinite-scroll list: the newest runs render
// first (newest at the TOP, the API's own order) and scrolling near the
// bottom of the loaded window appends the next older chunk — the shared
// lazy windowing (window-list.js, "append" mode), the same helper the
// chat transcript and the Events panels use. A transient inline
// "Loading older runs..." row marks the bottom of the list while a
// chunk is being appended.

// How many runs the initial render (and each appended chunk) covers.
const RUNS_WINDOW_SIZE = 100;
// How close to the bottom of the loaded window (px) the scroll position
// must get before the next older chunk is appended. Mirrors
// EVENTS_PREPEND_MARGIN_PX (events-view.js).
const RUNS_APPEND_MARGIN_PX = 600;
// A scroll-preserving refetch re-anchors at the top of the catalogue
// when the viewport sits this close to the top: runs that arrived above
// the user's window join the render then, instead of waiting for the
// next manual refresh.
const RUNS_NEAR_TOP_PX = 80;

function createRunsModule(deps) {
  const { api, stream } = deps;

  // The module resolves its own elements (see registry.js): no shared el
  // map from main.js.
  const el = {
    runList: byId("run-list"),
    runDetail: byId("run-detail"),
    runTitle: byId("run-title"),
    runConfig: byId("run-config"),
    iterationRail: byId("iteration-rail"),
    iterationEvents: byId("iteration-events"),
    eventFilter: byId("event-filter"),
    eventFilterCount: byId("event-filter-count"),
    systemPrompt: byId("system-prompt"),
  };

  const state = {
    // The full catalogue, newest first (the API's order), index 0 =
    // newest. The rendered window is the contiguous run
    // [state.renderedStart, state.renderedStart + state.renderedCount)
    // of this array, laid out newest-at-top.
    runs: [],
    renderedStart: 0,
    renderedCount: 0,
    selectedRun: null,
    selectedIteration: null,
    iterationData: null,
    eventFilter: "",
  };

  // -- windowed run list ---------------------------------------------------
  // The shared windowing logic (window-list.js, append mode) over the
  // run list: the scroll handler arms when the viewport nears the
  // bottom of the loaded window, and the next older chunk is appended
  // after the last rendered row. The transient loading indicator marks
  // the bottom of the list while a chunk load is in flight.
  const runWindow = createWindowListModule({
    container: el.runList,
    state,
    // window-list wants a raw node builder (chat/events contract);
    // buildRunItem returns the keyed-render record, so unwrap it.
    buildItem: (run) => buildRunItem(run).node,
    windowSize: RUNS_WINDOW_SIZE,
    appendMarginPx: RUNS_APPEND_MARGIN_PX,
    itemsKey: "runs",
    mode: "append",
    onLoadStart: showLoadingRow,
    onLoadEnd: hideLoadingRow,
  });

  // The transient "Loading older runs..." row (the list's sentinel):
  // shown when a chunk append starts, removed when it completes. Rows
  // appended by the chunk land after it and the row is removed at the
  // end of the same frame, so the final list order is plain rows.
  function showLoadingRow() {
    if (el.runList.querySelector("li.run-sentinel")) return;
    el.runList.appendChild(h("li", {
      class: "run-sentinel",
      text: "Loading older runs...",
    }));
  }

  function hideLoadingRow() {
    const row = el.runList.querySelector("li.run-sentinel");
    if (row && row.parentNode) row.parentNode.removeChild(row);
  }

  async function refresh(preserveScroll) {
    // Live refetches (a runs_updated signal) pass preserveScroll: the
    // user may be mid-read, and the refetch happens without user action,
    // so the viewport must not move.
    const savedTop = preserveScroll ? el.runList.scrollTop : 0;
    const savedCount = state.renderedCount;
    const savedStart = state.renderedStart;
    const savedFirstId = savedCount > 0
      ? (state.runs[savedStart] || {}).id || null
      : null;
    try {
      const data = await api.listRuns();
      state.runs = data.runs;
      if (preserveScroll && savedCount > 0) {
        // Scroll-preserving refetch (the live path): keep the user's
        // window anchored to the rows it already shows.
        //   - The anchor is the first (newest) rendered row. Runs that
        //     arrived above it (newest-first prepend) stay OUT of the
        //     render, so the DOM — and the viewport — do not move.
        //   - A viewport near the top re-anchors at index 0 instead, so
        //     fresh runs join the list immediately.
        //   - The anchor row itself was deleted: re-anchor at the top
        //     (the window slides to the newest rows; the viewport may
        //     shift, a rarer edge than a plain arrival).
        let start = savedFirstId
          ? state.runs.findIndex((r) => r.id === savedFirstId) : 0;
        if (start < 0 || savedTop <= RUNS_NEAR_TOP_PX) start = 0;
        state.renderedStart = start;
        // The window keeps its rendered LENGTH (the rows the user has
        // already paged through), re-anchored at `start`; deletions
        // outside the window shrink the catalogue, so clamp the end.
        state.renderedCount = Math.min(
          savedCount, state.runs.length - start);
        renderRunList();
      } else {
        // Plain refresh (onShow, the Refresh button, or a live refetch
        // before any window render): reset the window to the newest
        // RUNS_WINDOW_SIZE runs and rebuild the rows from scratch.
        state.renderedStart = 0;
        state.renderedCount = Math.min(state.runs.length, RUNS_WINDOW_SIZE);
        // No clear(): the keyed reconcile (renderList) reuses the rows
        // the new window still covers (node identity survives a plain
        // refresh) and drops the stale ones itself.
        renderRunList();
      }
    } catch (err) {
      clear(el.runList);
      renderRunListError(err.message);
    }
    runWindow.attach();
    if (preserveScroll) {
      // Absolute scroll-offset restoration. The anchored path above
      // leaves the content above the viewport untouched, so the same
      // offset shows exactly the same rows. The reset path can only
      // run before a window existed (a live refetch with nothing
      // rendered yet), where the pre-windowing discipline applies: the
      // list is newest-first, a new run prepends and shifts content
      // down; restoring savedTop keeps the viewport on the rows the
      // user was reading.
      el.runList.scrollTop = savedTop;
    }
  }

  // Keyed rendering (dom.js renderList) of the CURRENT window: the run
  // slice [renderedStart, renderedStart + renderedCount), newest first.
  // The reconcile is by run id, so a re-render (refresh, selecting a
  // run) updates the existing items in place instead of rebuilding
  // them — surviving nodes are never detached, which is what keeps a
  // scrolled list's scroll position stable across re-renders.
  function renderRunList() {
    if (state.runs.length === 0) {
      renderEmptyItem(el.runList, "empty", "No runs found in .ralph.");
      return;
    }
    const end = state.renderedStart + state.renderedCount;
    const rows = state.runs.slice(state.renderedStart, end);
    renderList(el.runList, rows, (run) => run.id,
      (run) => buildRunItem(run));
  }

  // One run list item: the item button with the formatted run id and the
  // iteration count. Built once per run id; later renders call `update`
  // to mutate the node in place.
  function buildRunItem(run) {
    // A real <button> inside the <li> keeps the item keyboard-focusable
    // and activatable with Enter/Space (native button behavior).
    const name = h("span", { class: "run-name" });
    const runSuffix = h("span", { class: "run-suffix" });
    const meta = h("span", { class: "meta" });
    const button = h("button", {
      type: "button",
      class: "item-button",
      on: { click: () => openRun(li.dataset.runId) },
    }, name, runSuffix, meta);
    // Stamp the keyed-render bookkeeping on the node: chunk-appended
    // rows bypass renderList, but a later re-render (refresh, selecting
    // a run) must still recognize them by key and reuse them.
    const li = h("li", { dataset: { runId: run.id } }, button);
    li._domKey = String(run.id);
    li._domUpdate = update;

    function update(next) {
      li.classList.toggle("selected", next.id === state.selectedRun);
      const parts = splitRunFolderName(next.id);
      name.textContent = formatRunId(parts.timestamp);
      runSuffix.textContent = parts.runId ? parts.runId : "";
      meta.textContent = next.iterations
        + (next.iterations === 1 ? " iteration" : " iterations");
    }

    update(run);
    li._domData = run;
    return { key: run.id, node: li, update };
  }

  function renderRunListError(message) {
    renderEmptyItem(el.runList, "empty error", message);
  }

  // Split an exported run folder name into its timestamp prefix and its
  // run_id suffix, joined by "--" (mirrors the exporter's
  // RUN_FOLDER_SEPARATOR in ralphman/log_exporter.py). Legacy folders
  // exported before run identity existed carry no suffix: runId is
  // then the empty string (omitted from the render, never a
  // placeholder). The suffix is the FIRST "--"-separated segment: the
  // timestamp prefix never contains "--", so the split is unambiguous.
  function splitRunFolderName(id) {
    const idx = id.indexOf("--");
    if (idx < 0) return { timestamp: id, runId: "" };
    return {
      timestamp: id.slice(0, idx),
      runId: id.slice(idx + 2).split("--")[0],
    };
  }

  function formatRunId(id) {
    // 20261207-181619-848154 -> 2026-12-07 18:16:19
    const m = /^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})/.exec(id);
    if (!m) return id;
    return m[1] + "-" + m[2] + "-" + m[3] + " " + m[4] + ":" + m[5] + ":" + m[6];
  }

  async function openRun(id) {
    state.selectedRun = id;
    state.selectedIteration = null;
    state.iterationData = null;
    setHidden(el.runDetail, false);
    // The header shows the formatted timestamp plus, when the folder
    // carries one, the run_id suffix (legacy folders render without it).
    const parts = splitRunFolderName(id);
    el.runTitle.textContent = "Run " + formatRunId(parts.timestamp)
      + (parts.runId ? " — " + parts.runId : "");
    // The rail is reconciled by iteration number in renderIterationRail
    // (dom.js renderList), so stale pills from a previously opened run
    // are removed there; no manual wipe needed.
    renderRunList();
    // Fetch → stale-check (the user may have selected another run while
    // the request was in flight) → apply, via dom.js loadGuarded. The
    // error path shows the message in the config pane, so it goes
    // through the onError callback instead of the fallback apply(null).
    const applied = await loadGuarded(
      () => api.getRun(id),
      (run) => {
        el.runConfig.textContent = JSON.stringify(run.config, null, 2);
        renderIterationRail(run.iterations);
        if (run.iterations.length > 0) {
          // Fire-and-forget: the apply callback is synchronous, so the
          // iteration fetch cannot be awaited from inside it. The stale
          // guard in openIteration covers a run switch mid-flight.
          openIteration(run.iterations[0]);
        }
      },
      () => state.selectedRun !== id,
      (err) => { el.runConfig.textContent = err.message; });
    return applied;
  }

  // Keyed rendering (dom.js renderList): the rail is reconciled by
  // iteration number, so a re-render updates the existing pills in
  // place instead of rebuilding them (same pattern as the board goal
  // dialog's iteration rail, slimmed to number-only labels).
  function renderIterationRail(iterations) {
    renderList(el.iterationRail, iterations, (it) => it,
      (it) => buildIterationPill(it));
    markSelectedIteration(state.selectedIteration);
  }

  // One rail pill: a real <button> labeled with just the iteration
  // number. The compact number-only label is a deliberate product
  // decision: the run data carries no per-iteration duration or step
  // counts, and token totals are not rendered on the pills.
  function buildIterationPill(it) {
    const pill = h("button", {
      type: "button",
      class: "rail-pill",
      text: String(it),
      on: { click: () => openIteration(Number(pill.dataset.iteration)) },
    });
    pill.dataset.iteration = String(it);

    function update(next) {
      pill.dataset.iteration = String(next);
      pill.textContent = String(next);
    }

    update(it);
    return { key: it, node: pill, update };
  }

  function markSelectedIteration(iteration) {
    for (const pill of el.iterationRail.children) {
      const selected = pill.dataset.iteration === String(iteration);
      pill.classList.toggle("selected", selected);
      pill.setAttribute("aria-pressed", selected ? "true" : "false");
    }
  }

  async function openIteration(iteration) {
    if (!state.selectedRun) return;
    state.selectedIteration = iteration;
    markSelectedIteration(iteration);
    setEventFilter("");
    // Fetch → stale-check (the user may have selected another run while
    // the request was in flight) → apply, via dom.js loadGuarded. The
    // error path shows the message in the events pane (and clears the
    // system prompt), so it goes through the onError callback instead of
    // the fallback apply(null). The guard checks the run only, not the
    // iteration: openIteration sets state.selectedIteration synchronously
    // before fetching, so an iteration-based guard would classify its own
    // in-flight request as stale. The run is captured before the await so
    // the guard compares against the run this request was made for.
    const runId = state.selectedRun;
    await loadGuarded(
      () => api.getRunIteration(runId, iteration),
      (data) => {
        state.iterationData = data;
        renderEvents(data.events);
        el.systemPrompt.textContent = data.system_prompt || "(no system prompt recorded)";
      },
      () => state.selectedRun !== runId,
      (err) => {
        el.iterationEvents.textContent = err.message;
        el.systemPrompt.textContent = "";
      });
  }

  // Case-insensitive "contains" search over the whole event record.
  function eventMatchesFilter(event, needle) {
    if (!needle) return true;
    return eventSearchText(event).includes(needle);
  }

  function eventSearchText(event) {
    // Search the formatted body plus the event metadata (kind, step, ...).
    const parts = [logEventBody(event)];
    if (event.kind) parts.push(String(event.kind));
    if (event.step !== undefined && event.step !== null) {
      parts.push("step " + event.step);
    }
    const payload = event.payload || {};
    if (payload.name) parts.push(String(payload.name));
    if (payload.command) parts.push(String(payload.command));
    if (payload.exit_code !== undefined && payload.exit_code !== null) {
      parts.push("exit " + payload.exit_code);
      parts.push("exit_code");
    }
    if (Array.isArray(payload.tool_calls)) {
      for (const call of payload.tool_calls) {
        if (call.name) parts.push(String(call.name));
        if (call.arguments) parts.push(String(call.arguments));
      }
    }
    return parts.join(String.fromCharCode(10)).toLowerCase();
  }

  function setEventFilter(value) {
    state.eventFilter = (value || "").trim().toLowerCase();
    if (el.eventFilter && el.eventFilter.value !== value) {
      el.eventFilter.value = value || "";
    }
    renderEvents(state.iterationData ? state.iterationData.events : []);
  }

  // -- event rendering ----------------------------------------------------
  // The Logs view delegates every canonical event to the shared
  // renderer (static/js/log-renderer.js), which also backs the goal
  // dialog — one node structure, one class
  // family, identical text for log-only kinds. The view keeps only the
  // list chrome (filtering, empty states, the filter count).

  function renderEvents(events) {
    clear(el.iterationEvents);
    if (!events || events.length === 0) {
      renderEmptyItem(el.iterationEvents, "empty", "No events recorded.");
      return;
    }
    const needle = state.eventFilter;
    let shown = 0;
    // One-cell group tracker shared across consecutive build calls: the
    // renderer wraps a row in a `log-event-group` wrapper when its step
    // key differs from the last WRAPPED row's key (tight spacing within
    // a step, clear boundary between steps). Filtered-out rows never
    // reach the renderer, so surviving rows of one step stay grouped
    // even when the list shows them interleaved with other steps.
    const groupCell = { value: undefined };
    for (const event of events) {
      if (!eventMatchesFilter(event, needle)) continue;
      const node = buildLogEventNode(event, { group: groupCell });
      if (!node) continue;
      shown++;
      el.iterationEvents.appendChild(node);
    }
    if (shown === 0) {
      renderEmptyItem(el.iterationEvents, "empty",
        "No events match \"" + needle + "\".");
    }
    updateEventFilterCount(events.length, shown);
  }

  function updateEventFilterCount(total, shown) {
    if (!el.eventFilterCount) return;
    if (!state.eventFilter) {
      el.eventFilterCount.textContent = "";
      return;
    }
    el.eventFilterCount.textContent = shown + " of " + total + " events";
  }

  function closeRun() {
    state.selectedRun = null;
    state.selectedIteration = null;
    setHidden(el.runDetail, true);
    renderRunList();
  }

  // Icon-only buttons: paint the icons once (the partial owns the
  // aria-label + title and leaves the content empty). The icons.js
  // markup is a trusted constant; the .icon guard keeps a re-wire
  // from duplicating an icon (the shared innerHTML button pattern).
  function paintButtonIcons() {
    const buttons = [
      [byId("btn-refresh-runs"), icon("arrow-path")],
      [byId("btn-close-run"), icon("x-mark")],
    ];
    for (const [button, markup] of buttons) {
      if (!button || button.querySelector(".icon")) continue;
      button.innerHTML = markup + button.innerHTML;
    }
  }

  function wire() {
    paintButtonIcons();
    byId("btn-refresh-runs").addEventListener("click", () => refresh(false));
    byId("btn-close-run").addEventListener("click", closeRun);
    if (el.eventFilter) {
      el.eventFilter.addEventListener("input", () => setEventFilter(el.eventFilter.value));
      el.eventFilter.addEventListener("keydown", (ev) => {
        if (ev.key === "Escape") setEventFilter("");
      });
    }
    // The log exporter publishes runs_updated on the "runs" channel
    // whenever it appends new events; the signal is a refetch trigger
    // only — the server is authoritative and the refetch reads the
    // freshly exported files. The refetch is scroll-preserving (a live
    // update must not move the user's viewport); the manual Refresh
    // button and the onShow refetch stay user-initiated and keep the
    // plain refresh. The subscription is permanent for the page's
    // lifetime; the stream itself is per-key closed on view leave
    // (see onLeave).
    if (stream) {
      stream.subscribe("runs_updated", () => refresh(true));
    }
  }

  // Subscribe-when-screen-open lifecycle (driven by the "logs"
  // registration's onShow / onLeave hooks): attach the runs channel
  // stream when the screen becomes visible, drop it per-key when the
  // user leaves. No reconnect refetch special-case: the view refetches
  // on show anyway, which covers a signal missed while the window was
  // hidden.
  function onShow() {
    if (stream) stream.attachChannel("runs");
  }

  function onLeave() {
    if (stream) stream.closeKey("channel:runs");
  }

  return {
    refresh, openRun, openIteration, closeRun, wire, onShow, onLeave,
    state, setEventFilter, eventMatchesFilter,
  };
}

// Registration (registry.js): the screen attaches the runs channel
// stream and refetches the list when shown (onShow, which also covers
// the boot load and a signal missed while the window was hidden) and
// drops the stream per-key when left (onLeave, invoked by main.js's
// nav hook). Live updates arrive as runs_updated signals (see wire()).
registerView("logs", createRunsModule, {
  viewId: "logs-view",
  refresh: (mod) => mod.refresh(),
  onShow: (mod) => { mod.onShow(); mod.refresh(); },
  onLeave: (mod) => mod.onLeave(),
});

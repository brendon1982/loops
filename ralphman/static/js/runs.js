"use strict";

// Logs panel: browse Ralph loop history from the .ralph folder.
// Each run folder contains config.json, iter-NN.system.txt and iter-NN.jsonl.

function createRunsModule(deps) {
  const { api } = deps;

  // The module resolves its own elements (see registry.js): no shared el
  // map from main.js.
  const el = {
    runList: byId("run-list"),
    runDetail: byId("run-detail"),
    runTitle: byId("run-title"),
    runConfig: byId("run-config"),
    iterationList: byId("iteration-list"),
    iterationDetail: byId("iteration-detail"),
    iterationTitle: byId("iteration-title"),
    iterationEvents: byId("iteration-events"),
    eventFilter: byId("event-filter"),
    eventFilterCount: byId("event-filter-count"),
    systemPrompt: byId("system-prompt"),
  };

  const state = {
    runs: [],
    selectedRun: null,
    selectedIteration: null,
    iterationData: null,
    iterationTokens: {},
    eventFilter: "",
  };

  async function refresh() {
    try {
      const data = await api.listRuns();
      state.runs = data.runs;
      renderRunList();
    } catch (err) {
      renderRunListError(err.message);
    }
  }

  // Keyed rendering (dom.js renderList): the run list is reconciled by
  // run id, so a re-render (refresh, selecting a run) updates the
  // existing items in place instead of rebuilding them.
  function renderRunList() {
    if (state.runs.length === 0) {
      renderEmptyItem(el.runList, "empty", "No runs found in .ralph.");
      return;
    }
    renderList(el.runList, state.runs, (run) => run.id,
      (run) => buildRunItem(run));
  }

  // One run list item: the item button with the formatted run id and the
  // iteration count. Built once per run id; later renders call `update`
  // to mutate the node in place.
  function buildRunItem(run) {
    // A real <button> inside the <li> keeps the item keyboard-focusable
    // and activatable with Enter/Space (native button behavior).
    const name = h("span", { class: "run-name" });
    const meta = h("span", { class: "meta" });
    const button = h("button", {
      type: "button",
      class: "item-button",
      on: { click: () => openRun(li.dataset.runId) },
    }, name, meta);
    const li = h("li", { dataset: { runId: run.id } }, button);

    function update(next) {
      li.classList.toggle("selected", next.id === state.selectedRun);
      name.textContent = formatRunId(next.id);
      meta.textContent = next.iterations
        + (next.iterations === 1 ? " iteration" : " iterations");
    }

    update(run);
    return { key: run.id, node: li, update };
  }

  function renderRunListError(message) {
    renderEmptyItem(el.runList, "empty error", message);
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
    state.iterationTokens = {};
    setHidden(el.runDetail, false);
    el.runTitle.textContent = "Run " + formatRunId(id);
    // The iteration list is reconciled by iteration number in
    // renderIterationList (dom.js renderList), so stale items from a
    // previously opened run are removed there; no manual wipe needed.
    setHidden(el.iterationDetail, true);
    renderRunList();
    // Fetch → stale-check (the user may have selected another run while
    // the request was in flight) → apply, via dom.js loadGuarded. The
    // error path shows the message in the config pane, so it goes
    // through the onError callback instead of the fallback apply(null).
    const applied = await loadGuarded(
      () => api.getRun(id),
      (run) => {
        el.runConfig.textContent = JSON.stringify(run.config, null, 2);
        // Per-iteration token totals: the run detail carries an
        // optional iteration_tokens map (number -> summed completion
        // tokens, or null for runs recorded before usage existed). Kept
        // in state so the iteration list items can render it.
        state.iterationTokens = run.iteration_tokens || {};
        renderIterationList(run.iterations);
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

  // Keyed rendering (dom.js renderList): the iteration list is
  // reconciled by iteration number, so a re-render updates the existing
  // items in place instead of rebuilding them.
  function renderIterationList(iterations) {
    renderList(el.iterationList, iterations, (it) => it,
      (it) => buildIterationItem(it));
  }

  // One iteration list item. Built once per iteration number; later
  // renders call `update` to mutate the node in place. The label carries
  // the iteration's summed completion tokens when the run detail
  // recorded usage (completion-only); the tokens
  // part is hidden for NULL/absent values (older runs).
  function buildIterationItem(it) {
    // A real <button> inside the <li> keeps the item keyboard-focusable
    // and activatable with Enter/Space (native button behavior).
    const name = h("span", { class: "iteration-name" });
    const tokens = h("span", { class: "meta iteration-tokens" });
    const button = h("button", {
      type: "button",
      class: "item-button",
      on: { click: () => openIteration(Number(li.dataset.iteration)) },
    }, name, tokens);
    const li = h("li", { dataset: { iteration: String(it) } }, button);

    function update(next) {
      li.dataset.iteration = String(next);
      name.textContent = "Iteration " + next;
      const total = state.iterationTokens[String(next)];
      if (typeof total === "number" && total > 0) {
        // Completion-only label (goal T3): the number is the sum of
        // generated tokens, not the prompt-inclusive total.
        tokens.textContent = formatTokens(total) + " out tokens";
        setHidden(tokens, false);
      } else {
        tokens.textContent = "";
        setHidden(tokens, true);
      }
    }

    update(it);
    return { key: it, node: li, update };
  }

  function markSelectedIteration(iteration) {
    for (const li of el.iterationList.children) {
      li.classList.toggle("selected", li.dataset.iteration === String(iteration));
    }
  }

  async function openIteration(iteration) {
    if (!state.selectedRun) return;
    state.selectedIteration = iteration;
    markSelectedIteration(iteration);
    setHidden(el.iterationDetail, false);
    el.iterationTitle.textContent = "Iteration " + iteration;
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
    byId("btn-refresh-runs").addEventListener("click", refresh);
    byId("btn-close-run").addEventListener("click", closeRun);
    if (el.eventFilter) {
      el.eventFilter.addEventListener("input", () => setEventFilter(el.eventFilter.value));
      el.eventFilter.addEventListener("keydown", (ev) => {
        if (ev.key === "Escape") setEventFilter("");
      });
    }
  }

  return {
    refresh, openRun, openIteration, closeRun, wire, state,
    setEventFilter, eventMatchesFilter,
  };
}

// Registration (registry.js): the runs list refreshes at boot and every
// 10s while the logs view is active.
registerView("logs", createRunsModule, {
  viewId: "logs-view",
  refresh: (mod) => mod.refresh(),
  intervals: [
    { ms: 10000, run: (mod) => mod.refresh(), whenActive: true },
  ],
});

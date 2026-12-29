"use strict";

// The goal dialog's Events tab: the event thread (replay + live SSE
// rows, deduped by seq) and the iteration rail above it. Extracted
// from board-goal-dialog.js so the dialog shell keeps the open/close
// lifecycle, the tab switcher and the wiring.
//
// Plain browser script (no modules): loaded after board-goal-dialog.js
// in foot.html / tests/load.js, so its top-level factory declaration is
// visible to board-goal-dialog.js in the shared scope.
//
// Closure dependencies are explicit (createGoalEventsModule(deps)):
//   api     — the board API client (same object board.js uses).
//   el      — the goal-dialog entries from board.js's element map.
//   shared  — accessors for the state shared with board.js (at least
//             getSelectedGoal()); the same bundle the dialog shell gets.
//   state   — the dialog's shared state object, owned by the shell:
//             seqTracker, expandedSeqs, goalEvents, goalIterations and
//             goalIterationSelection live here so a selection change
//             re-renders from cache.
//
// The shared log-event renderer (buildLogEventNode) lives in
// log-renderer.js; the generic helpers (createSeqTracker) in dom.js;
// the duration formatter in format.js — all read as shared globals.

function createGoalEventsModule(deps) {
  const { api, el, shared, state } = deps;

  // -- goal dialog: events ---------------------------------------------------

  // The shared renderer's expansion deps: reads and writes the shared
  // per-seq expansion Set (state.expandedSeqs), so a collapsed/expanded
  // bubble survives the full re-renders (reconnect refetch).
  const expandDeps = {
    isExpanded: (seq) => seq !== undefined && seq !== null
      && state.expandedSeqs.has(seq),
    rememberExpanded: (seq) => {
      if (seq !== undefined && seq !== null) state.expandedSeqs.add(seq);
    },
  };

  // One-cell tracker of the last appended node's step key: lets the
  // renderer group consecutive same-step events (spacing rhythm).
  let eventGroupCell = { value: undefined };

  // The per-call type actions (log-explain.js / log-image.js / the
  // per-call actions menu, log-call-menu.js): the goal events carry
  // the same canonical shapes the runs view's thread does, so the
  // explained/inspected call renders its action through the same
  // affordance. The explain correlation feed is fed per event as it
  // joins the cached list (appendEvent) and rebuilt on every replay
  // (renderEvents), newest first — the call and its result share no id
  // the renderer could use.
  const pendingResults = [];
  const logExplain = createLogExplainModule({ api, pendingResults });
  const logImage = createLogImageModule();
  const callMenu = createLogCallMenuModule({ host: el.goalEvents });

  // One canonical tool_result row -> one correlation entry for the
  // explain hook (command -> result text, plus the exit-status line).
  function feedPendingResult(event) {
    const p = (event && event.payload) || {};
    if (!event || event.kind !== "tool_result" || !p.command) return;
    const exit = p.exit_code !== undefined && p.exit_code !== null
      ? "exit " + p.exit_code : "";
    pendingResults.unshift({ command: p.command, result: p.result || "",
      exit });
    if (pendingResults.length > 100) pendingResults.pop();
  }

  // Append one goal event to the dialog thread, skipping seqs already
  // seen (the SSE channel and the paged replay can overlap). The event
  // always joins the cached list; it is only added to the DOM when it
  // matches the selected iteration, so switching selection re-renders
  // without a refetch.
  function appendEvent(event) {
    if (!state.seqTracker.shouldProcess(event)) return;
    state.goalEvents.push(event);
    // Feed the explain correlation list before the selection gate:
    // the feed spans every event of the cached list, not only the
    // rendered ones, so a filtered-out iteration's results still
    // correlate after a selection switch.
    feedPendingResult(event);
    if (!eventMatchesSelection(event)) return;
    // The shared one-cell group tracker carries the previous node's
    // step key, so consecutive events of one step join the same
    // log-event-group wrapper (spacing rhythm, runs.css).
    const div = buildLogEventNode(event, Object.assign(
      { group: eventGroupCell,
        onExplain: logExplain.explainLogRunCommand,
        onViewImage: logImage.viewLogImage,
        openCallMenu: (anchor, actions) => callMenu.open(anchor, actions),
      }, expandDeps));
    if (!div) return;
    // A builder that returned a non-node on an unexpected payload
    // shape must not throw a DOMException: log and skip this one
    // event so the rest of the thread still renders.
    if (!isNode(div)) {
      logClientError("goal dialog event append", new Error(
        "buildLogEventNode returned a non-Node for kind "
        + String(event && event.kind)));
      return;
    }
    const stick = isAtBottom(el.goalEvents);
    el.goalEvents.appendChild(div);
    if (stick) scrollBottom(el.goalEvents);
  }

  // The shared event renderer (buildLogEventNode, log-renderer.js)
  // takes the board's per-seq expansion Set through this deps object:
  // isExpanded/rememberExpanded read and mutate state.expandedSeqs in
  // place, so expansion survives full re-renders (reconnect refetch).

  // Full re-render of the events thread (open goal, reconnect refetch).
  // The full list is kept in state so the iteration rail's selection
  // can re-render from cache; only the selected run+iteration's rows
  // are in the DOM.
  function renderEvents(events) {
    state.goalEvents = (events || []).slice();
    // Seed the dedupe tracker with the replayed seqs: the SSE channel
    // and the paged replay can overlap, and a replayed seq must not be
    // appended a second time when it arrives live.
    state.seqTracker.reset();
    // Rebuild the explain correlation list from the replayed rows:
    // a refetch replaces the thread, so entries correlated against
    // the previous list must not survive it.
    pendingResults.length = 0;
    for (const event of state.goalEvents) {
      state.seqTracker.shouldProcess(event);
      feedPendingResult(event);
    }
    renderFilteredEvents();
  }

  // Re-render the events thread from the cached list, filtered to the
  // selected run group + iteration (null = "All", which shows every
  // run's rows). Expansion state is seq-keyed (state.expandedSeqs),
  // so it survives the re-render as-is.
  function renderFilteredEvents() {
    clear(el.goalEvents);
    eventGroupCell = { value: undefined };
    for (const event of state.goalEvents) {
      if (!eventMatchesSelection(event)) continue;
      // Fresh tracker per render: each new thread restarts grouping.
      const div = buildLogEventNode(event, Object.assign(
        { group: eventGroupCell,
          onExplain: logExplain.explainLogRunCommand,
          onViewImage: logImage.viewLogImage,
          openCallMenu: (anchor, actions) => callMenu.open(anchor, actions),
        }, expandDeps));
      if (!div) continue;
      // Same guard as appendEvent: skip (and log) a non-Node builder
      // result instead of throwing a DOMException mid-render.
      if (!isNode(div)) {
        logClientError("goal dialog event render", new Error(
          "buildLogEventNode returned a non-Node for kind "
          + String(event && event.kind)));
        continue;
      }
      el.goalEvents.appendChild(div);
    }
    scrollBottom(el.goalEvents);
  }

  function eventMatchesSelection(event) {
    const selection = state.goalIterationSelection;
    if (selection === null) return true;
    return (event.run_id || null) === selection.runKey
      && (event.iteration || 0) === selection.number;
  }

  // -- goal dialog: the iteration rail ---------------------------------------
  //
  // A slim horizontal list above the events thread: an "All" entry plus
  // one composite entry per iteration ("run N · iter M · status …"),
  // grouped by engine run from the goal DB's iterations table
  // (GET /api/board/cards/<id>/iterations returns the rows in run
  // groups: {run_id, first_event, iterations}). The API orders groups
  // oldest first; numbered runs count only real runs in that order.
  // Legacy rows (NULL run_id — pre-identity history) form their own
  // group labeled "earlier runs" instead of borrowing a run number.
  // Each entry also shows status (NULL while running renders as
  // "running"), duration (finished - started) and step count. Tokens
  // are never rendered (the column is always NULL). Selecting an entry
  // filters the rendered stream client-side; the default selection is
  // the latest run's latest iteration (mirroring the Runs view's
  // auto-open).

  // The selection's run-group key: a run_id string, or null for the
  // legacy "earlier runs" group (and for "All", carried by
  // number === null).
  function groupRunKey(group) {
    return group.run_id == null ? null : group.run_id;
  }

  function renderIterationRail() {
    clear(el.goalEventsRail);
    const groups = state.goalIterations;
    if (!groups.length) {
      setHidden(el.goalEventsRail, true);
      return;
    }
    setHidden(el.goalEventsRail, false);
    const selection = state.goalIterationSelection;
    const all = h("button", {
      type: "button",
      class: "rail-pill",
      text: "All",
      on: { click: () => selectGoalIteration(null, null) },
    });
    all.classList.toggle("selected", selection === null);
    el.goalEventsRail.appendChild(all);
    for (const { label, group, runKey, iteration } of railEntries(groups)) {
      const button = h("button", {
        type: "button",
        class: "rail-pill",
        text: label,
        on: { click: () => selectGoalIteration(runKey, iteration) },
      });
      button.classList.toggle("selected", selection !== null
        && selection.runKey === runKey
        && selection.number === iteration);
      el.goalEventsRail.appendChild(button);
    }
  }

  // Flat rail entries (label, group, run key, iteration) for every
  // iteration row across the groups.
  function railEntries(groups) {
    const entries = [];
    let runNumber = 0;
    for (const group of groups) {
      const runKey = groupRunKey(group);
      // Numbered runs count only real runs (API order, oldest first);
      // the legacy NULL-run_id group keeps runKey null and is labeled
      // separately, never folded into the numbering.
      if (runKey !== null) runNumber += 1;
      const runLabel = runKey === null
        ? "earlier runs" : "run " + runNumber;
      for (const iteration of group.iterations) {
        entries.push({ label: iterationEntryText(runLabel, iteration),
          group, runKey, iteration: iteration.number });
      }
    }
    return entries;
  }

  function iterationEntryText(runLabel, entry) {
    const status = entry.status || "running";
    const parts = [runLabel, "iter " + entry.number, status];
    const duration = iterationDuration(entry);
    if (duration !== null) parts.push(formatDurationSeconds(duration));
    parts.push((entry.steps || 0) + " steps");
    return metaLine(...parts);
  }

  function iterationDuration(entry) {
    if (entry.started == null || entry.finished == null) return null;
    return Math.max(0, entry.finished - entry.started);
  }

  function selectGoalIteration(runKey, number) {
    state.goalIterationSelection =
      number === null ? null : { runKey, number };
    renderIterationRail();
    renderFilteredEvents();
  }

  // Fetch the goal DB's iterations rows (grouped by run) and refresh
  // the rail. The selection is preserved when its (run, iteration)
  // pair still exists; otherwise it falls back to the latest run's
  // latest iteration (or "All" when there are none).
  async function loadGoalIterations(cardId) {
    try {
      const data = await api.cardIterations(cardId);
      if (shared.getSelectedGoal() !== cardId) return;
      state.goalIterations = data.iterations || [];
      const previous = state.goalIterationSelection;
      if (previous !== null && !selectionExists(previous)) {
        state.goalIterationSelection = null;
      }
      if (state.goalIterationSelection === null
          && state.goalIterations.length) {
        // Default selection: the latest run's latest iteration
        // (mirrors the Runs view's auto-open).
        const last = state.goalIterations[state.goalIterations.length - 1];
        const lastIteration = last.iterations[last.iterations.length - 1];
        if (lastIteration) {
          state.goalIterationSelection =
            { runKey: groupRunKey(last), number: lastIteration.number };
        }
      }
      renderIterationRail();
      if (state.goalIterationSelection !== previous) {
        renderFilteredEvents();
      }
    } catch (err) {
      logClientError("goal dialog iterations load", err);
      if (shared.getSelectedGoal() !== cardId) return;
      state.goalIterations = [];
      renderIterationRail();
    }
  }

  function selectionExists(selection) {
    for (const group of state.goalIterations) {
      if (groupRunKey(group) !== selection.runKey) continue;
      if (group.iterations.some((it) => it.number === selection.number)) {
        return true;
      }
    }
    return false;
  }

  // The per-call menu's dismissal seam: the dialog shell's wire()
  // runs it once (outside click / Escape close the open menu).
  function wire() {
    callMenu.wire();
  }

  return {
    appendEvent, renderEvents, renderFilteredEvents, loadGoalIterations,
    selectGoalIteration, renderIterationRail, wire,
  };
}

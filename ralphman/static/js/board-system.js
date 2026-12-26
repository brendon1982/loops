"use strict";

// The board's system controls: the single Start work / Stop work
// switch (renderSystem), the goal-card lookup shared with the rest of
// the board module (findGoalCard), the system status fetch
// (refreshSystem), the start/stop actions (startSystem, stopSystem),
// and the per-card stops (stopFeature, stopGoal). Extracted from
// board.js so the board shell keeps the module state, the card
// rendering, the dialogs and the SSE wiring.
//
// Plain browser script (no modules): loaded before board.js in
// foot.html / tests/load.js, so its top-level factory declaration is
// visible to board.js in the shared scope.
//
// Closure dependencies are explicit (createBoardSystemModule(deps)):
//   el   — the system-control entries from board.js's element map
//          (btnSystemStart, btnSystemStop, systemStatus).
//   state — board.js's board state object (columns, system), read by
//           reference.
//   COLUMNS — the feature column list, shared by board.js.
//   api  — the board API client (same object board.js uses).
//   shared — accessors shared with the rest of the board module:
//            setMessage(text, kind), refresh().
//
// The shared builders it reads as globals live in board-helpers.js
// (setMessage) and format.js (truncate), dom.js (setHidden,
// logClientError) — all loaded before this file.

// Normalize a scheduler-status payload (the fetch body or the
// `scheduler_status` SSE event — same shape) into state.system, keeping
// the last known halt when the payload omits the field (the minimal
// start/stop publishes do not report it). Shared by refreshSystem and
// the board stream's SSE path so both apply the payload identically.
function applySystemStatus(state, data) {
  state.system = {
    running: Boolean(data.running),
    currentCardId: data.currentCardId || null,
    currentFeatureId: (data.coordinator && data.coordinator.currentFeatureId) || null,
    coordinatorRunning: Boolean(data.coordinator && data.coordinator.running),
    halted: "halted" in data ? (data.halted || null)
                             : state.system.halted,
  };
}

function createBoardSystemModule(deps) {
  const { el, state, COLUMNS, api, shared } = deps;
  // Local aliases for the shared accessors board.js hands in.
  const { setMessage, refresh } = shared;

  // -- system controls ---------------------------------------------------------

  // The cap on the feature title in the halted system-status line; the
  // shared truncate helper keeps it on one line.
  const TITLE_MAX = 60;

  // The single Start work / Stop work switch. What it starts/stops under
  // the hood (scheduler + coordinator) is transparent to the UI: the
  // button drives the system-level endpoints only.
  function renderSystem() {
    const running = Boolean(state.system.running);
    if (el.btnSystemStart) el.btnSystemStart.disabled = running;
    // Show/hide contract: the Stop button only exists in the cluster
    // while the system runs (the partial ships it hidden). Disabled
    // alone is not enough — a greyed square still paints.
    if (el.btnSystemStop) {
      el.btnSystemStop.disabled = !running;
      setHidden(el.btnSystemStop, !running);
    }
    if (el.systemStatus) {
      // Line precedence: Stopped > Halted > Working. A halt (any
      // feature needs attention) blocks NEW picks queue-wide; even if
      // a loop is technically in flight, the halt is the actionable
      // state, so it outranks "Working". The buttons still reflect
      // the raw running flag.
      const halted = state.system.halted;
      let text;
      if (!running) {
        text = "Stopped";
      } else if (halted) {
        text = 'Halted: "' + truncate(halted.featureTitle, TITLE_MAX)
          + '" needs attention';
      } else {
        const current = state.system.currentCardId;
        const card = current ? findGoalCard(current) : null;
        text = "Working" + (card ? ": " + card.title : "");
      }
      el.systemStatus.textContent = text;
      el.systemStatus.classList.toggle("running", running);
    }
  }

  // Find a goal (card) across every feature's nested list.
  function findGoalCard(cardId) {
    for (const column of COLUMNS) {
      for (const feature of state.columns[column]) {
        const card = (feature.cards || []).find((c) => c.id === cardId);
        if (card) return card;
      }
    }
    return null;
  }

  // Fetch the system status (scheduler + coordinator) and re-render the
  // controls. Called once on boot and on navigation to the board view
  // (registry meta); steady-state freshness comes from the board
  // stream's scheduler_status events.
  async function refreshSystem() {
    try {
      const data = await api.schedulerStatus();
      applySystemStatus(state, data);
    } catch (err) {
      // Keep the last known status; the board refresh will retry.
      return;
    }
    renderSystem();
  }

  // The server publishes a `scheduler_status` board event on start/stop,
  // which reconciles the controls via refresh(); the local status update
  // here is only a fallback for when the SSE channel is not attached.
  async function startSystem() {
    try {
      await api.systemStart();
      setMessage("");
      state.system.running = true;
      renderSystem();
    } catch (err) {
      logClientError("board start system", err);
      setMessage(err.message, "error");
    }
    await refreshSystem();
  }

  async function stopSystem() {
    try {
      await api.systemStop();
      setMessage("");
      state.system.running = false;
      renderSystem();
    } catch (err) {
      logClientError("board stop system", err);
      setMessage(err.message, "error");
    }
    await refreshSystem();
  }

  // Stop the selected goal's loop (per-card stop endpoint).
  async function stopGoal(cardId) {
    try {
      await api.stopCard(cardId);
      setMessage("Loop stop requested.");
    } catch (err) {
      logClientError("board stop goal", err);
      setMessage(err.message, "error");
    }
  }

  // Per-feature stop: stops the feature's running goal loop. After the
  // stop lands the feature becomes movable again.
  async function stopFeature(featureId) {
    try {
      const result = await api.stopFeature(featureId);
      setMessage((result && result.message) || "Loop stop requested.");
    } catch (err) {
      logClientError("board stop feature", err);
      setMessage(err.message, "error");
    }
  }

  return {
    renderSystem, findGoalCard, refreshSystem, startSystem,
    stopSystem, stopFeature, stopGoal,
  };
}

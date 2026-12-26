"use strict";

// The board's SSE wiring: the board-channel and card-event
// subscriptions (wireStream), the permanent channel + per-dialog
// overlay stream management (attachStreams), the event-kind sets
// (RUNNING_KINDS, TERMINAL_KINDS, isRunningKind) and the status
// indicator (setRunning / setGoalPhase / resetGoalPhase: two modes,
// "Thinking..." and "Executing tool...", driven by goal_phase
// events). Extracted from board.js so the board shell
// keeps the module state, the card rendering, the dialogs and the
// system controls.
//
// Plain browser script (no modules): loaded before board.js in
// foot.html / tests/load.js, so its top-level factory declaration is
// visible to board.js in the shared scope.
//
// Closure dependencies are explicit (createBoardStreamModule(deps)):
//   stream — the board.js event-stream client (or null when the
//            board is booted without one).
//   el     — the goal-dialog entries from board.js's element map
//            (goalThinking).
//   state  — board.js's board state object (selectedFeature,
//            selectedGoal, system, overlayChannel), read by reference.
//   shared — accessors shared with the rest of the board module:
//            renderSystem(), refresh(), archiveList() (the archive
//            listing module, or null: the feature_unarchived local
//            drop goes through it).
//   dialogs — the open dialog facades: closeFeature(), closeGoal(),
//             appendEvent(event), loadGoalIterations(cardId).
//
// The shared builders it reads as globals live in dom.js (setHidden).

function createBoardStreamModule(deps) {
  const { stream, el, state, shared, dialogs } = deps;
  // Local aliases for the shared accessors board.js hands in.
  const { renderSystem, refresh, archiveList } = shared;
  const { closeFeature, closeGoal, appendEvent, loadGoalIterations } = dialogs;


  // -- SSE wiring ----------------------------------------------------------------

  function wireStream() {
    if (!stream) return;
    // Board channel: feature/card lifecycle and system status. The server
    // is authoritative — every event triggers a refresh so the board
    // always reflects the database, not the local mutation.
    // Wire shape per channel: on card-/feature- streams the server
    // multiplexes the board base layer into the same connection, each
    // board event wrapped as {channel: "board", type, data} under the
    // "board" event name; on the plain "board" channel the server
    // delivers each event under its own name (event: card_moved) and
    // the events registry re-dispatches it under "board" in the same
    // {channel, type, data} shape. One handler, one shape on every
    // channel (the live-update win: a card_moved refreshes the board
    // even while the goal dialog is open).
    stream.subscribe("board", (payload) => {
      const type = payload && payload.type;
      const data = payload && payload.data;
      if (type === "feature_deleted" && data
          && data.featureId === state.selectedFeature) {
        closeFeature();
      }
      // An archived feature leaves the live columns (the refresh
      // below refetches them); if its dialog is open, close it — the
      // archived record is no longer a board card. An unarchived one
      // drops from the loaded archive listing (the local half of the
      // same server apply; the refresh refetches the live columns).
      if (data && data.featureId) {
        if (type === "feature_archived"
            && data.featureId === state.selectedFeature) {
          closeFeature();
        }
        if (type === "feature_unarchived" && archiveList) {
          archiveList().removeFeature(data.featureId);
        }
      }
      if (type === "card_deleted" && data && data.cardId === state.selectedGoal) {
        closeGoal();
      }
      if (type === "scheduler_status" && data) {
        // Same payload normalization the fetch path uses (shared
        // top-level helper in board-system.js, loaded before this file).
        applySystemStatus(state, data);
        renderSystem();
      }
      refresh();
    });
    // Card channel: new goal-DB event rows for the selected goal. The
    // overlay is per-card, so every card_event belongs to the selected
    // goal; dedupe by seq handles overlap with the paged replay. Board
    // lifecycle events are NOT seq-deduped (they are not log rows on
    // this channel) and stay that way.
    stream.subscribe("card_event", (event) => {
      if (!state.selectedGoal || !event) return;
      appendEvent(event);
      if (event.kind === "goal_phase") {
        const payload = event.payload || {};
        setGoalPhase(payload.phase);
      }
      if (isRunningKind(event.kind)) setRunning(true);
      if (TERMINAL_KINDS.has(event.kind)) setRunning(false);
      // Keep the iteration rail current while the loop runs:
      // an iteration boundary changes the table's rows.
      if (event.kind === "iteration_start"
          || event.kind === "iteration_end") {
        loadGoalIterations(state.selectedGoal);
      }
    });
  }

  // Stream layout: the board channel stream is attached once and stays
  // live permanently (including while the chat view is visible) — board
  // events keep triggering refresh() whatever the current view is. A
  // dialog overlay is a SEPARATE stream scoped to the open dialog
  // ("card-<id>" for the goal dialog, "feature-<id>" for the feature
  // dialog), attached on open and dropped per-key on close; the server
  // multiplexes the board base layer onto overlay connections too, but
  // that is irrelevant here — the board's own stream never goes away.
  // Closing the overlay touches only its own key: the board stream
  // (and the chat view's streams) stay live. attach/attachChannel are
  // per-key no-ops when the stream is already live, so calling this on
  // every open/close is idempotent.
  function attachStreams() {
    if (!stream) return;
    stream.attachChannel("board");
    let overlay = null;
    if (state.selectedGoal) overlay = "card-" + state.selectedGoal;
    else if (state.selectedFeature) {
      overlay = "feature-" + state.selectedFeature;
    }
    // Drop the previous overlay when it is no longer the one wanted
    // (dialog closed, or the selection moved to another dialog).
    if (state.overlayChannel && state.overlayChannel !== overlay) {
      stream.closeKey("channel:" + state.overlayChannel);
    }
    state.overlayChannel = overlay;
    if (overlay) stream.attachChannel(overlay);
  }

  const RUNNING_KINDS = new Set([
    "iteration_start", "model_message", "tool_call", "tool_result",
    "duplicate_warning", "progress_phase", "reflection", "goal_phase",
  ]);

  // The indicator's two modes and their labels, keyed by the payload
  // ``phase`` of a ``goal_phase`` event.
  const GOAL_PHASE_MODES = new Set(["thinking", "executing"]);
  const GOAL_PHASE_TEXT = {
    thinking: "Thinking...",
    executing: "Executing tool...",
  };

  const TERMINAL_KINDS = new Set([
    "complete", "blocked", "error", "stopped", "max_iterations",
  ]);

  function isRunningKind(kind) {
    return RUNNING_KINDS.has(kind);
  }

  // The thinking indicator: shown while the selected goal's loop is
  // running (wip column with a live scheduler), cleared on terminal
  // kinds. Two modes, driven by the loop's ``goal_phase`` events:
  // "thinking" while the model call for a step is in flight (the
  // default — the indicator is also shown by board.js's refresh
  // heuristic before any phase event arrives, and a refresh never
  // clobbers the mode), "executing" while a tool is running. The mode
  // is per-dialog state: reset to the default when the goal dialog
  // closes so the next open starts clean (see resetGoalPhase).
  function setRunning(running) {
    setHidden(el.goalThinking, !running);
  }

  function setGoalPhase(mode) {
    if (!GOAL_PHASE_MODES.has(mode)) mode = "thinking";
    state.goalPhase = mode;
    // This module owns the node's text: written through textContent,
    // never hand-built markup.
    el.goalThinking.textContent = GOAL_PHASE_TEXT[mode];
  }

  // Reset the mode to the default ("thinking") without touching the
  // indicator's visibility — board.js calls this when the goal dialog
  // closes, mirroring its ``setRunning(false)`` reset.
  function resetGoalPhase() {
    state.goalPhase = "thinking";
    el.goalThinking.textContent = GOAL_PHASE_TEXT.thinking;
  }


  return {
    wireStream, attachStreams, isRunningKind, setRunning, setGoalPhase,
    resetGoalPhase,
  };
}

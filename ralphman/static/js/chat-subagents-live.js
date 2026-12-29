"use strict";

// The subagents dialog's run-list refresh and live-event dispatch
// (extracted from chat-subagents.js, file-size split — the live
// discipline block): refreshRuns (re-fetch the open chat's run list
// and re-render the affected pieces) and appendLiveEvent (one
// `subagent_message` payload in, "consumed or stale" out). The block
// is the dialog's external surface: chat.js feeds `subagent_message`
// events here, chat-stream.js feeds button visibility checks, and the
// dialog module feeds the transcript-append seam.
//
// Plain browser script (no modules): loaded after chat-subagents.js
// in foot.html / tests/load.js, so its top-level factory declaration
// is visible to chat-subagents.js in the shared scope.
//
// Closure dependencies are explicit
// (createSubagentsLiveModule(deps)):
//   api            — the shared API client.
//   state          — the dialog module's shared state object (`mod`:
//                    open/chatId/openGen/runs/eventsByRun/
//                    selectedRunId/seqTracker/buttonChatId).
//   eventsNode     — the dialog's transcript container (the
//                    bottom-stick check reads its scroll position).
//   buttonEl       — the header button element (its hidden flag is
//                    the button-visibility writer's output).
//   isCurrent(gen) — the generation guard: false when the dialog
//                    closed or re-opened since the async start.
//   runById(runId) — the state's run lookup.
//   renderTabs() / renderTab(runId, gen) — the dialog's rail and
//                    transcript renders.
//   runHeaderModule / resultModule — the sibling view modules
//                    (renderRunHeader / renderResult).
//   appendEventNode(event, stick) — the dialog's transcript append
//                    seam.
//   close() — the dialog's close action (the refresh's lost-runs
//                    guard).
//   updateButton() — the dialog's button-visibility writer.
// logClientError / isAtBottom (dom.js) and setHidden (dom.js) are
// shared globals.

function createSubagentsLiveModule(deps) {
  const { api, state, eventsNode, buttonEl, isCurrent, runById,
    renderTabs, renderTab, runHeaderModule, resultModule,
    appendEventNode, close, updateButton } = deps;

  // -- run-list refresh ------------------------------------------------------

  // Re-fetch the run list of the open chat (a `subagent_message`
  // event for a run the dialog is not showing means the run's
  // status/report may have changed). Refreshes the tab labels, the
  // open tab's header block, and the button visibility. A failed
  // fetch keeps the previous list (the next event retries).
  async function refreshRuns() {
    if (!state.open || !state.chatId) {
      // Dialog closed: refresh the button's visibility for the chat
      // the button check last ran against (a run's creation/terminal
      // transition can happen while the dialog is closed).
      if (buttonEl) await checkRuns(state.buttonChatId);
      return;
    }
    const gen = state.openGen;
    const chatId = state.chatId;
    let data;
    try {
      data = await api.subagentRuns(chatId);
    } catch (err) {
      logClientError("subagents runs refresh", err);
      return;
    }
    if (!isCurrent(gen) || state.chatId !== chatId) return;
    const knownIds = new Set(state.runs.map((r) => r.id));
    state.runs = (data && data.runs) || [];
    const selected = runById(state.selectedRunId);
    if (!selected) {
      if (!state.runs.length) {
        // The chat lost its runs: close rather than show an empty tab
        // strip (the open path's empty-list guard).
        close();
        return;
      }
      // No selection (or the selected run vanished): select the latest
      // run so the dialog always shows one run's transcript.
      const latest = state.runs[state.runs.length - 1];
      state.selectedRunId = latest.id;
      renderTabs();
      runHeaderModule.renderRunHeader(latest);
      resultModule.renderResult(latest);
      renderTab(latest.id, gen);
      updateButton();
      return;
    }
    renderTabs();
    runHeaderModule.renderRunHeader(selected);
    resultModule.renderResult(selected);
    // A run that joined the list after the dialog opened: render its
    // tab's transcript so the thread matches the (new) selection.
    if (!knownIds.has(selected.id)
        && state.eventsByRun[selected.id] === undefined) {
      renderTab(selected.id, gen);
    }
    updateButton();
  }

  // -- live event dispatch ----------------------------------------------------

  // One `subagent_message` payload ({chatId, runId, event}). Returns
  // true when the dialog handled the live append (the selected tab's
  // row was patched in place, or the duplicate was dropped), false
  // when the caller should refresh the run list instead.
  function appendLiveEvent(payload) {
    const chatId = payload && payload.chatId;
    const runId = payload && payload.runId;
    const event = payload && payload.event;
    if (!event || !chatId || !runId) return false;
    // The chat switched away from the dialog's chat: the run list is
    // stale — let the caller refresh (the selection guard in
    // chat-stream.js already dropped other chats' events).
    if (chatId !== state.chatId) return false;
    if (runById(runId)) {
      // A known run of the open dialog: the dialog consumed this
      // event (no run-list refresh — the live discipline is
      // patch-in-place, refetch only on reconnect). Dedupe through
      // the seq tracker (a row the open tab's paged render already
      // covered, or that was just patched in, is dropped) and keep
      // the cached transcript in sync when the tab is not the open
      // one, so a later tab switch renders from cache.
      if (!state.seqTracker.shouldProcess(event)) return true;
      const cached = state.eventsByRun[runId];
      if (cached) cached.push(event);
    } else if (!state.open) {
      // The dialog is closed: the event only refreshes the button's
      // run list (the caller does it on `false`).
      return false;
    }
    // The open tab of the dialog: patch in place (no refetch).
    if (runId === state.selectedRunId) {
      appendEventNode(event, isAtBottom(eventsNode));
    }
    return true;
  }

  // Refetch the given chat's run list just for the button check
  // (the dialog is closed; nothing else consumes the list). A null
  // chatId hides the button without a fetch (no selection = no runs).
  // A failed fetch hides the button (a best-effort affordance).
  async function checkRuns(chatId) {
    if (!buttonEl) return;
    if (!chatId) {
      state.runs = [];
      updateButton();
      return;
    }
    state.buttonChatId = chatId;
    let data;
    try {
      data = await api.subagentRuns(chatId);
    } catch (err) {
      logClientError("subagents run-list check", err);
      state.runs = [];
      updateButton();
      return;
    }
    // A later chat switch may have already superseded this check.
    if (chatId !== state.buttonChatId) return;
    state.runs = (data && data.runs) || [];
    updateButton();
  }

  return { refreshRuns, appendLiveEvent, checkRuns };
}

"use strict";

// The chat view's UI-state toggles and panel sync: the Stop-button /
// composer / watch-pending flag setters, the scroll-guard start, the
// scheduleScroll deferral seam, and the empty-state/thread panel
// visibility derived from state.selected. Extracted from chat.js so the
// shell keeps the module wiring (construction, commands, refresh,
// render, wire); the flags and panels are one cohesive group driven by
// the same three state booleans. Loaded before chat.js in foot.html /
// tests/load.js; it exposes a createChatPanelsModule(deps) factory like
// the other chat group modules.
//
// Closure dependencies are explicit (createChatPanelsModule(deps)):
//   el, state — the shell's element map and chat state object
//               (state.selected / state.turnRunning / state.watchPending
//               / state.stopFlagged), read and written by reference.
//   deps.scheduleScroll — the optional test seam: a synchronous
//               scheduler the tests inject through the module deps so
//               scroll work lands within flush() (production defaults
//               to rAF).
//   deps.messages — the chat-messages.js module instance (startScrollGuard).
//   deps.thinking — the chat-thinking.js module instance (hideThinking).
//   deps.window — the chat-window.js module instance (detach).
//   deps.attachments / deps.queue — the composer-side modules the
//               no-selection reset clears.
//   deps.subagents — the subagents module (checkRuns/close).
//   deps.stream — the event-stream client; the no-selection reset
//               attaches the global "chats" channel.

function createChatPanelsModule(deps) {
  const { el, state, messages, thinking, window: windowModule,
          attachments, queue, subagents, stream } = deps;

  // The Stop button is visible while the chat is genuinely stoppable:
  // a turn is running, or a watch/subagent is parked (a parked chat's
  // dangling call is stoppable even with no turn running). The durable
  // stop flag (state.stopFlagged) is server STATE mirrored here, not a
  // visibility term: flagged-and-idle has nothing left to stop, so the
  // button hides; a flagged chat stays visible through the watchPending
  // term while parked.
  function updateStopButton() {
    if (!el.btnStopChat) return;
    const stoppable = state.turnRunning || state.watchPending;
    setHidden(el.btnStopChat, !stoppable);
  }

  function setTurnRunning(running) {
    state.turnRunning = running;
    updateStopButton();
    updateComposerEnabled();
  }

  // Only a running turn disables Send. When the chat is not running —
  // idle, parked, or carrying the durable stop flag — Send stays
  // enabled: the server accepts (and enqueues) sends in every one of
  // those states, and the Enter key already sends while the button
  // would be disabled, so the button must match. All composer state
  // derives here, refreshed by every flag setter (setTurnRunning,
  // setWatchPending, setStopFlagged) so the Stop button's visibility
  // (updateStopButton) and the composer can never drift apart. The
  // stop flag affects neither Send's enabled state nor the Stop
  // button's visibility on its own — it is mirrored server state.
  function updateComposerEnabled() {
    if (el.btnSendChat) {
      el.btnSendChat.disabled = state.turnRunning;
    }
    if (el.chatInput) {
      el.chatInput.disabled = false;
    }
    if (el.chatWatchPending) {
      setHidden(el.chatWatchPending, !state.watchPending);
    }
    // The cancel button pairs with the waiting indicator — the
    // escape hatch while the chat is parked (watch or subagent).
    if (el.btnCancelWatch) {
      setHidden(el.btnCancelWatch, !state.watchPending);
    }
    updateStopButton();
  }

  // Parked state: set the flag from the server's authoritative chat
  // record and refresh the composer UI. Called on chat open and on the
  // reconnect reconcile; cleared on chat switch.
  function setWatchPending(pending) {
    state.watchPending = Boolean(pending);
    updateComposerEnabled();
  }

  // Mirror the server's durable chat-level stop flag into the UI
  // (chat open + reconnect reconcile). The composer refreshes too:
  // while the chat is not running, Send stays enabled whether or not
  // the flag is set (the server accepts and enqueues flagged sends).
  function setStopFlagged(flagged) {
    state.stopFlagged = Boolean(flagged);
    updateStopButton();
    updateComposerEnabled();
  }

  // Deferral seam for the messages module's scroll guard: production
  // defaults to rAF (one frame before paint, so no intermediate frame
  // shows the jump); tests pass a synchronous scheduler through the
  // module deps so the re-pin lands within flush().
  function scheduleScroll(fn) {
    (deps.scheduleScroll || ((f) => requestAnimationFrame(f)))(fn);
  }

  // Strip-layout guard (watch-pending banner): start observing the
  // scroll container once the thread is visible, so a strip toggling
  // inside .chat-scroll never unpins a bottom-pinned view (the
  // invariant lives in dom.js createScrollBottomGuard).
  let scrollGuardStarted = false;
  function maybeStartScrollGuard() {
    if (scrollGuardStarted) return;
    if (el.chatThread && !el.chatThread.hidden) {
      scrollGuardStarted = true;
      messages.startScrollGuard();
    }
  }

  // The context meter is rendered by renderContextMeter in
  // chat-helpers.js (loaded before this file).

  // Show either the "Select a chat" empty state or the open chat thread.
  // Also drives the open path directly (chat-actions.js open()): a
  // bottom-pin applied to a hidden scroll container is a silent no-op
  // (a display:none subtree cannot scroll), so the thread is shown
  // BEFORE renderMessages pins the view — show the thread, then pin.
  function setPanelVisible(visible) {
    setHidden(el.chatEmpty, visible);
    setHidden(el.chatThread, !visible);
    if (visible) maybeStartScrollGuard();
  }

  // Single source of truth for panel visibility: derive it from
  // state.selected so the panels can never drift out of sync. When no chat
  // is selected, clear any stale thread content (title, messages) so a
  // deleted chat leaves no ghost behind.
  function syncPanels() {
    // The Delete Chat button is only meaningful with a chat open; mirror
    // the Send button's disabled-when-inapplicable pattern.
    if (el.btnDeleteChat) {
      el.btnDeleteChat.disabled = !state.selected;
    }
    if (state.selected) {
      setPanelVisible(true);
      // Push-driven subagent state: the dialog never survives a chat
      // switch (close it); otherwise re-check the new selection's run
      // list so the header button's visibility follows it.
      if (subagents.isOpen()) subagents.close();
      subagents.checkRuns(state.selected);
      return;
    }
    if (subagents.isOpen()) subagents.close();
    // No selection: the header button hides (no fetch).
    subagents.checkRuns(null);
    setPanelVisible(false);
    state.seqTracker.reset();
    state.expandedSeqs.clear();
    // Lazy windowing: drop the retained transcript and the
    // window bookkeeping, and stop the scroll-up prepend listener so a
    // stale chat can never prepend into the empty thread.
    state.allMessages = [];
    state.renderedFrom = 0;
    windowModule.detach();
    // Parked state: no chat selected means no parked state; clear the
    // flag so the waiting indicator and the composer reset with the
    // thread.
    setWatchPending(false);
    // Attachments never leak across chats: the pending tray is cleared
    // with the thread.
    attachments.clearAttachments();
    // Nor do queued messages: the strip empties with the thread.
    queue.setQueued([]);
    // No chat selected: attach the single EventSource to the global
    // "chats" channel so chat_reordered events from other
    // tabs still reach the list. attach(null) would leave the stream
    // closed and the list deaf to reorders.
    if (stream) stream.attachChannel("chats");
    setTurnRunning(false);
    el.chatTitle.textContent = "Chat";
    renderContextMeter(el.chatContextMeter, null);
    clear(el.chatMessages);
    thinking.hideThinking();
  }

  return { setTurnRunning, setWatchPending, setStopFlagged,
           syncPanels, setPanelVisible, scheduleScroll };
}
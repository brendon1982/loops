"use strict";

// The chat view's subagents dialog: the header button (visible only
// when the open chat has at least one subagent run) and a
// run-per-entry selection rail sharing the goal dialog's iteration
// rail chrome (components.css .rail-pill) with a two-line entry
// layout (chat-subagents.css). Under the rail, a Log / Result /
// Prompt view switch (the shared .tab trio): the Log view shows the run's
// error line plus its full persisted transcript (projected
// server-side into the canonical event-view row shape,
// chats/subagent_projection.py, and rendered through the shared log
// event renderer, log-renderer.js buildLogEventNode); the Result view
// shows the delivered report (chat-subagents-result.js) or a
// placeholder while the run has none; the Prompt view shows the brief
// preformatted — neither crowds the transcript.
//
// Live discipline matches the goal dialog: the server publishes
// `subagent_message` (payload {chatId, runId, event}) on the chat's
// own channel at append time; the dialog patches the open tab in
// place (deduped by seq) and refetches the run list on a terminal
// `subagent_run_status` event ({chatId, runId, status} — the run's
// record is the source of truth, the event a push hint), on tab
// render / dialog open / reconnect, and for an event the dialog did
// not handle. An event for a known run that is not the open tab
// keeps that run's cached transcript in sync (a later tab switch
// renders from cache); events that arrive while the dialog is closed
// refresh the run list so the header button's visibility follows the
// runs' status changes. A terminal-status refresh re-renders the
// rail, the header, and the Result view (the delivered report
// replaces the placeholder) without closing the dialog.
//
// Plain browser script (no modules): loaded after chat-actions.js and
// before chat.js in foot.html / tests/load.js, so its top-level
// factory declaration is visible to chat.js in the shared scope.
//
// Closure dependencies are explicit (createChatSubagentsModule(deps)):
//   api    — the shared API client (same object chat.js uses).
// Failure notices surface as toasts (toast.js), not a status line.
//
// The module resolves its own elements by id (registry.js
// convention): chat.js never extends its own element map for the
// dialog. h / setHidden / clear / byId / isAtBottom / scrollBottom /
// isNode / logClientError / createSeqTracker (dom.js) and
// buildLogEventNode (log-renderer.js) are shared globals.

function createChatSubagentsModule(deps) {
  const { api } = deps;

  // The Log view's error line and the Result view's report live in
  // the sibling modules (chat-subagents-header.js /
  // chat-subagents-result.js, loaded after this one); the factories
  // resolve their own elements.
  const runHeaderModule = createSubagentRunHeaderModule();
  const resultModule = createSubagentResultModule();

  // The dialog's own elements (resolved once; the partial is static).
  const el = {
    button: byId("btn-subagents-chat"),
    dialog: byId("subagents-dialog"),
    close: byId("btn-subagents-close"),
    tabs: byId("subagents-tabs"),
    viewTabs: byId("subagent-view-tabs"),
    tabLog: byId("subagent-tab-log"),
    tabResult: byId("subagent-tab-result"),
    tabPrompt: byId("subagent-tab-prompt"),
    events: byId("subagent-events"),
    prompt: byId("subagent-prompt"),
    result: byId("subagent-result"),
  };

  // Module state: the runs of the open chat (oldest start first, the
  // server's order), their cached transcript events (lazy, per run),
  // the selected tab, and the dialog-open generation token. Every
  // async result carries the generation it was started with and is
  // dropped when it no longer matches — the dialog can close (or
  // re-open on another chat) while a fetch is in flight.
  const mod = {
    open: false,
    chatId: null,
    // The chat the header button's visibility currently mirrors (the
    // dialog's chat while open, else the last checked selection).
    buttonChatId: null,
    openGen: 0,
    runs: [],
    eventsByRun: {},   // runId -> projected event rows (cached)
    selectedRunId: null,
    // The selected view: "log" (transcript + error line), "result"
    // (delivered report or placeholder), or "prompt" (the brief).
    selectedView: "log",
    // Seq dedupe for the live appends of the selected tab, and the
    // per-render grouping tracker (consecutive rows share one
    // log-event-group wrapper — spacing rhythm, runs.css).
    seqTracker: createSeqTracker(),
    groupCell: { value: undefined },
    // The dialog's own per-seq expansion state for collapsible tool
    // bubbles (same discipline as the goal dialog's expandedSeqs).
    expandedSeqs: new Set(),
  };

  // The shared renderer's expansion deps: reads and writes the
  // dialog's per-seq expansion Set, so a collapsed/expanded bubble
  // survives the tab re-renders.
  const expandDeps = {
    isExpanded: (seq) => seq !== undefined && seq !== null
      && mod.expandedSeqs.has(seq),
    rememberExpanded: (seq) => {
      if (seq !== undefined && seq !== null) mod.expandedSeqs.add(seq);
    },
  };

  function isCurrent(gen) {
    return mod.open && gen === mod.openGen;
  }

  function runById(runId) {
    return mod.runs.find((r) => r.id === runId) || null;
  }

  // -- the header button ----------------------------------------------------

  // The button's visibility mirrors the run list of the chat the
  // caller last checked (mod.buttonChatId): visible only when that
  // chat has at least one run. checkRuns(chatId) refetches and
  // updates; refreshRuns() (below) is the same check for the dialog's
  // own chat. A failed fetch hides the button (a best-effort
  // affordance).
  function updateButton() {
    if (!el.button) return;
    setHidden(el.button, mod.runs.length === 0);
  }

  // Refetch the given chat's run list just for the button check
  // (the dialog is closed; nothing else consumes the list). A null
  // chatId hides the button without a fetch (no selection = no runs).
  async function checkRuns(chatId) {
    if (!el.button) return;
    if (!chatId) {
      mod.runs = [];
      updateButton();
      return;
    }
    mod.buttonChatId = chatId;
    let data;
    try {
      data = await api.subagentRuns(chatId);
    } catch (err) {
      logClientError("subagents run-list check", err);
      mod.runs = [];
      updateButton();
      return;
    }
    // A later chat switch may have already superseded this check.
    if (chatId !== mod.buttonChatId) return;
    mod.runs = (data && data.runs) || [];
    updateButton();
  }

  // -- open / close ---------------------------------------------------------

  // Open the dialog for `chatId`: fetch the run list, render one tab
  // per run, and render the latest run's transcript (the runs list is
  // oldest-first, so the last entry is the most recent).
  async function open(chatId) {
    if (!chatId) return;
    mod.open = true;
    mod.openGen += 1;
    const gen = mod.openGen;
    mod.chatId = chatId;
    mod.buttonChatId = chatId;
    mod.runs = [];
    mod.eventsByRun = {};
    mod.selectedRunId = null;
    mod.selectedView = "log";
    setHidden(el.dialog, false);
    clear(el.tabs);
    runHeaderModule.resetRunHeader();
    resultModule.resetResult();
    clear(el.events);
    applyView();
    try {
      const data = await api.subagentRuns(chatId);
      if (!isCurrent(gen)) return;
      mod.runs = (data && data.runs) || [];
      if (!mod.runs.length) {
        // The chat lost its runs between the button click and the
        // fetch: close with the (empty) list rather than show an
        // empty dialog.
        close();
        return;
      }
      const latest = mod.runs[mod.runs.length - 1];
      renderTabs();
      selectRun(latest.id, gen);
    } catch (err) {
      logClientError("subagents dialog open", err);
      if (!isCurrent(gen)) return;
      close();
      toast("Could not load subagent runs.", "error");
    }
  }

  // Close the dialog and reset all per-open state (the next open
  // starts fresh: no cached events, no expansion state carried over).
  // The header button's visibility is re-evaluated from a fresh run
  // list of the chat the button check mirrors (the dialog's chat
  // while open) — the button must not disappear on close just
  // because the per-open state was cleared.
  function close() {
    const buttonChatId = mod.buttonChatId;
    mod.open = false;
    mod.openGen += 1;
    mod.chatId = null;
    mod.runs = [];
    mod.eventsByRun = {};
    mod.selectedRunId = null;
    mod.selectedView = "log";
    mod.buttonChatId = null;
    mod.seqTracker.reset();
    mod.expandedSeqs.clear();
    setHidden(el.dialog, true);
    // checkRuns refetches and updates the button from the fresh list
    // (a null selection hides it without a fetch; a failed fetch
    // hides it — the best-effort contract).
    checkRuns(buttonChatId);
  }

  // -- the run rail ----------------------------------------------------------

  // One entry per run (the partial's #subagents-tabs), styled after
  // the goal dialog's iteration rail (components.css .rail-pill) but laid out
  // like the shared two-line item stack (lists.css .item-stack, used by the
  // chat list and runs list): line 1 is the run's label (or its 1-based
  // ordinal), line 2 the dimmer status right-aligned (chat-subagents.css).
  // Dynamic — the entry set changes per open.
  function renderTabs() {
    clear(el.tabs);
    mod.runs.forEach((run, index) => {
      const button = h("button", {
        type: "button",
        class: "rail-pill subagent-rail-entry"
          + (run.id === mod.selectedRunId ? " selected" : ""),
        on: { click: () => selectRun(run.id, mod.openGen) },
      },
        h("span", { class: "subagent-rail-label",
                     text: run.label || ("Run " + (index + 1)) }),
        h("span", { class: "subagent-rail-status",
                     text: run.status || "running" }));
      el.tabs.appendChild(button);
    });
  }

  // Select a run's rail entry: toggle the active button, then render
  // that run's header block, prompt, and transcript (cached events
  // render without a refetch; a cache miss pages the whole history).
  function selectRun(runId, gen) {
    mod.selectedRunId = runId;
    const buttons = el.tabs.children;
    for (let i = 0; i < mod.runs.length && i < buttons.length; i++) {
      buttons[i].classList.toggle("selected", mod.runs[i].id === runId);
    }
    runHeaderModule.renderRunHeader(runById(runId));
    resultModule.renderResult(runById(runId));
    renderPrompt(runById(runId));
    renderTab(runId, gen);
  }

  // -- the Log / Result / Prompt view switch --------------------------------

  // The three views are mutually exclusive containers over the same
  // dialog section: the Log view (error line + transcript thread),
  // the Result view (the sibling module's report/placeholder
  // container), or the Prompt view (the brief, preformatted). The
  // transcript keeps rendering into its container regardless of the
  // visible view (the cache and live-append discipline is
  // view-independent); only visibility toggles.
  function applyView() {
    const log = mod.selectedView === "log";
    setHidden(el.events, !log);
    setHidden(el.prompt, mod.selectedView !== "prompt");
    setHidden(el.result, mod.selectedView !== "result");
    if (el.tabLog) {
      el.tabLog.classList.toggle("active", log);
    }
    if (el.tabResult) {
      el.tabResult.classList.toggle("active",
        mod.selectedView === "result");
    }
    if (el.tabPrompt) {
      el.tabPrompt.classList.toggle("active",
        mod.selectedView === "prompt");
    }
  }

  function selectView(view) {
    mod.selectedView = view;
    applyView();
  }


  // The sibling modules own the error line (chat-subagents-header.js)
  // and the Result view's contents (chat-subagents-result.js); this
  // module only calls renderRunHeader / resetRunHeader and
  // renderResult / resetResult on selection / refresh.

  // The Prompt view: the run's full brief as preformatted text (the
  // prompt the run was spawned with). An empty brief renders a muted
  // placeholder rather than an empty box.
  function renderPrompt(run) {
    el.prompt.textContent = (run && run.brief)
      ? run.brief : "(no brief recorded)";
  }

  // -- the transcript thread -------------------------------------------------

  // Render one run's transcript: the cached rows when present (a tab
  // switch re-renders without a refetch), otherwise page the whole
  // history through the events endpoint. The dedupe tracker is
  // seeded with the replayed seqs BEFORE any live append can land, so
  // an event that arrives mid-fetch is not appended twice.
  async function renderTab(runId, gen) {
    clear(el.events);
    mod.groupCell = { value: undefined };
    const cached = mod.eventsByRun[runId];
    if (cached) {
      seedAndRender(cached);
      return;
    }
    let events;
    try {
      events = await api.fetchAllEvents(
        (after) => api.subagentEvents(mod.chatId, runId, after));
    } catch (err) {
      logClientError("subagents transcript load", err);
      if (!isCurrent(gen) || mod.selectedRunId !== runId) return;
      toast("Could not load the run transcript.", "error");
      return;
    }
    if (!isCurrent(gen) || mod.selectedRunId !== runId) return;
    mod.eventsByRun[runId] = events;
    seedAndRender(events);
  }

  // Seed the dedupe tracker with the full row list, then render it.
  function seedAndRender(events) {
    mod.seqTracker.reset();
    const stick = isAtBottom(el.events);
    for (const event of events) {
      // Dedupe through the tracker (a row can only appear once in a
      // full history page) and render only what the tracker accepts —
      // the same shouldProcess gate the live appends use.
      if (!mod.seqTracker.shouldProcess(event)) continue;
      appendEventNode(event, stick);
    }
    scrollBottom(el.events);
  }

  // Append one row to the open tab's thread. The shared renderer
  // returns null for empty model messages and may return a non-Node
  // on an unexpected payload shape: skip (and log) rather than throw
  // a DOMException mid-render (the goal dialog's guard).
  function appendEventNode(event, stick) {
    const div = buildLogEventNode(event,
      Object.assign({ group: mod.groupCell }, expandDeps));
    if (!div) return;
    if (!isNode(div)) {
      logClientError("subagents dialog event append", new Error(
        "buildLogEventNode returned a non-Node for kind "
        + String(event && event.kind)));
      return;
    }
    el.events.appendChild(div);
    if (stick) scrollBottom(el.events);
  }

  // -- live streaming --------------------------------------------------------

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
    if (chatId !== mod.chatId) return false;
    if (runById(runId)) {
      // A known run of the open dialog: the dialog consumed this
      // event (no run-list refresh — the live discipline is
      // patch-in-place, refetch only on reconnect). Dedupe through
      // the seq tracker (a row the open tab's paged render already
      // covered, or that was just patched in, is dropped) and keep
      // the cached transcript in sync when the tab is not the open
      // one, so a later tab switch renders from cache.
      if (!mod.seqTracker.shouldProcess(event)) return true;
      const cached = mod.eventsByRun[runId];
      if (cached) cached.push(event);
    } else if (!mod.open) {
      // The dialog is closed: the event only refreshes the button's
      // run list (the caller does it on `false`).
      return false;
    }
    // The open tab of the dialog: patch in place (no refetch).
    if (runId === mod.selectedRunId) {
      appendEventNode(event, isAtBottom(el.events));
    }
    return true;
  }

  // Re-fetch the run list of the open chat (a `subagent_message`
  // event for a run the dialog is not showing means the run's
  // status/report may have changed). Refreshes the tab labels, the
  // open tab's header block, and the button visibility. A failed
  // fetch keeps the previous list (the next event retries).
  async function refreshRuns() {
    if (!mod.open || !mod.chatId) {
      // Dialog closed: refresh the button's visibility for the chat
      // the button check last ran against (a run's creation/terminal
      // transition can happen while the dialog is closed).
      if (el.button) await checkRuns(mod.buttonChatId);
      return;
    }
    const gen = mod.openGen;
    const chatId = mod.chatId;
    let data;
    try {
      data = await api.subagentRuns(chatId);
    } catch (err) {
      logClientError("subagents runs refresh", err);
      return;
    }
    if (!isCurrent(gen) || mod.chatId !== chatId) return;
    const knownIds = new Set(mod.runs.map((r) => r.id));
    mod.runs = (data && data.runs) || [];
    const selected = runById(mod.selectedRunId);
    if (!selected) {
      if (!mod.runs.length) {
        // The chat lost its runs: close rather than show an empty tab
        // strip (the open path's empty-list guard).
        close();
        return;
      }
      // No selection (or the selected run vanished): select the latest
      // run so the dialog always shows one run's transcript.
      const latest = mod.runs[mod.runs.length - 1];
      mod.selectedRunId = latest.id;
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
        && mod.eventsByRun[selected.id] === undefined) {
      renderTab(selected.id, gen);
    }
    updateButton();
  }

  function wire() {
    // The close button is icon-only (the partial owns its aria-label
    // + title): paint the x-mark glyph via the shared trusted-markup
    // innerHTML pattern (the .icon guard keeps a re-wire from
    // duplicating it), same as the board dialog close buttons.
    if (el.close && !el.close.querySelector(".icon")) {
      el.close.innerHTML = icon("x-mark");
    }
    if (el.close) {
      el.close.addEventListener("click", close);
    }
    if (el.tabLog) {
      el.tabLog.addEventListener("click", () => selectView("log"));
    }
    if (el.tabResult) {
      el.tabResult.addEventListener("click", () => selectView("result"));
    }
    if (el.tabPrompt) {
      el.tabPrompt.addEventListener("click", () => selectView("prompt"));
    }
  }

  wire();

  function isOpen() { return mod.open; }

  return { open, close, isOpen, refreshRuns, checkRuns,
           appendLiveEvent, updateButton };
}
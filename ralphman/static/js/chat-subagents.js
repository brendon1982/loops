"use strict";

// The chat view's subagents dialog: the header button (visible only
// when the open chat has at least one subagent run) and a
// tab-per-run transcript viewer mirroring the goal dialog's iteration
// tabs. Each tab shows the run's header block (brief, error, the
// delivered report) plus the run's full persisted transcript,
// projected server-side into the canonical event-view row shape
// (chats/subagent_projection.py) and rendered through the shared log
// event renderer (log-renderer.js buildLogEventNode).
//
// Live discipline matches the goal dialog: the server publishes
// `subagent_message` (payload {chatId, runId, event}) on the chat's
// own channel at append time; the dialog patches the open tab in
// place (deduped by seq) and refetches only on tab render / dialog
// open / reconnect. An event for a known run that is not the open
// tab keeps that run's cached transcript in sync (a later tab switch
// renders from cache); events that arrive while the dialog is closed
// refresh the run list so the header button's visibility follows the
// runs' status changes.
//
// Plain browser script (no modules): loaded after chat-actions.js and
// before chat.js in foot.html / tests/load.js, so its top-level
// factory declaration is visible to chat.js in the shared scope.
//
// Closure dependencies are explicit (createChatSubagentsModule(deps)):
//   api    — the shared API client (same object chat.js uses).
//   state  — the chat module's state object (kept for future shared
//            state; the guards today read only the module's own
//            open/generation fields).
//   callbacks.setMessage — the chat module's status-line writer.
//
// The module resolves its own elements by id (registry.js
// convention): chat.js never extends its own element map for the
// dialog. h / setHidden / clear / byId / isAtBottom / scrollBottom
// (dom.js), isNode / logClientError (dom.js), createSeqTracker
// (dom.js) and buildLogEventNode (log-renderer.js) are shared globals.

function createChatSubagentsModule(deps) {
  const { api, callbacks } = deps;

  // The dialog's own elements (resolved once; the partial is static).
  const el = {
    button: byId("btn-subagents-chat"),
    dialog: byId("subagents-dialog"),
    close: byId("btn-subagents-close"),
    tabs: byId("subagents-tabs"),
    runHeader: byId("subagent-run-header"),
    brief: byId("subagent-run-brief"),
    error: byId("subagent-run-error"),
    report: byId("subagent-run-report"),
    events: byId("subagent-events"),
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
    setHidden(el.dialog, false);
    clear(el.tabs);
    resetRunHeader();
    clear(el.events);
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
      if (callbacks && callbacks.setMessage) {
        callbacks.setMessage("Could not load subagent runs.", "error");
      }
    }
  }

  // Close the dialog and reset all per-open state (the next open
  // starts fresh: no cached events, no expansion state carried over).
  function close() {
    mod.open = false;
    mod.openGen += 1;
    mod.chatId = null;
    mod.runs = [];
    mod.eventsByRun = {};
    mod.selectedRunId = null;
    mod.buttonChatId = null;
    mod.seqTracker.reset();
    mod.expandedSeqs.clear();
    setHidden(el.dialog, true);
    updateButton();
  }

  // -- the tab strip ---------------------------------------------------------

  // One tab per run (the partial's #subagents-tabs): the label is the
  // run's label (or its 1-based ordinal) plus the status. Dynamic —
  // wireTabs does not apply (the tab set changes per open); the
  // buttons reuse the board dialog tab styling (.board-tab).
  function renderTabs() {
    clear(el.tabs);
    mod.runs.forEach((run, index) => {
      const button = h("button", {
        type: "button",
        class: "board-tab"
          + (run.id === mod.selectedRunId ? " active" : ""),
        text: tabLabel(run, index),
        on: { click: () => selectRun(run.id, mod.openGen) },
      });
      el.tabs.appendChild(button);
    });
  }

  function tabLabel(run, index) {
    const name = run.label || ("Run " + (index + 1));
    return name + " · " + (run.status || "running");
  }

  // Select a run's tab: toggle the active button, then render that
  // run's header block and transcript (cached events render without a
  // refetch; a cache miss pages the whole history).
  function selectRun(runId, gen) {
    mod.selectedRunId = runId;
    const buttons = el.tabs.children;
    for (let i = 0; i < mod.runs.length && i < buttons.length; i++) {
      buttons[i].classList.toggle("active", mod.runs[i].id === runId);
    }
    renderRunHeader(runById(runId));
    renderTab(runId, gen);
  }

  // -- the run header block --------------------------------------------------

  function resetRunHeader() {
    setHidden(el.runHeader, true);
    el.brief.textContent = "";
    el.error.textContent = "";
    clear(el.report);
  }

  // The header shows the run's brief, its error (terminal failures),
  // and the delivered report payload — the same fields the parent
  // transcript's digest renders (subagent/digest.py). Every block is
  // hidden when absent; the whole header hides when there is nothing
  // to show.
  function renderRunHeader(run) {
    resetRunHeader();
    if (!run) return;
    let shown = false;
    if (run.brief) {
      el.brief.textContent = run.brief;
      setHidden(el.brief, false);
      shown = true;
    }
    if (run.error) {
      el.error.textContent = run.error;
      setHidden(el.error, false);
      shown = true;
    }
    const blocks = reportBlocks(run.report);
    if (blocks.length) {
      for (const block of blocks) el.report.appendChild(block);
      setHidden(el.report, false);
      shown = true;
    }
    setHidden(el.runHeader, !shown);
  }

  // The report payload as plain-text blocks (label + value lines),
  // mirroring the digest's field set. Empty fields degrade to
  // nothing; a malformed payload renders no blocks (never a crash).
  function reportBlocks(report) {
    if (!report || typeof report !== "object") return [];
    const blocks = [];
    const summary = String(report.summary || "").trim();
    if (summary) {
      blocks.push(h("p", { class: "subagent-report-block" },
        h("strong", { text: "Summary:" }),
        h("span", { class: "subagent-report-value", text: "\n" + summary })));
    }
    const files = (report.files_touched || [])
      .map((f) => String(f || "")).filter(Boolean);
    if (files.length) {
      blocks.push(h("p", { class: "subagent-report-block" },
        h("strong", { text: "Files touched:" }),
        h("span", { class: "subagent-report-value",
          text: "\n" + files.map((f) => "- " + f).join("\n") })));
    }
    const tests = String(report.test_results || "").trim();
    if (tests) {
      blocks.push(h("p", { class: "subagent-report-block" },
        h("strong", { text: "Tests:" }),
        h("span", { class: "subagent-report-value", text: "\n" + tests })));
    }
    const questions = (report.open_questions || [])
      .map((q) => String(q || "")).filter(Boolean);
    if (questions.length) {
      blocks.push(h("p", { class: "subagent-report-block" },
        h("strong", { text: "Open questions:" }),
        h("span", { class: "subagent-report-value",
          text: "\n" + questions.map((q) => "- " + q).join("\n") })));
    }
    return blocks;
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
      if (callbacks && callbacks.setMessage) {
        callbacks.setMessage("Could not load the run transcript.",
          "error");
      }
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
      renderRunHeader(latest);
      renderTab(latest.id, gen);
      updateButton();
      return;
    }
    renderTabs();
    renderRunHeader(selected);
    // A run that joined the list after the dialog opened: render its
    // tab's transcript so the thread matches the (new) selection.
    if (!knownIds.has(selected.id)
        && mod.eventsByRun[selected.id] === undefined) {
      renderTab(selected.id, gen);
    }
    updateButton();
  }

  function wire() {
    if (el.close) {
      el.close.addEventListener("click", close);
    }
  }

  wire();

  function isOpen() { return mod.open; }

  return { open, close, isOpen, refreshRuns, checkRuns,
           appendLiveEvent, updateButton };
}
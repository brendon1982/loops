"use strict";

// Board view: a five-column Kanban (backlog, to-do, wip, done, failed)
// plus a chat-style card detail panel.
//
// The server is the source of truth: every mutation goes through the
// board API and the UI reconciles from `board`-channel SSE events
// (card_created / card_updated / card_moved / card_deleted /
// scheduler_status). The card detail replays events from the goal DB
// (GET /api/board/cards/<id>/events) and appends live rows from the
// `card-<id>` SSE channel, deduped by seq — the same replay/dedupe
// pattern chat.js uses.

function createBoardModule(deps) {
  const { api, el, confirm: confirmFn, stream } = deps;

  const COLUMNS = ["backlog", "todo", "wip", "done", "failed"];
  const COLUMN_LABELS = {
    backlog: "Backlog", todo: "To-do", wip: "Wip",
    done: "Done", failed: "Failed",
  };
  const REASON_LABELS = {
    create: "created", user: "moved by user", scheduler: "scheduler",
    recovery: "recovery", stop: "stopped",
  };
  const DESC_MAX = 160;

  const state = {
    columns: { backlog: [], todo: [], wip: [], done: [], failed: [] },
    selected: null,        // id of the card whose detail panel is open
    scheduler: { running: false, currentCardId: null },
    seenSeqs: new Set(),   // event seqs already rendered (dedupe on replay)
    expandedSeqs: new Set(), // per-event expansion state for tool bubbles
    lastSeq: 0,            // high-water mark of rendered events
    editing: false,        // the detail panel is in edit mode
    tab: "events",         // "events" | "history"
    dragging: null,        // { id, from } while a drag is in flight
  };

  // -- helpers -------------------------------------------------------------

  function findCard(id) {
    for (const column of COLUMNS) {
      const card = state.columns[column].find((c) => c.id === id);
      if (card) return card;
    }
    return null;
  }

  function truncate(text, max) {
    text = String(text || "").replace(/\s+/g, " ").trim();
    return text.length > max ? text.slice(0, max - 1) + "\u2026" : text;
  }

  function formatDate(epochSeconds) {
    if (!epochSeconds) return "";
    const date = new Date(epochSeconds * 1000);
    return date.toLocaleDateString() + " " + date.toLocaleTimeString();
  }

  function setMessage(text, severity) {
    el.boardMessage.textContent = text || "";
    el.boardMessage.classList.remove("error", "warning");
    if (severity === "error" || severity === "warning") {
      el.boardMessage.classList.add(severity);
    }
  }

  // -- board rendering ------------------------------------------------------

  function renderBoard() {
    for (const column of COLUMNS) {
      const list = el.boardColumns[column];
      if (!list) continue;
      list.innerHTML = "";
      for (const card of state.columns[column]) {
        list.appendChild(buildCard(card, column));
      }
    }
    renderScheduler();
  }

  function buildCard(card, column) {
    const div = document.createElement("div");
    div.className = "board-card board-card-" + column;
    div.dataset.cardId = card.id;
    div.dataset.column = column;
    // Backlog and to-do cards can be dragged; wip/done/failed are read-only.
    const draggable = column === "backlog" || column === "todo";
    if (draggable) {
      div.draggable = true;
      div.addEventListener("dragstart", (event) => onDragStart(event, card, column));
      div.addEventListener("dragend", onDragEnd);
    }
    const title = document.createElement("div");
    title.className = "board-card-title";
    title.textContent = card.title || "(untitled)";
    div.appendChild(title);
    if (card.description) {
      const desc = document.createElement("div");
      desc.className = "board-card-desc";
      desc.textContent = truncate(card.description, DESC_MAX);
      div.appendChild(desc);
    }
    if (column === "wip") {
      // The Stop button appears only while this card's loop is running.
      const stop = document.createElement("button");
      stop.type = "button";
      stop.className = "danger board-card-stop";
      stop.textContent = "Stop";
      stop.addEventListener("click", (event) => {
        event.stopPropagation();
        stopCard(card.id);
      });
      div.appendChild(stop);
    }
    if (column === "backlog") {
      const del = document.createElement("button");
      del.type = "button";
      del.className = "danger board-card-delete";
      del.textContent = "Delete";
      del.addEventListener("click", (event) => {
        event.stopPropagation();
        remove(card.id);
      });
      div.appendChild(del);
    }
    // Clicking a card opens its detail panel (backlog cards open in edit
    // mode; every other column is read-only).
    div.addEventListener("click", () => open(card.id));
    return div;
  }

  // -- drag and drop --------------------------------------------------------

  function onDragStart(event, card, column) {
    state.dragging = { id: card.id, from: column };
    if (event.dataTransfer) {
      try {
        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("text/plain", card.id);
      } catch (err) { /* older test doubles may lack setData */ }
    }
  }

  function onDragEnd() {
    state.dragging = null;
  }

  function onDragOver(event, column) {
    if (!state.dragging) return;
    if (event.preventDefault) event.preventDefault();
    if (event.dataTransfer) {
      try { event.dataTransfer.dropEffect = "move"; } catch (err) { /* ignore */ }
    }
  }

  function onDrop(event, column) {
    if (!state.dragging) return;
    if (event.preventDefault) event.preventDefault();
    const drag = state.dragging;
    state.dragging = null;
    const card = findCard(drag.id);
    // Dropping a card back where it started is a no-op (no move call).
    // A card that moved columns mid-drag (e.g. the scheduler picked it
    // up) is still sent: the server is authoritative and refuses it.
    if (card && card.column === column && drag.from === column) return;
    move(drag.id, column);
  }

  // -- moves -----------------------------------------------------------------

  // Position for a card dropped at the end of `column`: past the last
  // card currently there. The server inserts at the midpoint between
  // neighbours (or appends when the slot is past the end), so sending
  // last.position + 1 keeps the drop order deterministic.
  function endPosition(column) {
    const cards = state.columns[column] || [];
    const last = cards[cards.length - 1];
    return last ? last.position + 1 : 1;
  }

  // Move a card to a column (appended at the end). The server is
  // authoritative: on success the SSE `card_moved` event re-renders the
  // board; on failure the error is shown and the next refresh reconciles.
  async function move(cardId, column, position) {
    if (position === undefined) position = endPosition(column);
    try {
      await api.moveCard(cardId, column, position);
      setMessage("");
    } catch (err) {
      // Refresh first, then report: syncPanels() clears the message line
      // when nothing is selected, which would swallow the error.
      await refresh();
      setMessage(err.message, "error");
    }
  }

  // -- scheduler controls ----------------------------------------------------

  function renderScheduler() {
    const running = Boolean(state.scheduler.running);
    if (el.btnSchedulerStart) el.btnSchedulerStart.disabled = running;
    if (el.btnSchedulerStop) el.btnSchedulerStop.disabled = !running;
    if (el.schedulerStatus) {
      const current = state.scheduler.currentCardId;
      const card = current ? findCard(current) : null;
      el.schedulerStatus.textContent = running
        ? "Scheduler running" + (card ? ": " + card.title : "")
        : "Scheduler stopped";
      el.schedulerStatus.classList.toggle("running", running);
    }
  }

  // Fetch the scheduler status and re-render the controls. Exposed so
  // main.js can poll it while the board view is active.
  async function refreshScheduler() {
    try {
      state.scheduler = await api.schedulerStatus();
    } catch (err) {
      // Keep the last known status; the board refresh will retry.
      return;
    }
    renderScheduler();
  }

  // The server publishes a `scheduler_status` board event on start/stop,
  // which reconciles the controls via refresh(); the local status update
  // here is only a fallback for when the SSE channel is not attached.
  async function startScheduler() {
    try {
      await api.startScheduler();
      setMessage("");
      state.scheduler.running = true;
      renderScheduler();
    } catch (err) {
      setMessage(err.message, "error");
    }
    await refreshScheduler();
  }

  async function stopScheduler() {
    try {
      await api.stopScheduler();
      setMessage("");
      state.scheduler.running = false;
      renderScheduler();
    } catch (err) {
      setMessage(err.message, "error");
    }
    await refreshScheduler();
  }

  async function stopCard(cardId) {
    try {
      await api.stopCard(cardId);
      setMessage("Loop stop requested.");
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  // -- card detail: events ---------------------------------------------------

  // Append one goal event to the detail thread, skipping seqs already
  // rendered (the SSE channel and the paged replay can overlap).
  function appendEvent(event) {
    if (event.seq !== undefined) {
      if (state.seenSeqs.has(event.seq)) return;
      state.seenSeqs.add(event.seq);
      if (event.seq > state.lastSeq) state.lastSeq = event.seq;
    }
    const div = buildEventNode(event);
    if (!div) return;
    const stick = isAtBottom(el.boardEvents);
    el.boardEvents.appendChild(div);
    if (stick) scrollBottom(el.boardEvents);
  }

  function isAtBottom(node) {
    return node.scrollHeight - node.scrollTop - node.clientHeight <= 40;
  }

  function scrollBottom(node) {
    node.scrollTop = node.scrollHeight;
  }

  // Build one event bubble. Returns null for kinds with nothing to show
  // (e.g. the system prompt is available in the goal text, not the thread).
  // Build one event bubble. Returns null for kinds with nothing to show
  // (e.g. the system prompt is available in the goal text, not the thread).
  // Tool-call bubbles are returned bare (they carry their own wrapper);
  // every other kind is wrapped in a labelled, kind-styled node.
  function buildEventNode(event) {
    const kind = event.kind;
    const payload = event.payload || {};
    switch (kind) {
      case "model_message": {
        if (!payload.content && !(payload.tool_calls || []).length) return null;
        const wrapper = buildEventWrapper(event, "model_message");
        if (payload.content) {
          wrapper.appendChild(textNode("board-event-body", payload.content));
        }
        for (const call of payload.tool_calls || []) {
          wrapper.appendChild(buildToolCallBubble(event, call));
        }
        return wrapper;
      }
      case "tool_call":
        return buildToolCallBubble(event, {
          name: payload.name, arguments: payload.arguments,
          command: payload.command,
        });
      case "tool_result": {
        const summary = "\u2713 " + truncate(payload.name || "tool", 60)
          + (payload.exit_code !== undefined && payload.exit_code !== null
            ? " \u2192 exit " + payload.exit_code : "");
        return buildCollapsible(event, summary, String(payload.result || ""));
      }
      case "duplicate_warning": {
        const wrapper = buildEventWrapper(event, "warning");
        wrapper.appendChild(textNode("board-event-body",
          "Repeated tool call: " + (payload.command || "unknown")
          + " (\u00d7" + (payload.count || 1) + ")"));
        return wrapper;
      }
      case "duplicate_blocked":
      case "stuck": {
        const wrapper = buildEventWrapper(event, "error");
        wrapper.appendChild(textNode("board-event-body",
          (kind === "stuck" ? "Stuck on: " : "Duplicate tool call blocked: ")
          + (payload.command || "unknown")));
        return wrapper;
      }
      case "complete": {
        const wrapper = buildEventWrapper(event, "ok");
        wrapper.appendChild(textNode("board-event-body",
          "Complete. " + (payload.content || "")));
        return wrapper;
      }
      case "blocked": {
        const wrapper = buildEventWrapper(event, "error");
        wrapper.appendChild(textNode("board-event-body",
          "Blocked. " + (payload.content || payload.reason || "")));
        return wrapper;
      }
      case "error": {
        const wrapper = buildEventWrapper(event, "error");
        wrapper.appendChild(textNode("board-event-body",
          payload.error || "The loop failed."));
        return wrapper;
      }
      case "iteration_start": {
        const wrapper = buildEventWrapper(event, "note");
        wrapper.appendChild(textNode("board-event-body",
          "Iteration " + (event.iteration || 0) + " started"
          + (payload.model ? " (" + payload.model + ")" : "") + "."));
        return wrapper;
      }
      case "iteration_end": {
        const wrapper = buildEventWrapper(event, "note");
        wrapper.appendChild(textNode("board-event-body",
          "Iteration " + (event.iteration || 0) + " ended ("
          + (payload.status || "?") + ")."));
        return wrapper;
      }
      case "progress_phase":
      case "reflection":
      case "no_action":
      case "empty_response":
      case "truncated_tool_call":
      case "truncated_tool_call_gave_up":
      case "complete_ignored":
      case "blocked_ignored":
      case "step_limit":
      case "max_iterations":
      case "stopped": {
        const wrapper = buildEventWrapper(event, "note");
        wrapper.appendChild(textNode("board-event-body", noteText(kind, payload)));
        return wrapper;
      }
      default:
        // system_prompt and anything unknown: nothing to render inline.
        return null;
    }
  }

  // A labelled, kind-styled wrapper for non-collapsible events.
  // `style` is the severity class suffix (model_message, warning, error,
  // ok, note); the raw kind is kept as a class too for CSS hooks.
  function buildEventWrapper(event, style) {
    const wrapper = document.createElement("div");
    wrapper.className = "board-event board-event-" + event.kind
      + " board-event-" + style;
    const label = document.createElement("div");
    label.className = "board-event-label";
    label.textContent = "iter " + (event.iteration || 0)
      + (event.step ? " \u00b7 step " + event.step : "");
    wrapper.appendChild(label);
    return wrapper;
  }

  function noteText(kind, payload) {
    switch (kind) {
      case "progress_phase":
        return "Progress phase: updating PROGRESS.md.";
      case "reflection":
        return "Reflecting on blocked command: " + (payload.command || "");
      case "no_action":
        return "No action taken.";
      case "empty_response":
        return "The model returned an empty response.";
      case "truncated_tool_call":
        return "Truncated tool call; retrying.";
      case "truncated_tool_call_gave_up":
        return "Truncated tool call gave up.";
      case "complete_ignored":
        return "Complete marker ignored (not the final step).";
      case "blocked_ignored":
        return "Blocked marker ignored (not the final step).";
      case "step_limit":
        return "Step limit reached.";
      case "max_iterations":
        return "Maximum iterations reached.";
      case "stopped":
        return "Loop stopped (" + (payload.reason || "cancel requested") + ").";
      default:
        return kind;
    }
  }

  function textNode(className, text) {
    const node = document.createElement("pre");
    node.className = className;
    node.textContent = text;
    return node;
  }

  // A collapsed tool-call bubble: one summary line, full payload on
  // expand. Expansion state is tracked per event seq so a full re-render
  // (reconnect refetch) restores what the user had open.
  function buildToolCallBubble(event, call) {
    const name = call.name || "tool";
    let args = call.arguments;
    if (typeof args === "string") {
      try { args = JSON.parse(args); } catch (err) { /* keep raw */ }
    }
    let hint = "";
    if (typeof call.command === "string") hint = call.command;
    else if (args && typeof args === "object") {
      for (const key of ["path", "file_path", "filename"]) {
        if (typeof args[key] === "string") { hint = args[key]; break; }
      }
      if (!hint) {
        try { hint = JSON.stringify(args); } catch (err) { hint = ""; }
      }
    }
    const summary = "\ud83d\udd27 " + name + (hint ? " \u2014 " + truncate(hint, 120) : "");
    let detail;
    try {
      detail = "tool_call: " + name + "\n"
        + (typeof args === "string" ? args : JSON.stringify(args, null, 2));
    } catch (err) {
      detail = "tool_call: " + name;
    }
    return buildCollapsible(event, summary, detail);
  }

  function buildCollapsible(event, summaryText, detailText) {
    const expanded = event.seq !== undefined
      && state.expandedSeqs.has(event.seq);
    const div = document.createElement("div");
    div.className = "board-event board-event-collapsible";
    const label = document.createElement("div");
    label.className = "board-event-label";
    label.textContent = "iter " + (event.iteration || 0)
      + (event.step ? " \u00b7 step " + event.step : "");
    div.appendChild(label);
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "board-event-summary";
    toggle.textContent = summaryText;
    const body = document.createElement("pre");
    body.className = "board-event-body board-event-detail";
    body.textContent = detailText;
    body.hidden = !expanded;
    const expand = () => {
      body.hidden = !body.hidden;
      toggle.setAttribute("aria-expanded", body.hidden ? "false" : "true");
      if (event.seq !== undefined) {
        if (body.hidden) state.expandedSeqs.delete(event.seq);
        else state.expandedSeqs.add(event.seq);
      }
    };
    toggle.addEventListener("click", expand);
    div.addEventListener("click", (e) => {
      if (e.target === toggle) return;
      expand();
    });
    toggle.setAttribute("aria-expanded", expanded ? "true" : "false");
    div.appendChild(toggle);
    div.appendChild(body);
    return div;
  }

  // Full re-render of the events thread (open card, reconnect refetch).
  function renderEvents(events) {
    el.boardEvents.innerHTML = "";
    state.seenSeqs.clear();
    state.lastSeq = 0;
    for (const event of events) appendEvent(event);
    scrollBottom(el.boardEvents);
  }

  // -- card detail: history --------------------------------------------------

  function renderHistory(rows) {
    el.boardHistory.innerHTML = "";
    if (!rows || rows.length === 0) {
      el.boardHistory.appendChild(textNode("board-history-empty",
        "No history yet."));
      return;
    }
    for (const row of rows) {
      const div = document.createElement("div");
      div.className = "board-history-row";
      const from = row.from_column ? COLUMN_LABELS[row.from_column] || row.from_column : "\u2014";
      const to = COLUMN_LABELS[row.to_column] || row.to_column;
      const reason = REASON_LABELS[row.reason] || row.reason || "?";
      let text = formatDate(row.created) + " \u2014 " + from + " \u2192 " + to
        + " (" + reason + ")";
      if (row.exit_status) text += " \u00b7 " + row.exit_status;
      if (row.error) text += " \u00b7 " + row.error;
      div.appendChild(textNode("board-history-text", text));
      el.boardHistory.appendChild(div);
    }
  }

  async function loadHistory(cardId) {
    try {
      const data = await api.cardHistory(cardId);
      renderHistory(data.history || []);
    } catch (err) {
      el.boardHistory.innerHTML = "";
      el.boardHistory.appendChild(textNode("board-history-empty",
        err.message));
    }
  }

  // -- tabs -------------------------------------------------------------------

  function setTab(tab) {
    state.tab = tab === "history" ? "history" : "events";
    el.boardTabEvents.classList.toggle("active", state.tab === "events");
    el.boardTabHistory.classList.toggle("active", state.tab === "history");
    el.boardEvents.toggleAttribute("hidden", state.tab !== "events");
    el.boardHistory.toggleAttribute("hidden", state.tab !== "history");
    if (state.tab === "history" && state.selected) {
      loadHistory(state.selected);
    }
  }

  // -- card detail: open/close ------------------------------------------------

  function setDetailVisible(visible) {
    el.boardDetailEmpty.toggleAttribute("hidden", visible);
    el.boardDetail.toggleAttribute("hidden", !visible);
  }

  function syncPanels() {
    if (el.btnDeleteCard) el.btnDeleteCard.disabled = !state.selected;
    if (!state.selected) {
      setDetailVisible(false);
      state.seenSeqs.clear();
      state.expandedSeqs.clear();
      state.lastSeq = 0;
      state.editing = false;
      el.boardTitle.textContent = "Card";
      el.boardEvents.innerHTML = "";
      el.boardHistory.innerHTML = "";
      setMessage("");
      return;
    }
    setDetailVisible(true);
  }

  // Open a card's detail panel: fetch the card (goal text included),
  // replay its events, and attach the `card-<id>` SSE channel. Backlog
  // cards open in edit mode; every other column is read-only.
  async function open(cardId) {
    try {
      const card = await api.getCard(cardId);
      state.selected = cardId;
      state.editing = card.column === "backlog";
      state.expandedSeqs.clear();
      el.boardTitle.textContent = card.title || "Card";
      renderEditForm(card);
      const data = await api.cardEvents(cardId, 0);
      renderEvents(data.events || []);
      setTab("events");
      attachStreams();
      syncPanels();
      setMessage("");
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  function close() {
    state.selected = null;
    attachStreams();
    syncPanels();
  }

  // -- backlog editing ---------------------------------------------------------

  function renderEditForm(card) {
    const editable = card.column === "backlog";
    el.boardEditForm.toggleAttribute("hidden", !state.editing || !editable);
    el.boardEditTitle.value = card.title || "";
    el.boardEditDescription.value = card.description || "";
    // The goal textarea holds the raw goal text (title line + body),
    // exactly as the server stores it; saving sends it back verbatim.
    const goal = card.goal || {};
    const body = goal.body || "";
    el.boardEditGoal.value = body ? (goal.title || card.title || "") + "\n" + body
      : (goal.title || card.title || "");
  }

  async function saveEdit() {
    if (!state.selected) return;
    const title = el.boardEditTitle.value.trim();
    if (!title) {
      setMessage("Card title must not be empty.", "error");
      return;
    }
    try {
      await api.updateCard(state.selected, {
        title,
        description: el.boardEditDescription.value,
        goal: el.boardEditGoal.value,
      });
      state.editing = false;
      el.boardTitle.textContent = title;
      setMessage("");
      await refresh();
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  function toggleEdit() {
    if (!state.selected) return;
    const card = findCard(state.selected);
    if (!card || card.column !== "backlog") return;
    state.editing = !state.editing;
    renderEditForm(card);
  }

  // -- create / delete ----------------------------------------------------------

  async function create() {
    const title = el.boardNewTitle.value.trim();
    if (!title) {
      setMessage("Card title must not be empty.", "error");
      return;
    }
    try {
      const card = await api.createCard(title, el.boardNewDescription.value,
        el.boardNewGoal.value);
      el.boardNewTitle.value = "";
      el.boardNewDescription.value = "";
      el.boardNewGoal.value = "";
      setMessage("");
      await refresh();
      await open(card.id);
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  async function remove(cardId) {
    const card = findCard(cardId);
    const ok = await confirmFn("Delete this card?\n\""
      + ((card && card.title) || cardId) + "\" will be removed permanently.");
    if (!ok) return;
    try {
      await api.deleteCard(cardId);
      if (state.selected === cardId) close();
      await refresh();
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  // -- SSE wiring ----------------------------------------------------------------

  function wireStream() {
    if (!stream) return;
    // Board channel: card lifecycle and scheduler status. The server is
    // authoritative — every event triggers a refresh so the board always
    // reflects the database, not the local mutation.
    stream.subscribe("board", (payload) => {
      const type = payload && payload.type;
      const data = payload && payload.data;
      if (type === "card_deleted" && data && data.cardId === state.selected) {
        close();
      }
      if (type === "scheduler_status" && data) {
        state.scheduler = {
          running: Boolean(data.running),
          currentCardId: data.currentCardId || null,
        };
        renderScheduler();
      }
      refresh();
    });
    // Card channel: new goal-DB event rows for the selected card. The
    // channel is per-card, so every event belongs to the selected card;
    // dedupe by seq handles overlap with the paged replay.
    stream.subscribe("card_event", (event) => {
      if (!state.selected || !event) return;
      appendEvent(event);
      if (isRunningKind(event.kind)) setRunning(true);
      if (TERMINAL_KINDS.has(event.kind)) setRunning(false);
    });
  }

  // Attach the stream's board channel for the selected card. The board
  // channel (card lifecycle + scheduler status) is attached once at wire
  // time; the per-card channel follows the selection. Only one channel
  // can be open at a time, so the per-card channel takes precedence
  // while a card is selected; board-level events are reconciled by the
  // periodic refresh instead.
  function attachStreams() {
    if (!stream) return;
    stream.attachChannel(state.selected ? "card-" + state.selected : "board");
  }

  const RUNNING_KINDS = new Set([
    "iteration_start", "model_message", "tool_call", "tool_result",
    "duplicate_warning", "progress_phase", "reflection",
  ]);

  const TERMINAL_KINDS = new Set([
    "complete", "blocked", "error", "stopped", "max_iterations",
  ]);

  function isRunningKind(kind) {
    return RUNNING_KINDS.has(kind);
  }

  // The thinking indicator: shown while the selected card's loop is
  // running (wip column with a live scheduler), cleared on terminal kinds.
  function setRunning(running) {
    el.boardThinking.toggleAttribute("hidden", !running);
  }

  // -- refresh --------------------------------------------------------------------

  async function refresh() {
    try {
      const data = await api.listBoard();
      state.columns = data.columns || state.columns;
    } catch (err) {
      setMessage(err.message, "error");
      return;
    }
    // The selected card may have been deleted elsewhere; drop the selection.
    if (state.selected && !findCard(state.selected)) {
      state.selected = null;
    }
    renderBoard();
    syncPanels();
    // Keep the wip card's thinking indicator in sync with the server:
    // a wip card with a running scheduler is running; anything else is not.
    // (A selected card that is no longer on the board was deleted —
    // refresh() already dropped the selection above.)
    if (state.selected) {
      const card = findCard(state.selected);
      setRunning(Boolean(card && card.column === "wip"
        && state.scheduler.running));
    }
  }

  // -- wiring ----------------------------------------------------------------------

  function wire() {
    for (const column of COLUMNS) {
      const list = el.boardColumns[column];
      if (!list) continue;
      list.addEventListener("dragover", (event) => onDragOver(event, column));
      list.addEventListener("drop", (event) => onDrop(event, column));
    }
    el.btnNewCard.addEventListener("click", create);
    el.btnSchedulerStart.addEventListener("click", startScheduler);
    el.btnSchedulerStop.addEventListener("click", stopScheduler);
    el.btnEditCard.addEventListener("click", toggleEdit);
    el.btnSaveCard.addEventListener("click", saveEdit);
    if (el.btnDeleteCard) {
      el.btnDeleteCard.addEventListener("click", () => {
        if (state.selected) remove(state.selected);
      });
    }
    el.boardTabEvents.addEventListener("click", () => setTab("events"));
    el.boardTabHistory.addEventListener("click", () => setTab("history"));
    wireStream();
    attachStreams();
  }

  return {
    refresh, renderBoard, open, close, create, remove, move,
    startScheduler, stopScheduler, stopCard, setTab, state, wire,
    refreshScheduler,
  };
}
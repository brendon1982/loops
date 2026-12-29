"use strict";

// Thin wrapper around the RalphMan JSON API exposed by server.py.

const api = {
  async request(method, url, body) {
    const options = { method };
    if (body !== undefined) {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(body);
    }
    const response = await fetch(url, options);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.error || ("HTTP " + response.status));
    }
    return data;
  },
  // Instance identity (workspace directory, data dir, instance, port):
  // the header indicator reads it once at boot.
  status() { return api.request("GET", "/api/status"); },
  // One-shot command explanation (the per-message menu's "Explain"
  // action on a run_command tool-call bubble): resolves the call plus
  // its tool result server-side and returns {"explanation": "<text>"}.
  // Synchronous request/response — no persistence, no SSE event.
  explainCommand(id, toolCallId) {
    return api.request("POST",
      "/api/chats/" + encodeURIComponent(id) + "/explain-command",
      { tool_call_id: toolCallId });
  },
  // The generic sibling: the literal {command, result?} shape for the
  // loop log surfaces (runs view, subagents dialog), whose events
  // carry the text directly instead of a resolvable chat tool_call_id.
  explainCommandNow(payload) {
    return api.request("POST", "/api/explain-command", payload);
  },
  // Control plane's workspace registry + instance supervision (the
  // switcher view's endpoints; absent on a workspace server, where the
  // registry routes still answer but the switcher is not part of the UI).
  workspaces() { return api.request("GET", "/api/workspaces"); },
  createWorkspace(payload) {
    return api.request("POST", "/api/workspaces", payload);
  },
  updateWorkspace(id, payload) {
    return api.request("PUT", "/api/workspaces/" + encodeURIComponent(id), payload);
  },
  deleteWorkspace(id) {
    return api.request("DELETE", "/api/workspaces/" + encodeURIComponent(id));
  },
  startWorkspace(id) {
    return api.request("POST",
      "/api/workspaces/" + encodeURIComponent(id) + "/start", {});
  },
  stopWorkspace(id) {
    return api.request("POST",
      "/api/workspaces/" + encodeURIComponent(id) + "/stop", {});
  },
  // Aggregated per-instance status for the whole registry, in one
  // request (control plane only; the per-id /status endpoint below is
  // the fallback path).
  workspaceStatuses() {
    return api.request("GET", "/api/workspaces-status");
  },
  settings() { return api.request("GET", "/api/settings"); },
  saveSettings(payload) { return api.request("POST", "/api/settings", payload); },
  // Every skill resolvable for this workspace: each entry carries the
  // per-consumer effective state (``enabled_chat`` / ``enabled_loop``)
  // so the settings view can seed both checkbox columns (Chat/Loop,
  // the ``skills`` settings maps) from one request; ``maps`` mirrors
  // the effective per-consumer enable maps.
  skills() { return api.request("GET", "/api/skills"); },
  // The per-tool icon catalog (name -> emoji) for the tool bubbles,
  // sourced from the server's tool registries. Fetched once at boot
  // (main.js) and installed via setToolIconCatalog.
  toolIcons() { return api.request("GET", "/api/tool-icons"); },
  listChats() { return api.request("GET", "/api/chats"); },
  createChat(title) { return api.request("POST", "/api/chats", { title }); },
  getChat(id) { return api.request("GET", "/api/chats/" + encodeURIComponent(id)); },
  deleteChat(id) { return api.request("DELETE", "/api/chats/" + encodeURIComponent(id)); },
  // Branch a chat at a message cut: the new chat's transcript is the
  // source chat's prefix (seq <= atSeq). The 201 response carries the
  // new chat record; the server announces it on the global "chats"
  // channel as a chat_created event (same shape as createChat).
  branchChat(id, atSeq) {
    return api.request("POST",
      "/api/chats/" + encodeURIComponent(id) + "/branch", { atSeq });
  },
  // The attachments list (optional): [{name, mime, data}] with base64
  // data. Omitted from the payload when empty so plain text sends keep
  // their original body shape.
  sendChatMessage(id, text, attachments) {
    const body = { text };
    if (attachments && attachments.length) body.attachments = attachments;
    return api.request("POST", "/api/chats/" + encodeURIComponent(id) + "/messages", body);
  },
  // Ask-agent: the declarative option maps (single source of truth on
  // the server; the action menu renders from them), and the action
  // itself (resolve/create the card's chat, seed it with the option).
  // `questionText` is only sent when non-empty so plain option clicks
  // keep their original body shape.
  askAgentOptions() { return api.request("GET", "/api/chats/ask-agent/options"); },
  askAgent(cardId, cardKind, optionId, questionText) {
    const body = { card_id: cardId, card_kind: cardKind, option: optionId };
    if (questionText) body.question_text = questionText;
    return api.request("POST", "/api/chats/ask-agent", body);
  },
  stopChatTurn(id) {
    return api.request("POST", "/api/chats/" + encodeURIComponent(id) + "/stop", {});
  },
  // Messages enqueued while a turn runs (oldest first).
  listQueued(id) {
    return api.request("GET", "/api/chats/" + encodeURIComponent(id) + "/queued");
  },
  deleteQueued(id, messageId) {
    return api.request("DELETE", "/api/chats/" + encodeURIComponent(id)
      + "/queued/" + encodeURIComponent(messageId));
  },
  // The escape hatch while a watch is pending — cancels the
  // chat's pending watch subscription(s) and closes the history.
  cancelWatch(id) {
    return api.request("POST", "/api/chats/" + encodeURIComponent(id) + "/cancel-watch", {});
  },
  reorderChat(id, position) {
    return api.request("POST", "/api/chats/" + encodeURIComponent(id) + "/position",
      { position });
  },
  // Status lifecycle: a status transition (archive / do later and
  // their restores) moves the chat between the live list and the
  // status's listing; each status's listing pages {chats, limit,
  // offset} (the sidebar's status views fetch the first page and
  // append the next on scroll).
  archiveChat(id) {
    return api.request("POST",
      "/api/chats/" + encodeURIComponent(id) + "/archive", {});
  },
  unarchiveChat(id) {
    return api.request("POST",
      "/api/chats/" + encodeURIComponent(id) + "/unarchive", {});
  },
  listArchivedChats(params) {
    return api.listChatsByStatus("archived", params);
  },
  doLaterChat(id) {
    return api.request("POST",
      "/api/chats/" + encodeURIComponent(id) + "/do-later", {});
  },
  undoLaterChat(id) {
    return api.request("POST",
      "/api/chats/" + encodeURIComponent(id) + "/undolater", {});
  },
  listDoLaterChats(params) {
    return api.listChatsByStatus("do-later", params);
  },
  listChatsByStatus(segment, params) {
    const p = params || {};
    const query = "?limit=" + (p.limit || 50) + "&offset=" + (p.offset || 0);
    const title = p.title ? "&title=" + encodeURIComponent(p.title) : "";
    return api.request("GET", "/api/chats/" + segment + query + title);
  },
  listBoard() { return api.request("GET", "/api/board"); },
  listFeatures() { return api.request("GET", "/api/board/features"); },
  getFeature(id) {
    return api.request("GET", "/api/board/features/" + encodeURIComponent(id));
  },
  updateFeature(id, payload) {
    return api.request("PUT", "/api/board/features/" + encodeURIComponent(id), payload);
  },
  moveFeature(id, status, position) {
    const body = {};
    if (status !== undefined && status !== null) body.status = status;
    if (position !== undefined && position !== null) body.position = position;
    return api.request("POST", "/api/board/features/" + encodeURIComponent(id) + "/move", body);
  },
  stopFeature(id) {
    return api.request("POST", "/api/board/features/" + encodeURIComponent(id) + "/stop", {});
  },
  featureHistory(id) {
    return api.request("GET", "/api/board/features/" + encodeURIComponent(id) + "/history");
  },
  // Feature archive: archive/unarchive move a feature between the
  // board columns and the archived listing; the listing pages
  // {features, limit, offset} (lean rows, no goal payload; the title
  // filter runs through the server's FTS index). Chat-archive precedent.
  archiveFeature(id) {
    return api.request("POST",
      "/api/board/features/" + encodeURIComponent(id) + "/archive", {});
  },
  unarchiveFeature(id) {
    return api.request("POST",
      "/api/board/features/" + encodeURIComponent(id) + "/unarchive", {});
  },
  listArchivedFeatures(params) {
    const p = params || {};
    const query = "?limit=" + (p.limit || 50) + "&offset=" + (p.offset || 0);
    const title = p.title ? "&title=" + encodeURIComponent(p.title) : "";
    return api.request("GET",
      "/api/board/features/archived" + query + title);
  },
  // Page through a paged event endpoint (the goal events) until the
  // server returns an empty page or stops advancing lastSeq. The
  // server caps each page (default 200); a single fetch would
  // silently drop everything past the first page.
  // `fetchPage(afterSeq)` returns { events, lastSeq }.
  async fetchAllEvents(fetchPage) {
    const all = [];
    let afterSeq = 0;
    for (;;) {
      const data = await fetchPage(afterSeq);
      const events = (data && data.events) || [];
      all.push(...events);
      const lastSeq = data ? data.lastSeq : undefined;
      if (!events.length || typeof lastSeq !== "number"
          || lastSeq <= afterSeq) break;
      afterSeq = lastSeq;
    }
    return all;
  },
  getCard(id) { return api.request("GET", "/api/board/cards/" + encodeURIComponent(id)); },
  createCard(title, description, goal) {
    return api.request("POST", "/api/board/cards",
      { title, description: description || "", goal: goal || "" });
  },
  updateCard(id, payload) {
    return api.request("PUT", "/api/board/cards/" + encodeURIComponent(id), payload);
  },
  deleteCard(id) {
    return api.request("DELETE", "/api/board/cards/" + encodeURIComponent(id));
  },
  moveCard(id, column, position) {
    const body = { column };
    if (position !== undefined && position !== null) body.position = position;
    return api.request("POST", "/api/board/cards/" + encodeURIComponent(id) + "/move", body);
  },
  stopCard(id) {
    return api.request("POST", "/api/board/cards/" + encodeURIComponent(id) + "/stop", {});
  },
  // End the running iteration's current work and request a progress
  // report (the server signals the loop; a non-wip goal or an idle
  // scheduler answers 409).
  forceProgressCard(id) {
    return api.request("POST",
      "/api/board/cards/" + encodeURIComponent(id) + "/force-progress", {});
  },
  cardEvents(id, afterSeq) {
    return api.request("GET", "/api/board/cards/" + encodeURIComponent(id)
      + "/events?after_seq=" + (afterSeq || 0));
  },
  // Subagents dialog (per-chat subagent runs): the run catalogue
  // (oldest start first) and one run's transcript page in the
  // canonical event-view shape (same after_seq discipline as
  // cardEvents above).
  subagentRuns(chatId) {
    return api.request("GET", "/api/chats/" + encodeURIComponent(chatId)
      + "/subagent-runs");
  },
  subagentEvents(chatId, runId, afterSeq) {
    return api.request("GET", "/api/chats/" + encodeURIComponent(chatId)
      + "/subagent-runs/" + encodeURIComponent(runId)
      + "/events?after_seq=" + (afterSeq || 0));
  },
  cardHistory(id) {
    return api.request("GET", "/api/board/cards/" + encodeURIComponent(id) + "/history");
  },
  // Goal dialog Events tab: the goal DB's iterations table
  // (number, status, started, finished, steps, tokens), oldest first.
  cardIterations(id) {
    return api.request("GET", "/api/board/cards/" + encodeURIComponent(id) + "/iterations");
  },
  // Goal dialog "Goal" tab: tags, links and comments.
  cardTags(id) {
    return api.request("GET", "/api/board/cards/" + encodeURIComponent(id) + "/tags");
  },
  updateCardTags(id, add, remove) {
    const body = {};
    if (add !== undefined && add !== null) body.add = add;
    if (remove !== undefined && remove !== null) body.remove = remove;
    return api.request("POST", "/api/board/cards/" + encodeURIComponent(id) + "/tags", body);
  },
  cardLinks(id) {
    return api.request("GET", "/api/board/cards/" + encodeURIComponent(id) + "/links");
  },
  cardComments(id) {
    return api.request("GET", "/api/board/cards/" + encodeURIComponent(id) + "/comments");
  },
  addCardComment(id, text) {
    return api.request("POST", "/api/board/cards/" + encodeURIComponent(id) + "/comments",
      { text });
  },
  setCardCommentSendToLoop(id, commentId, send) {
    return api.request("POST",
      "/api/board/cards/" + encodeURIComponent(id) + "/comments/"
      + encodeURIComponent(commentId) + "/send-to-loop",
      { send });
  },
  boardHistory(limit, offset) {
    return api.request("GET", "/api/board/history?limit=" + (limit || 50)
      + "&offset=" + (offset || 0));
  },
  schedulerStatus() { return api.request("GET", "/api/scheduler/status"); },
  startScheduler() { return api.request("POST", "/api/scheduler/start"); },
  stopScheduler() { return api.request("DELETE", "/api/scheduler/stop"); },
  // The single system-level switch the board header drives: starts or
  // stops the goal scheduler and the feature coordinator together. The
  // UI never reasons about which component is running.
  systemStart() { return api.request("POST", "/api/system/start", {}); },
  systemStop() { return api.request("DELETE", "/api/system/stop", {}); },
  // Prompts screen: the read-only prompt inventory. The catalog is one
  // light entry per prompt kind; the per-kind render returns the full
  // composed texts for one variant ("current" or "default").
  promptsCatalog() { return api.request("GET", "/api/prompts"); },
  promptsRender(kind, variant) {
    return api.request("GET", "/api/prompts/" + encodeURIComponent(kind)
      + "?variant=" + encodeURIComponent(variant || "current"));
  },
  // Events screen: the durable queue read API.
  eventsQueue() { return api.request("GET", "/api/events/queue"); },
  eventsDeadLetter() { return api.request("GET", "/api/events/dead-letter"); },
  // Health screen: the aggregator's read-only snapshot.
  health() { return api.request("GET", "/api/health"); },
  listRuns() { return api.request("GET", "/api/runs"); },
  getRun(id) { return api.request("GET", "/api/runs/" + encodeURIComponent(id)); },
  getRunIteration(id, iteration) {
    return api.request("GET", "/api/runs/" + encodeURIComponent(id) + "/iterations/" + iteration);
  },
};

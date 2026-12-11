"use strict";

// Shared helpers for board.js (goal 57): small pure functions and DOM
// builders used by both the feature dialog's pipeline section and the
// goal dialog. Plain browser script (no modules): loaded before board.js
// in foot.html / tests/load.js, so its top-level function declarations
// are visible to board.js in the shared scope.
//
// Closure dependencies are explicit parameters:
//   setMessage(text, severity) — resolves the #board-message element
//     itself via byId() (dom.js), so no element map is needed.
//   buildEventNode(event, expandedSeqs) / buildToolCallBubble(event,
//     call, expandedSeqs) / buildCollapsible(event, summaryText,
//     detailText, expandedSeqs) — `expandedSeqs` is the board module's
//     per-seq expansion Set (state.expandedSeqs), mutated in place by
//     the toggle handler.

// truncate and formatDate live in format.js; setMessage, isAtBottom,
// scrollBottom, textNode, renderEmpty, makeToggle and setHidden live in
// dom.js (loaded before this file).

// History-row reason labels (card_history.reason), shared by both
// dialogs' history tabs via buildHistoryRow.
const REASON_LABELS = {
  create: "created", user: "moved by user", scheduler: "scheduler",
  recovery: "recovery", stop: "stopped", status: "status change",
};

// Goal columns, in board order (mirrors board.COLUMNS). Shared by
// board.js (the nested goal lists and the goal summary), the goal
// dialog (history labels) and the feature dialog (goal rows).
const GOAL_COLUMN_LABELS = {
  backlog: "backlog", todo: "todo", wip: "wip",
  done: "done", failed: "failed",
};

// The card title fallback used everywhere a title is rendered.
function displayName(x) {
  return x.title || "(untitled)";
}

// The "iter N · step M" label shared by every event bubble. The step
// part is omitted when the event carries no step (or step 0).
function eventLabel(event) {
  return "iter " + (event.iteration || 0)
    + (event.step ? " \u00b7 step " + event.step : "");
}

// Seq-dedupe tracker: the "seenSeqs Set + lastSeq + skip-if-seen +
// track-max" pattern shared by the goal dialog's event thread, the
// pipeline transcripts and the chat message list. `reset()` clears the
// tracker (full re-render / dialog close); `shouldProcess(item)`
// returns false when the item's seq was already seen (the caller
// skips it) and otherwise records the seq and returns true. Items
// without a seq always pass.
function createSeqTracker() {
  return {
    seenSeqs: new Set(),
    lastSeq: 0,
    reset() {
      this.seenSeqs.clear();
      this.lastSeq = 0;
    },
    shouldProcess(item) {
      if (item.seq === undefined) return true;
      if (this.seenSeqs.has(item.seq)) return false;
      this.seenSeqs.add(item.seq);
      if (item.seq > this.lastSeq) this.lastSeq = item.seq;
      return true;
    },
  };
}

// Stale-guarded loader: fetch, then check `isStale()` (the selection
// may have changed while the request was in flight), apply the result
// to state and render. On failure the same guard runs before the
// fallback apply. Returns whether the result was applied.
async function loadGuarded(fetcher, apply, isStale) {
  try {
    const data = await fetcher();
    if (isStale()) return false;
    apply(data);
    return true;
  } catch (err) {
    if (isStale()) return false;
    apply(null);
    return true;
  }
}

// Tab switching: toggle `.active` on the tab buttons and `hidden` on
// the panels for the selected tab, then run the tab-specific side
// effects via `onSelect(tab)`. `tabs` maps tab name -> { button,
// panel }.
function wireTabs({ tabs, onSelect }) {
  return function setTab(tab) {
    for (const name of Object.keys(tabs)) {
      const entry = tabs[name];
      entry.button.classList.toggle("active", name === tab);
      setHidden(entry.panel, name !== tab);
    }
    if (onSelect) onSelect(tab);
  };
}

// One nested goal row: title, column state, failed indicator. Built
// once per goal id; later renders call `update` to mutate it in place
// (the renderList keyed contract in dom.js). `options` carries the
// view-specific extras:
//   onRowClick(goalId) — row click handler (board.js opens the goal
//     dialog; the feature dialog's rows carry buttons instead).
//   onOpen(goalId) / onMove(goalId) — the Open/Move buttons (feature
//     dialog only).
//   canMove(column) — the Move button's visibility rule.
function buildGoalRow(goal, options) {
  const opts = options || {};
  const row = document.createElement("div");
  row.className = "board-goal-row board-goal-" + (goal.column || "?");
  row.dataset.goalId = goal.id;
  const title = document.createElement("span");
  title.className = "board-goal-title";
  row.appendChild(title);
  const column = document.createElement("span");
  column.className = "board-goal-column";
  row.appendChild(column);
  const failed = document.createElement("span");
  failed.className = "board-goal-failed";
  failed.textContent = "\u2716 failed";
  row.appendChild(failed);
  let openButton = null;
  let moveButton = null;
  if (opts.onOpen) {
    // Open the goal dialog.
    openButton = document.createElement("button");
    openButton.type = "button";
    openButton.className = "board-goal-open";
    openButton.textContent = "Open";
    openButton.addEventListener("click", (event) => {
      event.stopPropagation();
      opts.onOpen(row.dataset.goalId);
    });
    row.appendChild(openButton);
  }
  if (opts.onMove) {
    // Move: the caller's `canMove` rule decides visibility (the
    // server is authoritative for the rest).
    moveButton = document.createElement("button");
    moveButton.type = "button";
    moveButton.className = "board-goal-move";
    moveButton.textContent = "Move";
    moveButton.addEventListener("click", (event) => {
      event.stopPropagation();
      opts.onMove(row.dataset.goalId);
    });
    row.appendChild(moveButton);
  }
  if (opts.onRowClick) {
    // Clicking the goal opens the goal dialog (the feature card's own
    // click handler must not fire).
    row.addEventListener("click", (event) => {
      event.stopPropagation();
      opts.onRowClick(row.dataset.goalId);
    });
  }

  function update(next) {
    row.className = "board-goal-row board-goal-" + (next.column || "?");
    title.textContent = displayName(next);
    column.textContent = GOAL_COLUMN_LABELS[next.column] || next.column || "?";
    failed.hidden = next.column !== "failed";
    if (moveButton) {
      moveButton.hidden = !opts.canMove(next.column);
    }
  }

  update(goal);
  return { key: goal.id, node: row, update };
}

// The shared history-row renderer, used by both the goal and the
// feature dialog (feature history lives in the same card_history
// table). `labels` picks the column-label map: goal columns vs
// feature statuses. Renders date, from \u2192 to, reason, and appends
// \u00b7 exit_status and \u00b7 error when present.
function buildHistoryRow(row, labels) {
  const div = document.createElement("div");
  div.className = "board-history-row";
  const text = textNode("board-history-text", "");
  div.appendChild(text);

  function update(next) {
    const from = next.from_column
      ? labels[next.from_column] || next.from_column : "\u2014";
    const to = labels[next.to_column] || next.to_column;
    const reason = REASON_LABELS[next.reason] || next.reason || "?";
    let line = formatDate(next.created) + " \u2014 " + from
      + " \u2192 " + to + " (" + reason + ")";
    if (next.exit_status) line += " \u00b7 " + next.exit_status;
    if (next.error) line += " \u00b7 " + next.error;
    text.textContent = line;
  }

  update(row);
  return { key: row.id, node: div, update };
}

// Thin board wrapper: resolves the #board-message element itself so
// board.js and the dialog modules keep calling setMessage(text, severity).
function setMessage(text, severity) {
  domSetMessage(byId("board-message"), text, severity);
}

// Build one event bubble. Returns null for kinds with nothing to show
// (e.g. the system prompt is available in the goal text, not the thread).
// Tool-call bubbles are returned bare (they carry their own wrapper);
// every other kind is wrapped in a labelled, kind-styled node.
function buildEventNode(event, expandedSeqs) {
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
        wrapper.appendChild(buildToolCallBubble(event, call, expandedSeqs));
      }
      return wrapper;
    }
    case "tool_call":
      return buildToolCallBubble(event, {
        name: payload.name, arguments: payload.arguments,
        command: payload.command,
      }, expandedSeqs);
    case "tool_result": {
      const summary = "\u2713 " + truncate(payload.name || "tool", 60)
        + (payload.exit_code !== undefined && payload.exit_code !== null
          ? " \u2192 exit " + payload.exit_code : "");
      return buildCollapsible(event, summary, String(payload.result || ""),
        expandedSeqs);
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
  label.textContent = eventLabel(event);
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

// A collapsed tool-call bubble: one summary line, full payload on
// expand. Expansion state is tracked per event seq so a full re-render
// (reconnect refetch) restores what the user had open.
function buildToolCallBubble(event, call, expandedSeqs) {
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
  return buildCollapsible(event, summary, detail, expandedSeqs);
}

function buildCollapsible(event, summaryText, detailText, expandedSeqs) {
  const expanded = event.seq !== undefined
    && expandedSeqs.has(event.seq);
  const div = document.createElement("div");
  div.className = "board-event board-event-collapsible";
  const label = document.createElement("div");
  label.className = "board-event-label";
  label.textContent = eventLabel(event);
  div.appendChild(label);
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "board-event-summary";
  toggle.textContent = summaryText;
  const body = document.createElement("pre");
  body.className = "board-event-body board-event-detail";
  body.textContent = detailText;
  // The expand function also mutates the board's per-seq expansion Set.
  const expand = makeToggle(toggle, body, {
    expanded,
    onExpand: () => {
      if (event.seq !== undefined) expandedSeqs.add(event.seq);
    },
  });
  div.addEventListener("click", (e) => {
    if (e.target === toggle) return;
    expand();
  });
  div.appendChild(toggle);
  div.appendChild(body);
  return div;
}

"use strict";

// Shared helpers for board.js: small pure functions and DOM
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
// scrollBottom, textNode, renderEmpty, makeToggle, setHidden,
// createSeqTracker and loadGuarded live in dom.js (loaded before this
// file).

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
  const title = h("span", { class: "board-goal-title" });
  const column = h("span", { class: "board-goal-column" });
  const failed = h("span", {
    class: "board-goal-failed",
    text: "\u2716 failed",
  });
  let openButton = null;
  let moveButton = null;
  if (opts.onOpen) {
    // Open the goal dialog.
    openButton = h("button", {
      type: "button",
      class: "board-goal-open",
      text: "Open",
      on: { click: (event) => {
        event.stopPropagation();
        opts.onOpen(goal.id);
      } },
    });
  }
  if (opts.onMove) {
    // Move: the caller's `canMove` rule decides visibility (the
    // server is authoritative for the rest).
    moveButton = h("button", {
      type: "button",
      class: "board-goal-move",
      text: "Move",
      on: { click: (event) => {
        event.stopPropagation();
        opts.onMove(goal.id);
      } },
    });
  }
  const row = h("div", {
    class: "board-goal-row board-goal-" + (goal.column || "?"),
    dataset: { goalId: goal.id },
    on: opts.onRowClick ? { click: (event) => {
      // Clicking the goal opens the goal dialog (the feature card's
      // own click handler must not fire).
      event.stopPropagation();
      opts.onRowClick(goal.id);
    } } : {},
  }, title, column, failed, openButton, moveButton);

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
  const text = textNode("board-history-text", "");
  const div = h("div", { class: "board-history-row" }, text);

  function update(next) {
    const from = next.from_column
      ? labels[next.from_column] || next.from_column : "\u2014";
    const to = labels[next.to_column] || next.to_column;
    const reason = REASON_LABELS[next.reason] || next.reason || "?";
    const line = metaLine(
      formatDate(next.created) + " \u2014 " + from
        + " \u2192 " + to + " (" + reason + ")",
      next.exit_status,
      next.error);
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
      // The usage readout joins the label line (runs view pattern):
      // visible for content bubbles and tool-call-only bubbles alike.
      const usage = buildBoardUsageMeta(payload);
      if (usage) wrapper.firstChild.appendChild(usage);
      if (payload.content) {
        wrapper.appendChild(textNode("board-event-body", payload.content));
      }
      for (const call of payload.tool_calls || []) {
        wrapper.appendChild(buildToolCallBubble(event, call, expandedSeqs));
      }
      return wrapper;
    }
    case "tool_call":
      // Every executed call also ships inside the model_message's
      // tool_calls at the same step, and that wrapper already renders
      // one bubble per call -- a standalone bubble here would render
      // the same call twice. Suppress it (mirroring the Logs export,
      // which skips tool_call for the same reason); event handling
      // (thinking indicator, seq tracking) is unaffected because it
      // keys on the event row, not this render.
      return null;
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
  return h("div", {
    class: "board-event board-event-" + event.kind
      + " board-event-" + style,
  }, h("div", { class: "board-event-label" }, eventLabel(event)));
}

// The per-message token readout for an event that carries usage
// (model_message payloads). Returns null when usage is absent or
// malformed (older runs, endpoints that omit usage): never zeros,
// never garbage. Parses via the shared parseUsage and renders via the
// shared formatUsageText/usageTooltip helpers (tool-bubble.js), so the
// chat, runs, and board readouts all render identically.
function buildBoardUsageMeta(payload) {
  const parsed = parseUsage(payload && payload.usage);
  if (!parsed) return null;
  const readout = h("span", { class: "board-event-usage",
    text: formatUsageText(parsed) });
  // Exact raw numbers on hover for debugging individual tool calls.
  readout.title = usageTooltip(parsed);
  return readout;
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
//
// The summary/detail strings come from the shared tool-bubble.js
// helpers (toolCallSummary/toolCallDetail), which accept both the
// OpenAI-style { function: { name, arguments } } shape and this board's
// flat { name, arguments, command } shape. The board-specific bit is
// the `call.command` hint preference: run_command events carry the
// command outside the args, so it is passed through as the hint
// override (toolCallHint's third parameter).
function buildToolCallBubble(event, call, expandedSeqs) {
  const summary = toolCallSummary(call);
  const detail = toolCallDetail(call);
  return buildCollapsible(event, summary, detail, expandedSeqs);
}

function buildCollapsible(event, summaryText, detailText, expandedSeqs) {
  const expanded = event.seq !== undefined
    && expandedSeqs.has(event.seq);
  const toggle = h("button", {
    type: "button",
    class: "board-event-summary",
    text: summaryText,
  });
  const body = textNode("board-event-body board-event-detail", detailText);
  const div = h("div", {
    class: "board-event board-event-collapsible",
    on: { click: (e) => {
      if (e.target === toggle) return;
      expand();
    } },
  }, h("div", { class: "board-event-label", text: eventLabel(event) }),
      toggle, body);
  // The expand function also mutates the board's per-seq expansion Set.
  const expand = makeToggle(toggle, body, {
    expanded,
    onExpand: () => {
      if (event.seq !== undefined) expandedSeqs.add(event.seq);
    },
  });
  return div;
}

// anchorEditFormToHeader(anchor, form) — seat the inline edit form's
// floating popover just under the dialog header. The anchor is the
// zero-height .board-edit-anchor node placed right after the header
// row; when a layout engine is available its offsetTop is the header's
// bottom edge relative to the positioned dialog, and the form gets
// that offset as an inline `top` (the CSS fallback docks the popover
// to the dialog body for environments without geometry — the test
// shim, detached nodes). Geometry is purely presentational: a failed
// measurement leaves the CSS fallback in place and is reported via
// logClientError.
function anchorEditFormToHeader(anchor, form) {
  if (!anchor || !form) return;
  try {
    if (!anchor.offsetTop) return;
    if (form.style) form.style.top = anchor.offsetTop + "px";
  } catch (err) {
    if (typeof logClientError === "function") {
      logClientError("board edit form anchor", err);
    }
  }
}

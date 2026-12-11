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
  const node = byId("board-message");
  node.textContent = text || "";
  node.classList.remove("error", "warning");
  if (severity === "error" || severity === "warning") {
    node.classList.add(severity);
  }
}

function isAtBottom(node) {
  return node.scrollHeight - node.scrollTop - node.clientHeight <= 40;
}

function scrollBottom(node) {
  node.scrollTop = node.scrollHeight;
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
      if (body.hidden) expandedSeqs.delete(event.seq);
      else expandedSeqs.add(event.seq);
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

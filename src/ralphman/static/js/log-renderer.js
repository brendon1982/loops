"use strict";

// Shared renderer for canonical log events — ONE implementation behind
// both log surfaces (the Logs view's runs.js and the board's goal
// dialog).
//
// Wire model (owned by ralphman/events/log_events.py on the server):
//
//   { seq: int|null, iteration: int, kind: "model_message",
//     step: int|null, payload: {...}, created: float|null }
//
// `kind` uses engine naming and `payload` is a flat dict
// (content, tool_calls as flat {name, arguments, command?} dicts,
// usage, name, command, result, exit_code, ...). `seq`/`created` are
// null for runs-sourced events. The renderer holds NO per-source
// shape logic: consumers fold their storage format into the canonical
// model (Python adapters) and feed events in unchanged.
//
// Dedupe policy (encoded once, here): a tool call renders exactly
// once, from the model_message event's embedded tool_calls. A
// standalone tool_call row is skipped by the renderer — the event
// plumbing (SSE handling, thinking indicators, seq tracking) still
// sees it; only the rendering skips it, mirroring the log exporter.
//
// Node contract: buildLogEventNode returns ONE <div class="log-event
// log-event-<kind> log-event-<severity>"> per event (a model_message
// carries its tool bubbles inside that one node), or null for kinds
// with nothing to show inline (standalone tool_call, system_prompt,
// unknown). Every node carries `data-group="<iteration>:<step>"`: the
// container CSS hangs the spacing rhythm on it — tight between bubbles
// of one step, clear between step groups (see runs.css).
//
// Expansion tracking is the caller's business: `deps.isExpanded(seq)`
// / `deps.rememberExpanded(seq)` report and record per-seq expansion
// state. The Logs view passes no-op deps (every render is fresh);
// the board passes its per-seq Set (state.expandedSeqs). Styling is
// NOT a dep — the class family below is the single styling language.

// The "iter N · step M" label shared by every log-event node. The step
// part is omitted when the event carries no step.
function logEventLabel(event) {
  return "iter " + (event.iteration || 0)
    + (event.step ? " \u00b7 step " + event.step : "");
}

// The shared note-text mapping: log-only kinds render with identical
// text in every viewer. (Merged from the runs view's per-kind bodies
// and board-helpers.js's noteText.)
function logNoteText(kind, payload) {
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

// One-line summary for a tool result: the command plus exit code, with
// the first output line when there is room.
function logToolResultSummary(payload) {
  const parts = [];
  if (payload.command) parts.push("$ " + truncate(payload.command, 60));
  if (payload.exit_code !== undefined && payload.exit_code !== null) {
    parts.push("\u2192 exit " + payload.exit_code);
  }
  const text = String(payload.result || "");
  const lines = text.split("\n");
  if (lines[0]) parts.push(truncate(lines[0], 60));
  if (lines.length > 1) parts.push("(" + lines.length + " lines)");
  return "\u2713 " + parts.join(" ");
}

// Full body text for a tool result: command, exit code, raw output.
function logToolResultBody(payload) {
  const lines = [];
  if (payload.command) lines.push("$ " + payload.command);
  if (payload.exit_code !== undefined && payload.exit_code !== null) {
    lines.push("exit_code: " + payload.exit_code);
  }
  if (payload.result) lines.push(payload.result);
  return lines.join("\n");
}

// Body text for filtering/search: model messages carry the content
// plus every call's pretty-printed arguments; iteration_start carries
// the model/shell hint; everything else serializes its payload.
function logEventBody(event) {
  const kind = event.kind;
  const payload = event.payload || {};
  switch (kind) {
    case "model_message": {
      const lines = [];
      if (payload.content) lines.push(payload.content);
      if (Array.isArray(payload.tool_calls)) {
        for (const call of payload.tool_calls) {
          lines.push("tool_call: " + (call.name || "?"));
          if (call.arguments) {
            let pretty = call.arguments;
            try {
              pretty = JSON.stringify(JSON.parse(call.arguments), null, 2);
            } catch (err) { /* keep raw */ }
            lines.push(pretty);
          }
        }
      }
      return lines.join("\n");
    }
    case "tool_result":
      return logToolResultBody(payload);
    case "iteration_start":
      return "model: " + (payload.model || "?")
        + ", shell: " + (payload.shell || "?");
    default:
      return JSON.stringify(payload || {}, null, 2);
  }
}

// The per-message token readout for an event that carries usage
// (model_message payloads). Returns null when usage is absent or
// malformed (older runs, endpoints that omit usage): never zeros,
// never garbage. Parses via the shared parseUsage and renders via the
// shared formatUsageText/usageTooltip helpers (tool-bubble.js), so
// every surface renders identical readouts.
function buildLogUsageMeta(payload) {
  const parsed = parseUsage(payload && payload.usage);
  if (!parsed) return null;
  return h("span", { class: "log-event-usage",
    text: formatUsageText(parsed), title: usageTooltip(parsed) });
}

// The event node's class list: the family root, the raw kind (CSS
// hook), and the severity suffix.
function logEventClasses(event, severity) {
  return "log-event log-event-" + (event.kind || "unknown")
    + " log-event-" + severity;
}

// True when one tool-call entry is a run_command call with a command
// to explain (the log surfaces' Explain affordance). The command
// rides either the flat `command` field or the arguments JSON.
function logCallIsRunCommand(call) {
  const normalized = normalizeToolCall(call);
  if (normalized.name !== "run_command") return false;
  return Boolean(normalized.command
    || (normalized.args && typeof normalized.args.command === "string"
        && normalized.args.command));
}

// True when one tool-call entry is a read_image call with a usable
// path argument (the log surfaces' "View image" affordance). Loop
// events never persist image bytes, so the path is the only source —
// the affordance opens the guarded image route for it
// (log-image.js viewLogImage).
function logCallIsReadImage(call) {
  return Boolean(logImageCallPath(call));
}

// The type-action rows for ONE tool-call entry, built from the
// caller-supplied hooks: "Explain" for a run_command call carrying a
// command (deps.onExplain), "View image" for a read_image call with a
// usable path argument (deps.onViewImage). Each row closes through
// the surface's hook with the event, the call entry, and an options
// object carrying the collapsible node (read at click time — the
// node does not exist mid-build); a row stays enabled while its
// request is in flight (the menu already closed on activation, so a
// second click is impossible). An empty list means the call has no
// type actions: the caller renders no affordance at all.
function logCallActionRows(event, call, d, selfNode) {
  const rows = [];
  const self = () => selfNode && selfNode.value || null;
  if (d.onExplain && logCallIsRunCommand(call)) {
    rows.push({ label: "Explain", run: () =>
      d.onExplain(event, call, { node: self() }) });
  }
  if (d.onViewImage && logCallIsReadImage(call)) {
    rows.push({ label: "View image", run: () =>
      d.onViewImage(event, call, { node: self() }) });
  }
  return rows;
}

// A collapsed bubble: label line plus a summary button revealing the
// full body. Expansion state is tracked per event seq through deps so
// a full re-render (reconnect refetch) restores what the user had
// open. The board's collapsible pattern, shared by every viewer.
// `callActions` (optional): the call's type-action rows
// ([{label, run}], from logCallActionRows) with the caller's menu
// seam `openCallMenu(anchor, actions)`. When present the bubble
// carries the shared per-call affordance: a three-dots icon leading
// the children (opens the menu anchored to itself) and a right-click
// handler opening the same menu at the cursor — both stop propagation
// so the click never toggles expansion and the native context menu
// never surfaces. A bubble with no action rows (or no menu seam) gets
// no dots and no handler: the native right-click stays and no dead
// affordance renders.
function buildLogCollapsible(event, deps, summaryText, detailText,
                             callActions, openCallMenu, selfNode) {
  const props = {
    class: logEventClasses(event, "tool") + " log-event-collapsible",
  };
  const group = logEventGroup(event);
  if (group !== null) props.dataset = { group };
  const expanded = deps.isExpanded(event.seq);
  const toggle = h("button", {
    type: "button",
    class: "log-event-summary",
    text: summaryText,
  });
  const body = textNode("log-event-body log-event-detail", detailText);
  const labelLine = h("div", { class: "log-event-label" },
    logEventLabel(event));
  const expand = makeToggle(toggle, body, {
    expanded,
    onExpand: () => deps.rememberExpanded(event.seq),
  });
  // Registered BEFORE the node is built: makeToggle's setup touches
  // the handler's state, and a click landing mid-build must not see a
  // half-wired node.
  props.on = { click: (e) => { if (e.target !== toggle) expand(); } };
  const hasActions = Array.isArray(callActions)
    && callActions.length > 0 && typeof openCallMenu === "function";
  if (hasActions) props.class += " has-call-actions";
  const li = h("div", props, labelLine, toggle, body);
  // The one-cell box the caller's action rows read at click time:
  // the node does not exist mid-build, so buildLogEventNode passes a
  // box in and this fills it before any handler can run.
  if (selfNode) selfNode.value = li;
  if (!hasActions) return li;
  // The affordance: the dots icon leads the children (CSS places it
  // at the bubble's top-right; the padding reservation on
  // .has-call-actions keeps the label line clear of it). Its click
  // stops at the icon — it must not toggle expansion nor reach the
  // document-level menu dismissal.
  const dots = h("span", {
    class: "log-call-dots",
    title: "Tool actions",
    html: icon("ellipsis-vertical"),
    on: { click: (e) => {
      if (e && e.stopPropagation) e.stopPropagation();
      openCallMenu(dots, callActions);
    } },
  });
  dots.setAttribute("aria-label", "Tool actions");
  li.insertBefore(dots, li.children[0]);
  // Right-click on the bubble opens the SAME menu at the cursor, with
  // the native menu suppressed. An action-less bubble never reaches
  // this handler (hasActions gated the wiring), so the decorated
  // bubble never falls back to the native menu.
  li.addEventListener("contextmenu", (e) => {
    if (e && e.preventDefault) e.preventDefault();
    if (e && e.stopPropagation) e.stopPropagation();
    const point = (typeof e.clientX === "number"
                   && typeof e.clientY === "number")
      ? { x: e.clientX, y: e.clientY } : null;
    openCallMenu(point || dots, callActions);
  });
  return li;
}

// A non-collapsible node: label line (+ optional usage readout) and a
// monospace body. `severity` picks the severity class suffix.
function buildLogNote(event, deps, severity, text) {
  const head = h("div", { class: "log-event-label" },
    logEventLabel(event), buildLogUsageMeta(event.payload));
  const props = { class: logEventClasses(event, severity) };
  const group = logEventGroup(event);
  if (group !== null) props.dataset = { group };
  return h("div", props, head, textNode("log-event-body", text));
}

// The step-group key a node carries as `data-group`: nodes sharing it
// belong to one step (the model message, its call bubbles, and their
// result rows) and render tight together; different keys mark a group
// boundary. `null` when the event carries no step at all (the rhythm
// falls back to plain adjacency spacing).
function logEventGroup(event) {
  if (event.step === undefined || event.step === null) return null;
  return (event.iteration || 0) + ":" + event.step;
}

// Wrap a node carrying a step key in a `log-event-group` wrapper when
// it differs from the previous node's key (tracked through the caller's
// one-cell group dep). CSS cannot compare attribute values between
// adjacent siblings, so DOM adjacency inside a wrapper is what encodes
// "same step" for the spacing rhythm (runs.css). Returns the wrapper
// when one was created, the node itself otherwise.
function applyLogEventGroup(node, groupDep) {
  if (!groupDep || !node.dataset || node.dataset.group === undefined) {
    return node;
  }
  const group = node.dataset.group;
  if (group === groupDep.value) return node;
  groupDep.value = group;
  return h("div", { class: "log-event-group", dataset: { group } }, node);
}

// Render one canonical event as a single node, or null when the kind
// has nothing to show inline. deps: { isExpanded(seq),
// rememberExpanded(seq), group: { value }, onExplain(event, call,
// {node}), onViewImage(event, call, {node}), openCallMenu(anchor,
// actions) } — isExpanded/rememberExpanded are optional; the no-op
// default makes every collapsible start collapsed and forget
// expansion (the Logs view's fresh-render pattern). `group` is a
// one-cell tracking object shared across consecutive build calls for
// the same container (applyLogEventGroup); without it every node
// renders unwrapped.
// `onExplain(event, call, { node })` is the caller's explain hook
// (log-explain.js): a run_command tool-call bubble with the hook
// available carries an "Explain" type action. `onViewImage(event,
// call, { node })` is the parallel read_image hook (log-image.js).
// `openCallMenu(anchor, actions)` (log-call-menu.js's open) is the
// surface's per-call menu seam: with it, the action rows render
// through the bubble's dots / right-click affordance instead of the
// label line; without it the actions have no surface and no
// affordance renders.
function buildLogEventNode(event, deps) {
  const d = deps || {};
  const isExpanded = d.isExpanded || (() => false);
  const rememberExpanded = d.rememberExpanded || (() => {});
  const deps2 = { isExpanded, rememberExpanded };
  const kind = event.kind;
  const payload = event.payload || {};
  const wrapped = (node) => {
    if (!node) return null;
    return applyLogEventGroup(node, d.group);
  };
  const note = (severity, text) =>
    wrapped(buildLogNote(event, deps2, severity, text));
  switch (kind) {
    case "model_message": {
      if (!payload.content && !(payload.tool_calls || []).length) return null;
      const props = { class: logEventClasses(event, "model") };
      const group = logEventGroup(event);
      if (group !== null) props.dataset = { group };
      const li = h("div", props,
        h("div", { class: "log-event-label" },
          logEventLabel(event), buildLogUsageMeta(payload)));
      if (payload.content) {
        li.appendChild(textNode("log-event-body", payload.content));
      }
      for (const call of payload.tool_calls || []) {
        // Each collapsible reports itself back through a one-cell box
        // so the action handlers can hand the node to the caller's
        // hook at click time (the node does not exist mid-build).
        const selfNode = { value: null };
        const callActions = logCallActionRows(event, call, d, selfNode);
        li.appendChild(buildLogCollapsible(event, deps2,
          toolCallSummary(call), toolCallDetail(call),
          callActions, d.openCallMenu, selfNode));
      }
      return wrapped(li);
    }
    case "tool_call":
      // The executed call also ships inside the model_message's
      // tool_calls at the same step, and that node already renders one
      // bubble per call — a standalone bubble would render the same
      // call twice. Suppressed here (the exporter never emits it on
      // its own either); event handling is unaffected because it keys
      // on the event row, not this render.
      return null;
    case "tool_result":
      return wrapped(buildLogCollapsible(event, deps2,
        logToolResultSummary(payload), logToolResultBody(payload),
        null, null));
    case "complete":
      return note("ok", "Complete. " + (payload.content || ""));
    case "blocked":
      return note("error",
        "Blocked. " + (payload.content || payload.reason || ""));
    case "error":
      return note("error", payload.error || "The loop failed.");
    case "iteration_start":
      return note("note",
        "Iteration " + (event.iteration || 0) + " started"
        + (payload.model ? " (" + payload.model + ")" : "")
        + (payload.shell ? ", shell: " + payload.shell : "") + ".");
    case "iteration_end":
      return note("note",
        "Iteration " + (event.iteration || 0) + " ended ("
        + (payload.status || "?") + ").");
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
    case "stopped":
      return note("note", logNoteText(kind, payload));
    default:
      // system_prompt and anything unknown: nothing to render inline.
      return null;
  }
}

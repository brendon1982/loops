"use strict";

// The Explain affordance for run_command events in the shared log
// surfaces (the Logs view's runs.js and the subagents dialog's Log
// view). Both feed the canonical log events (log-renderer.js
// buildLogEventNode) that carry the command and its result directly in
// the event payload — there is no chat id and no tool_call_id to
// resolve — so the request is the generic one-shot shape
// (api.explainCommandNow, POST /api/explain-command).
//
// Ephemeral by design, mirroring the chat view's readout
// (chat-message-explanation.js): the answer renders as a DOM-only
// card after the explained event's node; nothing is persisted, and a
// re-render (filter change, tab switch, reconnect refetch) rebuilds
// the list without it. A repeated Explain on the same call replaces
// the previous readout rather than stacking a second card.
//
// Plain browser script (no modules): loaded after api.js /
// log-renderer.js in foot.html / tests/load.js. Factory style like
// the other view modules: createLogExplainModule(deps) returns the
// surface's onExplain hook (passed as buildLogEventNode's deps
// .onExplain) plus the readout renderer. The readout is seated
// relative to the explained node the renderer hands back, so each
// surface needs no container wiring.

function createLogExplainModule(deps) {
  const { api, pendingResults } = deps;

  // The readout card of the last Explain click (per surface): a
  // repeated Explain replaces it instead of stacking a second card
  // under the same call.
  let lastReadout = null;

  // The command and result text of one tool-call entry for the
  // explain request: the entry's command (tool_calls argument, or the
  // flat command field), plus the result of the most recent
  // standalone tool_result the surface fed carrying the same command.
  // Loop surfaces never share ids between the two events (a tool_call
  // row is suppressed at render), so the command text is the
  // correlation key. Returns null for anything that is not a
  // run_command call or carries no command.
  function logRunCommandPayload(call) {
    if (!call) return null;
    const normalized = normalizeToolCall(call);
    if (normalized.name !== "run_command") return null;
    const command = normalized.command
      || (normalized.args && typeof normalized.args.command === "string"
          ? normalized.args.command : null);
    if (!command) return null;
    let result = null;
    for (const pending of pendingResults || []) {
      if (pending && pending.command === command
          && typeof pending.result === "string" && pending.result) {
        result = pending.result;
        break;
      }
    }
    // Loop tool results carry the command as the event's `command`
    // field — for non-shell tools that field is the tool NAME
    // (loop/tool_calls.py), so the match above never fires for them.
    // Fall back to the exit-status line the result row summarizes.
    if (!result) {
      for (const pending of pendingResults || []) {
        if (pending && pending.command === command
            && typeof pending.exit === "string" && pending.exit) {
          result = pending.exit;
          break;
        }
      }
    }
    return { command, result };
  }

  // Render one explanation readout after the explained event's node:
  // an uppercase micro-heading label ("Explaining <command>") over the
  // text rendered as Markdown (renderMarkdown is the only sanctioned
  // path from model text to innerHTML) — the chat view's readout
  // conventions, adapted to the log-event family.
  function renderLogExplanation(node, text, command) {
    if (!node || !node.parentNode) return;
    if (lastReadout && lastReadout.parentNode) {
      lastReadout.parentNode.removeChild(lastReadout);
    }
    const label = command
      ? "Explaining " + truncate(command, 80)
      : "Explanation";
    const card = h("div", {
      class: "log-event log-event-explanation",
    });
    card.appendChild(h("div", {
      class: "log-event-explanation-label", text: label,
    }));
    const body = h("div", { class: "log-event-explanation-body" });
    body.innerHTML = renderMarkdown(text || "");
    card.appendChild(body);
    const next = node.nextSibling;
    if (next) node.parentNode.insertBefore(card, next);
    else node.parentNode.appendChild(card);
    lastReadout = card;
    return card;
  }

  // The surface's onExplain hook (buildLogEventNode deps): the
  // renderer passes the explained call's entry plus an options object
  // carrying the collapsible node the call sits in; one click per
  // affordance (the button disables while the request is in flight),
  // success renders the ephemeral readout after that node, failure
  // toasts the server's message like the chat view does.
  async function explainLogRunCommand(event, call, opts) {
    const payload = logRunCommandPayload(call);
    if (!payload) return null;
    try {
      const data = await api.explainCommandNow(payload);
      if (data && typeof data.explanation === "string") {
        return renderLogExplanation(opts && opts.node, data.explanation,
          payload.command);
      }
    } catch (err) {
      logClientError("log explain-command", err);
      toast(err.message, "error");
    }
    return null;
  }

  return {
    logRunCommandPayload,
    renderLogExplanation,
    explainLogRunCommand,
  };
}

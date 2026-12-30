"use strict";

// The Explain affordance for run_command events in the shared log
// surfaces (the goal dialog's Events tab, the Logs view's runs.js and
// the subagents dialog's Log view). All feed the canonical log events (log-renderer.js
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
// the previous readout rather than stacking a second card. The click
// seats an "Analyzing…" placeholder card immediately (same shape);
// the readout replaces it on success and a failed request removes it.
//
// Plain browser script (no modules): loaded after api.js in
// foot.html / tests/load.js. Factory style like
// the other view modules: createLogExplainModule(deps) returns the
// surface's onExplain hook (passed as buildLogEventNode's deps
// .onExplain), the readout renderer, and the tool_result correlation
// feeder (feedPendingResult) that fills the command->result list the
// hook correlates against. The readout is seated
// relative to the explained node the renderer hands back, so each
// surface needs no container wiring.

function createLogExplainModule(deps) {
  const { api, pendingResults } = deps;

  // The readout card of the last Explain click (per surface): a
  // repeated Explain replaces it instead of stacking a second card
  // under the same call.
  let lastReadout = null;
  // The "Analyzing…" placeholder card of the in-flight request, or
  // null: the click seats it immediately so the wait is visible; the
  // resolved readout replaces it and a failed request removes it.
  let pendingReadout = null;

  // The label of the readout/placeholder card: the micro-heading idiom
  // over the (truncated) explained command, or the plain fallback.
  function logExplainLabel(command) {
    return command ? "Explaining " + truncate(command, 80) : "Explanation";
  }

  // One canonical tool_result row -> one correlation entry for the
  // explain hook (command -> result text, plus the exit-status line).
  // Surfaces feed it per event as the row joins their thread (or walk
  // the whole list on a replay rebuild); the 100-entry cap and the
  // entry shape are the correlation contract with the hook below.
  function feedPendingResult(event) {
    const p = (event && event.payload) || {};
    if (!event || event.kind !== "tool_result" || !p.command) return;
    const exit = p.exit_code !== undefined && p.exit_code !== null
      ? "exit " + p.exit_code : "";
    pendingResults.unshift({ command: p.command, result: p.result || "",
      exit });
    if (pendingResults.length > 100) pendingResults.pop();
  }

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

  // Seat one card after the explained event's node and track it.
  // The node the renderer hands back is the collapsible bubble; the
  // card lands as its next sibling within the same parent.
  function seatAfterNode(node, card) {
    const next = node.nextSibling;
    if (next) node.parentNode.insertBefore(card, next);
    else node.parentNode.appendChild(card);
  }

  // Render one explanation readout after the explained event's node:
  // an uppercase micro-heading label ("Explaining <command>") over the
  // text rendered as Markdown (renderMarkdown is the only sanctioned
  // path from model text to innerHTML) — the chat view's readout
  // conventions, adapted to the log-event family. Also drops the
  // tracked placeholder (a resolved answer replaces the pending card
  // rather than stacking) and the previous readout.
  function renderLogExplanation(node, text, command) {
    if (!node || !node.parentNode) return;
    removePending();
    if (lastReadout && lastReadout.parentNode) {
      lastReadout.parentNode.removeChild(lastReadout);
    }
    const card = h("div", {
      class: "log-event log-event-explanation",
    });
    card.appendChild(h("div", {
      class: "log-event-explanation-label", text: logExplainLabel(command),
    }));
    const body = h("div", { class: "log-event-explanation-body" });
    body.innerHTML = renderMarkdown(text || "");
    card.appendChild(body);
    seatAfterNode(node, card);
    lastReadout = card;
    return card;
  }

  // The in-flight placeholder: the same card shape as the readout with
  // a muted "Analyzing…" body, seated after the explained node the
  // moment the Explain row is clicked. Removed by the next render
  // (success) or by a failed request.
  function renderPendingLogExplanation(node, command) {
    if (!node || !node.parentNode) return;
    removePending();
    const card = h("div", {
      class: "log-event log-event-explanation",
    });
    card.appendChild(h("div", {
      class: "log-event-explanation-label", text: logExplainLabel(command),
    }));
    const body = h("div", {
      class: "log-event-explanation-body pending", text: "Analyzing\u2026",
    });
    card.appendChild(body);
    seatAfterNode(node, card);
    pendingReadout = card;
    return card;
  }

  function removePending() {
    if (pendingReadout && pendingReadout.parentNode) {
      pendingReadout.parentNode.removeChild(pendingReadout);
    }
    pendingReadout = null;
  }

  // The surface's onExplain hook (buildLogEventNode deps): the
  // renderer passes the explained call's entry plus an options object
  // carrying the collapsible node the call sits in; the click seats
  // the placeholder immediately, success replaces it with the
  // ephemeral readout after that node, failure removes it and toasts
  // the server's message like the chat view does.
  async function explainLogRunCommand(event, call, opts) {
    const payload = logRunCommandPayload(call);
    if (!payload) return null;
    const node = opts && opts.node;
    renderPendingLogExplanation(node, payload.command);
    try {
      const data = await api.explainCommandNow(payload);
      if (data && typeof data.explanation === "string") {
        return renderLogExplanation(node, data.explanation,
          payload.command);
      }
      // No usable explanation in the answer: drop the placeholder —
      // the toast-less no-render outcome mirrors the pre-placeholder
      // behavior.
      removePending();
    } catch (err) {
      removePending();
      logClientError("log explain-command", err);
      toast(err.message, "error");
    }
    return null;
  }

  return {
    feedPendingResult,
    logRunCommandPayload,
    renderLogExplanation,
    renderPendingLogExplanation,
    explainLogRunCommand,
  };
}


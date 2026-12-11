"use strict";

// Logs panel: browse Ralph loop history from the .ralph folder.
// Each run folder contains config.json, iter-NN.system.txt and iter-NN.jsonl.

function createRunsModule(deps) {
  const { api } = deps;

  // The module resolves its own elements (see registry.js): no shared el
  // map from main.js.
  const el = {
    runList: byId("run-list"),
    runDetail: byId("run-detail"),
    runTitle: byId("run-title"),
    runConfig: byId("run-config"),
    iterationList: byId("iteration-list"),
    iterationDetail: byId("iteration-detail"),
    iterationTitle: byId("iteration-title"),
    iterationEvents: byId("iteration-events"),
    eventFilter: byId("event-filter"),
    eventFilterCount: byId("event-filter-count"),
    systemPrompt: byId("system-prompt"),
  };

  const state = {
    runs: [],
    selectedRun: null,
    selectedIteration: null,
    iterationData: null,
    iterationTokens: {},
    eventFilter: "",
  };

  async function refresh() {
    try {
      const data = await api.listRuns();
      state.runs = data.runs;
      renderRunList();
    } catch (err) {
      renderRunListError(err.message);
    }
  }

  // Keyed rendering (dom.js renderList): the run list is reconciled by
  // run id, so a re-render (refresh, selecting a run) updates the
  // existing items in place instead of rebuilding them.
  function renderRunList() {
    if (state.runs.length === 0) {
      renderEmptyItem(el.runList, "empty", "No runs found in .ralph.");
      return;
    }
    renderList(el.runList, state.runs, (run) => run.id,
      (run) => buildRunItem(run));
  }

  // One run list item: the item button with the formatted run id and the
  // iteration count. Built once per run id; later renders call `update`
  // to mutate the node in place.
  function buildRunItem(run) {
    const li = document.createElement("li");
    li.dataset.runId = run.id;
    // A real <button> inside the <li> keeps the item keyboard-focusable
    // and activatable with Enter/Space (native button behavior).
    const button = document.createElement("button");
    button.type = "button";
    button.className = "item-button";
    const name = document.createElement("span");
    name.className = "run-name";
    button.appendChild(name);
    const meta = document.createElement("span");
    meta.className = "meta";
    button.appendChild(meta);
    button.addEventListener("click", () => openRun(li.dataset.runId));
    li.appendChild(button);

    function update(next) {
      li.classList.toggle("selected", next.id === state.selectedRun);
      name.textContent = formatRunId(next.id);
      meta.textContent = next.iterations
        + (next.iterations === 1 ? " iteration" : " iterations");
    }

    update(run);
    return { key: run.id, node: li, update };
  }

  function renderRunListError(message) {
    renderEmptyItem(el.runList, "empty error", message);
  }

  function formatRunId(id) {
    // 20261207-181619-848154 -> 2026-12-07 18:16:19
    const m = /^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})/.exec(id);
    if (!m) return id;
    return m[1] + "-" + m[2] + "-" + m[3] + " " + m[4] + ":" + m[5] + ":" + m[6];
  }

  async function openRun(id) {
    state.selectedRun = id;
    state.selectedIteration = null;
    state.iterationData = null;
    state.iterationTokens = {};
    setHidden(el.runDetail, false);
    el.runTitle.textContent = "Run " + formatRunId(id);
    el.runConfig.textContent = "Loading...";
    // The iteration list is reconciled by iteration number in
    // renderIterationList (dom.js renderList), so stale items from a
    // previously opened run are removed there; no manual wipe needed.
    setHidden(el.iterationDetail, true);
    renderRunList();
    // Fetch → stale-check (the user may have selected another run while
    // the request was in flight) → apply, via dom.js loadGuarded. The
    // error path shows the message in the config pane, so it goes
    // through the onError callback instead of the fallback apply(null).
    const applied = await loadGuarded(
      () => api.getRun(id),
      (run) => {
        el.runConfig.textContent = JSON.stringify(run.config, null, 2);
        // Per-iteration token totals (goal 68): the run detail carries an
        // optional iteration_tokens map (number -> summed completion
        // tokens, or null for runs recorded before usage existed). Kept
        // in state so the iteration list items can render it.
        state.iterationTokens = run.iteration_tokens || {};
        renderIterationList(run.iterations);
        if (run.iterations.length > 0) {
          // Fire-and-forget: the apply callback is synchronous, so the
          // iteration fetch cannot be awaited from inside it. The stale
          // guard in openIteration covers a run switch mid-flight.
          openIteration(run.iterations[0]);
        }
      },
      () => state.selectedRun !== id,
      (err) => { el.runConfig.textContent = err.message; });
    return applied;
  }

  // Keyed rendering (dom.js renderList): the iteration list is
  // reconciled by iteration number, so a re-render updates the existing
  // items in place instead of rebuilding them.
  function renderIterationList(iterations) {
    renderList(el.iterationList, iterations, (it) => it,
      (it) => buildIterationItem(it));
  }

  // One iteration list item. Built once per iteration number; later
  // renders call `update` to mutate the node in place. The label carries
  // the iteration's summed completion tokens when the run detail
  // recorded usage (goal 68, completion-only since goal T3); the tokens
  // part is hidden for NULL/absent values (older runs).
  function buildIterationItem(it) {
    const li = document.createElement("li");
    li.dataset.iteration = String(it);
    // A real <button> inside the <li> keeps the item keyboard-focusable
    // and activatable with Enter/Space (native button behavior).
    const button = document.createElement("button");
    button.type = "button";
    button.className = "item-button";
    const name = document.createElement("span");
    name.className = "iteration-name";
    button.appendChild(name);
    const tokens = document.createElement("span");
    tokens.className = "meta iteration-tokens";
    button.appendChild(tokens);
    button.addEventListener("click", () => openIteration(Number(li.dataset.iteration)));
    li.appendChild(button);

    function update(next) {
      li.dataset.iteration = String(next);
      name.textContent = "Iteration " + next;
      const total = state.iterationTokens[String(next)];
      if (typeof total === "number" && total > 0) {
        // Completion-only label (goal T3): the number is the sum of
        // generated tokens, not the prompt-inclusive total.
        tokens.textContent = formatTokens(total) + " out tokens";
        setHidden(tokens, false);
      } else {
        tokens.textContent = "";
        setHidden(tokens, true);
      }
    }

    update(it);
    return { key: it, node: li, update };
  }

  function markSelectedIteration(iteration) {
    for (const li of el.iterationList.children) {
      li.classList.toggle("selected", li.dataset.iteration === String(iteration));
    }
  }

  async function openIteration(iteration) {
    if (!state.selectedRun) return;
    state.selectedIteration = iteration;
    markSelectedIteration(iteration);
    setHidden(el.iterationDetail, false);
    el.iterationTitle.textContent = "Iteration " + iteration;
    setEventFilter("");
    el.iterationEvents.textContent = "Loading...";
    el.systemPrompt.textContent = "Loading...";
    // Fetch → stale-check (the user may have selected another run while
    // the request was in flight) → apply, via dom.js loadGuarded. The
    // error path shows the message in the events pane (and clears the
    // system prompt), so it goes through the onError callback instead of
    // the fallback apply(null). The guard checks the run only, not the
    // iteration: openIteration sets state.selectedIteration synchronously
    // before fetching, so an iteration-based guard would classify its own
    // in-flight request as stale. The run is captured before the await so
    // the guard compares against the run this request was made for.
    const runId = state.selectedRun;
    await loadGuarded(
      () => api.getRunIteration(runId, iteration),
      (data) => {
        state.iterationData = data;
        renderEvents(data.events);
        el.systemPrompt.textContent = data.system_prompt || "(no system prompt recorded)";
      },
      () => state.selectedRun !== runId,
      (err) => {
        el.iterationEvents.textContent = err.message;
        el.systemPrompt.textContent = "";
      });
  }

  // Case-insensitive "contains" search over the whole event record.
  function eventMatchesFilter(event, needle) {
    if (!needle) return true;
    return eventSearchText(event).includes(needle);
  }

  function eventSearchText(event) {
    // Search the formatted body plus the event metadata (kind, step, ...).
    const parts = [formatEventBody(event)];
    if (event.event) parts.push(String(event.event));
    if (event.step !== undefined) parts.push("step " + event.step);
    if (event.name) parts.push(String(event.name));
    if (event.command) parts.push(String(event.command));
    if (Array.isArray(event.tool_calls)) {
      for (const call of event.tool_calls) {
        const fn = call.function || {};
        if (fn.name) parts.push(String(fn.name));
        if (fn.arguments) parts.push(String(fn.arguments));
      }
    }
    return parts.join(String.fromCharCode(10)).toLowerCase();
  }

  function setEventFilter(value) {
    state.eventFilter = (value || "").trim().toLowerCase();
    if (el.eventFilter && el.eventFilter.value !== value) {
      el.eventFilter.value = value || "";
    }
    renderEvents(state.iterationData ? state.iterationData.events : []);
  }

  // -- chat-style event rendering ------------------------------------------
  // The Logs view borrows the chat's visual language: model messages are
  // plain bubbles, tool calls and tool results are collapsed one-line
  // bubbles that expand on click, and warnings / errors / notes carry a
  // severity class. The filter box still searches the full event record.
  //
  // The collapsible bubble itself is a <tool-bubble> custom element
  // (static/js/tool-bubble.js); the event-list chrome around it (kind
  // label, step meta, ▸/▾ toggle glyph) stays here. The shared
  // formatting helpers (toolCallSummary, toolCallDetail) live in
  // tool-bubble.js; the logs-specific result summary stays here.

  // One-line summary for a tool result: the command plus exit code, with
  // the first output line when there is room.
  function toolResultSummary(event) {
    const parts = [];
    if (event.command) parts.push("$ " + truncate(event.command, 60));
    if (event.exit_code !== undefined) parts.push("→ exit " + event.exit_code);
    const text = String(event.result || "");
    const lines = text.split("\n");
    if (lines[0]) parts.push(truncate(lines[0], 60));
    if (lines.length > 1) parts.push("(" + lines.length + " lines)");
    return "✓ " + parts.join(" ");
  }

  // A collapsed bubble: the event-list chrome (kind label, step meta and
  // a ▸/▾ toggle glyph in a clickable head) around a <tool-bubble>
  // element. Clicking the head toggles the bubble; the element's own
  // summary button handles clicks on the bubble itself.
  function buildCollapsible(event, style, summaryText, detailText) {
    const li = document.createElement("li");
    li.className = "event event-collapsible event-" + (event.event || "unknown")
      + " event-" + style + " collapsed";
    const head = document.createElement("div");
    head.className = "event-head";
    const kind = document.createElement("span");
    kind.className = "event-kind";
    kind.textContent = event.event || "event";
    head.appendChild(kind);
    if (event.step !== undefined) {
      const step = document.createElement("span");
      step.className = "event-meta";
      step.textContent = "step " + event.step;
      head.appendChild(step);
    }
    const toggle = document.createElement("span");
    toggle.className = "event-toggle";
    toggle.textContent = "▸";
    head.appendChild(toggle);
    // Append first, then configure via the appendChild return value: the
    // browser upgrades the element on insertion, and the returned node is
    // the upgraded one, so the property writes land on the live element.
    const bubble = li.appendChild(document.createElement("tool-bubble"));
    bubble.summary = summaryText;
    bubble.detail = detailText;
    // The element dispatches "toggle" on every expansion change; mirror
    // it onto the list item's chrome (collapsed class + glyph).
    bubble.addEventListener("toggle", () => {
      const collapsed = li.classList.toggle("collapsed", !bubble.expanded);
      toggle.textContent = collapsed ? "▸" : "▾";
    });
    head.addEventListener("click", () => bubble.toggle());
    // Head above the bubble, matching the old event-list layout.
    li.insertBefore(head, bubble);
    return li;
  }

  // A non-collapsible bubble: label + body, styled by severity. When the
  // event carries usage (assistant events, goal 63/65), a small usage
  // line joins the head: "\u2191 12.4k / \u2193 512 tokens". Hidden when
  // usage is null/absent (older runs).
  function buildEventBubble(event, style, text) {
    const li = document.createElement("li");
    li.className = "event event-" + (event.event || "unknown")
      + " event-" + style;
    const head = document.createElement("div");
    head.className = "event-head";
    const kind = document.createElement("span");
    kind.className = "event-kind";
    kind.textContent = event.event || "event";
    head.appendChild(kind);
    if (event.step !== undefined) {
      const step = document.createElement("span");
      step.className = "event-meta";
      step.textContent = "step " + event.step;
      head.appendChild(step);
    }
    const usage = buildUsageMeta(event);
    if (usage) head.appendChild(usage);
    const body = document.createElement("pre");
    body.className = "event-body";
    body.textContent = text;
    li.appendChild(head);
    li.appendChild(body);
    return li;
  }

  // The per-message usage readout for an event, or null when the event
  // carries no usable usage record. Compact (k) formatting, matching the
  // chat meter (goal 49).
  function buildUsageMeta(event) {
    const usage = event.usage;
    if (!usage || typeof usage !== "object") return null;
    const prompt = Number(usage.prompt_tokens);
    const completion = Number(usage.completion_tokens);
    if (!(prompt >= 0) || !(completion >= 0)) return null;
    const meta = document.createElement("span");
    meta.className = "event-meta event-usage";
    meta.textContent = "\u2191 " + formatTokens(prompt)
      + " / \u2193 " + formatTokens(completion) + " tokens";
    return meta;
  }

  // Map one exported event to its bubble(s). Returns an array (an
  // assistant message with tool calls yields one bubble per call).
  function buildEventNodes(event) {
    switch (event.event) {
      case "assistant": {
        const nodes = [];
        if (event.content) {
          nodes.push(buildEventBubble(event, "model", event.content));
        }
        for (const call of event.tool_calls || []) {
          nodes.push(buildCollapsible(event, "tool",
            toolCallSummary(call), toolCallDetail(call)));
        }
        if (nodes.length === 0) {
          nodes.push(buildEventBubble(event, "model", "(empty response)"));
        }
        // Tool-call-only assistant events render as collapsible bubbles
        // without a usage line; attach the usage readout to the head of
        // the first bubble so the message's usage is still visible.
        if (event.tool_calls && event.tool_calls.length > 0
            && !event.content && nodes.length > 0) {
          const usage = buildUsageMeta(event);
          const head = nodes[0].querySelector(".event-head");
          if (usage && head) head.appendChild(usage);
        }
        return nodes;
      }
      case "tool_result":
        return [buildCollapsible(event, "tool", toolResultSummary(event),
          formatEventBody(event))];
      case "duplicate_warning":
        return [buildEventBubble(event, "warning",
          "Repeated tool call: " + (event.command || "unknown")
          + (event.count !== undefined ? " (×" + event.count + ")" : ""))];
      case "duplicate_blocked":
      case "stuck":
        return [buildEventBubble(event, "error",
          (event.event === "stuck" ? "Stuck on: " : "Duplicate tool call blocked: ")
          + (event.command || "unknown"))];
      case "complete":
        return [buildEventBubble(event, "ok",
          "Complete. " + (event.content || ""))];
      case "blocked":
        return [buildEventBubble(event, "error",
          "Blocked. " + (event.content || event.reason || ""))];
      case "error":
        return [buildEventBubble(event, "error",
          event.error || "The loop failed.")];
      case "iteration_start":
        return [buildEventBubble(event, "note",
          "Iteration " + (event.iteration || 0) + " started"
          + (event.model ? " (" + event.model + ")" : "")
          + (event.shell ? ", shell: " + event.shell : "") + ".")];
      case "iteration_end":
        return [buildEventBubble(event, "note",
          "Iteration " + (event.iteration || 0) + " ended ("
          + (event.status || "?") + ").")];
      case "progress_phase":
        return [buildEventBubble(event, "note",
          "Progress phase: updating PROGRESS.md.")];
      case "reflection":
        return [buildEventBubble(event, "note",
          "Reflecting on blocked command: " + (event.command || ""))];
      case "no_action":
        return [buildEventBubble(event, "note", "No action taken.")];
      case "empty_response":
        return [buildEventBubble(event, "note",
          "The model returned an empty response.")];
      case "truncated_tool_call":
        return [buildEventBubble(event, "note", "Truncated tool call; retrying.")];
      case "truncated_tool_call_gave_up":
        return [buildEventBubble(event, "note", "Truncated tool call gave up.")];
      case "complete_ignored":
        return [buildEventBubble(event, "note",
          "Complete marker ignored (not the final step).")];
      case "blocked_ignored":
        return [buildEventBubble(event, "note",
          "Blocked marker ignored (not the final step).")];
      case "step_limit":
        return [buildEventBubble(event, "note", "Step limit reached.")];
      case "max_iterations":
        return [buildEventBubble(event, "note", "Maximum iterations reached.")];
      case "stopped":
        return [buildEventBubble(event, "note",
          "Loop stopped (" + (event.reason || "cancel requested") + ").")];
      default:
        return [buildEventBubble(event, "note", formatEventBody(event))];
    }
  }

  function renderEvents(events) {
    clear(el.iterationEvents);
    if (!events || events.length === 0) {
      renderEmptyItem(el.iterationEvents, "empty", "No events recorded.");
      return;
    }
    const needle = state.eventFilter;
    let shown = 0;
    for (const event of events) {
      if (!eventMatchesFilter(event, needle)) continue;
      shown++;
      for (const node of buildEventNodes(event)) {
        el.iterationEvents.appendChild(node);
      }
    }
    if (shown === 0) {
      renderEmptyItem(el.iterationEvents, "empty",
        "No events match \"" + needle + "\".");
    }
    updateEventFilterCount(events.length, shown);
  }

  function updateEventFilterCount(total, shown) {
    if (!el.eventFilterCount) return;
    if (!state.eventFilter) {
      el.eventFilterCount.textContent = "";
      return;
    }
    el.eventFilterCount.textContent = shown + " of " + total + " events";
  }

  function formatEventBody(event) {
    switch (event.event) {
      case "assistant": {
        const lines = [];
        if (event.content) lines.push(event.content);
        if (Array.isArray(event.tool_calls)) {
          for (const call of event.tool_calls) {
            const fn = call.function || {};
            lines.push("tool_call: " + (fn.name || "?"));
            if (fn.arguments) {
              let pretty = fn.arguments;
              try { pretty = JSON.stringify(JSON.parse(fn.arguments), null, 2); } catch (_) { /* keep raw */ }
              lines.push(pretty);
            }
          }
        }
        return lines.join("\n");
      }
      case "tool_result": {
        const lines = [];
        if (event.command) lines.push("$ " + event.command);
        if (event.exit_code !== undefined) lines.push("exit_code: " + event.exit_code);
        if (event.result) lines.push(event.result);
        return lines.join("\n");
      }
      case "iteration_start":
        return "model: " + (event.model || "?") + ", shell: " + (event.shell || "?");
      default: {
        const { event: _kind, iteration: _it, step: _step, ...rest } = event;
        return JSON.stringify(rest, null, 2);
      }
    }
  }

  function closeRun() {
    state.selectedRun = null;
    state.selectedIteration = null;
    setHidden(el.runDetail, true);
    renderRunList();
  }

  function wire() {
    byId("btn-refresh-runs").addEventListener("click", refresh);
    byId("btn-close-run").addEventListener("click", closeRun);
    if (el.eventFilter) {
      el.eventFilter.addEventListener("input", () => setEventFilter(el.eventFilter.value));
      el.eventFilter.addEventListener("keydown", (ev) => {
        if (ev.key === "Escape") setEventFilter("");
      });
    }
  }

  return {
    refresh, openRun, openIteration, closeRun, wire, state,
    setEventFilter, eventMatchesFilter,
  };
}

// Registration (registry.js): the runs list refreshes at boot and every
// 10s while the logs view is active.
registerView("logs", createRunsModule, {
  viewId: "logs-view",
  refresh: (mod) => mod.refresh(),
  intervals: [
    { ms: 10000, run: (mod) => mod.refresh(), whenActive: true },
  ],
});

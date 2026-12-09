"use strict";

// Logs panel: browse Ralph loop history from the .ralph folder.
// Each run folder contains config.json, iter-NN.system.txt and iter-NN.jsonl.

function createRunsModule(deps) {
  const { api, el } = deps;

  const state = {
    runs: [],
    selectedRun: null,
    selectedIteration: null,
    iterationData: null,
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

  function renderRunList() {
    el.runList.innerHTML = "";
    if (state.runs.length === 0) {
      const li = document.createElement("li");
      li.className = "empty";
      li.textContent = "No runs found in .ralph.";
      el.runList.appendChild(li);
      return;
    }
    for (const run of state.runs) {
      const li = document.createElement("li");
      if (run.id === state.selectedRun) li.classList.add("selected");
      // A real <button> inside the <li> keeps the item keyboard-focusable
      // and activatable with Enter/Space (native button behavior).
      const button = document.createElement("button");
      button.type = "button";
      button.className = "item-button";
      const name = document.createElement("span");
      name.className = "run-name";
      name.textContent = formatRunId(run.id);
      const meta = document.createElement("span");
      meta.className = "meta";
      meta.textContent = run.iterations + (run.iterations === 1 ? " iteration" : " iterations");
      button.appendChild(name);
      button.appendChild(meta);
      button.addEventListener("click", () => openRun(run.id));
      li.appendChild(button);
      el.runList.appendChild(li);
    }
  }

  function renderRunListError(message) {
    el.runList.innerHTML = "";
    const li = document.createElement("li");
    li.className = "empty error";
    li.textContent = message;
    el.runList.appendChild(li);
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
    el.runDetail.hidden = false;
    el.runTitle.textContent = "Run " + formatRunId(id);
    el.runConfig.textContent = "Loading...";
    el.iterationList.innerHTML = "";
    el.iterationDetail.hidden = true;
    renderRunList();
    try {
      const run = await api.getRun(id);
      el.runConfig.textContent = JSON.stringify(run.config, null, 2);
      renderIterationList(run.iterations);
      if (run.iterations.length > 0) {
        await openIteration(run.iterations[0]);
      }
    } catch (err) {
      el.runConfig.textContent = err.message;
    }
  }

  function renderIterationList(iterations) {
    el.iterationList.innerHTML = "";
    for (const it of iterations) {
      const li = document.createElement("li");
      li.dataset.iteration = String(it);
      // A real <button> inside the <li> keeps the item keyboard-focusable
      // and activatable with Enter/Space (native button behavior).
      const button = document.createElement("button");
      button.type = "button";
      button.className = "item-button";
      button.textContent = "Iteration " + it;
      button.addEventListener("click", () => openIteration(it));
      li.appendChild(button);
      el.iterationList.appendChild(li);
    }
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
    el.iterationDetail.hidden = false;
    el.iterationTitle.textContent = "Iteration " + iteration;
    setEventFilter("");
    el.iterationEvents.textContent = "Loading...";
    el.systemPrompt.textContent = "Loading...";
    try {
      const data = await api.getRunIteration(state.selectedRun, iteration);
      state.iterationData = data;
      renderEvents(data.events);
      el.systemPrompt.textContent = data.system_prompt || "(no system prompt recorded)";
    } catch (err) {
      el.iterationEvents.textContent = err.message;
      el.systemPrompt.textContent = "";
    }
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

  const SUMMARY_MAX = 120;

  function truncate(text, max) {
    text = String(text).replace(/\s+/g, " ").trim();
    return text.length > max ? text.slice(0, max - 1) + "\u2026" : text;
  }

  // Short argument hint for a tool call: the command for run_command,
  // the path for file tools, otherwise a compact JSON of the arguments.
  function toolCallHint(name, args) {
    if (!args || typeof args !== "object") return "";
    if (name === "run_command" && typeof args.command === "string") {
      return args.command;
    }
    for (const key of ["path", "file_path", "filename"]) {
      if (typeof args[key] === "string") return args[key];
    }
    try {
      return JSON.stringify(args);
    } catch (err) {
      return "";
    }
  }

  // One collapsed line per tool call: "🔧 name — hint".
  function toolCallSummary(call) {
    const fn = call.function || {};
    const name = fn.name || "tool";
    let args = fn.arguments;
    if (typeof args === "string") {
      try { args = JSON.parse(args); } catch (err) { /* keep raw */ }
    }
    const hint = toolCallHint(name, args);
    return "🔧 " + name + (hint ? " — " + truncate(hint, SUMMARY_MAX) : "");
  }

  // Full payload shown when a tool-call bubble is expanded.
  function toolCallDetail(call) {
    const fn = call.function || {};
    let args = fn.arguments;
    if (typeof args === "string") {
      try { args = JSON.stringify(JSON.parse(args), null, 2); } catch (err) { /* raw */ }
    } else if (args !== undefined && args !== null) {
      try { args = JSON.stringify(args, null, 2); } catch (err) { /* raw */ }
    }
    return "tool_call: " + (fn.name || "tool") + "\n" + (args || "");
  }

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

  // A collapsed bubble: a summary line plus a hidden full payload. The
  // summary is a real <button> so it is keyboard-accessible; clicking
  // anywhere on the bubble toggles it.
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
    const summary = document.createElement("button");
    summary.type = "button";
    summary.className = "event-summary";
    summary.textContent = summaryText;
    summary.setAttribute("aria-expanded", "false");
    const body = document.createElement("pre");
    body.className = "event-body";
    body.textContent = detailText;
    const expand = () => {
      const collapsed = li.classList.toggle("collapsed");
      toggle.textContent = collapsed ? "▸" : "▾";
      summary.setAttribute("aria-expanded", collapsed ? "false" : "true");
    };
    summary.addEventListener("click", (e) => {
      // The head handler also fires for bubbled clicks; stop the summary's
      // own click from bubbling so the toggle does not fire twice.
      if (e && e.stopPropagation) e.stopPropagation();
      expand();
    });
    head.addEventListener("click", expand);
    li.appendChild(head);
    li.appendChild(summary);
    li.appendChild(body);
    return li;
  }

  // A non-collapsible bubble: label + body, styled by severity.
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
    const body = document.createElement("pre");
    body.className = "event-body";
    body.textContent = text;
    li.appendChild(head);
    li.appendChild(body);
    return li;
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
    el.iterationEvents.innerHTML = "";
    if (!events || events.length === 0) {
      const li = document.createElement("li");
      li.className = "empty";
      li.textContent = "No events recorded.";
      el.iterationEvents.appendChild(li);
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
      const li = document.createElement("li");
      li.className = "empty";
      li.textContent = "No events match \"" + needle + "\".";
      el.iterationEvents.appendChild(li);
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
    el.runDetail.hidden = true;
    renderRunList();
  }

  function wire() {
    document.getElementById("btn-refresh-runs").addEventListener("click", refresh);
    document.getElementById("btn-close-run").addEventListener("click", closeRun);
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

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
    return parts.join(String.fromCharCode(10)).toLowerCase();
  }

  function setEventFilter(value) {
    state.eventFilter = (value || "").trim().toLowerCase();
    if (el.eventFilter && el.eventFilter.value !== value) {
      el.eventFilter.value = value || "";
    }
    renderEvents(state.iterationData ? state.iterationData.events : []);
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
      const li = document.createElement("li");
      li.className = "event event-" + (event.event || "unknown");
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
      head.addEventListener("click", () => {
        const collapsed = li.classList.toggle("collapsed");
        toggle.textContent = collapsed ? "▸" : "▾";
      });
      li.classList.add("collapsed");
      toggle.textContent = "▸";
      li.appendChild(head);
      const body = document.createElement("pre");
      body.className = "event-body";
      body.textContent = formatEventBody(event);
      li.appendChild(body);
      el.iterationEvents.appendChild(li);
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

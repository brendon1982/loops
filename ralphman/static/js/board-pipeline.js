"use strict";

// The feature dialog's pipeline section (goal 59): everything the
// section renders and mutates — the rich pipeline view (rounds with
// per-step feedback and expandable chat-style transcripts, proposals
// with links to materialized goals, the attention state with its
// resolve affordance), the feature dialog's history tab, the tab
// switcher, and the live SSE reconciliation (run/step/proposal status
// updates in place, transcript appends deduped by seq). Extracted
// from board.js so the board module keeps only the board rendering,
// the feature dialog shell and the system controls.
//
// Plain browser script (no modules): loaded before board.js in
// foot.html / tests/load.js, so its top-level factory declaration is
// visible to board.js in the shared scope.
//
// Closure dependencies are explicit (createPipelineModule(deps)):
//   api     — the board API client (same object board.js uses).
//   el      — the pipeline/history/tab entries from board.js's element
//             map (featurePipeline, featureHistory, featureTab*).
//   shared  — accessors for the state this module shares with board.js:
//             getSelectedFeature(), getFeatureTab(), findFeature(id),
//             refresh(), renderFeatureDialog(feature). Everything else
//             (the pipeline payload, the per-step transcript state, the
//             expanded run ids) is private to this module.
//   boardHelpers — the shared builders board.js passes in:
//             { setMessage, buildEventNode, buildHistoryRow,
//               formatDurationSeconds }. board-helpers.js provides the
//             first two; the history-row builder and the duration
//             formatter stay in board.js (the goal dialog uses them
//             too) and are handed over here.

function createPipelineModule(deps) {
  const { api, el, shared, boardHelpers } = deps;
  const { setMessage, buildEventNode, buildHistoryRow,
          formatDurationSeconds } = boardHelpers;

  // Feature statuses, in board-column order (mirrors board.FEATURE_STATUSES).
  // Used to label the feature dialog's history rows.
  const COLUMN_LABELS = {
    draft: "Draft", running: "Running", reviewing: "Reviewing",
    complete: "Complete", attention: "Attention",
  };

  // Section-local state (goal 59): the loaded pipeline payload, the
  // per-step transcript state (loaded flag, dedupe by seq, expanded
  // seqs), and the expanded run ids. `selectedFeature` and the tab
  // stay shared with board.js and are read through the `shared`
  // accessors; `expandedSeqs` is shared too (the goal dialog's event
  // thread keys its collapsible bubbles by the same seq-keyed Set),
  // so it is handed in via deps.
  const state = {
    pipeline: null,        // the last /pipeline payload for the dialog
    pipelineSteps: {},     // stepId -> { loaded, seenSeqs, lastSeq }
    expandedRuns: new Set(),
    expandedSeqs: deps.expandedSeqs,
  };

  // Reset the section state for a newly opened (or closed) feature.
  // board.js calls this from openFeature/closeFeature.
  function reset() {
    state.pipeline = null;
    state.pipelineSteps = {};
    state.expandedRuns = new Set();
  }

  // Load the rich pipeline payload (runs + steps + proposals) for the
  // given feature and render the section. board.js calls this from
  // openFeature after the dialog shell is up; the summary payload
  // (feature.pipeline) is the fallback when the endpoint fails.
  async function load(featureId, feature) {
    try {
      state.pipeline = await api.featurePipeline(featureId);
    } catch (err) {
      state.pipeline = feature.pipeline || { runs: [], proposals: [] };
    }
    if (shared.getSelectedFeature() === featureId) {
      renderFeaturePipeline(feature);
    }
  }

  // -- feature dialog: pipeline section (goal 16) ---------------------------
  //
  // The rich pipeline view: rounds (newest first) with per-step
  // feedback and expandable chat-style transcripts, the proposals
  // (with links to materialized goals), and the attention state with
  // its resolve affordance. Data comes from the dedicated
  // ``/pipeline`` endpoint (runs carry their steps and proposals);
  // live updates ride the ``feature-<id>`` SSE channel and append
  // without a full re-render (dedupe by seq, the goal-events
  // discipline).

  // Outcome summaries: "2 findings \u2192 2 goals" / "clean" / the raw
  // failure text. The proposal count comes from the run's proposals.
  function outcomeSummary(run) {
    const outcome = run.outcome || "";
    if (outcome === "clean") return "clean";
    if (outcome === "findings") {
      const count = (run.proposals || []).length;
      return count + (count === 1 ? " finding \u2192 1 goal"
        : " findings \u2192 " + count + " goals");
    }
    if (outcome === "cap") return "round cap exceeded";
    return outcome || "\u2014";
  }

  // "12s" / "1m 5s" from the step's started/finished timestamps.
  function formatDuration(started, finished) {
    if (!started || !finished) return "";
    return formatDurationSeconds(Math.max(0, finished - started));
  }

  // Format a token count compactly: 1234 -> "1.2k", 128000 -> "128k".
  // Same helper as the chat's context meter (goal 49); duplicated here
  // because chat.js keeps its copy private.
  function formatTokens(count) {
    if (count >= 1000) {
      const thousands = count / 1000;
      const text = thousands >= 100 ? String(Math.round(thousands))
        : String(Math.round(thousands * 10) / 10);
      return text + "k";
    }
    return String(count);
  }

  // One step's meta line: name, status, duration, tokens/steps, error.
  function stepMetaText(step) {
    const parts = [step.name || "step"];
    parts.push(step.status || "?");
    const duration = formatDuration(step.started, step.finished);
    if (duration) parts.push(duration);
    if (step.tokens) parts.push(formatTokens(step.tokens) + " tokens");
    if (step.steps) parts.push(step.steps + " steps");
    if (step.error) parts.push("\u2716 " + step.error);
    return parts.join(" \u00b7 ");
  }

  // The attention state: why the feature needs attention (the
  // coordinator's explanatory note in the description) plus the
  // resolve affordance (move the feature back to running).
  function buildAttentionBlock(feature) {
    const div = document.createElement("div");
    div.className = "board-pipeline-attention";
    const failed = (feature.cards || [])
      .filter((card) => card.column === "failed");
    let why = "";
    if (feature.status === "attention") {
      why = "The feature needs attention.";
      const note = attentionNote(feature);
      if (note) why += " " + note;
    } else if (failed.length > 0) {
      why = failed.length + (failed.length === 1
        ? " goal failed" : " goals failed") + ": "
        + failed.map((card) => card.title || "(untitled)").join(", ")
        + ". Resolve the failed goal(s) to clear the flag.";
    }
    if (why) {
      div.appendChild(textNode("board-pipeline-attention-why", "\u26a0 " + why));
    }
    if (feature.status === "attention") {
      const resolve = document.createElement("button");
      resolve.type = "button";
      resolve.className = "board-pipeline-resolve";
      resolve.textContent = "Resolve";
      resolve.addEventListener("click", () => {
        resolveAttention(feature.id);
      });
      div.appendChild(resolve);
    }
    return div;
  }

  // The coordinator's explanatory note ("[attention] ..." appended to
  // the feature's description by the coordinator).
  function attentionNote(feature) {
    const description = feature.description || "";
    const index = description.indexOf("[attention]");
    if (index === -1) return "";
    return description.slice(index + "[attention]".length).trim();
  }

  // The resolve affordance: move the feature back to running (the
  // server is authoritative; the flag clears automatically once no
  // failed cards remain).
  async function resolveAttention(featureId) {
    try {
      await api.moveFeature(featureId, "running");
      setMessage("");
      await shared.refresh();
      if (shared.getSelectedFeature() === featureId) {
        const feature = await api.getFeature(featureId);
        shared.renderFeatureDialog(feature);
      }
    } catch (err) {
      setMessage(err.message, "error");
    }
  }

  // Full render of the pipeline section from the /pipeline payload.
  function renderFeaturePipeline(feature) {
    el.featurePipeline.innerHTML = "";
    if (feature.needs_attention || feature.status === "attention") {
      el.featurePipeline.appendChild(buildAttentionBlock(feature));
    }
    const pipeline = state.pipeline || {};
    const runs = pipeline.runs || [];
    if (runs.length === 0) {
      el.featurePipeline.appendChild(textNode("board-history-empty",
        "No pipeline runs yet."));
      return;
    }
    for (const run of runs) {
      el.featurePipeline.appendChild(buildPipelineRun(feature, run));
    }
  }

  // One round: the header line (round, status, outcome summary) and,
  // when expanded, the steps and the run's proposals.
  function buildPipelineRun(feature, run) {
    const div = document.createElement("div");
    div.className = "board-pipeline-run";
    div.dataset.runId = String(run.id);
    const line = document.createElement("button");
    line.type = "button";
    line.className = "board-pipeline-run-line";
    line.textContent = "Round " + (run.round || 0) + " \u2014 "
      + (run.status || "?") + " \u00b7 " + outcomeSummary(run);
    const body = document.createElement("div");
    body.className = "board-pipeline-run-body";
    const expanded = state.expandedRuns.has(run.id);
    body.hidden = !expanded;
    line.setAttribute("aria-expanded", expanded ? "true" : "false");
    // The steps and proposals are built once and kept in the body;
    // expanding only toggles visibility (the transcript inside each
    // step still loads lazily on first expand).
    for (const step of run.steps || []) {
      body.appendChild(buildPipelineStep(feature, run, step));
    }
    for (const proposal of run.proposals || []) {
      body.appendChild(buildProposalRow(feature, proposal));
    }
    line.addEventListener("click", () => {
      body.hidden = !body.hidden;
      line.setAttribute("aria-expanded", body.hidden ? "false" : "true");
      if (body.hidden) state.expandedRuns.delete(run.id);
      else state.expandedRuns.add(run.id);
    });
    div.appendChild(line);
    div.appendChild(body);
    return div;
  }

  // One step: the meta line and the expandable transcript container.
  // The transcript loads lazily on first expand (the paged endpoint).
  function buildPipelineStep(feature, run, step) {
    const div = document.createElement("div");
    div.className = "board-pipeline-step";
    div.dataset.stepId = String(step.id);
    const line = document.createElement("button");
    line.type = "button";
    line.className = "board-pipeline-step-line";
    line.textContent = stepMetaText(step);
    const transcript = document.createElement("div");
    transcript.className = "board-pipeline-transcript";
    transcript.hidden = true;
    line.setAttribute("aria-expanded", "false");
    line.addEventListener("click", () => {
      transcript.hidden = !transcript.hidden;
      line.setAttribute("aria-expanded", transcript.hidden ? "false" : "true");
      if (!transcript.hidden) loadStepTranscript(feature.id, run.id, step.id);
    });
    div.appendChild(line);
    div.appendChild(transcript);
    return div;
  }

  // One proposal row: title, rationale, status; materialized proposals
  // link to the goal dialog.
  function buildProposalRow(feature, proposal) {
    const div = document.createElement("div");
    div.className = "board-pipeline-proposal";
    div.dataset.proposalId = String(proposal.id);
    const title = document.createElement("div");
    title.className = "board-pipeline-proposal-title";
    title.textContent = proposal.title || "(untitled)";
    div.appendChild(title);
    if (proposal.rationale) {
      div.appendChild(textNode("board-pipeline-proposal-rationale",
        proposal.rationale));
    }
    const status = document.createElement("div");
    status.className = "board-pipeline-proposal-status";
    status.textContent = proposal.status || "proposed";
    div.appendChild(status);
    if (proposal.status === "materialized" && proposal.materialized_card_id) {
      const open = document.createElement("button");
      open.type = "button";
      open.className = "board-pipeline-proposal-open";
      open.textContent = "Open goal";
      open.addEventListener("click", (event) => {
        event.stopPropagation();
        shared.openGoal(proposal.materialized_card_id);
      });
      div.appendChild(open);
    }
    return div;
  }

  // Load (once) and render one step's transcript into its container.
  async function loadStepTranscript(featureId, runId, stepId) {
    const key = String(stepId);
    const stepState = state.pipelineSteps[key]
      || (state.pipelineSteps[key] = {
        loaded: false, seenSeqs: new Set(), lastSeq: 0,
      });
    if (stepState.loaded) return;
    stepState.loaded = true;
    const container = findStepTranscript(stepId);
    if (!container) return;
    try {
      const data = await api.pipelineStepEvents(featureId, runId, stepId, 0);
      for (const event of data.events || []) {
        appendPipelineEvent(container, stepState, event);
      }
      if (!container.children.length) {
        container.appendChild(textNode("board-history-empty",
          "No events recorded."));
      }
    } catch (err) {
      container.appendChild(textNode("board-history-empty", err.message));
    }
  }

  // Find a step's transcript container in the rendered section.
  function findStepTranscript(stepId) {
    const step = el.featurePipeline.querySelector(
      '[data-step-id="' + stepId + '"]');
    if (!step) return null;
    return step.querySelector(".board-pipeline-transcript") || null;
  }

  // Append one pipeline event to a transcript, deduped by seq (the SSE
  // channel and the paged replay can overlap).
  function appendPipelineEvent(container, stepState, event) {
    if (event.seq !== undefined) {
      if (stepState.seenSeqs.has(event.seq)) return;
      stepState.seenSeqs.add(event.seq);
      if (event.seq > stepState.lastSeq) stepState.lastSeq = event.seq;
    }
    const div = buildEventNode(event, state.expandedSeqs);
    if (!div) return;
    // Drop the "No events recorded." placeholder when real events land.
    const placeholder = container.querySelector(".board-history-empty");
    if (placeholder && container.children.length === 1) {
      container.innerHTML = "";
    }
    container.appendChild(div);
  }

  // -- live pipeline updates (goal 16) ---------------------------------------
  //
  // The ``feature-<id>`` channel carries the pipeline run/step/proposal
  // events. Run/step status changes update the rendered rows in place;
  // new transcript events append to an expanded transcript (dedupe by
  // seq). Anything the dialog cannot reconcile in place triggers a
  // reload of the pipeline payload.

  function onPipelineEvent(eventType, payload) {
    const selectedFeature = shared.getSelectedFeature();
    if (!selectedFeature || !payload) return;
    if (payload.featureId && payload.featureId !== selectedFeature) {
      return;
    }
    switch (eventType) {
      case "pipeline_run_started":
        // A new round: reload so the run (with its steps) renders.
        reloadPipeline(selectedFeature);
        break;
      case "pipeline_run_finished":
        updateRunLine(payload);
        break;
      case "pipeline_step_finished":
        updateStepLine(payload);
        break;
      case "proposal_materialized":
        updateProposalStatus(payload);
        break;
      default:
        break;
    }
  }

  // Reload the pipeline payload and re-render the section.
  async function reloadPipeline(featureId) {
    try {
      state.pipeline = await api.featurePipeline(featureId);
      if (shared.getSelectedFeature() === featureId
          && shared.getFeatureTab() === "pipeline") {
        const feature = shared.findFeature(featureId);
        if (feature) renderFeaturePipeline(feature);
      }
    } catch (err) {
      // Keep the last known payload; the next refresh reconciles.
    }
  }

  function updateRunLine(payload) {
    const run = ((state.pipeline || {}).runs || [])
      .find((r) => r.id === payload.runId);
    if (run) {
      run.status = payload.status;
      run.outcome = payload.outcome;
    }
    const div = el.featurePipeline.querySelector(
      '[data-run-id="' + payload.runId + '"]');
    if (!div) return;
    const line = div.querySelector(".board-pipeline-run-line");
    if (line) {
      line.textContent = "Round " + ((run && run.round) || 0) + " \u2014 "
        + (payload.status || "?") + " \u00b7 " + outcomeSummary(run || {});
    }
  }

  function updateStepLine(payload) {
    const div = el.featurePipeline.querySelector(
      '[data-step-id="' + payload.stepId + '"]');
    if (!div) return;
    const line = div.querySelector(".board-pipeline-step-line");
    if (!line) return;
    const parts = [payload.name || "step", payload.status || "?"];
    if (payload.error) parts.push("\u2716 " + payload.error);
    line.textContent = parts.join(" \u00b7 ");
  }

  function updateProposalStatus(payload) {
    const div = el.featurePipeline.querySelector(
      '[data-proposal-id="' + payload.proposalId + '"]');
    if (!div) return;
    const status = div.querySelector(".board-pipeline-proposal-status");
    if (status) status.textContent = "materialized";
    if (!div.querySelector(".board-pipeline-proposal-open")) {
      const open = document.createElement("button");
      open.type = "button";
      open.className = "board-pipeline-proposal-open";
      open.textContent = "Open goal";
      open.addEventListener("click", (event) => {
        event.stopPropagation();
        shared.openGoal(payload.cardId);
      });
      div.appendChild(open);
    }
  }

  // Append a live transcript event to every expanded transcript whose
  // step matches the event's step id (the event carries no feature id,
  // so the rendered transcripts are the filter).
  function onPipelineEventRow(event) {
    if (!shared.getSelectedFeature() || !event || event.stepId === undefined) {
      return;
    }
    const stepState = state.pipelineSteps[String(event.stepId)];
    if (!stepState || !stepState.loaded) return;
    const container = findStepTranscript(event.stepId);
    if (!container || container.hidden) return;
    appendPipelineEvent(container, stepState, event);
  }

  // -- feature dialog: history tab -------------------------------------------

  async function loadFeatureHistory(featureId) {
    try {
      const data = await api.featureHistory(featureId);
      renderFeatureHistory(data.history || []);
    } catch (err) {
      clear(el.featureHistory);
      el.featureHistory.appendChild(textNode("board-history-empty",
        err.message));
    }
  }

  // Keyed by history row id: rows survive re-renders like every other
  // board list.
  function renderFeatureHistory(rows) {
    if (!rows || rows.length === 0) {
      clear(el.featureHistory);
      el.featureHistory.appendChild(textNode("board-history-empty",
        "No history yet."));
      return;
    }
    renderList(el.featureHistory, rows, (row) => row.id,
      (row) => buildHistoryRow(row, COLUMN_LABELS));
  }

  // -- feature dialog: tab switcher ------------------------------------------

  function setFeatureTab(tab) {
    shared.setFeatureTab(tab === "pipeline" ? "pipeline"
      : tab === "history" ? "history" : "goals");
    el.featureTabGoals.classList.toggle("active", shared.getFeatureTab() === "goals");
    el.featureTabPipeline.classList.toggle("active", shared.getFeatureTab() === "pipeline");
    el.featureTabHistory.classList.toggle("active", shared.getFeatureTab() === "history");
    el.featureGoals.toggleAttribute("hidden", shared.getFeatureTab() !== "goals");
    el.featurePipeline.toggleAttribute("hidden", shared.getFeatureTab() !== "pipeline");
    el.featureHistory.toggleAttribute("hidden", shared.getFeatureTab() !== "history");
  }

  return {
    reset, load, setFeatureTab,
    renderFeaturePipeline,
    resolveAttention, onPipelineEvent, onPipelineEventRow,
    loadStepTranscript, reloadPipeline,
    loadFeatureHistory,
  };
}
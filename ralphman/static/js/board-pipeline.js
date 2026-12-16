"use strict";

// The feature dialog's pipeline section: everything the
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
//
// The shared builders (setMessage, buildHistoryRow, wireTabs,
// displayName) live in board-helpers.js and the shared log-event
// renderer (buildLogEventNode) in log-renderer.js; the generic
// seq-dedupe tracker (createSeqTracker) lives in dom.js, all read as
// shared globals. The duration formatter lives in format.js.

function createPipelineModule(deps) {
  const { api, el, shared } = deps;

  // The class of the empty-placeholder <pre> the pipeline section puts in
  // its empty containers ("No pipeline runs yet." / "No events recorded.").
  // Defined once here so appendPipelineEvent can find and drop it.
  const PIPELINE_EMPTY_CLASS = "board-history-empty";

  // Feature statuses, in board-column order (mirrors board.FEATURE_STATUSES).
  // Used to label the feature dialog's history rows.
  const COLUMN_LABELS = {
    draft: "Draft", running: "Running", reviewing: "Reviewing",
    complete: "Complete", attention: "Attention",
  };

  // Section-local state: the loaded pipeline payload, the
  // per-step transcript state (loaded flag, dedupe by seq, expanded
  // seqs), and the expanded run ids. `selectedFeature` and the tab
  // stay shared with board.js and are read through the `shared`
  // accessors; `expandedSeqs` is shared too (the goal dialog's event
  // thread keys its collapsible bubbles by the same seq-keyed Set),
  // so it is handed in via deps.
  const state = {
    pipeline: null,        // the last /pipeline payload for the dialog
    // stepId -> { loaded, tracker } — the per-step transcript state:
    // the loaded flag plus the seq-dedupe tracker (dom.js).
    pipelineSteps: {},
    expandedRuns: new Set(),
    expandedSeqs: deps.expandedSeqs,
  };

  // The shared renderer's expansion deps: reads and writes the shared
  // per-seq expansion Set (state.expandedSeqs), so expansion survives
  // the transcript's full re-renders.
  const expandDeps = {
    isExpanded: (seq) => seq !== undefined && seq !== null
      && state.expandedSeqs.has(seq),
    rememberExpanded: (seq) => {
      if (seq !== undefined && seq !== null) state.expandedSeqs.add(seq);
    },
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
      logClientError("pipeline load", err);
      state.pipeline = feature.pipeline || { runs: [], proposals: [] };
    }
    if (shared.getSelectedFeature() === featureId) {
      renderFeaturePipeline(feature);
    }
  }

  // -- feature dialog: pipeline section -------------------------------------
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

  // The run header line: "Round N — status · summary". Shared by the
  // full render (buildPipelineRun) and the live SSE update
  // (updateRunLine) so the two copies of the string stay in sync.
  function runLineText(run) {
    return metaLine("Round " + ((run && run.round) || 0) + " \u2014 "
      + ((run && run.status) || "?"), outcomeSummary(run || {}));
  }

  // "12s" / "1m 5s" from the step's started/finished timestamps.
  function formatDuration(started, finished) {
    if (!started || !finished) return "";
    return formatDurationSeconds(Math.max(0, finished - started));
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
    return metaLine(...parts);
  }

  // The attention state: why the feature needs attention (the
  // coordinator's explanatory note in the description) plus the
  // resolve affordance (move the feature back to running).
  function buildAttentionBlock(feature) {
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
        + failed.map((card) => displayName(card)).join(", ")
        + ". Resolve the failed goal(s) to clear the flag.";
    }
    return h("div", { class: "board-pipeline-attention" },
      why && textNode("board-pipeline-attention-why", "\u26a0 " + why),
      feature.status === "attention" && h("button", {
        type: "button",
        class: "board-pipeline-resolve",
        text: "Resolve",
        on: { click: () => resolveAttention(feature.id) },
      }));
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
      logClientError("pipeline attention resolve", err);
      setMessage(err.message, "error");
    }
  }

  // Full render of the pipeline section from the /pipeline payload.
  function renderFeaturePipeline(feature) {
    clear(el.featurePipeline);
    if (feature.needs_attention || feature.status === "attention") {
      el.featurePipeline.appendChild(buildAttentionBlock(feature));
    }
    const pipeline = state.pipeline || {};
    const runs = pipeline.runs || [];
    if (runs.length === 0) {
      // Append (not renderEmpty): the attention block above must
      // survive alongside the placeholder.
      el.featurePipeline.appendChild(textNode(PIPELINE_EMPTY_CLASS,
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
    const line = h("button", {
      type: "button",
      class: "board-pipeline-run-line",
      text: runLineText(run),
    });
    const body = h("div", { class: "board-pipeline-run-body" });
    // The steps and proposals are built once and kept in the body;
    // expanding only toggles visibility (the transcript inside each
    // step still loads lazily on first expand).
    for (const step of run.steps || []) {
      body.appendChild(buildPipelineStep(feature, run, step));
    }
    for (const proposal of run.proposals || []) {
      body.appendChild(buildProposalRow(feature, proposal));
    }
    makeToggle(line, body, {
      expanded: state.expandedRuns.has(run.id),
      onExpand: () => state.expandedRuns.add(run.id),
    });
    return h("div", {
      class: "board-pipeline-run",
      dataset: { runId: String(run.id) },
    }, line, body);
  }

  // One step: the meta line and the expandable transcript container.
  // The transcript loads lazily on first expand (the paged endpoint).
  function buildPipelineStep(feature, run, step) {
    const line = h("button", {
      type: "button",
      class: "board-pipeline-step-line",
      text: stepMetaText(step),
    });
    const transcript = h("div", { class: "board-pipeline-transcript" });
    makeToggle(line, transcript, {
      onExpand: () => loadStepTranscript(feature.id, run.id, step.id),
    });
    return h("div", {
      class: "board-pipeline-step",
      dataset: { stepId: String(step.id) },
    }, line, transcript);
  }

  // One proposal row: title, rationale, status; materialized proposals
  // link to the goal dialog.
  function buildProposalRow(feature, proposal) {
    const materialized = proposal.status === "materialized"
      && proposal.materialized_card_id;
    return h("div", {
      class: "board-pipeline-proposal",
      dataset: { proposalId: String(proposal.id) },
    },
      h("div", {
        class: "board-pipeline-proposal-title",
        text: displayName(proposal),
      }),
      proposal.rationale && textNode("board-pipeline-proposal-rationale",
        proposal.rationale),
      h("div", {
        class: "board-pipeline-proposal-status",
        text: proposal.status || "proposed",
      }),
      materialized && h("button", {
        type: "button",
        class: "board-pipeline-proposal-open",
        text: "Open goal",
        on: { click: (event) => {
          event.stopPropagation();
          shared.openGoal(proposal.materialized_card_id);
        } },
      }));
  }

  // Load (once) and render one step's transcript into its container.
  async function loadStepTranscript(featureId, runId, stepId) {
    const key = String(stepId);
    const stepState = state.pipelineSteps[key]
      || (state.pipelineSteps[key] = {
        loaded: false, tracker: createSeqTracker(),
      });
    if (stepState.loaded) return;
    stepState.loaded = true;
    const container = findStepTranscript(stepId);
    if (!container) return;
    try {
      // Page through the whole transcript: the server caps each page,
      // so a single fetch would silently drop every event past the
      // first page. The seq tracker dedupes any overlap with the live
      // SSE channel.
      const events = await api.fetchAllEvents(
        (afterSeq) => api.pipelineStepEvents(featureId, runId, stepId, afterSeq));
      for (const event of events) {
        appendPipelineEvent(container, stepState, event);
      }
      if (!container.children.length) {
        renderEmpty(container, PIPELINE_EMPTY_CLASS, "No events recorded.");
      }
    } catch (err) {
      logClientError("pipeline transcript load", err);
      renderEmpty(container, PIPELINE_EMPTY_CLASS, err.message);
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
    if (!stepState.tracker.shouldProcess(event)) return;
    // One-cell tracker of the last appended node's step key: lets the
    // renderer group consecutive same-step events (spacing rhythm).
    if (!stepState.groupCell) stepState.groupCell = { value: undefined };
    const div = buildLogEventNode(event,
      Object.assign({ group: stepState.groupCell }, expandDeps));
    if (!div) return;
    // A builder that returned a non-node on an unexpected payload
    // shape must not throw a DOMException: log and skip this one
    // event so the rest of the transcript still renders.
    if (!isNode(div)) {
      logClientError("pipeline event append", new Error(
        "buildLogEventNode returned a non-Node for kind "
        + String(event && event.kind)));
      return;
    }
    // Drop the "No events recorded." placeholder when real events land.
    const placeholder = container.querySelector("." + PIPELINE_EMPTY_CLASS);
    if (placeholder && container.children.length === 1) {
      clear(container);
    }
    container.appendChild(div);
  }

  // -- live pipeline updates ------------------------------------------------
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
      logClientError("pipeline reload", err);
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
      line.textContent = runLineText(run || { status: payload.status });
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
    line.textContent = metaLine(...parts);
  }

  function updateProposalStatus(payload) {
    const div = el.featurePipeline.querySelector(
      '[data-proposal-id="' + payload.proposalId + '"]');
    if (!div) return;
    const status = div.querySelector(".board-pipeline-proposal-status");
    if (status) status.textContent = "materialized";
    if (!div.querySelector(".board-pipeline-proposal-open")) {
      div.appendChild(h("button", {
        type: "button",
        class: "board-pipeline-proposal-open",
        text: "Open goal",
        on: { click: (event) => {
          event.stopPropagation();
          shared.openGoal(payload.cardId);
        } },
      }));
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
      logClientError("feature history load", err);
      renderEmpty(el.featureHistory, "board-history-empty", err.message);
    }
  }

  // Keyed by history row id: rows survive re-renders like every other
  // board list.
  function renderFeatureHistory(rows) {
    if (!rows || rows.length === 0) {
      renderEmpty(el.featureHistory, "board-history-empty", "No history yet.");
      return;
    }
    renderList(el.featureHistory, rows, (row) => row.id,
      (row) => buildHistoryRow(row, COLUMN_LABELS));
  }

  // -- feature dialog: tab switcher ------------------------------------------

  // The tab switcher: wireTabs toggles the buttons and panels; the
  // side effect (recording the tab in board.js's state) runs in
  // onSelect.
  const applyFeatureTab = wireTabs({
    tabs: {
      goals: { button: el.featureTabGoals, panel: el.featureGoals },
      pipeline: { button: el.featureTabPipeline, panel: el.featurePipeline },
      history: { button: el.featureTabHistory, panel: el.featureHistory },
    },
    onSelect: (tab) => shared.setFeatureTab(tab),
  });

  function setFeatureTab(tab) {
    applyFeatureTab(tab === "pipeline" ? "pipeline"
      : tab === "history" ? "history" : "goals");
  }

  return {
    reset, load, setFeatureTab,
    renderFeaturePipeline,
    resolveAttention, onPipelineEvent, onPipelineEventRow,
    loadStepTranscript, reloadPipeline,
    loadFeatureHistory,
  };
}
"use strict";

// Tests for the feature dialog's pipeline section:
// static/js/board-pipeline.js — rounds, steps, transcripts, proposals,
// and the pipeline SSE events. Split out of board.test.js.

const { describe, it, expect, flush, run } = require("./harness.js");
const { feature, goal, FEATURES, CARD_G1, EVENTS, HISTORY,
  FEATURE_HISTORY, SYSTEM_STOPPED, SYSTEM_RUNNING, eventsPage, bootBoard } =
  require("./board-fixtures.js");

describe("Board view: feature dialog pipeline section", () => {
  let dom, ctx, board, confirmDialog, fetchMock, streamStub;

  function setup(routes) {
    ({ dom, ctx, board, confirmDialog, fetchMock, streamStub } =
      bootBoard(routes));
  }

  function calls(method, urlPart) {
    return fetchMock.calls.filter((c) => c.method === method
      && String(c.url).includes(urlPart));
  }

  function featureDiv(column, id) {
    return Array.from(dom.getElementById("board-col-" + column).children)
      .find((c) => c.dataset.featureId === id);
  }

  function goalRow(container, id) {
    return Array.from(container.children).find((c) => c.dataset.goalId === id);
  }

// -- feature dialog: pipeline section -------------------------------------

// A rich /pipeline payload for f3: two rounds (newest first), each
// with steps; round 2 carries a materialized proposal.
const PIPELINE_F3 = {
  featureId: "f3",
  runs: [
    { id: 2, round: 2, status: "complete", started: 200, finished: 260,
      outcome: "findings",
      steps: [
        { id: 11, name: "review", status: "complete", started: 200,
          finished: 230, tokens: 1234, steps: 4, error: null },
        { id: 12, name: "consolidate", status: "complete", started: 230,
          finished: 260, tokens: 800, steps: 2, error: null },
      ],
      proposals: [
        { id: 21, run_id: 2, title: "Fix the flake", body: "",
          rationale: "The test is flaky.", status: "materialized",
          created: 260, materialized_card_id: "g9" },
      ] },
    { id: 1, round: 1, status: "complete", started: 100, finished: 160,
      outcome: "clean", steps: [], proposals: [] },
  ],
};

// One step's transcript (the goal-events shape).
const STEP_EVENTS = {
  stepId: 11, afterSeq: 0, lastSeq: 2,
  events: [
    // Production shape: the call is embedded in the model_message AND
    // carried as a standalone tool_call row; only the embedded bubble
    // renders (the standalone row is suppressed to avoid a duplicate).
    { seq: 1, iteration: 1, kind: "model_message", step: 1,
      payload: { content: "Reviewing the diff.", tool_calls: [
        { id: "call_1_0", type: "function",
          function: { name: "run_command",
            arguments: '{"command": "ls"}' } },
      ] }, created: 200 },
    { seq: 2, iteration: 1, kind: "tool_call", step: 2,
      payload: { name: "run_command", arguments: { command: "ls" } },
      created: 201 },
  ],
};

function pipelineRoutes() {
  return [
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/features/f3",
      body: FEATURES.features[2] },
    { method: "GET", url: "/api/board/features/f3/history",
      body: { history: [] } },
    { method: "GET", url: /\/api\/board\/features\/f\d+\/pipeline$/,
      body: PIPELINE_F3 },
    { method: "GET",
      url: /\/api\/board\/features\/f\d+\/pipeline\/runs\/\d+\/steps\/\d+\/events/,
      body: (url) => eventsPage(url, STEP_EVENTS) },
    { method: "GET", url: "/api/board/cards/g9",
      body: Object.assign({}, goal("g9", "Fix the flake", "todo"), {
        description: "", goal_db: "goal-g9.db",
        goal: { title: "Fix the flake", body: "Do the thing." },
      }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
      body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: "/api/scheduler/status", body: SYSTEM_STOPPED },
  ];
}

function pipelineSection() {
  return dom.getElementById("feature-pipeline");
}

function runDiv(runId) {
  return Array.from(pipelineSection().children)
    .find((c) => c.dataset.runId === String(runId));
}

function stepDiv(stepId) {
  return pipelineSection().querySelector('[data-step-id="' + stepId + '"]');
}

function stepLine(stepId) {
  return Array.from(stepDiv(stepId).children)
    .find((c) => c.hasClass("board-pipeline-step-line"));
}

function stepTranscript(stepId) {
  return Array.from(stepDiv(stepId).children)
    .find((c) => c.hasClass("board-pipeline-transcript"));
}

// Count top-level event nodes in a transcript. Nested tool bubbles
// also carry the log-event class, so querySelectorAll would
// double-count; rows sit either directly on the transcript or inside
// a step-group wrapper.
function topEventCount(transcript) {
  return Array.from(transcript.children)
    .reduce((n, c) => n + (c.hasClass("log-event-group") ? 1 : c.hasClass("log-event") ? 1 : 0), 0);
}

it("the pipeline section attaches the per-feature SSE channel", async () => {
  setup(pipelineRoutes());
  await board.refresh();
  await board.openFeature("f3");
  expect(streamStub.channels).toContain("feature-f3");
});

it("the pipeline section lists rounds newest-first with outcome summaries", async () => {
  setup(pipelineRoutes());
  await board.refresh();
  await board.openFeature("f3");
  const runs = Array.from(pipelineSection().children)
    .filter((c) => c.hasClass("board-pipeline-run"));
  expect(runs).toHaveLength(2);
  expect(runs[0].dataset.runId).toBe("2");
  expect(runs[0].children[0].textContent)
    .toContain("Round 2 \u2014 complete \u00b7 1 finding \u2192 1 goal");
  expect(runs[1].children[0].textContent)
    .toContain("Round 1 \u2014 complete \u00b7 clean");
});

it("expanding a run line reveals its steps and proposals", async () => {
  setup(pipelineRoutes());
  await board.refresh();
  await board.openFeature("f3");
  const run = runDiv(2);
  const body = Array.from(run.children).find((c) => c.hasClass("board-pipeline-run-body"));
  expect(body.hidden).toBeTruthy();
  run.children[0].click();
  expect(body.hidden).toBeFalsy();
  const steps = Array.from(body.children).filter((c) => c.hasClass("board-pipeline-step"));
  expect(steps).toHaveLength(2);
  // The step's real token total, formatted compactly like
  // the chat meter: 1234 -> "1.2k".
  expect(steps[0].children[0].textContent)
    .toContain("review \u00b7 complete \u00b7 30s \u00b7 1.2k tokens \u00b7 4 steps");
  // Sub-1000 totals stay raw; large totals round to whole k.
  expect(steps[1].children[0].textContent)
    .toContain("consolidate \u00b7 complete \u00b7 30s \u00b7 800 tokens \u00b7 2 steps");
  const proposal = Array.from(body.children)
    .find((c) => c.hasClass("board-pipeline-proposal"));
  expect(proposal).toBeTruthy();
  expect(proposal.textContent).toContain("Fix the flake");
  expect(proposal.textContent).toContain("materialized");
});

it("expanding a step line loads the transcript once", async () => {
  setup(pipelineRoutes());
  await board.refresh();
  await board.openFeature("f3");
  runDiv(2).children[0].click();
  const transcript = stepTranscript(11);
  expect(transcript.hidden).toBeTruthy();
  stepLine(11).click();
  expect(transcript.hidden).toBeFalsy();
  await flush();
  // Two fetches: the initial page plus one paging probe that comes
  // back empty (the client pages until the server stops returning
  // events).
  expect(calls("GET", "/pipeline/runs/2/steps/11/events")).toHaveLength(2);
  // One rendered row: the model_message wrapper (the standalone
  // tool_call row renders no bubble -- its call is embedded above).
  expect(topEventCount(transcript)).toBe(1);
  expect(transcript.textContent).toContain("Reviewing the diff.");
  // A second expand/collapse does not refetch (loaded once).
  stepLine(11).click();
  stepLine(11).click();
  await flush();
  expect(calls("GET", "/pipeline/runs/2/steps/11/events")).toHaveLength(2);
});

it("a live pipeline_event appends to an expanded transcript, deduped by seq", async () => {
  setup(pipelineRoutes());
  await board.refresh();
  await board.openFeature("f3");
  runDiv(2).children[0].click();
  stepLine(11).click();
  await flush();
  const transcript = stepTranscript(11);
  // One rendered row (the standalone tool_call fixture row renders
  // no bubble).
  expect(topEventCount(transcript)).toBe(1);
  streamStub.emit("pipeline_event", {
    featureId: "f3", runId: 2, stepId: 11, seq: 3, iteration: 2,
    kind: "model_message", step: 3,
    payload: { content: "Live update.", tool_calls: [] }, created: 300,
  });
  expect(transcript.textContent).toContain("Live update.");
  // The same seq again is skipped (dedupe).
  streamStub.emit("pipeline_event", {
    featureId: "f3", runId: 2, stepId: 11, seq: 3, iteration: 2,
    kind: "model_message", step: 3,
    payload: { content: "Live update.", tool_calls: [] }, created: 300,
  });
  expect(topEventCount(transcript)).toBe(2);
});

it("skips and logs a live pipeline_event whose builder returns a non-Node", async () => {
  // A builder that returns a non-node on an unexpected payload shape
  // must not throw a DOMException mid-render: the append guard logs
  // and skips the one bad event; the rest of the transcript still
  // renders.
  setup(pipelineRoutes());
  await board.refresh();
  await board.openFeature("f3");
  runDiv(2).children[0].click();
  stepLine(11).click();
  await flush();
  const transcript = stepTranscript(11);
  // One rendered row (the standalone tool_call fixture row renders
  // no bubble).
  expect(topEventCount(transcript)).toBe(1);
  // Force the bad shape: the builder returns a plain object instead of
  // a node for this one event.
  const realBuilder = ctx.buildLogEventNode;
  const errors = [];
  const realError = console.error;
  ctx.buildLogEventNode = () => ({ not: "a node" });
  console.error = (...args) => { errors.push(args); };
  try {
    streamStub.emit("pipeline_event", {
      featureId: "f3", runId: 2, stepId: 11, seq: 3, iteration: 2,
      kind: "model_message", step: 3,
      payload: { content: "Bad shape.", tool_calls: [] }, created: 300,
    });
  } finally {
    ctx.buildLogEventNode = realBuilder;
    console.error = realError;
  }
  // No DOMException, no append, one logged failure naming the context.
  expect(topEventCount(transcript)).toBe(1);
  expect(errors).toHaveLength(1);
  expect(String(errors[0][0])).toContain("[board] pipeline event append");
  // A well-formed event afterwards still appends: one bad event did
  // not kill the transcript render.
  streamStub.emit("pipeline_event", {
    featureId: "f3", runId: 2, stepId: 11, seq: 4, iteration: 2,
    kind: "model_message", step: 4,
    payload: { content: "Good shape.", tool_calls: [] }, created: 301,
  });
  expect(topEventCount(transcript)).toBe(2);
  expect(transcript.textContent).toContain("Good shape.");
});

it("pipeline lifecycle events update the rendered rows in place", async () => {
  setup(pipelineRoutes());
  await board.refresh();
  await board.openFeature("f3");
  runDiv(2).children[0].click();
  streamStub.emit("pipeline_run_finished", {
    featureId: "f3", runId: 2, status: "complete", outcome: "findings",
  });
  expect(runDiv(2).children[0].textContent)
    .toContain("Round 2 \u2014 complete \u00b7 1 finding \u2192 1 goal");
  streamStub.emit("pipeline_step_finished", {
    featureId: "f3", runId: 2, stepId: 11, name: "review",
    status: "failed", error: "boom",
  });
  expect(stepLine(11).textContent)
    .toContain("review \u00b7 failed \u00b7 \u2716 boom");
  streamStub.emit("proposal_materialized", {
    featureId: "f3", runId: 2, proposalId: 21, cardId: "g9",
  });
  const proposal = Array.from(runDiv(2).children[1].children)
    .find((c) => c.hasClass("board-pipeline-proposal"));
  expect(Array.from(proposal.children).find(
    (c) => c.hasClass("board-pipeline-proposal-status")).textContent)
    .toBe("materialized");
  expect(Array.from(proposal.children).find(
    (c) => c.hasClass("board-pipeline-proposal-open"))).toBeTruthy();
});

it("pipeline_run_started refetches the pipeline payload on the pipeline tab", async () => {
  setup(pipelineRoutes());
  await board.refresh();
  await board.openFeature("f3");
  dom.getElementById("feature-tab-pipeline").click();
  const before = calls("GET", "/api/board/features/f3/pipeline").length;
  streamStub.emit("pipeline_run_started", { featureId: "f3", runId: 3 });
  await flush();
  expect(calls("GET", "/api/board/features/f3/pipeline").length)
    .toBe(before + 1);
});

it("a materialized proposal's Open goal button opens the goal dialog", async () => {
  setup(pipelineRoutes());
  await board.refresh();
  await board.openFeature("f3");
  runDiv(2).children[0].click();
  const proposal = Array.from(runDiv(2).children[1].children)
    .find((c) => c.hasClass("board-pipeline-proposal"));
  Array.from(proposal.children).find(
    (c) => c.hasClass("board-pipeline-proposal-open")).click();
  await flush();
  expect(board.state.selectedGoal).toBe("g9");
  expect(dom.getElementById("goal-dialog").hidden).toBeFalsy();
  expect(dom.getElementById("goal-dialog-title").textContent)
    .toContain("Fix the flake");
});

// -- paged step transcripts --------------------------------------------------

// Builds a paged step-transcript fixture: `total` events split into
// pages of `pageSize`, mirroring the server's after_seq paging (events
// with seq > afterSeq, lastSeq = max seq on the page).
function pagedStepEvents(total, pageSize) {
  const events = [];
  for (let seq = 1; seq <= total; seq++) {
    events.push({ seq, iteration: 1, kind: "model_message", step: seq,
      payload: { content: "Step event " + seq, tool_calls: [] },
      created: seq });
  }
  return (url) => {
    const m = /after_seq=(\d+)/.exec(String(url));
    const afterSeq = m ? Number(m[1]) : 0;
    const page = events.filter((e) => e.seq > afterSeq).slice(0, pageSize);
    const lastSeq = page.length ? page[page.length - 1].seq : afterSeq;
    return { stepId: 11, afterSeq, lastSeq, events: page };
  };
}

it("pages through the whole step transcript when the server caps pages", async () => {
  // 432 transcript events, server pages of 200: the transcript must
  // render all of them, not just the first page. The step-transcript
  // route is replaced (not appended): the fetch stub matches the first
  // route in order, so a concat would leave the 2-event fixture in
  // front. The route URL is a RegExp whose source escapes the slashes
  // ("\/steps\/"), so match against the stringified pattern.
  setup(pipelineRoutes().map((route) => (
    String(route.url).indexOf("steps") !== -1
      ? Object.assign({}, route, { body: pagedStepEvents(432, 200) })
      : route
  )));
  await board.refresh();
  await board.openFeature("f3");
  runDiv(2).children[0].click();
  stepLine(11).click();
  await flush();
  const transcript = stepTranscript(11);
  // Count top-level rows (nested bubbles share the class).
  expect(topEventCount(transcript)).toBe(432);
  // Four fetches: seq 1-200, 201-400, 401-432, then the empty tail
  // page at after_seq=432 that terminates the loop.
  const eventCalls = calls("GET", "/pipeline/runs/2/steps/11/events");
  expect(eventCalls).toHaveLength(4);
  expect(String(eventCalls[0].url)).toContain("after_seq=0");
  expect(String(eventCalls[1].url)).toContain("after_seq=200");
  expect(String(eventCalls[2].url)).toContain("after_seq=400");
  expect(String(eventCalls[3].url)).toContain("after_seq=432");
});

});

run();

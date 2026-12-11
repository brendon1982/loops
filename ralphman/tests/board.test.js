"use strict";

// Tests for the features-first board view module (static/js/board.js):
// the five status columns rendering FEATURE cards, the nested goal
// lists, drag-and-drop of features, the feature dialog (edit, goal
// list, pipeline, history), the goal dialog (events, history, editing),
// the single Start work / Stop work system switch, SSE re-render, and
// the absence of manual creation controls.

const { describe, it, expect, buildDom, installFetch, run, flush } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");
const assert = require("assert");
const fs = require("fs");
const path = require("path");

const INDEX_HTML = assembleIndexHtml();

function feature(id, status, title, position, extra) {
  return Object.assign({
    id, title, description: "", status, position,
    needs_attention: 0, worktree_path: null,
    created: 100, updated: 100,
    cards: [], pipeline: { runs: [], proposals: [] },
  }, extra || {});
}

function goal(id, title, column) {
  return { id, title, column };
}

const FEATURES = {
  features: [
    feature("f1", "draft", "Draft feature", 1, {
      description: "A draft feature.",
      cards: [goal("g1", "Backlog goal", "backlog"),
              goal("g2", "Todo goal", "todo")],
    }),
    feature("f2", "running", "Running feature", 2, {
      cards: [goal("g3", "Wip goal", "wip")],
    }),
    feature("f3", "reviewing", "Reviewing feature", 3, {
      cards: [goal("g4", "Done goal", "done")],
      pipeline: {
        runs: [{ id: 1, round: 2, status: "running", started: 100,
                 finished: null, outcome: null }],
        proposals: [],
      },
    }),
    feature("f4", "complete", "Complete feature", 4, {
      cards: [goal("g5", "Done goal", "done")],
    }),
    feature("f5", "attention", "Attention feature", 5, {
      needs_attention: 1,
      cards: [goal("g6", "Failed goal", "failed")],
    }),
  ],
};

const CARD_G1 = Object.assign({}, FEATURES.features[0].cards[0], {
  description: "", goal_db: "goal-g1.db",
  goal: { title: "Backlog goal", body: "Do the thing.", prompt: "" },
});

const EVENTS = {
  cardId: "g3", afterSeq: 0, lastSeq: 2,
  events: [
    { seq: 1, iteration: 1, kind: "model_message", step: 1,
      payload: { content: "Let me look.", tool_calls: [] }, created: 100 },
    { seq: 2, iteration: 1, kind: "tool_call", step: 2,
      payload: { name: "run_command", arguments: { command: "ls" } },
      created: 101 },
  ],
};

const HISTORY = [
  { id: 1, card_id: "g3", from_column: null, to_column: "backlog",
    reason: "create", exit_status: null, error: null, created: 100 },
  { id: 2, card_id: "g3", from_column: "backlog", to_column: "todo",
    reason: "user", exit_status: null, error: null, created: 200 },
  { id: 3, card_id: "g3", from_column: "todo", to_column: "wip",
    reason: "scheduler", exit_status: null, error: null, created: 300 },
];

const FEATURE_HISTORY = [
  { id: 1, card_id: "f1", from_column: null, to_column: "draft",
    reason: "create", exit_status: null, error: null, created: 100 },
  { id: 2, card_id: "f1", from_column: "draft", to_column: "running",
    reason: "status", exit_status: null, error: null, created: 200 },
];

const SYSTEM_STOPPED = {
  running: false, currentCardId: null, blockedCards: [],
  coordinator: { running: false, currentFeatureId: null },
};

const SYSTEM_RUNNING = {
  running: true, currentCardId: "g3", blockedCards: [],
  coordinator: { running: true, currentFeatureId: "f2" },
};

describe("Board view", () => {
  let dom, ctx, board, confirmDialog, fetchMock, streamStub;

  // A minimal stand-in for events.js's createEventStream(): records the
  // board channels it was attached to and dispatches emitted events to
  // the board module's subscribers, mirroring the real stream's contract.
  function createStreamStub() {
    const handlers = {};
    const channels = [];
    return {
      channels,
      attachChannel(channel) { channels.push(channel); },
      subscribe(type, fn) {
        (handlers[type] = handlers[type] || []).push(fn);
      },
      unsubscribe(type, fn) {
        const list = handlers[type];
        if (!list) return;
        const i = list.indexOf(fn);
        if (i !== -1) list.splice(i, 1);
      },
      emit(type, payload) {
        for (const fn of (handlers[type] || []).slice()) fn(payload);
      },
      close() {},
    };
  }

  function setup(routes) {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
    fetchMock = installFetch(routes || [
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/features/f1", body: FEATURES.features[0] },
      { method: "GET", url: "/api/board/features/f1/history",
        body: { history: FEATURE_HISTORY } },
      { method: "GET", url: "/api/board/features/f2", body: FEATURES.features[1] },
      { method: "GET", url: "/api/board/features/f2/history",
        body: { history: FEATURE_HISTORY } },
      { method: "GET", url: "/api/board/cards/g1", body: CARD_G1 },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
      { method: "GET", url: "/api/board/cards/g3/history", body: { history: HISTORY } },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_STOPPED },
    ]);
    const el = {
      boardColumns: {
        draft: dom.getElementById("board-col-draft"),
        running: dom.getElementById("board-col-running"),
        reviewing: dom.getElementById("board-col-reviewing"),
        complete: dom.getElementById("board-col-complete"),
        attention: dom.getElementById("board-col-attention"),
      },
      boardMessage: dom.getElementById("board-message"),
      // Feature dialog.
      featureDialog: dom.getElementById("feature-dialog"),
      featureDialogTitle: dom.getElementById("feature-dialog-title"),
      featureEditForm: dom.getElementById("feature-edit-form"),
      featureEditTitle: dom.getElementById("feature-edit-title"),
      featureEditDescription: dom.getElementById("feature-edit-description"),
      featureGoals: dom.getElementById("feature-goals"),
      featurePipeline: dom.getElementById("feature-pipeline"),
      featureHistory: dom.getElementById("feature-history"),
      featureTabGoals: dom.getElementById("feature-tab-goals"),
      featureTabPipeline: dom.getElementById("feature-tab-pipeline"),
      featureTabHistory: dom.getElementById("feature-tab-history"),
      btnFeatureEdit: dom.getElementById("btn-feature-edit"),
      btnSaveFeature: dom.getElementById("btn-feature-save"),
      btnFeatureStop: dom.getElementById("btn-feature-stop"),
      btnFeatureClose: dom.getElementById("btn-feature-close"),
      // Goal dialog.
      goalDialog: dom.getElementById("goal-dialog"),
      goalDialogTitle: dom.getElementById("goal-dialog-title"),
      goalEditForm: dom.getElementById("goal-edit-form"),
      goalEditTitle: dom.getElementById("goal-edit-title"),
      goalEditDescription: dom.getElementById("goal-edit-description"),
      goalEditGoal: dom.getElementById("goal-edit-goal"),
      goalDetail: dom.getElementById("goal-detail"),
      goalDetailBody: dom.getElementById("goal-detail-body"),
      goalDetailProgress: dom.getElementById("goal-detail-progress"),
      goalDetailPrompt: dom.getElementById("goal-detail-prompt"),
      goalDetailPromptText: dom.getElementById("goal-detail-prompt-text"),
      goalDetailTags: dom.getElementById("goal-detail-tags"),
      goalDetailLinks: dom.getElementById("goal-detail-links"),
      goalDetailComments: dom.getElementById("goal-detail-comments"),
      goalEventsWrap: dom.getElementById("goal-events-wrap"),
      goalEventsRail: dom.getElementById("goal-events-rail"),
      goalEvents: dom.getElementById("goal-events"),
      goalHistory: dom.getElementById("goal-history"),
      goalThinking: dom.getElementById("goal-thinking"),
      goalTabGoal: dom.getElementById("goal-tab-goal"),
      goalTabEvents: dom.getElementById("goal-tab-events"),
      goalTabHistory: dom.getElementById("goal-tab-history"),
      btnGoalEdit: dom.getElementById("btn-goal-edit"),
      btnSaveGoal: dom.getElementById("btn-goal-save"),
      btnGoalStop: dom.getElementById("btn-goal-stop"),
      btnGoalClose: dom.getElementById("btn-goal-close"),
      // System switch.
      btnSystemStart: dom.getElementById("btn-system-start"),
      btnSystemStop: dom.getElementById("btn-system-stop"),
      systemStatus: dom.getElementById("system-status"),
    };
    // The confirmation dialogue is a <confirm-dialog> custom element in
    // the assembled page; its internals live in its shadow root.
    confirmDialog = dom.querySelector("confirm-dialog");
    streamStub = createStreamStub();
    board = ctx.createBoardModule({
      api: ctx.api, el,
      confirm: (message, options) => confirmDialog.ask(message, options),
      stream: streamStub,
    });
    board.wire();
  }

  function calls(method, urlPart) {
    return fetchMock.calls.filter((c) => c.method === method
      && String(c.url).includes(urlPart));
  }

  function featureDiv(column, id) {
    return dom.getElementById("board-col-" + column)
      .children.find((c) => c.dataset.featureId === id);
  }

  function goalRow(container, id) {
    return container.children.find((c) => c.dataset.goalId === id);
  }

  // -- rendering -------------------------------------------------------------

  it("renders one feature card per status column", async () => {
    setup();
    await board.refresh();
    expect(dom.getElementById("board-col-draft").children).toHaveLength(1);
    expect(dom.getElementById("board-col-running").children).toHaveLength(1);
    expect(dom.getElementById("board-col-reviewing").children).toHaveLength(1);
    expect(dom.getElementById("board-col-complete").children).toHaveLength(1);
    expect(dom.getElementById("board-col-attention").children).toHaveLength(1);
    expect(featureDiv("draft", "f1").textContent).toContain("Draft feature");
  });

  it("renders features in server order within a column", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: { features: [
        feature("f1", "draft", "First", 1),
        feature("f2", "draft", "Second", 2),
      ] } },
    ]);
    await board.refresh();
    const draft = dom.getElementById("board-col-draft").children;
    expect(draft).toHaveLength(2);
    expect(draft[0].dataset.featureId).toBe("f1");
    expect(draft[1].dataset.featureId).toBe("f2");
  });

  it("shows a truncated description on the feature card", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: { features: [
        feature("f1", "draft", "T", 1, { description: "x".repeat(300) }),
      ] } },
    ]);
    await board.refresh();
    const desc = featureDiv("draft", "f1").children
      .find((c) => c.hasClass("board-card-desc"));
    expect(desc).toBeTruthy();
    expect(desc.textContent.length <= 160).toBeTruthy();
    expect(desc.textContent.endsWith("\u2026")).toBeTruthy();
  });

  it("shows the needs-attention indicator", async () => {
    setup();
    await board.refresh();
    const attention = featureDiv("attention", "f5").children
      .find((c) => c.hasClass("board-feature-attention"));
    expect(attention).toBeTruthy();
    expect(attention.textContent).toContain("needs attention");
    // Keyed rendering keeps the node and hides it instead of removing it.
    const none = featureDiv("draft", "f1").children
      .find((c) => c.hasClass("board-feature-attention"));
    expect(none.hidden).toBe(true);
  });

  it("shows the goal count and per-column summary", async () => {
    setup();
    await board.refresh();
    const summary = featureDiv("draft", "f1").children
      .find((c) => c.hasClass("board-feature-summary"));
    expect(summary.textContent).toBe("2 goals: 1 backlog, 1 todo");
    const empty = featureDiv("complete", "f4");
    const emptySummary = empty.children
      .find((c) => c.hasClass("board-feature-summary"));
    expect(emptySummary.textContent).toBe("1 goal: 1 done");
  });

  it("shows 'No goals' for a feature without goals", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: { features: [
        feature("f1", "draft", "Empty", 1),
      ] } },
    ]);
    await board.refresh();
    const summary = featureDiv("draft", "f1").children
      .find((c) => c.hasClass("board-feature-summary"));
    expect(summary.textContent).toBe("No goals");
  });

  it("shows the round counter when a pipeline has run", async () => {
    setup();
    await board.refresh();
    const rounds = featureDiv("reviewing", "f3").children
      .find((c) => c.hasClass("board-feature-rounds"));
    expect(rounds).toBeTruthy();
    expect(rounds.textContent).toContain("2 pipeline rounds");
    // Keyed rendering keeps the node and hides it instead of removing it.
    const none = featureDiv("draft", "f1").children
      .find((c) => c.hasClass("board-feature-rounds"));
    expect(none.hidden).toBe(true);
  });

  it("nests the feature's goals as compact rows with column state", async () => {
    setup();
    await board.refresh();
    const card = featureDiv("draft", "f1");
    const goals = card.children.find((c) => c.hasClass("board-feature-goals"));
    expect(goals).toBeTruthy();
    expect(goals.children).toHaveLength(2);
    const row = goals.children[0];
    expect(row.dataset.goalId).toBe("g1");
    expect(row.textContent).toContain("Backlog goal");
    expect(row.textContent).toContain("backlog");
  });

  it("marks failed goals with a failed indicator", async () => {
    setup();
    await board.refresh();
    const goals = featureDiv("attention", "f5").children
      .find((c) => c.hasClass("board-feature-goals"));
    const failed = goals.children[0].children
      .find((c) => c.hasClass("board-goal-failed"));
    expect(failed).toBeTruthy();
    expect(failed.textContent).toContain("failed");
  });

  it("every feature card is draggable", async () => {
    setup();
    await board.refresh();
    for (const column of ["draft", "running", "reviewing", "complete", "attention"]) {
      const card = dom.getElementById("board-col-" + column).children[0];
      expect(card.draggable).toBe(true);
    }
  });

  it("running features get a Stop button, other columns do not", async () => {
    setup();
    await board.refresh();
    const stop = featureDiv("running", "f2").children
      .find((c) => c.hasClass("board-card-stop"));
    expect(stop).toBeTruthy();
    // Keyed rendering keeps the node and hides it instead of removing it.
    const draftStop = featureDiv("draft", "f1").children
      .find((c) => c.hasClass("board-card-stop"));
    expect(draftStop.hidden).toBe(true);
  });

  // -- drag and drop ----------------------------------------------------------

  it("dragging a feature onto another column calls the move endpoint", async () => {
    setup();
    await board.refresh();
    const runningList = dom.getElementById("board-col-running");
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    featureDiv("draft", "f1").listeners.dragstart[0](dragEvent);
    runningList.listeners.dragover[0]({ dataTransfer: {}, preventDefault() {} });
    runningList.listeners.drop[0](dragEvent);
    await flush();
    const moveCalls = calls("POST", "/api/board/features/f1/move");
    expect(moveCalls).toHaveLength(1);
    expect(JSON.parse(moveCalls[0].options.body)).toEqual({ status: "running", position: 3 });
  });

  it("dropping a feature in its own column does not call the move endpoint", async () => {
    setup();
    await board.refresh();
    const draftList = dom.getElementById("board-col-draft");
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    featureDiv("draft", "f1").listeners.dragstart[0](dragEvent);
    draftList.listeners.drop[0](dragEvent);
    await flush();
    expect(calls("POST", "/move")).toHaveLength(0);
  });

  it("a refused move (loop in flight) shows the error and refreshes", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "POST", url: /\/move/, status: 409,
        body: { error: "Cannot move a feature out of running while one of its goal loops is in flight; stop the feature first." } },
    ]);
    await board.refresh();
    const draftList = dom.getElementById("board-col-draft");
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    // Simulate a drag that started from running but the drop lands on
    // draft: the server refuses the move while the loop is in flight.
    board.state.dragging = { id: "f2", from: "running" };
    draftList.listeners.drop[0](dragEvent);
    await flush();
    expect(dom.getElementById("board-message").textContent)
      .toContain("Cannot move a feature out of running");
    expect(dom.getElementById("board-message").hasClass("error")).toBeTruthy();
  });

  // -- system controls ---------------------------------------------------------

  it("start/stop buttons reflect the system status", async () => {
    setup();
    await board.refreshSystem();
    expect(dom.getElementById("btn-system-start").disabled).toBe(false);
    expect(dom.getElementById("btn-system-stop").disabled).toBe(true);
    expect(dom.getElementById("system-status").textContent)
      .toContain("Stopped");
  });

  it("the start button calls POST /api/system/start", async () => {
    // installFetch returns the first matching route, so the status route
    // is stateful: flip the body after the start click.
    let status = SYSTEM_STOPPED;
    setup([
      { method: "GET", url: "/api/scheduler/status", body: () => status },
      { method: "POST", url: "/api/system/start", body: { ok: true } },
    ]);
    await board.refreshSystem();
    dom.getElementById("btn-system-start").click();
    status = SYSTEM_RUNNING;
    await flush();
    await flush();
    expect(calls("POST", "/api/system/start")).toHaveLength(1);
    expect(dom.getElementById("btn-system-start").disabled).toBe(true);
    expect(dom.getElementById("btn-system-stop").disabled).toBe(false);
    expect(dom.getElementById("system-status").textContent)
      .toContain("Working");
  });

  it("the stop button calls DELETE /api/system/stop", async () => {
    // Stateful status route (see the start test): flip after the stop click.
    let status = SYSTEM_RUNNING;
    setup([
      { method: "GET", url: "/api/scheduler/status", body: () => status },
      { method: "DELETE", url: "/api/system/stop", body: { ok: true } },
    ]);
    await board.refreshSystem();
    dom.getElementById("btn-system-stop").click();
    status = SYSTEM_STOPPED;
    await flush();
    await flush();
    expect(calls("DELETE", "/api/system/stop")).toHaveLength(1);
    expect(dom.getElementById("system-status").textContent)
      .toContain("Stopped");
  });

  it("the running feature's Stop button calls the feature stop endpoint", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "POST", url: "/api/board/features/f2/stop",
        body: { ok: true, message: "Loop stop requested." } },
    ]);
    await board.refresh();
    const stopButton = featureDiv("running", "f2").children
      .find((c) => c.hasClass("board-card-stop"));
    stopButton.click();
    await flush();
    expect(calls("POST", "/api/board/features/f2/stop")).toHaveLength(1);
    expect(dom.getElementById("board-message").textContent)
      .toContain("Loop stop requested.");
  });

  // -- manual creation is gone ---------------------------------------------------

  it("the board has no manual creation controls", () => {
    setup();
    // No "new card"/"new feature" buttons or inputs anywhere in the view.
    expect(dom.getElementById("btn-new-card")).toBeNull();
    expect(dom.getElementById("board-new-title")).toBeNull();
    expect(dom.getElementById("board-new-description")).toBeNull();
    expect(dom.getElementById("board-new-goal")).toBeNull();
    expect(INDEX_HTML).not.toContain("btn-new-card");
    expect(INDEX_HTML).not.toContain("board-new-title");
    expect(INDEX_HTML).not.toContain("New Card");
    expect(INDEX_HTML).not.toContain("New Feature");
  });

  // -- feature dialog ---------------------------------------------------------

  it("clicking a feature card opens the feature dialog", async () => {
    setup();
    await board.refresh();
    featureDiv("draft", "f1").click();
    await flush();
    expect(board.state.selectedFeature).toBe("f1");
    expect(dom.getElementById("feature-dialog").hidden).toBeFalsy();
    expect(dom.getElementById("feature-dialog-title").textContent)
      .toBe("Draft feature");
  });

  it("the feature dialog lists the goals with open and move actions", async () => {
    setup();
    await board.refresh();
    await board.openFeature("f1");
    const rows = dom.getElementById("feature-goals").children;
    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).toContain("Backlog goal");
    const openButton = rows[0].children
      .find((c) => c.hasClass("board-goal-open"));
    const moveButton = rows[0].children
      .find((c) => c.hasClass("board-goal-move"));
    expect(openButton).toBeTruthy();
    expect(moveButton).toBeTruthy();
    // A wip goal has no move button (only backlog-equivalent states).
    // Keyed rendering keeps the node and hides it instead of removing it.
    await board.openFeature("f2");
    const wipRow = goalRow(dom.getElementById("feature-goals"), "g3");
    expect(wipRow.children.find((c) => c.hasClass("board-goal-move")).hidden)
      .toBe(true);
  });

  it("the goal row's Open button opens the goal dialog", async () => {
    setup();
    await board.refresh();
    await board.openFeature("f1");
    const openButton = goalRow(dom.getElementById("feature-goals"), "g1").children
      .find((c) => c.hasClass("board-goal-open"));
    openButton.click();
    await flush();
    expect(board.state.selectedGoal).toBe("g1");
    expect(dom.getElementById("goal-dialog").hidden).toBeFalsy();
    expect(dom.getElementById("goal-dialog-title").textContent)
      .toBe("Backlog goal");
  });

  it("the goal row's Move button moves the goal via the card move endpoint", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/features/f1", body: FEATURES.features[0] },
      { method: "GET", url: "/api/board/features/f1/history",
        body: { history: FEATURE_HISTORY } },
      { method: "POST", url: "/api/board/cards/g1/move",
        body: FEATURES.features[0] },
    ]);
    await board.refresh();
    await board.openFeature("f1");
    const moveButton = goalRow(dom.getElementById("feature-goals"), "g1").children
      .find((c) => c.hasClass("board-goal-move"));
    moveButton.click();
    await flush();
    const moveCalls = calls("POST", "/api/board/cards/g1/move");
    expect(moveCalls).toHaveLength(1);
    expect(JSON.parse(moveCalls[0].options.body)).toEqual({ column: "todo" });
  });

  it("editing the feature title and saving calls PUT", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/features/f1", body: FEATURES.features[0] },
      { method: "GET", url: "/api/board/features/f1/history",
        body: { history: FEATURE_HISTORY } },
      { method: "PUT", url: "/api/board/features/f1",
        body: Object.assign({}, FEATURES.features[0], { title: "Renamed" }) },
    ]);
    await board.refresh();
    await board.openFeature("f1");
    dom.getElementById("btn-feature-edit").click();
    expect(dom.getElementById("feature-edit-form").hidden).toBeFalsy();
    expect(dom.getElementById("feature-edit-title").value).toBe("Draft feature");
    dom.getElementById("feature-edit-title").value = "Renamed";
    dom.getElementById("feature-edit-description").value = "New desc";
    dom.getElementById("btn-feature-save").click();
    await flush();
    const putCalls = calls("PUT", "/api/board/features/f1");
    expect(putCalls).toHaveLength(1);
    expect(JSON.parse(putCalls[0].options.body)).toEqual({
      title: "Renamed", description: "New desc",
    });
  });

  it("the feature dialog shows the full description under the title", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/features/f1", body: FEATURES.features[0] },
      { method: "GET", url: "/api/board/features/f1/history",
        body: { history: FEATURE_HISTORY } },
    ]);
    await board.refresh();
    await board.openFeature("f1");
    const block = dom.getElementById("feature-description");
    expect(block.hidden).toBeFalsy();
    // Full text, not the card's 160-char truncation.
    expect(block.textContent).toBe("A draft feature.");
  });

  it("the feature description block is hidden when the description is empty", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/features/f3", body: FEATURES.features[2] },
      { method: "GET", url: "/api/board/features/f3/history",
        body: { history: [] } },
    ]);
    await board.refresh();
    await board.openFeature("f3");
    expect(dom.getElementById("feature-description").hidden).toBeTruthy();
  });

  it("the feature edit description is a multi-line textarea", () => {
    setup();
    const field = dom.getElementById("feature-edit-description");
    expect(field.tagName).toBe("TEXTAREA");
    expect(field.attributes.rows).toBe("4");
  });

  it("saving an empty feature title shows a client-side error", async () => {
    setup();
    await board.refresh();
    await board.openFeature("f1");
    dom.getElementById("btn-feature-edit").click();
    dom.getElementById("feature-edit-title").value = "   ";
    dom.getElementById("btn-feature-save").click();
    await flush();
    expect(calls("PUT", "/api/board/features/f1")).toHaveLength(0);
    expect(dom.getElementById("board-message").textContent)
      .toContain("title must not be empty");
  });

  it("the feature dialog's pipeline tab lists runs and proposals", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/features/f3", body: FEATURES.features[2] },
      { method: "GET", url: "/api/board/features/f3/history",
        body: { history: [] } },
    ]);
    await board.refresh();
    await board.openFeature("f3");
    dom.getElementById("feature-tab-pipeline").click();
    expect(dom.getElementById("feature-pipeline").hidden).toBeFalsy();
    expect(dom.getElementById("feature-goals").hidden).toBeTruthy();
    const text = dom.getElementById("feature-pipeline").textContent;
    expect(text).toContain("Round 2");
    expect(text).toContain("running");
  });

  // -- feature dialog: pipeline section (goal 16) ---------------------------

  // A rich /pipeline payload for f3: two rounds (newest first), each
  // with steps; round 2 carries a materialized proposal.
  const PIPELINE_F3 = {
    featureId: "f3",
    runs: [
      { id: 2, round: 2, status: "complete", started: 200, finished: 260,
        outcome: "findings",
        steps: [
          { id: 11, name: "review", status: "complete", started: 200,
            finished: 230, tokens: 1200, steps: 4, error: null },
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
      { seq: 1, iteration: 1, kind: "model_message", step: 1,
        payload: { content: "Reviewing the diff.", tool_calls: [] },
        created: 200 },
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
        body: STEP_EVENTS },
      { method: "GET", url: "/api/board/cards/g9",
        body: Object.assign({}, goal("g9", "Fix the flake", "todo"), {
          description: "", goal_db: "goal-g9.db",
          goal: { title: "Fix the flake", body: "Do the thing.", prompt: "" },
        }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
        body: EVENTS },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_STOPPED },
    ];
  }

  function pipelineSection() {
    return dom.getElementById("feature-pipeline");
  }

  function runDiv(runId) {
    return pipelineSection().children
      .find((c) => c.dataset.runId === String(runId));
  }

  function stepDiv(stepId) {
    return pipelineSection().querySelector('[data-step-id="' + stepId + '"]');
  }

  function stepLine(stepId) {
    return stepDiv(stepId).children
      .find((c) => c.hasClass("board-pipeline-step-line"));
  }

  function stepTranscript(stepId) {
    return stepDiv(stepId).children
      .find((c) => c.hasClass("board-pipeline-transcript"));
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
    const runs = pipelineSection().children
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
    const body = run.children.find((c) => c.hasClass("board-pipeline-run-body"));
    expect(body.hidden).toBeTruthy();
    run.children[0].click();
    expect(body.hidden).toBeFalsy();
    const steps = body.children.filter((c) => c.hasClass("board-pipeline-step"));
    expect(steps).toHaveLength(2);
    expect(steps[0].children[0].textContent)
      .toContain("review \u00b7 complete \u00b7 30s \u00b7 1200 tokens \u00b7 4 steps");
    const proposal = body.children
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
    expect(calls("GET", "/pipeline/runs/2/steps/11/events")).toHaveLength(1);
    const bubbles = transcript.children
      .filter((c) => c.hasClass("board-event"));
    expect(bubbles).toHaveLength(2);
    expect(transcript.textContent).toContain("Reviewing the diff.");
    // A second expand/collapse does not refetch (loaded once).
    stepLine(11).click();
    stepLine(11).click();
    await flush();
    expect(calls("GET", "/pipeline/runs/2/steps/11/events")).toHaveLength(1);
  });

  it("a live pipeline_event appends to an expanded transcript, deduped by seq", async () => {
    setup(pipelineRoutes());
    await board.refresh();
    await board.openFeature("f3");
    runDiv(2).children[0].click();
    stepLine(11).click();
    await flush();
    const transcript = stepTranscript(11);
    expect(transcript.children.filter((c) => c.hasClass("board-event")))
      .toHaveLength(2);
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
    expect(transcript.children.filter((c) => c.hasClass("board-event")))
      .toHaveLength(3);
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
    const proposal = runDiv(2).children[1].children
      .find((c) => c.hasClass("board-pipeline-proposal"));
    expect(proposal.children.find(
      (c) => c.hasClass("board-pipeline-proposal-status")).textContent)
      .toBe("materialized");
    expect(proposal.children.find(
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
    const proposal = runDiv(2).children[1].children
      .find((c) => c.hasClass("board-pipeline-proposal"));
    proposal.children.find(
      (c) => c.hasClass("board-pipeline-proposal-open")).click();
    await flush();
    expect(board.state.selectedGoal).toBe("g9");
    expect(dom.getElementById("goal-dialog").hidden).toBeFalsy();
    expect(dom.getElementById("goal-dialog-title").textContent)
      .toContain("Fix the flake");
  });

  it("the attention block explains why and Resolve moves the feature back", async () => {
    const attentionFeature = feature("f6", "attention", "Attention feature", 6, {
      needs_attention: 1,
      description: "[attention] The review round failed twice.",
      cards: [goal("g7", "Failed goal", "failed")],
    });
    const runningFeature = feature("f6", "running", "Attention feature", 6, {
      cards: [goal("g7", "Failed goal", "failed")],
    });
    let listBody = { features: [attentionFeature] };
    setup([
      { method: "GET", url: "/api/board/features",
        body: () => listBody },
      { method: "GET", url: "/api/board/features/f6",
        body: () => listBody.features[0] },
      { method: "GET", url: "/api/board/features/f6/history",
        body: { history: [] } },
      { method: "POST", url: /\/api\/board\/features\/f6\/move/,
        body: { id: "f6", status: "running", position: 1 } },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_STOPPED },
    ]);
    await board.refresh();
    await board.openFeature("f6");
    const attention = pipelineSection().children
      .find((c) => c.hasClass("board-pipeline-attention"));
    expect(attention).toBeTruthy();
    expect(attention.textContent).toContain("The review round failed twice.");
    const resolve = attention.children
      .find((c) => c.hasClass("board-pipeline-resolve"));
    expect(resolve).toBeTruthy();
    // The server moved the feature: the board re-rendered it as running.
    // Flip the list body before the click so the refresh inside
    // resolveAttention's await chain sees the new state.
    listBody = { features: [runningFeature] };
    resolve.click();
    await flush();
    expect(calls("POST", "/api/board/features/f6/move")).toHaveLength(1);
    expect(featureDiv("running", "f6")).toBeTruthy();
    expect(featureDiv("attention", "f6")).toBeFalsy();
  });

  it("the feature dialog's history tab renders status transitions", async () => {
    setup();
    await board.refresh();
    await board.openFeature("f1");
    dom.getElementById("feature-tab-history").click();
    await flush();
    expect(dom.getElementById("feature-history").hidden).toBeFalsy();
    const rows = dom.getElementById("feature-history").children;
    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).toContain("created");
    expect(rows[1].textContent).toContain("Draft");
    expect(rows[1].textContent).toContain("Running");
  });

  it("feature history rows show exit status and error like goal history", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/features/f1", body: FEATURES.features[0] },
      { method: "GET", url: "/api/board/features/f1/history",
        body: { history: FEATURE_HISTORY.concat([
          { id: 3, card_id: "f1", from_column: "running", to_column: "attention",
            reason: "scheduler", exit_status: "failed", error: "loop crashed",
            created: 300 },
        ]) } },
    ]);
    await board.refresh();
    await board.openFeature("f1");
    dom.getElementById("feature-tab-history").click();
    await flush();
    const rows = dom.getElementById("feature-history").children;
    expect(rows).toHaveLength(3);
    expect(rows[2].textContent).toContain("Running");
    expect(rows[2].textContent).toContain("Attention");
    expect(rows[2].textContent).toContain("failed");
    expect(rows[2].textContent).toContain("loop crashed");
  });

  it("the feature dialog's Stop button shows while the loop is in flight", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/features/f2", body: FEATURES.features[1] },
      { method: "GET", url: "/api/board/features/f2/history",
        body: { history: [] } },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_RUNNING },
    ]);
    await board.refreshSystem();
    await board.refresh();
    await board.openFeature("f2");
    expect(dom.getElementById("btn-feature-stop").hidden).toBeFalsy();
    dom.getElementById("btn-feature-stop").click();
    await flush();
    expect(calls("POST", "/api/board/features/f2/stop")).toHaveLength(1);
  });

  it("closing the feature dialog hides it", async () => {
    setup();
    await board.refresh();
    await board.openFeature("f1");
    dom.getElementById("btn-feature-close").click();
    expect(board.state.selectedFeature).toBeNull();
    expect(dom.getElementById("feature-dialog").hidden).toBeTruthy();
  });

  // -- goal dialog ---------------------------------------------------------

  it("clicking a nested goal row opens the goal dialog", async () => {
    setup();
    await board.refresh();
    const goals = featureDiv("draft", "f1").children
      .find((c) => c.hasClass("board-feature-goals"));
    goals.children[0].click();
    await flush();
    expect(board.state.selectedGoal).toBe("g1");
    expect(dom.getElementById("goal-dialog").hidden).toBeFalsy();
    // The feature card's own click handler must not have fired.
    expect(board.state.selectedFeature).toBeNull();
  });

  it("opening a backlog goal shows the edit form with its values", async () => {
    setup();
    await board.refresh();
    await board.openGoal("g1");
    expect(dom.getElementById("goal-dialog").hidden).toBeFalsy();
    expect(dom.getElementById("goal-dialog-title").textContent)
      .toBe("Backlog goal");
    expect(dom.getElementById("goal-edit-form").hidden).toBeFalsy();
    expect(dom.getElementById("goal-edit-title").value).toBe("Backlog goal");
    expect(dom.getElementById("goal-edit-goal").value)
      .toBe("Backlog goal\nDo the thing.");
  });

  it("opening a non-backlog goal hides the edit form", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
    ]);
    await board.refresh();
    await board.openGoal("g3");
    expect(dom.getElementById("goal-edit-form").hidden).toBeTruthy();
  });

  it("saving the goal edit form calls PUT with the form values", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g1", body: CARD_G1 },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
      { method: "PUT", url: "/api/board/cards/g1", body: CARD_G1 },
    ]);
    await board.refresh();
    await board.openGoal("g1");
    dom.getElementById("goal-edit-title").value = "Renamed";
    dom.getElementById("goal-edit-description").value = "New desc";
    dom.getElementById("btn-goal-save").click();
    await flush();
    const putCalls = calls("PUT", "/api/board/cards/g1");
    expect(putCalls).toHaveLength(1);
    // The goal textarea round-trips the raw goal text (title line + body).
    expect(JSON.parse(putCalls[0].options.body)).toEqual({
      title: "Renamed", description: "New desc",
      goal: "Backlog goal\nDo the thing.",
    });
  });

  it("saving an empty goal title shows a client-side error", async () => {
    setup();
    await board.refresh();
    await board.openGoal("g1");
    dom.getElementById("goal-edit-title").value = "   ";
    dom.getElementById("btn-goal-save").click();
    await flush();
    expect(calls("PUT", "/api/board/cards/g1")).toHaveLength(0);
    expect(dom.getElementById("board-message").textContent)
      .toContain("title must not be empty");
  });

  it("opening a goal replays its events into the thread", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
    ]);
    await board.refresh();
    await board.openGoal("g3");
    const events = dom.getElementById("goal-events").children;
    expect(events).toHaveLength(2);
    expect(events[0].textContent).toContain("Let me look.");
    expect(events[1].textContent).toContain("run_command");
  });

  it("tool calls render as collapsed bubbles that expand on click", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
    ]);
    await board.refresh();
    await board.openGoal("g3");
    const bubble = dom.getElementById("goal-events").children[1];
    // The bubble is [label, toggle, detail]: buildCollapsible prepends a
    // stable iter/step label line.
    const toggle = bubble.children[1];
    const detail = bubble.children[2];
    expect(toggle.hasClass("board-event-summary")).toBeTruthy();
    expect(detail.hidden).toBe(true);
    toggle.click();
    expect(detail.hidden).toBe(false);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    toggle.click();
    expect(detail.hidden).toBe(true);
  });

  it("appends live SSE card events and dedupes by seq", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
    ]);
    await board.refresh();
    await board.openGoal("g3");
    expect(dom.getElementById("goal-events").children).toHaveLength(2);
    // A live event with a new seq is appended.
    streamStub.emit("card_event", { seq: 3, iteration: 1, kind: "tool_result",
      step: 3, payload: { name: "run_command", exit_code: 0, result: "ok" },
      created: 102 });
    expect(dom.getElementById("goal-events").children).toHaveLength(3);
    // A duplicate seq (overlap between the SSE channel and the replay)
    // is skipped.
    streamStub.emit("card_event", { seq: 2, iteration: 1, kind: "tool_call",
      step: 2, payload: { name: "run_command" }, created: 101 });
    expect(dom.getElementById("goal-events").children).toHaveLength(3);
  });

  it("attaches the card channel while a goal is selected and the board channel otherwise", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
    ]);
    await board.refresh();
    expect(streamStub.channels).toContain("board");
    await board.openGoal("g3");
    expect(streamStub.channels).toContain("card-g3");
    board.closeGoal();
    expect(streamStub.channels).toContain("board");
  });

  it("shows the thinking indicator for running kinds and clears it on terminal kinds", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
    ]);
    await board.refresh();
    await board.openGoal("g3");
    expect(dom.getElementById("goal-thinking").hidden).toBeTruthy();
    streamStub.emit("card_event", { seq: 3, iteration: 1, kind: "tool_call",
      step: 3, payload: { name: "run_command" }, created: 102 });
    expect(dom.getElementById("goal-thinking").hidden).toBeFalsy();
    streamStub.emit("card_event", { seq: 4, iteration: 1, kind: "complete",
      step: 4, payload: { content: "done" }, created: 103 });
    expect(dom.getElementById("goal-thinking").hidden).toBeTruthy();
  });

  it("the goal dialog's history tab renders transitions, reasons and timestamps", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
      { method: "GET", url: "/api/board/cards/g3/history", body: { history: HISTORY } },
    ]);
    await board.refresh();
    await board.openGoal("g3");
    dom.getElementById("goal-tab-history").click();
    await flush();
    expect(dom.getElementById("goal-history").hidden).toBeFalsy();
    expect(dom.getElementById("goal-events-wrap").hidden).toBeTruthy();
    const rows = dom.getElementById("goal-history").children;
    expect(rows).toHaveLength(3);
    // Newest at the bottom, chat-style: the create row is on top.
    expect(rows[0].textContent).toContain("created");
    expect(rows[0].textContent).toContain("\u2192");
    expect(rows[1].textContent).toContain("moved by user");
    expect(rows[2].textContent).toContain("scheduler");
    // Timestamps are rendered (locale-independent: just check a year).
    expect(/\d{4}/.test(rows[0].textContent)).toBeTruthy();
  });

  it("history rows show exit status and error when present", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
      { method: "GET", url: "/api/board/cards/g3/history", body: { history: [
        { id: 1, card_id: "g3", from_column: "todo", to_column: "failed",
          reason: "scheduler", exit_status: "failed", error: "loop crashed",
          created: 400 },
      ] } },
    ]);
    await board.refresh();
    await board.openGoal("g3");
    dom.getElementById("goal-tab-history").click();
    await flush();
    const rows = dom.getElementById("goal-history").children;
    expect(rows).toHaveLength(1);
    expect(rows[0].textContent).toContain("failed");
    expect(rows[0].textContent).toContain("loop crashed");
  });

  it("an empty history shows a placeholder", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
      { method: "GET", url: "/api/board/cards/g3/history", body: { history: [] } },
    ]);
    await board.refresh();
    await board.openGoal("g3");
    dom.getElementById("goal-tab-history").click();
    await flush();
    expect(dom.getElementById("goal-history").textContent)
      .toContain("No history yet.");
  });

  it("closing the goal dialog hides it", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
    ]);
    await board.refresh();
    await board.openGoal("g3");
    dom.getElementById("btn-goal-close").click();
    expect(board.state.selectedGoal).toBeNull();
    expect(dom.getElementById("goal-dialog").hidden).toBeTruthy();
  });

  // -- SSE re-render ---------------------------------------------------------

  it("board SSE events reconcile the board via a refresh", async () => {
    setup();
    await board.refresh();
    const before = calls("GET", "/api/board/features").length;
    streamStub.emit("board", { type: "feature_moved",
      data: { feature: feature("f1", "running", "Draft feature", 1) } });
    await flush();
    expect(calls("GET", "/api/board/features").length).toBe(before + 1);
  });

  it("a feature_deleted event closes the feature dialog", async () => {
    setup();
    await board.refresh();
    await board.openFeature("f1");
    streamStub.emit("board", { type: "feature_deleted",
      data: { featureId: "f1" } });
    await flush();
    expect(board.state.selectedFeature).toBeNull();
    expect(dom.getElementById("feature-dialog").hidden).toBeTruthy();
  });

  it("a card_deleted event closes the goal dialog", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
    ]);
    await board.refresh();
    await board.openGoal("g3");
    streamStub.emit("board", { type: "card_deleted", data: { cardId: "g3" } });
    await flush();
    expect(board.state.selectedGoal).toBeNull();
    expect(dom.getElementById("goal-dialog").hidden).toBeTruthy();
  });

  it("a scheduler_status event updates the system controls", async () => {
    setup();
    await board.refresh();
    streamStub.emit("board", { type: "scheduler_status",
      data: SYSTEM_RUNNING });
    await flush();
    expect(dom.getElementById("btn-system-start").disabled).toBe(true);
    expect(dom.getElementById("btn-system-stop").disabled).toBe(false);
    expect(dom.getElementById("system-status").textContent)
      .toContain("Working");
  });

  // -- keyed rendering (dom.js renderList) ----------------------------------

  it("a re-render triggered by an SSE event preserves card node identity", async () => {
    setup();
    await board.refresh();
    const card = featureDiv("draft", "f1");
    const goals = card.children.find((c) => c.hasClass("board-feature-goals"));
    const goalRowNode = goals.children[0];
    // An SSE event refetches and re-renders the board (the trigger is
    // unchanged); the keyed render must reuse the same DOM nodes.
    streamStub.emit("board", { type: "feature_updated",
      data: { featureId: "f1" } });
    await flush();
    expect(featureDiv("draft", "f1")).toBe(card);
    const goalsAfter = card.children
      .find((c) => c.hasClass("board-feature-goals"));
    expect(goalsAfter).toBe(goals);
    expect(goalsAfter.children[0]).toBe(goalRowNode);
  });

  it("an updated feature card is mutated in place, not rebuilt", async () => {
    let listBody = { features: [
      feature("f1", "draft", "Draft feature", 1,
        { description: "A draft feature." }),
    ] };
    setup([
      { method: "GET", url: "/api/board/features", body: () => listBody },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_STOPPED },
    ]);
    await board.refresh();
    const card = featureDiv("draft", "f1");
    // The server changed the feature: new title, description, attention
    // flag and a goal. The same node must reflect all of it.
    listBody = { features: [
      feature("f1", "draft", "Renamed", 1,
        { description: "Now with a description.", needs_attention: 1,
          cards: [goal("g1", "Backlog goal", "backlog")] }),
    ] };
    await board.refresh();
    expect(featureDiv("draft", "f1")).toBe(card);
    expect(card.children.find((c) => c.hasClass("board-card-title")).textContent)
      .toBe("Renamed");
    expect(card.children.find((c) => c.hasClass("board-card-desc")).textContent)
      .toBe("Now with a description.");
    expect(card.children.find(
      (c) => c.hasClass("board-feature-attention")).hidden).toBe(false);
    const goals = card.children.find((c) => c.hasClass("board-feature-goals"));
    expect(goals.children).toHaveLength(1);
    expect(goals.children[0].dataset.goalId).toBe("g1");
  });

  it("a moved feature appears in the new column and not the old", async () => {
    let listBody = { features: [
      feature("f1", "draft", "Draft feature", 1),
    ] };
    setup([
      { method: "GET", url: "/api/board/features", body: () => listBody },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_STOPPED },
    ]);
    await board.refresh();
    const card = featureDiv("draft", "f1");
    // The server moved the feature: the keyed render moves the same node
    // into the running column (and the Stop button appears on it).
    listBody = { features: [
      feature("f1", "running", "Draft feature", 1),
    ] };
    await board.refresh();
    // The draft column is empty and the card is now in running.
    expect(dom.getElementById("board-col-draft").children).toHaveLength(0);
    expect(featureDiv("running", "f1")).toBe(card);
    expect(card.dataset.column).toBe("running");
    expect(card.hasClass("board-feature-running")).toBe(true);
    expect(card.children.find((c) => c.hasClass("board-card-stop")).hidden)
      .toBe(false);
  });

  it("a deleted feature's node is gone after the re-render", async () => {
    let listBody = { features: [
      feature("f1", "draft", "Draft feature", 1),
      feature("f2", "draft", "Running feature", 2),
    ] };
    setup([
      { method: "GET", url: "/api/board/features", body: () => listBody },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_STOPPED },
    ]);
    await board.refresh();
    const kept = featureDiv("draft", "f1");
    // f2 is deleted server-side: its node is dropped, f1's survives.
    listBody = { features: [feature("f1", "draft", "Draft feature", 1)] };
    await board.refresh();
    expect(dom.getElementById("board-col-draft").children).toHaveLength(1);
    expect(featureDiv("draft", "f1")).toBe(kept);
  });

  it("a nested goal row survives a re-render and updates in place", async () => {
    let listBody = { features: [
      feature("f1", "draft", "Draft feature", 1, {
        cards: [goal("g1", "Backlog goal", "backlog")],
      }),
    ] };
    setup([
      { method: "GET", url: "/api/board/features", body: () => listBody },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_STOPPED },
    ]);
    await board.refresh();
    const goals = featureDiv("draft", "f1").children
      .find((c) => c.hasClass("board-feature-goals"));
    const row = goals.children[0];
    // The goal moved to todo and a second goal was added: the first row
    // is the same node, updated in place.
    listBody = { features: [
      feature("f1", "draft", "Draft feature", 1, {
        cards: [goal("g1", "Backlog goal", "todo"),
                goal("g2", "New goal", "backlog")],
      }),
    ] };
    await board.refresh();
    expect(goals.children).toHaveLength(2);
    expect(goals.children[0]).toBe(row);
    expect(row.hasClass("board-goal-todo")).toBe(true);
    expect(goals.children[1].dataset.goalId).toBe("g2");
  });

  it("the feature dialog's goal list keeps row identity across re-renders", async () => {
    let listBody = { features: [
      feature("f1", "draft", "Draft feature", 1, {
        cards: [goal("g1", "Backlog goal", "backlog")],
      }),
    ] };
    setup([
      { method: "GET", url: "/api/board/features", body: () => listBody },
      { method: "GET", url: "/api/board/features/f1",
        body: () => listBody.features[0] },
      { method: "GET", url: "/api/board/features/f1/history",
        body: { history: FEATURE_HISTORY } },
      { method: "POST", url: "/api/board/cards/g1/move",
        body: () => listBody.features[0] },
      { method: "GET", url: "/api/scheduler/status", body: SYSTEM_STOPPED },
    ]);
    await board.refresh();
    await board.openFeature("f1");
    const row = goalRow(dom.getElementById("feature-goals"), "g1");
    // The goal moves to todo server-side; clicking the row's Move button
    // exercises the real re-render path (moveGoal -> refresh ->
    // renderFeatureGoals): the row node must survive, updated in place.
    listBody = { features: [
      feature("f1", "draft", "Draft feature", 1, {
        cards: [goal("g1", "Backlog goal", "todo")],
      }),
    ] };
    const moveButton = row.children
      .find((c) => c.hasClass("board-goal-move"));
    moveButton.click();
    await flush();
    expect(calls("POST", "/api/board/cards/g1/move")).toHaveLength(1);
    expect(goalRow(dom.getElementById("feature-goals"), "g1")).toBe(row);
    expect(row.hasClass("board-goal-todo")).toBe(true);
  });

  // -- the goal dialog's "Goal" tab (goal 42) --------------------------------

  it("opening a goal shows the Goal tab by default with the full body", async () => {
    setup();
    await board.refresh();
    await board.openGoal("g1");
    expect(dom.getElementById("goal-detail").hidden).toBeFalsy();
    expect(dom.getElementById("goal-events-wrap").hidden).toBeTruthy();
    expect(dom.getElementById("goal-history").hidden).toBeTruthy();
    expect(dom.getElementById("goal-tab-goal").hasClass("active")).toBe(true);
    expect(dom.getElementById("goal-tab-events").hasClass("active")).toBe(false);
    const body = dom.getElementById("goal-detail-body");
    expect(body.textContent).toContain("Do the thing.");
  });

  it("the Goal tab renders the progress record and its timestamp", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "", prompt: "" },
            progress: { text: "Halfway there.", updated: 500 } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
    ]);
    await board.refresh();
    await board.openGoal("g3");
    const progress = dom.getElementById("goal-detail-progress");
    expect(progress.textContent).toContain("Latest progress");
    expect(progress.textContent).toContain("Halfway there.");
    expect(/\d{4}/.test(progress.textContent)).toBeTruthy();
  });

  it("an empty progress record shows the empty state", async () => {
    setup();
    await board.refresh();
    await board.openGoal("g1");
    expect(dom.getElementById("goal-detail-progress").textContent)
      .toContain("No progress recorded yet.");
  });

  it("the system prompt renders collapsed inside a disclosure", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "", prompt: "You are Ralph." } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
    ]);
    await board.refresh();
    await board.openGoal("g3");
    const disclosure = dom.getElementById("goal-detail-prompt");
    expect(disclosure.getAttribute("open")).toBe(null);
    expect(dom.getElementById("goal-detail-prompt-text").textContent)
      .toContain("You are Ralph.");
  });

  it("the Goal tab loads tags, links and comments on activation", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
      { method: "GET", url: "/api/board/cards/g3/tags", body: { tags: ["ui", "bug"] } },
      { method: "GET", url: "/api/board/cards/g3/links", body: { links: [
        { id: 1, from_id: "g3", to_id: "g1", kind: "depends_on",
          created: 100, direction: "out",
          card: { id: "g1", title: "Backlog goal", column: "backlog" } },
      ] } },
      { method: "GET", url: "/api/board/cards/g3/comments", body: { comments: [
        { id: 1, card_id: "g3", author: "user", text: "First note.", created: 100 },
      ] } },
    ]);
    await board.refresh();
    await board.openGoal("g3");
    // Not fetched yet: the tab is the default, but the extras load on
    // activation (setGoalTab("goal") on open triggers the load).
    await flush();
    const tags = dom.getElementById("goal-detail-tags");
    expect(tags.textContent).toContain("ui");
    expect(tags.textContent).toContain("bug");
    const links = dom.getElementById("goal-detail-links");
    expect(links.textContent).toContain("depends on");
    expect(links.textContent).toContain("Backlog goal");
    const comments = dom.getElementById("goal-detail-comments");
    expect(comments.textContent).toContain("user");
    expect(comments.textContent).toContain("First note.");
  });

  it("backlog cards get editable tag chips; other columns are read-only", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g1", body: CARD_G1 },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
      { method: "GET", url: "/api/board/cards/g1/tags", body: { tags: ["ui"] } },
      { method: "GET", url: "/api/board/cards/g1/links", body: { links: [] } },
      { method: "GET", url: "/api/board/cards/g1/comments", body: { comments: [] } },
      { method: "POST", url: "/api/board/cards/g1/tags",
        body: (url) => ({ cardId: "g1", tags: ["ui", "new"] }) },
    ]);
    await board.refresh();
    await board.openGoal("g1");
    await flush();
    const tags = dom.getElementById("goal-detail-tags");
    const chip = tags.children[1].children[0];
    expect(chip.hasClass("board-goal-tag-chip")).toBe(true);
    const remove = chip.children.find((c) => c.hasClass("board-goal-tag-remove"));
    expect(remove).toBeTruthy();
    const input = tags.children[1].children
      .find((c) => c.hasClass("board-goal-tag-input"));
    expect(input).toBeTruthy();
    // Adding via the input calls the tags endpoint with the new name.
    input.value = "new";
    input.click(); // no-op; the Add button below is the real trigger
    const addButton = tags.children[1].children
      .find((c) => c.tagName === "BUTTON" && !c.hasClass("board-goal-tag-remove"));
    addButton.click();
    await flush();
    const postCalls = calls("POST", "/api/board/cards/g1/tags");
    expect(postCalls).toHaveLength(1);
    expect(JSON.parse(postCalls[0].options.body)).toEqual({ add: ["new"] });
    expect(dom.getElementById("goal-detail-tags").textContent).toContain("new");
  });

  it("removing a tag chip calls the tags endpoint with remove", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g1", body: CARD_G1 },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
      { method: "GET", url: "/api/board/cards/g1/tags", body: { tags: ["ui"] } },
      { method: "GET", url: "/api/board/cards/g1/links", body: { links: [] } },
      { method: "GET", url: "/api/board/cards/g1/comments", body: { comments: [] } },
      { method: "POST", url: "/api/board/cards/g1/tags",
        body: () => ({ cardId: "g1", tags: [] }) },
    ]);
    await board.refresh();
    await board.openGoal("g1");
    await flush();
    const chip = dom.getElementById("goal-detail-tags").children[1].children[0];
    chip.children.find((c) => c.hasClass("board-goal-tag-remove")).click();
    await flush();
    const postCalls = calls("POST", "/api/board/cards/g1/tags");
    expect(postCalls).toHaveLength(1);
    expect(JSON.parse(postCalls[0].options.body)).toEqual({ remove: ["ui"] });
  });

  it("clicking a link row opens the linked goal's dialog", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
      { method: "GET", url: "/api/board/cards/g3/tags", body: { tags: [] } },
      { method: "GET", url: "/api/board/cards/g3/links", body: { links: [
        { id: 1, from_id: "g3", to_id: "g1", kind: "depends_on",
          created: 100, direction: "out",
          card: { id: "g1", title: "Backlog goal", column: "backlog" } },
      ] } },
      { method: "GET", url: "/api/board/cards/g3/comments", body: { comments: [] } },
      { method: "GET", url: "/api/board/cards/g1", body: CARD_G1 },
    ]);
    await board.refresh();
    await board.openGoal("g3");
    await flush();
    const row = dom.getElementById("goal-detail-links").children[1].children[0];
    row.click();
    await flush();
    expect(board.state.selectedGoal).toBe("g1");
    expect(dom.getElementById("goal-dialog-title").textContent)
      .toBe("Backlog goal");
  });

  it("adding a comment posts to the comments endpoint and refreshes the thread", async () => {
    let commentRows = [
      { id: 1, card_id: "g3", author: "user", text: "First note.", created: 100 },
    ];
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
      { method: "GET", url: "/api/board/cards/g3/tags", body: { tags: [] } },
      { method: "GET", url: "/api/board/cards/g3/links", body: { links: [] } },
      { method: "GET", url: "/api/board/cards/g3/comments",
        body: () => ({ comments: commentRows }) },
      { method: "POST", url: "/api/board/cards/g3/comments",
        // The harness passes only (url) to body functions, so read the
        // posted text from the recorded fetch calls instead.
        body: () => {
          const post = fetchMock.calls.filter((c) => c.method === "POST"
            && c.url === "/api/board/cards/g3/comments");
          const text = JSON.parse(post[post.length - 1].options.body).text;
          commentRows = commentRows.concat([
            { id: 2, card_id: "g3", author: "user", text, created: 200 },
          ]);
          return { id: 2, card_id: "g3", author: "user", text, created: 200 };
        } },
    ]);
    await board.refresh();
    await board.openGoal("g3");
    await flush();
    const comments = dom.getElementById("goal-detail-comments");
    const box = comments.children[comments.children.length - 1];
    const textarea = box.children[0];
    textarea.value = "Second note.";
    box.children[1].click();
    await flush();
    const postCalls = calls("POST", "/api/board/cards/g3/comments");
    expect(postCalls).toHaveLength(1);
    expect(JSON.parse(postCalls[0].options.body)).toEqual({ text: "Second note." });
    // The thread refreshed: both comments render, oldest first.
    const text = dom.getElementById("goal-detail-comments").textContent;
    assert.ok(text.indexOf("First note.") < text.indexOf("Second note."),
      "expected the older comment to render before the newer one");
    expect(textarea.value).toBe("");
  });

  it("the Events and History tabs still work from the Goal tab", async () => {
    setup([
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "", prompt: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: EVENTS },
      { method: "GET", url: "/api/board/cards/g3/history", body: { history: HISTORY } },
    ]);
    await board.refresh();
    await board.openGoal("g3");
    dom.getElementById("goal-tab-events").click();
    expect(dom.getElementById("goal-detail").hidden).toBeTruthy();
    expect(dom.getElementById("goal-events-wrap").hidden).toBeFalsy();
    expect(dom.getElementById("goal-events").children).toHaveLength(2);
    dom.getElementById("goal-tab-history").click();
    await flush();
    expect(dom.getElementById("goal-history").hidden).toBeFalsy();
    expect(dom.getElementById("goal-history").children).toHaveLength(3);
    dom.getElementById("goal-tab-goal").click();
    expect(dom.getElementById("goal-detail").hidden).toBeFalsy();
  });
});

run();

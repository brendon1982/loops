"use strict";

// The goal dialog's running-status indicator (#goal-thinking): its
// show/hide behavior (running kinds show it, terminal kinds clear it)
// and its two-mode text, driven by the loop engine's ``goal_phase``
// events — "Thinking..." while the model call is in flight (the
// default), "Executing tool..." while a tool runs. Split out of
// board-goal-events.test.js so the event-thread tests and the
// indicator tests stay cohesive, per-module files.

const assert = require("assert");
const { describe, it, expect, flush, run } = require("./harness.js");
const { FEATURES, EVENTS, eventsPage } = require("./board-fixtures.js");
const helpers = require("./board-goal-dialog-test-helpers.js");

describe("Board view: goal thinking indicator", () => {
  // Per-boot handles; setup() captures them so the test bodies share
  // the exact names from the source module.
  let dom, ctx, board, confirmDialog, fetchMock, streamStub;

  function capture(handles) {
    ({ dom, ctx, board, confirmDialog, fetchMock, streamStub } = handles);
  }

  function setup(routes) {
    capture(helpers.setup(routes));
  }

  // The default goal-dialog routes the indicator tests share: the
  // board list, g3's card, and g3's event history.
  function indicatorRoutes() {
    return [
      { method: "GET", url: "/api/board/features", body: FEATURES },
      { method: "GET", url: "/api/board/cards/g3",
        body: Object.assign({}, FEATURES.features[1].cards[0],
          { goal: { title: "Wip goal", body: "" } }) },
      { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
        body: (url) => eventsPage(url, EVENTS) },
    ];
  }

  it("shows the thinking indicator for running kinds and clears it on terminal kinds", async () => {
    setup(indicatorRoutes());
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

  it("goal_phase events drive the indicator's two-mode text", async () => {
    setup(indicatorRoutes());
    await board.refresh();
    await board.openGoal("g3");
    const indicator = dom.getElementById("goal-thinking");
    // Default: hidden, and the static "Thinking..." is the default
    // mode (the label the node ships with in the partial).
    expect(indicator.hidden).toBeTruthy();
    expect(indicator.textContent).toBe("Thinking...");
    // A goal_phase event is a running signal (the indicator shows)
    // AND relabels the text per its payload phase.
    streamStub.emit("card_event", { seq: 10, iteration: 1,
      kind: "goal_phase", step: 1, payload: { phase: "thinking" },
      created: 110 });
    expect(indicator.hidden).toBeFalsy();
    expect(indicator.textContent).toBe("Thinking...");
    streamStub.emit("card_event", { seq: 11, iteration: 1,
      kind: "goal_phase", step: 1, payload: { phase: "executing" },
      created: 111 });
    expect(indicator.hidden).toBeFalsy();
    expect(indicator.textContent).toBe("Executing tool...");
    // Back to thinking for the next model call.
    streamStub.emit("card_event", { seq: 12, iteration: 1,
      kind: "goal_phase", step: 2, payload: { phase: "thinking" },
      created: 112 });
    expect(indicator.textContent).toBe("Thinking...");
    // Terminal kinds still clear the indicator entirely.
    streamStub.emit("card_event", { seq: 13, iteration: 1, kind: "complete",
      step: 2, payload: { content: "done" }, created: 113 });
    expect(indicator.hidden).toBeTruthy();
  });

  it("an unknown or missing goal_phase payload falls back to thinking", async () => {
    setup(indicatorRoutes());
    await board.refresh();
    await board.openGoal("g3");
    const indicator = dom.getElementById("goal-thinking");
    // An unrecognized phase value never blanks the label: it renders
    // the default mode.
    streamStub.emit("card_event", { seq: 10, iteration: 1,
      kind: "goal_phase", step: 1, payload: { phase: "nonsense" },
      created: 110 });
    expect(indicator.hidden).toBeFalsy();
    expect(indicator.textContent).toBe("Thinking...");
    // A payload without a phase key is the same fallback.
    streamStub.emit("card_event", { seq: 11, iteration: 1,
      kind: "goal_phase", step: 1, payload: {}, created: 111 });
    expect(indicator.textContent).toBe("Thinking...");
  });

  it("closing the goal dialog resets the indicator mode to the default", async () => {
    setup(indicatorRoutes());
    await board.refresh();
    await board.openGoal("g3");
    const indicator = dom.getElementById("goal-thinking");
    streamStub.emit("card_event", { seq: 10, iteration: 1,
      kind: "goal_phase", step: 1, payload: { phase: "executing" },
      created: 110 });
    expect(indicator.textContent).toBe("Executing tool...");
    board.closeGoal();
    // Hidden with the dialog, and the label is back to the default so
    // the next open does not flash the previous mode.
    expect(indicator.hidden).toBeTruthy();
    expect(indicator.textContent).toBe("Thinking...");
  });
});

run();

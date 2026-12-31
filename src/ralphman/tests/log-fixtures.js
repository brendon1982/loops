"use strict";

// Shared canonical event fixtures for the log-renderer tests. The
// DB-shaped fixture mirrors the board-fixtures.js EVENTS page (the
// canonical row shape after the goal-DB adapter), kept in sync so the
// board-goal-dialog and log-renderer suites see the same data.

const EVENTS_DB = {
  cardId: "g3", afterSeq: 0, lastSeq: 2,
  events: [
    // Production shape: the call is embedded in the model_message AND
    // carried as a standalone tool_call row (the log keeps both; the
    // dialog renders only the embedded bubble).
    { seq: 1, iteration: 1, kind: "model_message", step: 1,
      payload: { content: "Let me look.", tool_calls: [
        { id: "call_1_0", type: "function",
          function: { name: "run_command",
            arguments: '{"command": "ls"}' } },
      ] }, created: 100 },
    { seq: 2, iteration: 1, kind: "tool_call", step: 2,
      payload: { name: "run_command", arguments: { command: "ls" } },
      created: 101 },
  ],
};

module.exports = { EVENTS_DB };

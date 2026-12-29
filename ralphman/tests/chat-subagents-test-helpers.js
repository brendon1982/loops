"use strict";

// Shared fixtures and boot helper for the subagents-dialog test files
// (chat-subagents, chat-subagents-dialog). Extracted from the former
// monolithic chat-subagents.test.js so every split file boots the chat
// module the same way; the fixtures are identical to the originals.

const { flush } = require("./harness.js");
const acc = require("./chat-test-helpers.js");
const { CHAT_C1, chatsFixture } = acc;

// Per-boot accessors: setup() (chat-test-helpers.js) refills the
// helpers' backing state on every call; the getters below expose them
// (each test file runs in its own child process, so module-level
// state is per-file safe).

// One run record per the server's shape (chats/subagent_runs.py
// _run_from_row): the list endpoint returns them oldest start first.
function runFixture(overrides) {
  return Object.assign({
    id: "r1", chat_id: "c1", brief: "Investigate the flaky test",
    label: "flaky-hunter", status: "complete", iterations: 3,
    tokens_in: 100, tokens_out: 50,
    report: {
      summary: "The flake was a missing await.",
      files_touched: ["tests/test_x.py"],
      test_results: "all passed",
      open_questions: ["Should we also fix test_y?"],
    },
    error: null, interruptions: 0, tool_call_id: "call_1",
    started: 1000, finished: 2000,
  }, overrides || {});
}

// One projected event row per the server's projection shape
// (chats/subagent_projection.py): {seq, run_id, iteration, kind,
// step: null, payload, created}. The default kind is "tool_result",
// whose payload carries {result} (plus the optional command /
// exit_code): the shared renderer (log-renderer.js buildLogEventNode)
// reads exactly those fields. The projection's vocabulary is
// model_message / tool_result / user_message / system.
function eventFixture(overrides) {
  return Object.assign({
    seq: 1, run_id: "r1", iteration: 1, kind: "tool_result",
    step: null,
    payload: { result: "Looking into it." },
    created: 1000,
  }, overrides || {});
}

const EVENTS_R1 = {
  runId: "r1", chatId: "c1", afterSeq: 0, lastSeq: 1,
  events: [eventFixture({})],
};

function subagentRoutes(runsBody, eventRoutes) {
  return [
    // The image route the read_image "View image" affordance opens
    // (log-image.js): a successful stub so wiring tests never fall
    // through to the default 404. installFetch matches the FIRST
    // matching route, so a test-specific answer belongs here.
    { method: "GET", url: /^\/api\/chat-image\?path=/, body: {} },
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    { method: "GET", url: "/api/chats/c1/subagent-runs", body: runsBody },
    { method: "GET", url: /\/api\/chats\/c1\/subagent-runs\/r1\/events/,
      body: (eventRoutes && eventRoutes.r1) || EVENTS_R1 },
    { method: "GET", url: /\/api\/chats\/c1\/subagent-runs\/r2\/events/,
      body: (eventRoutes && eventRoutes.r2) || {
        runId: "r2", chatId: "c1", afterSeq: 0, lastSeq: 1,
        events: [eventFixture({ seq: 1, run_id: "r2", iteration: 1,
          kind: "tool_result", payload: { result: "r2 row" },
          created: 1000 })],
      } },
  ];
}

// Boot the chat view over the given routes.
async function setup(routes) {
  await acc.setup(routes);
}

// Select the first chat in the list (the shared first chat).
async function openChat1() {
  await acc.chat.refresh();
  acc.dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
}

// The run-list fetches recorded so far (the button-visibility check
// and the dialog open both refetch it; the tests assert deltas).
function countRunFetches() {
  return acc.fetchMock.calls.filter((c) =>
    /\/api\/chats\/c1\/subagent-runs$/.test(c.url)).length;
}

module.exports = {
  CHAT_C1,
  chatsFixture,
  runFixture,
  eventFixture,
  subagentRoutes,
  setup,
  openChat1,
  countRunFetches,
  get dom() { return acc.dom; },
  get ctx() { return acc.ctx; },
  get chat() { return acc.chat; },
  get fetchMock() { return acc.fetchMock; },
  get streamStub() { return acc.streamStub; },
};

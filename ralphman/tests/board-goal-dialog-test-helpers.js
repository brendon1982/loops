"use strict";

// Shared setup for the board goal dialog test modules
// (board-goal-events.test.js, board-goal-detail.test.js,
// board-goal-edit.test.js): the boot harness, DOM/fetch/stream handles,
// and the two-run iteration fixture. Extracted verbatim from the
// monolithic board-goal-dialog.test.js during its split.

const { feature, goal, FEATURES, CARD_G1, EVENTS, ITERATIONS, HISTORY,
  FEATURE_HISTORY, SYSTEM_STOPPED, SYSTEM_RUNNING, eventsPage, bootBoard } =
  require("./board-fixtures.js");

// A goal with two engine runs: iteration 1 exists in both, stamped
// with distinct run ids (the retried-goal history the rail must keep
// readable run by run), plus a legacy pre-identity group. The API
// returns groups oldest-first; the events fixture mirrors the groups.
const RUN_EVENTS = {
  cardId: "g3", afterSeq: 0, lastSeq: 4,
  events: [
    { seq: 1, run_id: null, iteration: 1, kind: "model_message", step: null,
      payload: { content: "legacy note" }, created: 10 },
    { seq: 2, run_id: "run-a", iteration: 1, kind: "model_message", step: null,
      payload: { content: "run-a first try" }, created: 20 },
    { seq: 3, run_id: "run-b", iteration: 1, kind: "model_message", step: null,
      payload: { content: "run-b retry first" }, created: 30 },
    { seq: 4, run_id: "run-b", iteration: 2, kind: "model_message", step: null,
      payload: { content: "run-b second try" }, created: 40 },
  ],
};
const RUN_ITERATIONS = { iterations: [
  { run_id: null, first_event: null,
    iterations: [{ number: 1, status: "complete", started: 5,
      finished: 10, steps: 1, tokens: null }] },
  { run_id: "run-a", first_event: 20,
    iterations: [{ number: 1, status: "failed", started: 20,
      finished: 25, steps: 1, tokens: null }] },
  { run_id: "run-b", first_event: 30,
    iterations: [
      { number: 1, status: "complete", started: 30, finished: 35,
        steps: 1, tokens: null },
      { number: 2, status: "running", started: 40, finished: null,
        steps: 1, tokens: null },
    ] },
] };

let dom, ctx, board, confirmDialog, fetchMock, streamStub;

// The toast cards in the host's shadow stack (oldest first) and their
// texts — the assertion surface for the dialogs' error toasts.
function toastCards() {
  const host = dom && dom.querySelector("toast-host");
  return host ? host.shadowRoot.querySelector(".toast-stack").children : [];
}

function toastTexts() {
  return Array.prototype.map.call(toastCards(), (card) =>
    card.querySelector(".toast-text").textContent);
}

// Boot the board and return the per-boot handles; each test module
// captures them so the test bodies keep their original names.
function setup(routes) {
  ({ dom, ctx, board, confirmDialog, fetchMock, streamStub } =
    bootBoard(routes));
  return { dom, ctx, board, confirmDialog, fetchMock, streamStub };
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

// Boot the board against the two-run fixture (g3's dialog).
function setupTwoRuns() {
  return setup([
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/cards/g3",
      body: Object.assign({}, FEATURES.features[1].cards[0],
        { goal: { title: "Wip goal", body: "" } }) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/,
      body: (url) => eventsPage(url, RUN_EVENTS) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/iterations/,
      body: RUN_ITERATIONS },
  ]);
}

function railEntries() {
  return Array.from(dom.getElementById("goal-events-rail").children);
}

// Builds a paged events fixture: `total` events split into pages of
// `pageSize`, mirroring the server's after_seq paging (events with
// seq > afterSeq, lastSeq = max seq on the page).
function pagedEvents(total, pageSize) {
  const events = [];
  for (let seq = 1; seq <= total; seq++) {
    events.push({ seq, iteration: 1, kind: "model_message", step: seq,
      payload: { content: "Event " + seq, tool_calls: [] }, created: seq });
  }
  return (url) => {
    const m = /after_seq=(\d+)/.exec(String(url));
    const afterSeq = m ? Number(m[1]) : 0;
    const page = events.filter((e) => e.seq > afterSeq).slice(0, pageSize);
    const lastSeq = page.length ? page[page.length - 1].seq : afterSeq;
    return { cardId: "g3", afterSeq, lastSeq, events: page };
  };
}

module.exports = {
  get dom() { return dom; },
  get ctx() { return ctx; },
  get board() { return board; },
  get confirmDialog() { return confirmDialog; },
  get fetchMock() { return fetchMock; },
  get streamStub() { return streamStub; },
  setup, calls, featureDiv, goalRow, setupTwoRuns, railEntries,
  pagedEvents, RUN_EVENTS, RUN_ITERATIONS, toastCards, toastTexts,
};

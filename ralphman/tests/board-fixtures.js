"use strict";

// Shared fixtures and boot helpers for the board view test files
// (board-render.test.js, board-feature-dialog.test.js,
// board-goal-dialog.test.js). Extracted from
// the former board.test.js so every split file boots the board module
// the same way; the fixtures are identical to the originals.

const { describe, it, buildDom, installFetch } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");
const { makeToastTimerShim } = require("./chat-test-helpers.js");

const INDEX_HTML = assembleIndexHtml();

function feature(id, status, title, position, extra) {
  return Object.assign({
    id, title, description: "", status, position,
    needs_attention: 0, worktree_path: null, branch: null, base_sha: null,
    created: 100, updated: 100,
    cards: [],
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
    feature("f3", "running", "Attention feature 3", 3, {
      needs_attention: 1,
      cards: [goal("g4", "Done goal", "done")],
    }),
    feature("f4", "complete", "Complete feature", 4, {
      cards: [goal("g5", "Done goal", "done")],
    }),
    feature("f5", "running", "Attention feature", 5, {
      needs_attention: 1,
      cards: [goal("g6", "Failed goal", "failed")],
    }),
  ],
};

const CARD_G1 = Object.assign({}, FEATURES.features[0].cards[0], {
  description: "", goal_db: "goal-gdb.db",
  goal: { title: "Backlog goal", body: "Do the thing." },
});

// The DB-shaped event fixture lives in log-fixtures.js (shared with
// the log-renderer suite); re-exported here for the board tests.
const { EVENTS_DB: EVENTS } = require("./log-fixtures.js");

// The iterations endpoint's grouped-by-run body (the API returns run
// groups: {run_id, first_event, iterations}, oldest run first). The
// default fixture is one legacy (NULL run_id) group holding iteration 1,
// matching EVENTS_DB; multi-run tests supply their own route body.
const ITERATIONS = { iterations: [
  { run_id: null, first_event: null,
    iterations: [{ number: 1, status: "running", started: 100,
      finished: null, steps: 2, tokens: null }] },
] };

// A paged events route body: the client pages through the event history
// (api.fetchAllEvents), so a static body would be fetched again at
// after_seq=2 and duplicate every event. This mirrors the server: return
// only events with seq > afterSeq, with lastSeq = max seq seen.
function eventsPage(url, fixture) {
  const m = /after_seq=(\d+)/.exec(String(url));
  const afterSeq = m ? Number(m[1]) : 0;
  const events = fixture.events.filter((e) => e.seq > afterSeq);
  const lastSeq = events.length
    ? events[events.length - 1].seq : afterSeq;
  return { cardId: fixture.cardId, afterSeq, lastSeq, events };
}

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

// The attention-flag lifecycle rows the feature history records
// alongside status transitions (reason "attention_set" / "attention_cleared").
const FEATURE_HISTORY_ATTENTION = FEATURE_HISTORY.concat([
  { id: 3, card_id: "f1", from_column: "running", to_column: "running",
    reason: "attention_set", exit_status: null, error: null, created: 300 },
  { id: 4, card_id: "f1", from_column: "running", to_column: "running",
    reason: "attention_cleared", exit_status: null, error: null,
    created: 400 },
]);

const SYSTEM_STOPPED = {
  running: false, currentCardId: null, blockedCards: [], halted: null,
  coordinator: { running: false, currentFeatureId: null },
};

const SYSTEM_RUNNING = {
  running: true, currentCardId: "g3", blockedCards: [], halted: null,
  coordinator: { running: true, currentFeatureId: "f2" },
};

// The same payload while the scheduler's global halt names a flagged
// feature (the queue blocks NEW picks; a loop may still be in flight).
const SYSTEM_HALTED = {
  running: true, currentCardId: "g3", blockedCards: [],
  halted: { featureId: "f3", featureTitle: "Attention feature 3" },
  coordinator: { running: true, currentFeatureId: "f2" },
};

// A minimal stand-in for events.js's createEventStream(): records the
// board channels it was attached to and dispatches emitted events to
// the board module's subscribers, mirroring the real stream's contract.
function createStreamStub() {
  const handlers = {};
  const channels = [];
  const closedChannels = [];
  return {
    channels,
    closedChannels,
    attachChannel(channel) {
      const index = channels.indexOf(channel);
      // Per-key no-op semantics (mirrors events.js): re-attaching a
      // live channel does not re-create its stream.
      if (index === -1) channels.push(channel);
    },
    closeKey(key) {
      const channel = key.indexOf("channel:") === 0
        ? key.slice("channel:".length) : key;
      const index = channels.indexOf(channel);
      if (index !== -1) channels.splice(index, 1);
      closedChannels.push(channel);
    },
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

// The cross-view navigation seam stand-in (mirrors the deps.nav object
// main.js provides): records show() calls, and module() hands back
// preloaded chat-module stand-ins the test installed. The default chat
// stand-in records open() calls; tests can replace it with a richer one
// (e.g. one whose open() rejects) via navStub.setChatModule().
function createNavStub(ctx) {
  const shownViews = [];
  const openedChats = [];
  let chatModule = { open: (id) => { openedChats.push(id); } };
  return {
    shownViews,
    openedChats,
    setChatModule(mod) { chatModule = mod; },
    nav: {
      show: (view) => { shownViews.push(view); },
      module: (name) => (name === "chat" ? chatModule : null),
    },
  };
}

// Boots the board module against a fresh fake DOM and fetch stub, then
// returns the handles every board test file needs. `routes` replaces the
// default fixture routes when provided.
function bootBoard(routes) {
  const ctx = loadClientModules();
  // Install the toast timer shim BEFORE buildDom so the <toast-host>
  // upgrade picks it up; no real timer is ever waited on (the hook is
  // resolved per toast, so this ordering is safe either way --
  // chat-test-helpers.js pattern).
  const toastTimers = makeToastTimerShim();
  ctx.window._toastScheduler = toastTimers.schedule;
  ctx.window._toastCanceller = toastTimers.cancel;
  const dom = buildDom(INDEX_HTML);
  ctx.document = dom;
  const fetchMock = installFetch(routes || [
    { method: "GET", url: "/api/board/features", body: FEATURES },
    { method: "GET", url: "/api/board/features/f1", body: FEATURES.features[0] },
    { method: "GET", url: "/api/board/features/f1/history",
      body: { history: FEATURE_HISTORY } },
    { method: "GET", url: "/api/board/features/f2", body: FEATURES.features[1] },
    { method: "GET", url: "/api/board/features/f2/history",
      body: { history: FEATURE_HISTORY } },
    { method: "GET", url: "/api/board/cards/g1", body: CARD_G1 },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/events/, body: (url) => eventsPage(url, EVENTS) },
    { method: "GET", url: /^\/api\/board\/cards\/[^/]+\/iterations/, body: ITERATIONS },
    { method: "GET", url: "/api/board/cards/g3/history", body: { history: HISTORY } },
    { method: "GET", url: "/api/scheduler/status", body: SYSTEM_STOPPED },
  ]);
  const el = {
    boardColumns: {
      draft: dom.getElementById("board-col-draft"),
      running: dom.getElementById("board-col-running"),
      complete: dom.getElementById("board-col-complete"),
    },
    boardPanel: dom.getElementById("board-panel"),
    // Feature dialog.
    featureDialog: dom.getElementById("feature-dialog"),
    featureDialogTitle: dom.getElementById("feature-dialog-title"),
    featureEditForm: dom.getElementById("feature-edit-form"),
    featureEditTitle: dom.getElementById("feature-edit-title"),
    featureEditDescription: dom.getElementById("feature-edit-description"),
    featureGoals: dom.getElementById("feature-goals"),
    featureHistory: dom.getElementById("feature-history"),
    featureTabGoals: dom.getElementById("feature-tab-goals"),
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
    goalDetailTitle: dom.getElementById("goal-detail-title"),
    goalDetailDescription: dom.getElementById("goal-detail-description"),
    goalDetailBody: dom.getElementById("goal-detail-body"),
    goalDetailProgress: dom.getElementById("goal-detail-progress"),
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
  const confirmDialog = dom.querySelector("confirm-dialog");
  const streamStub = createStreamStub();
  // The cross-view navigation seam (main.js wires the real one): the
  // stub records show() calls and hands out chat-module stand-ins, so
  // tests can assert the board navigated without booting the whole app.
  const navStub = createNavStub(ctx);
  const board = ctx.createBoardModule({
    api: ctx.api, el,
    confirm: (message, options) => confirmDialog.ask(message, options),
    stream: streamStub,
    nav: navStub.nav,
  });
  board.wire();
  return { dom, ctx, board, confirmDialog, fetchMock, streamStub, navStub };
}

// Give every .board-card element a fixed vertical layout rect so the
// drag tests can compute insertion indices from clientY midpoints:
// cards stack 50px tall with a 6px gap, in DOM order, from y=0. The
// harness's fake elements carry no layout by default, so this installs
// the getBoundingClientRect stand-in the drop-placeholder code guards
// for. Call after boot and after any refresh that changes the cards.
function layoutFeatureCards(dom) {
  const GAP = 6;
  const HEIGHT = 50;
  for (const column of ["draft", "running", "complete"]) {
    const list = dom.getElementById("board-col-" + column);
    if (!list) continue;
    const cards = Array.prototype.filter.call(list.children,
      (child) => child.hasClass && child.hasClass("board-card"));
    cards.forEach((card, i) => {
      card.getBoundingClientRect = () => ({
        top: i * (HEIGHT + GAP), height: HEIGHT, bottom: i * (HEIGHT + GAP) + HEIGHT,
      });
    });
  }
}

// The toast cards in the host's shadow stack (oldest first) and their
// texts -- the assertion surface for the board's action toasts.
function toastCards(dom) {
  const host = dom && dom.querySelector("toast-host");
  return host ? host.shadowRoot.querySelector(".toast-stack").children : [];
}

function toastTexts(dom) {
  return Array.prototype.map.call(toastCards(dom), (card) =>
    card.querySelector(".toast-text").textContent);
}

module.exports = {
  INDEX_HTML, feature, goal, FEATURES, CARD_G1, EVENTS,
  EVENTS_DB: EVENTS, ITERATIONS, HISTORY,
  FEATURE_HISTORY, FEATURE_HISTORY_ATTENTION,
  SYSTEM_STOPPED, SYSTEM_RUNNING, SYSTEM_HALTED, eventsPage,
  createStreamStub, createNavStub, bootBoard, layoutFeatureCards,
  toastCards, toastTexts,
};

"use strict";

// Shared fixtures and boot helper for the status-view test files
// (chat-status, chat-status-list). Extracted from the monolithic
// status test files following the per-area split precedent (see
// chat-subagents-test-helpers.js): every split file boots the chat
// module the same way and shares the page-row factories.

const { flush } = require("./harness.js");
const acc = require("./chat-test-helpers.js");

// Per-boot accessors: setup() (chat-test-helpers.js) refills the
// helpers' backing state on every call; reading them inside each test
// (not at import time) is what keeps them in sync with boot. Each
// split file runs in its own child process, so module-level state is
// per-file safe.

async function setup(routes) {
  await acc.setup(routes);
  // Refresh synchronously: acc.setup() reassigns the backing state
  // before its first await, so callers that do not await setup still
  // see the new module before touching the DOM.
}

// One non-live record, reused by the listings: the store's non-live
// rows carry the same keys as live rows (id, title, created, updated,
// position).
function statusRow(id, status) {
  return { id: "c1", title: "First", created: 100, updated: 200,
           position: 1, status };
}
// Route bodies must be FUNCTIONS: the harness stores the body by
// reference and the status list replaces state.chats with it, so a
// shared literal would be mutated in place by one test's splice and
// leak into every later test that reuses the fixture.
function doLaterPage() {
  return { chats: [statusRow("c1", "do_later")], limit: 50, offset: 0 };
}
function archivedPage() {
  return { chats: [statusRow("c1", "archived")], limit: 50, offset: 0 };
}

// Status-row factories for the paging tests: the server's
// updated-DESC order is authoritative — the client must append pages,
// never re-sort.
function pageRow(id, title, updated) {
  return { id, title, created: 100, updated, position: 1 };
}
// A full page (the page limit is 50): ids p0..p49, newest first.
function fullPage(offset) {
  const chats = [];
  for (let i = 0; i < 50; i++) {
    const index = offset + i;
    chats.push(pageRow("p" + index, "Chat " + index, 9000 - index));
  }
  return { chats, limit: 50, offset };
}
// A short page: fewer rows than the limit marks paging done.
function shortPage(offset, count) {
  const chats = [];
  for (let i = 0; i < count; i++) {
    const index = offset + i;
    chats.push(pageRow("p" + index, "Chat " + index, 9000 - index));
  }
  return { chats, limit: 50, offset };
}

// The status listing fetches, in order (url keeps the paging params).
function statusCalls(segment) {
  return acc.fetchMock.calls.filter(
    (c) => c.url.indexOf("/api/chats/" + segment) === 0);
}

// Enter a status view: the toggle click here, drain here.
async function enterStatus(status) {
  acc.dom.getElementById(status === "do_later"
    ? "btn-toggle-do-later" : "btn-toggle-archive").click();
  await drain();
}

// A scroll near the bottom of the list: inside the 600px append
// margin (scrollHeight - scrollTop - clientHeight = 500 <= 600).
// The fake DOM does not lay rows out, so the layout numbers are
// re-applied right before the dispatch: a render inside the same
// burst (the keyed renderer resets scrollHeight on row swaps) would
// otherwise mask the near-bottom position.
//
// The harness's scroll scheduler is synchronous, so the scroll
// handler runs the append check (and fires the fetch) DURING the
// dispatch; the fake fetch resolves on a microtask, so the append
// completes within the first await after the call. Tests observe
// the in-flight sentinel by inspecting the DOM synchronously right
// after this returns (before any await).
function scrollNearBottom() {
  const list = acc.dom.getElementById("chat-list");
  list.clientHeight = 100;
  list.scrollHeight = 4000;
  list.scrollTop = 3400;
  list.dispatchEvent({ type: "scroll" });
}

function sentinel() {
  return acc.dom.getElementById("chat-list").querySelector(
    "li.chat-status-sentinel");
}

// The search input for a status view ("do_later" / "archived").
function searchInput(status) {
  return acc.dom.getElementById("chat-list-search-" + status + "-input");
}

// Drain the promise chain behind an async handler (a toggle drives a
// fetch, a render and a header paint across several microtask turns;
// flush() is one setImmediate tick, so loop until settled).
async function drain() {
  for (let i = 0; i < 8; i++) await flush();
}

// One timer tick: the vm context's requestAnimationFrame is a
// setTimeout stand-in, so each rAF callback needs one real tick.
function tick() {
  return new Promise((resolve) => setTimeout(resolve, 0));
}

// The rendered row ids, in order. children is an HTMLCollection
// (browser-faithful), so spread it before filtering.
function rowIds() {
  return [...acc.dom.getElementById("chat-list").children]
    .filter((li) => li.dataset.chatId)
    .map((li) => li.dataset.chatId);
}

module.exports = {
  CHAT_C1: acc.CHAT_C1,
  chatsFixture: acc.chatsFixture,
  setup,
  get confirmDialog() { return acc.confirmDialog; },
  statusRow, doLaterPage, archivedPage,
  pageRow, fullPage, shortPage,
  drain, tick, rowIds,
  statusCalls, enterStatus, scrollNearBottom, sentinel, searchInput,
  get dom() { return acc.dom; },
  get ctx() { return acc.ctx; },
  get chat() { return acc.chat; },
  get fetchMock() { return acc.fetchMock; },
  get streamStub() { return acc.streamStub; },
  get toastTexts() { return acc.toastTexts; },
};

"use strict";

// Shared fixtures and boot helper for the chat view test files
// (chat-list, chat-composer, chat-queue, chat-watch, chat-messages,
// chat-scroll-guard, chat-updates, chat-reorder, chat-stream,
// chat-window, chat-watch-banner). Extracted from the former
// monolithic chat.test.js so every split file boots the chat
// module the same way; the fixtures are identical to the
// originals.

const { buildDom, installFetch } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");

const INDEX_HTML = assembleIndexHtml();

const CHATS = [
  { id: "c1", title: "First", created: 100, updated: 200, position: 1 },
  { id: "c2", title: "Second", created: 300, updated: 400, position: 2 },
];

// Fresh copies per response: the client stores the fetched array by
// reference in state.chats, and the optimistic reorder mutates
// chat positions in place. Returning the shared fixture objects would let
// one test's reorder corrupt the catalogue seen by later tests.
function chatsFixture() {
  return CHATS.map((c) => ({ ...c }));
}

const CHAT_C1 = {
  id: "c1", title: "First", created: 100, updated: 200,
  messages: [
    { seq: 1, role: "user", content: "hello" },
    { seq: 2, role: "assistant", content: "hi there" },
  ],
};

// Per-boot shared state: setup() fills these in; the accessors below
// expose them to the caller. Each test file runs in its own child
// process (run-all.js), so module-level state is per-file safe.
const state = {};

// A minimal stand-in for events.js's createEventStream(): records the
// chats it was attached to and dispatches emitted events to the chat
// module's subscribers, mirroring the real stream's contract — including
// its dispatch try/catch: a handler that throws is swallowed and logged
// via console.error("event handler failed for " + type, err), exactly
// like events.js's dispatch().
function createStreamStub() {
  const handlers = {};
  const attached = [];
  const attachedChannels = [];
  const closedChannels = [];
  const closedKeys = [];
  return {
    attached,
    attachedChannels,
    closedChannels,
    closedKeys,
    attach(chatId) {
      const index = attached.indexOf(chatId);
      // Per-key no-op semantics (mirrors events.js): re-attaching a
      // live chat does not re-create its stream.
      if (index === -1) attached.push(chatId);
    },
    attachChannel(channel) {
      const index = attachedChannels.indexOf(channel);
      if (index === -1) attachedChannels.push(channel);
    },
    closeKey(key) {
      // The raw key is recorded ("chat:<id>" / "channel:<name>") so a
      // test can assert exactly which attachment key was closed — the
      // registry closes per key, and a chat switch must only ever
      // close chat: keys.
      closedKeys.push(key);
      // Mirror events.js: the prefix decides which attachment the key
      // names, and only that attachment is dropped.
      if (key.indexOf("chat:") === 0) {
        const id = key.slice("chat:".length);
        const index = attached.indexOf(id);
        if (index !== -1) attached.splice(index, 1);
        return;
      }
      if (key.indexOf("channel:") === 0) {
        const channel = key.slice("channel:".length);
        const index = attachedChannels.indexOf(channel);
        if (index !== -1) attachedChannels.splice(index, 1);
        closedChannels.push(channel);
      }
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
      for (const fn of (handlers[type] || []).slice()) {
        try {
          fn(payload);
        } catch (err) {
          console.error("event handler failed for " + type, err);
        }
      }
    },
    close() {},
  };
}

async function setup(routes) {
  state.toastTimers = makeToastTimerShim();
  state.ctx = loadClientModules();
  // Install the toast timer shim BEFORE buildDom so the <toast-host>
  // upgrade picks it up; no real timer is ever waited on.
  state.ctx.window._toastScheduler = state.toastTimers.schedule;
  state.ctx.window._toastCanceller = state.toastTimers.cancel;
  state.dom = buildDom(INDEX_HTML);
  state.ctx.document = state.dom;
  state.fetchMock = installFetch(routes || [
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  const el = {
    chatList: state.dom.getElementById("chat-list"),
    chatEmpty: state.dom.getElementById("chat-empty"),
    chatThread: state.dom.getElementById("chat-thread"),
    chatTitle: state.dom.getElementById("chat-title"),
    chatContextMeter: state.dom.getElementById("chat-context-meter"),
    chatMessages: state.dom.getElementById("chat-messages"),
    chatInput: state.dom.getElementById("chat-input"),
    btnSendChat: state.dom.getElementById("btn-send-chat"),
    btnDeleteChat: state.dom.getElementById("btn-delete-chat"),
    btnStopChat: state.dom.getElementById("btn-stop-chat"),
  };
  // The confirmation dialogue is a <confirm-dialog> custom element in
  // the assembled page; its internals live in its shadow root.
  state.confirmDialog = state.dom.querySelector("confirm-dialog");
  // Synchronous scroll-guard scheduler: production injects rAF, so a
  // guard re-pin lands on a timer tick; tests that apply a layout
  // delta by hand (the watch-pending banner's withBannerLayout)
  // need the re-pin to be visible right after flush(), so the seam
  // runs it synchronously.
  const scheduleScrollSync = (fn) => fn();
  // A stub event stream: records attach() calls and lets tests emit
  // events to the chat module's subscribers.
  state.streamStub = createStreamStub();
  state.chat = state.ctx.createChatModule({
    api: state.ctx.api, el,
    // The scroll-deferral seam (chat.js scheduleScroll): synchronous in
    // tests so a scroll burst's throttled check lands within flush().
    scheduleScroll: scheduleScrollSync,
    confirm: (message, options) => state.confirmDialog.ask(message, options),
    stream: state.streamStub,
    scheduleScroll: scheduleScrollSync,
  });
  state.chat.wire();
  // The view's one-time initial fetch (what the real registry's
  // onShow drives): every test gets the catalogue pre-loaded, so a
  // click-driven test sees the list a real page load would show.
  // ensureLoaded is idempotent, so a later chat.refresh() in a test
  // simply re-syncs; tests counting GET /api/chats include this
  // initial fetch in their totals.
  await state.chat.ensureLoaded();
}

// A queue-based toast timer shim: schedule() records a closure, fire()
// drains it (like a timer elapsing), cancel() drops a pending entry —
// the toast.test.js pattern. Installed per boot BEFORE buildDom so the
// toast host never waits on a real timer (the hook is resolved per
// toast, so this ordering is safe either way).
function makeToastTimerShim() {
  const queue = [];
  return {
    schedule(fn) { queue.push(fn); },
    cancel(fn) {
      const i = queue.indexOf(fn);
      if (i !== -1) queue.splice(i, 1);
    },
    fire() {
      const batch = queue.splice(0);
      for (const fn of batch) fn();
    },
    pending() { return queue.length; },
  };
}

module.exports = {
  CHAT_C1,
  CHATS,
  chatsFixture,
  createStreamStub,
  makeToastTimerShim,
  setup,
  get dom() { return state.dom; },
  get ctx() { return state.ctx; },
  get chat() { return state.chat; },
  get confirmDialog() { return state.confirmDialog; },
  get fetchMock() { return state.fetchMock; },
  get streamStub() { return state.streamStub; },
  // The queue-based toast timer shim installed for this boot (see
  // makeToastTimerShim): tests use pending() to assert that a toast
  // scheduled no auto-dismiss timer and fire() to drive one.
  get toastTimers() { return state.toastTimers; },
  get toastHost() { return state.dom.querySelector("toast-host"); },
  get toastCards() {
    const host = state.dom.querySelector("toast-host");
    return host ? host.shadowRoot.querySelector(".toast-stack").children : [];
  },
  get toastTexts() {
    return Array.prototype.map.call(module.exports.toastCards, (card) =>
      card.querySelector(".toast-text").textContent);
  },
  // The turn-running placeholder bubbles currently attached to the
  // thread (chat-thinking.js). An array (not a live HTMLCollection)
  // so a caller can assert on length and contents directly.
  get thinkingNodes() {
    const kids = state.dom.getElementById("chat-messages").children;
    const out = [];
    for (let i = 0; i < kids.length; i++) {
      if (kids[i].hasClass("chat-message-thinking")) out.push(kids[i]);
    }
    return out;
  },
};

// The message-thread children (live HTMLCollection), for tests that
// assert on the thread's order or last child. Mirrors the local
// messageDivs() helper each split test file keeps for its own tests.
function messageDivs() {
  return state.dom.getElementById("chat-messages").children;
}

module.exports.messageDivs = messageDivs;

// Override this boot's explain endpoint with a DEFERRED answer: the
// request returns a promise the test resolves or rejects by hand, so
// the in-flight "Analyzing…" placeholder state is observable before
// the readout lands. The override is installed on the vm context (the
// module's fetch global) and the original is restored on the next
// setup(), so a later boot never inherits the stub. The recorded
// calls stay inspectable through the returned object's `calls`.
function deferExplainFetch() {
  const saved = state.ctx.fetch;
  const deferred = { calls: [] };
  let settle = null;
  state.ctx.fetch = async function (url, options) {
    if (String(url).indexOf("/explain-command") === -1) {
      return saved(url, options);
    }
    deferred.calls.push({ url, options });
    return new Promise((resolve, reject) => {
      settle = { resolve, reject };
    });
  };
  deferred.resolveWith = (body) => {
    settle.resolve({ ok: true, status: 200, json: async () => body });
  };
  deferred.rejectWith = (error) => {
    settle.reject(new Error(error));
  };
  deferred.restore = () => { state.ctx.fetch = saved; };
  return deferred;
}

module.exports.deferExplainFetch = deferExplainFetch;

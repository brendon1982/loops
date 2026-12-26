"use strict";

// Tests for the chat module's turn-event stream plumbing: the
// duplicate-tool-call ladder and the turn lifecycle events
// (turn_started / turn_error / turn_completed / turn_cancelled)
// (static/js/chat-stream.js turn wiring). Extracted mechanically
// from chat-stream.test.js so every file stays under the line-size
// limit.

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, CHATS, chatsFixture } =
  require("./chat-test-helpers.js");

describe("Chat stream: duplicate ladder + turn lifecycle events", () => {
  let setup = require("./chat-test-helpers.js").setup;
  // Per-boot accessors: setup() (chat-test-helpers.js) refills these
  // getters' backing state on every call; reading them inside each
  // test (not at import time) is what keeps them in sync with boot.
  const acc = require("./chat-test-helpers.js");
  let dom = acc.dom, ctx = acc.ctx, chat = acc.chat;
  let confirmDialog = acc.confirmDialog, fetchMock = acc.fetchMock,
    streamStub = acc.streamStub;
  const _setup = setup;
  setup = (routes) => {
    const p = _setup(routes);
    // Refresh synchronously: _setup() reassigns the backing state
    // before its first await, so callers that do not await setup
    // still see the new module before touching the DOM (matches
    // the original single-file semantics).
    dom = acc.dom; ctx = acc.ctx; chat = acc.chat;
    confirmDialog = acc.confirmDialog; fetchMock = acc.fetchMock;
    streamStub = acc.streamStub;
    return p;
  };

// -- duplicate-ladder toast notices --------------------------------------
// The ladder subscriptions live in the chat stream wiring
// (chat-stream.js): rare statuses belong in toasts, not the
// transcript or a status line. (Moved here from
// chat-messages.test.js — the tests drive stream subscriptions.)

it("shows toast notices for duplicate ladder events", async () => {
  await setup();
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // duplicate_warning: the model repeated a call; the turn keeps running.
  streamStub.emit("duplicate_warning", {
    chatId: "c1", command: "ls", intent: "run_command:ls", count: 2,
  });
  expect(acc.toastTexts).toEqual(["Repeated tool call detected: ls"]);
  expect(acc.toastCards[0].hasClass("warning")).toBeTruthy();
  // duplicate_blocked: the call was not executed.
  streamStub.emit("duplicate_blocked", {
    chatId: "c1", command: "ls", intent: "run_command:ls", count: 3,
  });
  expect(acc.toastTexts).toEqual([
    "Repeated tool call detected: ls",
    "Duplicate tool call blocked: ls",
  ]);
  expect(acc.toastCards[1].hasClass("error")).toBeTruthy();
  // Events for another chat are ignored.
  streamStub.emit("duplicate_blocked", {
    chatId: "c2", command: "rm", intent: "run_command:rm", count: 3,
  });
  expect(acc.toastTexts).toHaveLength(2);
});

// -- turn_error delivery: unguarded, names the chat -------------------------
// A turn failure must be seen even when the user is not watching that
// chat: the toast fires regardless of the selection and prefixes the
// message with the chat's title. All OTHER terminal events stay
// selection-guarded (they drive the watched chat's UI state).

it("turn_error for a non-selected chat still toasts, naming the chat", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // c1 is mid-turn (watched); c2's turn fails in the background.
  streamStub.emit("turn_started", { chatId: "c1" });
  await flush();
  streamStub.emit("turn_error", { chatId: "c2", error: "boom" });
  await flush();
  expect(acc.toastTexts).toEqual(["Second: boom"]);
  expect(acc.toastCards[0].hasClass("error")).toBeTruthy();
  // The watched chat's turn UI is untouched by another chat's failure.
  expect(chat.state.turnRunning).toBeTruthy();
  expect(acc.thinkingNodes).toHaveLength(1);
});

it("turn_error for an unknown chat falls back to a generic prefix", async () => {
  await setup();
  await chat.refresh();
  streamStub.emit("turn_error", { chatId: "nope", error: "boom" });
  await flush();
  expect(acc.toastTexts).toEqual(["A chat: boom"]);
});

it("turn_error for the selected chat clears the turn UI as before", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("turn_started", { chatId: "c1" });
  await flush();
  expect(chat.state.turnRunning).toBeTruthy();
  streamStub.emit("turn_error", { chatId: "c1", error: "boom" });
  await flush();
  expect(acc.toastTexts).toEqual(["First: boom"]);
  expect(chat.state.turnRunning).toBeFalsy();
  expect(acc.thinkingNodes).toHaveLength(0);
});

it("turn_completed / turn_cancelled for a non-selected chat fire nothing", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("turn_started", { chatId: "c1" });
  await flush();
  // Guards intact: another chat's completion/cancellation drives no
  // toast and no UI state for the watched chat.
  streamStub.emit("turn_completed", { chatId: "c2" });
  streamStub.emit("turn_cancelled", { chatId: "c2" });
  await flush();
  expect(acc.toastTexts).toEqual([]);
  expect(chat.state.turnRunning).toBeTruthy();
  expect(acc.thinkingNodes).toHaveLength(1);
});

// -- turn_status: the placeholder's two-mode relabel -----------------------
// The engine publishes turn_status ({chatId, mode}) at the turn's two
// in-flight phase boundaries; the placeholder relabels in place, its
// visibility staying owned by turn_started / the terminal events.

function thinkingText() {
  const nodes = acc.thinkingNodes;
  return nodes.length > 0 ? nodes[0].textContent : null;
}

it("turn_status relabels the placeholder between the two modes", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("turn_started", { chatId: "c1" });
  await flush();
  // turn_started defaults the placeholder to "Thinking...".
  expect(thinkingText()).toContain("Thinking...");
  // A model call goes in flight.
  streamStub.emit("turn_status", { chatId: "c1", mode: "thinking" });
  await flush();
  expect(thinkingText()).toContain("Thinking...");
  // The batch starts executing.
  streamStub.emit("turn_status", { chatId: "c1", mode: "executing" });
  await flush();
  expect(thinkingText()).toContain("Executing tool...");
  // The turn UI is untouched by a phase event: still running, still
  // exactly one placeholder bubble.
  expect(chat.state.turnRunning).toBeTruthy();
  expect(acc.thinkingNodes).toHaveLength(1);
  streamStub.emit("turn_completed", { chatId: "c1" });
  await flush();
  expect(chat.state.turnRunning).toBeFalsy();
  expect(acc.thinkingNodes).toHaveLength(0);
});

it("turn_status for another chat leaves the placeholder alone", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("turn_started", { chatId: "c1" });
  await flush();
  expect(thinkingText()).toContain("Thinking...");
  // Selection guard: another chat's phase drives no relabel.
  streamStub.emit("turn_status", { chatId: "c2", mode: "executing" });
  await flush();
  expect(thinkingText()).toContain("Thinking...");
});

it("an unknown mode falls back to the thinking default", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("turn_started", { chatId: "c1" });
  streamStub.emit("turn_status", { chatId: "c1", mode: "executing" });
  streamStub.emit("turn_status", { chatId: "c1", mode: "nonsense" });
  await flush();
  expect(thinkingText()).toContain("Thinking...");
});

it("switching chats seeds the placeholder mode from the record", async () => {
  // The mode is seeded FROM THE FETCHED RECORD (chat-actions.js open
  // reads the record's turnMode): chat A's retained mode can never
  // flash on chat B's turn because the value comes from B's newly
  // fetched record, not the module state. A hide (A's turn
  // completing) does NOT reset — only a new fetch seeds.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    { method: "GET", url: "/api/chats/c2", body: {
        id: "c2", title: "Second", created: 300, updated: 400,
        messages: [],
      } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // Chat A's turn ends mid-"executing" (A's mode retained while
  // hidden, per the preservation invariant below).
  streamStub.emit("turn_started", { chatId: "c1" });
  streamStub.emit("turn_status", { chatId: "c1", mode: "executing" });
  await flush();
  expect(thinkingText()).toContain("Executing tool...");
  streamStub.emit("turn_completed", { chatId: "c1" });
  await flush();
  expect(acc.thinkingNodes).toHaveLength(0);
  // Switch to chat B: its record carries no turnMode (no turn
  // running), so the seed is the default — never A's "Executing
  // tool...". A turn started there shows "Thinking..." until a
  // turn_status event of B's own lands.
  dom.getElementById("chat-list").children[1].children[0].click();
  await flush();
  streamStub.emit("turn_started", { chatId: "c2" });
  await flush();
  expect(acc.thinkingNodes).toHaveLength(1);
  expect(thinkingText()).toContain("Thinking...");
  // B's own phase event relabels in place.
  streamStub.emit("turn_status", { chatId: "c2", mode: "executing" });
  await flush();
  expect(thinkingText()).toContain("Executing tool...");
});

it("opening a chat mid-tool-execution seeds the executing mode", async () => {
  // The record carries the running turn's in-flight mode (turnMode,
  // decorated server-side from the turn manager): a chat opened
  // while a tool executes shows "Executing tool..." immediately,
  // instead of "Thinking..." until the next turn_status transition.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1",
      body: { ...CHAT_C1, turnRunning: true, turnMode: "executing" } },
  ]);
  await chat.refresh();
  await chat.open("c1");
  expect(chat.state.turnRunning).toBeTruthy();
  expect(acc.thinkingNodes).toHaveLength(1);
  expect(thinkingText()).toContain("Executing tool...");
});

it("a re-show after a mode change preserves the last mode", async () => {
  // The placeholder's node is retained across hide/show, so the mode
  // is too: a turn that hid while executing (say, a terminal event
  // raced the batch) shows "Executing tool..." again when the next
  // turn_started re-shows it — until the engine's next phase event
  // says otherwise.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("turn_started", { chatId: "c1" });
  streamStub.emit("turn_status", { chatId: "c1", mode: "executing" });
  await flush();
  expect(thinkingText()).toContain("Executing tool...");
  // The turn ends (placeholder hidden, node retained); a new turn
  // starts before any phase event of its own lands.
  streamStub.emit("turn_completed", { chatId: "c1" });
  streamStub.emit("turn_started", { chatId: "c1" });
  await flush();
  expect(acc.thinkingNodes).toHaveLength(1);
  expect(thinkingText()).toContain("Executing tool...");
});

// -- turn_started placeholder delivery -------------------------------------

it("turn_started shows the placeholder for a remotely-started turn", async () => {
  // A turn the dispatcher spawned (a queued message drained after a
  // completion, a watch-resumed turn) has no local send path: the
  // turn_started event is the only delivery, so it must show the
  // placeholder — the terminal event hides it again.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  expect(acc.thinkingNodes).toHaveLength(0);
  streamStub.emit("turn_started", { chatId: "c1" });
  await flush();
  expect(acc.thinkingNodes).toHaveLength(1);
  expect(chat.state.turnRunning).toBeTruthy();
  streamStub.emit("turn_completed", { chatId: "c1" });
  await flush();
  expect(chat.state.turnRunning).toBeFalsy();
  expect(acc.thinkingNodes).toHaveLength(0);
});

it("turn_started for another chat does not show the placeholder", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("turn_started", { chatId: "c2" });
  await flush();
  expect(chat.state.turnRunning).toBeFalsy();
  expect(acc.thinkingNodes).toHaveLength(0);
});

});

run();

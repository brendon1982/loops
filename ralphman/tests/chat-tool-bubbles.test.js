"use strict";


// Tests for tool-call rendering: collapsed one-line bubbles,
// compaction markers on stripped tool results and user
// messages, compaction_recorded marking, role labels, and
// expand/collapse behavior including reconnect persistence
// (static/js/chat-messages.js tool-bubble path).

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, CHATS, chatsFixture, messageDivs } =
  require("./chat-test-helpers.js");

describe("Chat tool bubbles: collapse, compaction, expansion", () => {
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

it("renders tool-call messages as collapsed one-line bubbles", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200,
      messages: [
        { seq: 1, role: "user", content: "list files" },
        { seq: 2, role: "assistant", content: "",
          tool_calls: [
            { id: "call_1", function: {
              name: "run_command",
              arguments: JSON.stringify({ command: "ls -la" }),
            } },
          ] },
        { seq: 3, role: "tool", tool_call_id: "call_1",
          content: "total 0\n-rw-r--r-- 1 a a 0 Dec 8 10:00 f.txt" },
        { seq: 4, role: "assistant", content: "There is one file." },
      ],
    } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const messages = messageDivs();
  expect(messages).toHaveLength(4);
  // The assistant message with tool_calls is not an empty bubble: it
  // contains a collapsed one-line summary of the call.
  const callBubble = messages[1].find(
    (c) => c.tagName === "TOOL-BUBBLE");
  expect(callBubble).toBeTruthy();
  expect(callBubble.summary).toContain("run_command");
  expect(callBubble.summary).toContain("ls -la");
  // The full arguments payload is present but hidden until expanded.
  expect(callBubble.expanded).toBeFalsy();
  expect(callBubble.detail).toContain("ls -la");
  // The tool-result bubble shows a one-line summary, not the full text.
  const resultBubble = messages[2];
  expect(resultBubble.hasClass("chat-message-collapsible")).toBeTruthy();
  const resultElement = resultBubble.find(
    (c) => c.tagName === "TOOL-BUBBLE");
  expect(resultElement).toBeTruthy();
  expect(resultElement.summary).toContain("total 0");
  expect(resultElement.summary).toContain("2 lines");
  // The full result text is present but hidden until expanded.
  expect(resultElement.expanded).toBeFalsy();
  expect(resultElement.detail).toContain("f.txt");
  // The plain assistant reply is unchanged: full text, no collapsing.
  expect(messages[3].hasClass("chat-message-collapsible")).toBeFalsy();
  expect(messages[3].textContent).toContain("There is one file.");
});

it("renders the server-mapped tool icon in the chat path", async () => {
  // The boot catalog maps run_command; the chat bubble's one-line
  // summary must show the mapped icon, not the wrench fallback.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200,
      messages: [
        { seq: 1, role: "user", content: "list files" },
        { seq: 2, role: "assistant", content: "",
          tool_calls: [
            { id: "call_1", function: {
              name: "run_command",
              arguments: JSON.stringify({ command: "ls -la" }),
            } },
          ] },
      ],
    } },
  ]);
  ctx.setToolIconCatalog({ run_command: "\ud83d\udcbb" });
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const messages = messageDivs();
  const callBubble = messages[1].find(
    (c) => c.tagName === "TOOL-BUBBLE");
  expect(callBubble).toBeTruthy();
  expect(callBubble.summary).toContain("\ud83d\udcbb run_command");
  expect(callBubble.summary).toContain("ls -la");
});

it("renders a compacted marker on a compacted tool result bubble", async () => {
  // A tool result stripped from the API view (carrying the
  // ``compacted`` flag from get_chat) stays in the transcript with a
  // one-line marker; unflagged tool results carry no marker.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200,
      messages: [
        { seq: 1, role: "user", content: "list files" },
        { seq: 2, role: "tool", tool_call_id: "call_1",
          content: "total 0", compacted: true },
        { seq: 3, role: "tool", tool_call_id: "call_2",
          content: "# Goal" },
      ],
    } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const messages = messageDivs();
  expect(messages).toHaveLength(3);
  // The compacted bubble carries the marker class and the label.
  const compacted = messages[1];
  expect(compacted.hasClass("chat-message-compacted")).toBeTruthy();
  const marker = compacted.find(
    (c) => c.hasClass("chat-message-compacted-marker"));
  expect(marker).toBeTruthy();
  expect(marker.textContent).toBe("compacted");
  // The unflagged tool result carries no marker.
  const plain = messages[2];
  expect(plain.hasClass("chat-message-compacted")).toBeFalsy();
  expect(plain.find(
    (c) => c.hasClass("chat-message-compacted-marker"))).toBeFalsy();
});

it("renders a compacted marker on a user message whose images were stripped", async () => {
  // The image strip rule: a user message whose image parts were
  // stripped from the API view (carrying the server's authoritative
  // ``compacted`` flag from get_chat) gets the same compacted
  // treatment as a stripped tool result; unflagged user messages
  // carry no marker.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200,
      messages: [
        { seq: 1, role: "user", content: "first look", compacted: true },
        { seq: 2, role: "assistant", content: "ok" },
        { seq: 3, role: "user", content: "second look" },
      ],
    } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const messages = messageDivs();
  expect(messages).toHaveLength(3);
  // The stripped user message carries the marker class and label.
  const stripped = messages[0];
  expect(stripped.hasClass("chat-message-compacted")).toBeTruthy();
  const marker = stripped.find(
    (c) => c.hasClass("chat-message-compacted-marker"));
  expect(marker).toBeTruthy();
  expect(marker.textContent).toBe("compacted");
  // The unflagged user message carries no marker.
  const plain = messages[2];
  expect(plain.hasClass("chat-message-compacted")).toBeFalsy();
  expect(plain.find(
    (c) => c.hasClass("chat-message-compacted-marker"))).toBeFalsy();
});

it("marks compacted tool results in place on compaction_recorded", async () => {
  // The compaction_recorded event flags the matching
  // tool-result bubbles in place (no full re-render) and updates the
  // retained transcript, so a later full render stays consistent.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200,
      messages: [
        { seq: 1, role: "user", content: "list files" },
        { seq: 2, role: "tool", tool_call_id: "call_1",
          content: "total 0" },
        { seq: 3, role: "tool", tool_call_id: "call_2",
          content: "# Goal" },
      ],
    } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const messages = messageDivs();
  expect(messages).toHaveLength(3);
  expect(messages[1].hasClass("chat-message-compacted")).toBeFalsy();
  // The event arrives: the marker lands on the right bubble only.
  streamStub.emit("compaction_recorded", {
    chatId: "c1", toolCallIds: ["call_1"],
  });
  const marked = messages[1];
  expect(marked.hasClass("chat-message-compacted")).toBeTruthy();
  const markers = Array.from(marked.children).filter(
    (c) => c.hasClass("chat-message-compacted-marker"));
  expect(markers).toHaveLength(1);
  expect(markers[0].textContent).toBe("compacted");
  // The unflagged bubble is untouched.
  expect(messages[2].hasClass("chat-message-compacted")).toBeFalsy();
  // The local cache is updated: a later full re-render (reconnect /
  // reconcile / chat open) renders the marker consistently.
  const cached = chat.state.allMessages.find(
    (m) => m.tool_call_id === "call_1");
  expect(cached.compacted).toBe(true);
  // Idempotent: a repeated delivery adds no second marker.
  streamStub.emit("compaction_recorded", {
    chatId: "c1", toolCallIds: ["call_1"],
  });
  const again = Array.from(marked.children).filter(
    (c) => c.hasClass("chat-message-compacted-marker"));
  expect(again).toHaveLength(1);
  // Events for other chats are ignored.
  streamStub.emit("compaction_recorded", {
    chatId: "c2", toolCallIds: ["call_2"],
  });
  expect(messages[2].hasClass("chat-message-compacted")).toBeFalsy();
});

it("ignores compaction_recorded while no chat is selected", async () => {
  // Edge case: the event arrives before any chat is opened
  // (state.selected is null). The guard must return cleanly — no
  // crash — and the cache must stay untouched.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
  ]);
  await chat.refresh();
  expect(chat.state.selected).toBeFalsy();
  streamStub.emit("compaction_recorded", {
    chatId: "c1", toolCallIds: ["call_1"],
  });
  expect(chat.state.allMessages).toHaveLength(0);
});

it("ignores compaction_recorded for a chat that is not selected", async () => {
  // Edge case: c1 is open, but the event names c2. The guard
  // filters by chatId only; the open chat's cache stays untouched.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200,
      messages: [
        { seq: 1, role: "tool", tool_call_id: "call_1",
          content: "total 0" },
      ],
    } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  expect(chat.state.selected).toBe("c1");
  streamStub.emit("compaction_recorded", {
    chatId: "c2", toolCallIds: ["call_1"],
  });
  const cached = chat.state.allMessages.find(
    (m) => m.tool_call_id === "call_1");
  expect(cached.compacted).toBeUndefined();
  expect(messageDivs()[0].hasClass("chat-message-compacted")).toBeFalsy();
});

it("renders a compacted marker on an assistant bubble whose calls were all dropped", async () => {
  // Strip mode: the assistant message whose ``tool_calls`` entries
  // were ALL edited out of the API view arrives with the server's
  // authoritative ``compacted`` flag (the surviving text stays —
  // the view keeps a content-only form) and carries the same marker
  // treatment as a stripped tool result. An unflagged assistant
  // carrying calls renders no marker.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200,
      messages: [
        { seq: 1, role: "user", content: "list files" },
        { seq: 2, role: "assistant", content: "checking now",
          tool_calls: [
            { id: "call_1", function: {
              name: "run_command",
              arguments: JSON.stringify({ command: "ls -la" }),
            } },
          ], compacted: true },
        { seq: 3, role: "assistant", content: "all done",
          tool_calls: [
            { id: "call_2", function: {
              name: "run_command",
              arguments: JSON.stringify({ command: "ls" }),
            } },
          ] },
      ],
    } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const messages = messageDivs();
  expect(messages).toHaveLength(3);
  // The fully-dropped assistant's wrapper carries the marker class
  // and the label, ONCE.
  const dropped = messages[1];
  expect(dropped.hasClass("chat-message-compacted")).toBeTruthy();
  const markers = Array.from(dropped.children).filter(
    (c) => c.hasClass("chat-message-compacted-marker"));
  expect(markers).toHaveLength(1);
  expect(markers[0].textContent).toBe("compacted");
  // Its tool-call summary bubble still renders (the transcript stays
  // whole — the marker only says the view stripped the entries).
  const callBubble = dropped.find((c) => c.tagName === "TOOL-BUBBLE");
  expect(callBubble).toBeTruthy();
  expect(callBubble.summary).toContain("run_command");
  // The unflagged assistant bubble carries no marker.
  const plain = messages[2];
  expect(plain.hasClass("chat-message-compacted")).toBeFalsy();
  expect(plain.find(
    (c) => c.hasClass("chat-message-compacted-marker"))).toBeFalsy();
});

it("marks the full dropped set on compaction_recorded with a dropped-seq payload", async () => {
  // The strip-mode live payload: the recorded tool-result ids plus
  // the additive dropped-set keys. The event must mark the SAME rows
  // the next refetch flags — the fully-dropped assistant bubble AND
  // the stripped tool result — in place, update the retained
  // transcript, and stay idempotent on repeat.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200,
      messages: [
        { seq: 1, role: "user", content: "list files" },
        { seq: 2, role: "assistant", content: "",
          tool_calls: [
            { id: "call_1", function: {
              name: "run_command",
              arguments: JSON.stringify({ command: "ls -la" }),
            } },
          ] },
        { seq: 3, role: "tool", tool_call_id: "call_1",
          content: "total 0" },
        { seq: 4, role: "assistant", content: "all done" },
      ],
    } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const messages = messageDivs();
  expect(messages).toHaveLength(4);
  // The event arrives: the assistant wrapper (seq 2) and the tool
  // row (seq 3) are both marked; the plain replies are untouched.
  streamStub.emit("compaction_recorded", {
    chatId: "c1", toolCallIds: ["call_1"],
    droppedSeqs: [2, 3],
    droppedToolCallIds: ["call_1", "call_1"],
    compactMode: "strip",
  });
  const assistant = messages[1];
  expect(assistant.hasClass("chat-message-compacted")).toBeTruthy();
  const aMarkers = Array.from(assistant.children).filter(
    (c) => c.hasClass("chat-message-compacted-marker"));
  expect(aMarkers).toHaveLength(1);
  expect(aMarkers[0].textContent).toBe("compacted");
  const toolRow = messages[2];
  expect(toolRow.hasClass("chat-message-compacted")).toBeTruthy();
  const tMarkers = Array.from(toolRow.children).filter(
    (c) => c.hasClass("chat-message-compacted-marker"));
  expect(tMarkers).toHaveLength(1);
  // The retained transcript is updated for both rows: a later full
  // re-render (reconnect / reconcile / chat open) stays consistent.
  const cachedAssistant = chat.state.allMessages.find(
    (m) => m.seq === 2);
  expect(cachedAssistant.compacted).toBe(true);
  const cachedTool = chat.state.allMessages.find(
    (m) => m.tool_call_id === "call_1");
  expect(cachedTool.compacted).toBe(true);
  // The untouched rows stay unflagged in the transcript too.
  expect(chat.state.allMessages[0].compacted).toBeUndefined();
  expect(chat.state.allMessages[3].compacted).toBeUndefined();
  // Idempotent: a repeated delivery adds no second marker.
  streamStub.emit("compaction_recorded", {
    chatId: "c1", toolCallIds: ["call_1"], droppedSeqs: [2, 3],
    droppedToolCallIds: ["call_1", "call_1"], compactMode: "strip",
  });
  expect(Array.from(assistant.children).filter(
    (c) => c.hasClass("chat-message-compacted-marker")))
    .toHaveLength(1);
  expect(Array.from(toolRow.children).filter(
    (c) => c.hasClass("chat-message-compacted-marker")))
    .toHaveLength(1);
  // Events for other chats are ignored.
  streamStub.emit("compaction_recorded", {
    chatId: "c2", toolCallIds: ["call_1"], droppedSeqs: [2, 3],
  });
  expect(messages[3].hasClass("chat-message-compacted")).toBeFalsy();
});

it("marks an assistant bubble that renders after a dropped-seq event", async () => {
  // Edge case: the compaction_recorded event arrives BEFORE the
  // message is appended (the message event is still in flight). The
  // dropped seq is remembered, and the assistant bubble renders
  // already marked when it is appended later.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200,
      messages: [
        { seq: 1, role: "user", content: "list files" },
      ],
    } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  expect(messageDivs()).toHaveLength(1);
  // The event lands first: no bubble to mark yet, but the seq is
  // remembered.
  streamStub.emit("compaction_recorded", {
    chatId: "c1", toolCallIds: ["call_1"], droppedSeqs: [2],
    droppedToolCallIds: ["call_1", "call_1"], compactMode: "strip",
  });
  // The assistant message arrives afterwards and renders already
  // marked (seq 2 is in the remembered dropped set).
  streamStub.emit("message", {
    chatId: "c1", seq: 2, role: "assistant", content: "",
    tool_calls: [
      { id: "call_1", function: {
        name: "run_command",
        arguments: JSON.stringify({ command: "ls -la" }),
      } },
    ],
  });
  const messages = messageDivs();
  expect(messages).toHaveLength(2);
  const bubble = messages[1];
  expect(bubble.hasClass("chat-message-compacted")).toBeTruthy();
  const markers = Array.from(bubble.children).filter(
    (c) => c.hasClass("chat-message-compacted-marker"));
  expect(markers).toHaveLength(1);
  expect(markers[0].textContent).toBe("compacted");
  // The retained transcript carries the flag too.
  const cached = chat.state.allMessages.find((m) => m.seq === 2);
  expect(cached.compacted).toBe(true);
});

it("marks a tool bubble that renders after compaction_recorded", async () => {
  // Edge case: the event arrives BEFORE the tool bubble is
  // rendered (the message is still in flight). The cache flag is set
  // now, and the bubble carries the marker when it is appended later.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200,
      messages: [
        { seq: 1, role: "user", content: "list files" },
      ],
    } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  expect(messageDivs()).toHaveLength(1);
  // The event lands first: no bubble to mark yet, but the retained
  // transcript must record the compaction.
  streamStub.emit("compaction_recorded", {
    chatId: "c1", toolCallIds: ["call_1"],
  });
  // The tool result arrives afterwards and renders already marked.
  streamStub.emit("message", {
    chatId: "c1", seq: 2, role: "tool", tool_call_id: "call_1",
    content: "total 0",
  });
  const messages = messageDivs();
  expect(messages).toHaveLength(2);
  const bubble = messages[1];
  expect(bubble.hasClass("chat-message-compacted")).toBeTruthy();
  const markers = Array.from(bubble.children).filter(
    (c) => c.hasClass("chat-message-compacted-marker"));
  expect(markers).toHaveLength(1);
  expect(markers[0].textContent).toBe("compacted");
});

function messageDivs() {
  return dom.getElementById("chat-messages").children;
}


});

run();

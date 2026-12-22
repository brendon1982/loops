"use strict";


// Tests for tool-call rendering: collapsed one-line bubbles and the
// server-mapped tool icon (static/js/chat-messages.js tool-bubble
// path). The compaction-marker tests (compacted flag on stripped
// tool results, user messages and fully-dropped assistant bubbles,
// plus the live compaction_recorded marking) live in
// chat-tool-bubbles-compaction.test.js (line-size split).

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, CHATS, chatsFixture } =
  require("./chat-test-helpers.js");


describe("Chat tool bubbles: collapse, expansion", () => {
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

function messageDivs() {
  return dom.getElementById("chat-messages").children;
}

});

run();

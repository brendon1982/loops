"use strict";


// Tests for tool-bubble role labels and per-chat expansion
// state: one role label per assistant message with multiple
// tool calls, click-to-expand/collapse, expansion surviving
// reconnects, and expansion state not leaking across chats
// (static/js/chat-messages.js tool-bubble path).

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, CHATS, chatsFixture, messageDivs } =
  require("./chat-test-helpers.js");

describe("Chat bubbles: role labels and expansion state", () => {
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

it("labels an assistant message with multiple tool calls only once", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200,
      messages: [
        { seq: 1, role: "assistant", content: "Checking two things.",
          tool_calls: [
            { id: "call_1", function: {
              name: "run_command",
              arguments: JSON.stringify({ command: "ls" }),
            } },
            { id: "call_2", function: {
              name: "read_file",
              arguments: JSON.stringify({ path: "GOAL.md" }),
            } },
          ] },
        { seq: 2, role: "tool", tool_call_id: "call_1", content: "f.txt" },
        { seq: 3, role: "tool", tool_call_id: "call_2", content: "# Goal" },
      ],
    } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const messages = messageDivs();
  expect(messages).toHaveLength(3);
  // The wrapper carries the "assistant" role label exactly once.
  // The label sits inside the role line, so search the
  // whole subtree rather than only the direct children.
  const wrapper = messages[0];
  const wrapperRoles = wrapper.findAll(
    (c) => c.hasClass("chat-message-role"));
  expect(wrapperRoles).toHaveLength(1);
  expect(wrapperRoles[0].textContent).toBe("assistant");
  // The inner tool-call bubbles carry no "tool call" label at all, so
  // the label is not repeated once per call.
  const callBubbles = Array.from(wrapper.children).filter(
    (c) => c.hasClass("chat-message-collapsible"));
  expect(callBubbles).toHaveLength(2);
  for (const bubble of callBubbles) {
    const roles = Array.from(bubble.children).filter(
      (c) => c.hasClass("chat-message-role"));
    expect(roles).toHaveLength(0);
  }
  // Standalone tool-result bubbles still show their "tool result" label.
  for (const result of [messages[1], messages[2]]) {
    const roles = result.findAll(
      (c) => c.hasClass("chat-message-role"));
    expect(roles).toHaveLength(1);
    expect(roles[0].textContent).toBe("tool result");
  }
});

it("expands and collapses a tool bubble on click", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200,
      messages: [
        { seq: 1, role: "assistant", content: "",
          tool_calls: [
            { id: "call_1", function: {
              name: "read_file",
              arguments: JSON.stringify({ path: "GOAL.md" }),
            } },
          ] },
        { seq: 2, role: "tool", tool_call_id: "call_1",
          content: "# Goal\nsecond line" },
      ],
    } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const messages = messageDivs();
  const callBubble = messages[0].find(
    (c) => c.tagName === "TOOL-BUBBLE");
  const resultBubble = messages[1].find(
    (c) => c.tagName === "TOOL-BUBBLE");
  // The call summary hints at the path argument.
  expect(callBubble.summary).toContain("read_file");
  expect(callBubble.summary).toContain("GOAL.md");
  // Clicking the summary toggles the hidden detail payload.
  const summary = callBubble.shadowRoot.querySelector("button");
  expect(callBubble.expanded).toBeFalsy();
  summary.click();
  expect(callBubble.expanded).toBeTruthy();
  summary.click();
  expect(callBubble.expanded).toBeFalsy();
  // Clicking the bubble itself (not the summary) also toggles.
  resultBubble.click();
  expect(resultBubble.expanded).toBeTruthy();
  resultBubble.click();
  expect(resultBubble.expanded).toBeFalsy();
});

it("renders tool bubbles arriving as live stream events", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    { method: "POST", url: /\/api\/chats\/c1\/messages$/,
      status: 202, body: { ok: true } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("message", { chatId: "c1", seq: 3, role: "assistant",
    content: "",
    tool_calls: [{ id: "call_9", function: {
      name: "run_command",
      arguments: JSON.stringify({ command: "echo hi" }),
    } }] });
  streamStub.emit("message", { chatId: "c1", seq: 4, role: "tool",
    tool_call_id: "call_9", content: "hi" });
  const messages = messageDivs();
  expect(messages).toHaveLength(4);
  const callBubble = messages[2].find(
    (c) => c.tagName === "TOOL-BUBBLE");
  expect(callBubble.summary).toContain("echo hi");
  expect(messages[3].hasClass("chat-message-collapsible")).toBeTruthy();
  const resultBubble = messages[3].find(
    (c) => c.tagName === "TOOL-BUBBLE");
  expect(resultBubble.summary).toContain("\u2713 hi");
  // A replayed seq is deduped, not appended twice.
  streamStub.emit("message", { chatId: "c1", seq: 4, role: "tool",
    tool_call_id: "call_9", content: "hi" });
  expect(messageDivs()).toHaveLength(4);
});

it("keeps expanded tool bubbles expanded across a reconnect re-render", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200,
      messages: [
        { seq: 1, role: "assistant", content: "",
          tool_calls: [
            { id: "call_1", function: {
              name: "run_command",
              arguments: JSON.stringify({ command: "ls" }),
            } },
          ] },
        { seq: 2, role: "tool", tool_call_id: "call_1", content: "f.txt" },
      ],
    } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // The user expands the tool-call bubble and the tool-result bubble.
  const messages = messageDivs();
  messages[0].find((c) => c.tagName === "TOOL-BUBBLE").click();
  messages[1].find((c) => c.tagName === "TOOL-BUBBLE").click();
  expect(messages[0].find(
    (c) => c.tagName === "TOOL-BUBBLE").expanded).toBeTruthy();
  expect(messages[1].find(
    (c) => c.tagName === "TOOL-BUBBLE").expanded).toBeTruthy();
  // The SSE connection drops and reconnects: the stream refetches the
  // chat and dispatches "reconnect", triggering a full re-render.
  streamStub.emit("reconnect", {
    chatId: "c1",
    turnRunning: false,
    messages: [
      { seq: 1, role: "assistant", content: "",
        tool_calls: [
          { id: "call_1", function: {
            name: "run_command",
            arguments: JSON.stringify({ command: "ls" }),
          } },
        ] },
      { seq: 2, role: "tool", tool_call_id: "call_1", content: "f.txt" },
    ],
  });
  await flush();
  // The re-rendered bubbles the user had expanded stay expanded.
  const rerendered = messageDivs();
  expect(rerendered).toHaveLength(2);
  expect(rerendered[0].find(
    (c) => c.tagName === "TOOL-BUBBLE").expanded).toBeTruthy();
  expect(rerendered[1].find(
    (c) => c.tagName === "TOOL-BUBBLE").expanded).toBeTruthy();
  // aria-expanded reflects the restored state.
  expect(rerendered[0].find(
    (c) => c.tagName === "TOOL-BUBBLE")
    .shadowRoot.querySelector("button").getAttribute("aria-expanded"))
    .toBe("true");
});

it("collapsing an expanded bubble is remembered across a reconnect", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200,
      messages: [
        { seq: 1, role: "tool", tool_call_id: "call_1", content: "f.txt" },
      ],
    } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const bubble = messageDivs()[0].find(
    (c) => c.tagName === "TOOL-BUBBLE");
  bubble.click(); // expand
  bubble.click(); // collapse again
  streamStub.emit("reconnect", {
    chatId: "c1",
    turnRunning: false,
    messages: [
      { seq: 1, role: "tool", tool_call_id: "call_1", content: "f.txt" },
    ],
  });
  await flush();
  expect(messageDivs()[0].find(
    (c) => c.tagName === "TOOL-BUBBLE").expanded).toBeFalsy();
});

it("a freshly opened chat starts with all tool bubbles collapsed", async () => {
  const toolMessages = [
    { seq: 1, role: "assistant", content: "",
      tool_calls: [
        { id: "call_1", function: {
          name: "run_command",
          arguments: JSON.stringify({ command: "ls" }),
        } },
      ] },
    { seq: 2, role: "tool", tool_call_id: "call_1", content: "f.txt" },
  ];
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: {
      id: "c1", title: "First", created: 100, updated: 200,
      messages: toolMessages,
    } },
    { method: "GET", url: "/api/chats/c2", body: {
      id: "c2", title: "Second", created: 300, updated: 400,
      messages: toolMessages,
    } },
  ]);
  await chat.refresh();
  // Open c1 and expand its bubbles.
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  messageDivs()[0].find(
    (c) => c.tagName === "TOOL-BUBBLE").click();
  messageDivs()[1].find(
    (c) => c.tagName === "TOOL-BUBBLE").click();
  expect(messageDivs()[0].find(
    (c) => c.tagName === "TOOL-BUBBLE").expanded).toBeTruthy();
  // Switch to another chat: expansion state must not leak, so its
  // bubbles render collapsed even though the seqs match.
  dom.getElementById("chat-list").children[1].children[0].click();
  await flush();
  expect(chat.state.selected).toBe("c2");
  const messages = messageDivs();
  expect(messages).toHaveLength(2);
  expect(messages[0].find(
    (c) => c.tagName === "TOOL-BUBBLE").expanded).toBeFalsy();
  expect(messages[1].find(
    (c) => c.tagName === "TOOL-BUBBLE").expanded).toBeFalsy();
});

function messageDivs() {
  return dom.getElementById("chat-messages").children;
}


});

run();

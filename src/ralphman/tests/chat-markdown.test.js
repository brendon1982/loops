"use strict";


// Tests for Markdown rendering in assistant message bodies:
// headings/bold/code/links, sanitization, streaming, plain
// user text, and the tool-result / tool-call rendering paths
// (static/js/chat-messages.js Markdown wiring).

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, CHATS, chatsFixture, messageDivs } =
  require("./chat-test-helpers.js");

describe("Chat markdown: assistant bodies, sanitization, streaming", () => {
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

it("renders assistant Markdown: headings, bold, fenced code, links", async () => {
  await setup();
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("message", { chatId: "c1", seq: 3, role: "assistant",
    content: "# Title\n\n**bold** text\n\n```js\nconst x = 1;\n```\n\n"
      + "- one\n- two\n\n[link](https://example.com)" });
  const body = bodyOf(messageDivs()[2]);
  // The body is the Markdown variant, not the plain-text <pre>.
  expect(body.hasClass("chat-message-markdown")).toBeTruthy();
  expect(body.tagName).toBe("DIV");
  // Heading, bold, fenced code block, list items and link all render.
  expect(body.find((n) => n.tagName === "H1")).toBeTruthy();
  expect(body.find((n) => n.tagName === "STRONG")).toBeTruthy();
  const pre = body.find((n) => n.tagName === "PRE");
  expect(pre).toBeTruthy();
  expect(pre.find((n) => n.tagName === "CODE")).toBeTruthy();
  expect(body.findAll((n) => n.tagName === "LI")).toHaveLength(2);
  const link = body.find((n) => n.tagName === "A");
  expect(link).toBeTruthy();
  expect(link.getAttribute("href")).toBe("https://example.com");
});

it("sanitizes assistant Markdown end-to-end: no script, no handlers", async () => {
  await setup();
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("message", { chatId: "c1", seq: 3, role: "assistant",
    content: "<script>alert(1)</script>\n\n<img src=x onerror=alert(1)>" });
  const body = bodyOf(messageDivs()[2]);
  // DOMPurify strips the script element and the onerror handler.
  expect(body.find((n) => n.tagName === "SCRIPT")).toBeNull();
  expect(body.findAll((n) => n.getAttribute("onerror") !== null)).toHaveLength(0);
  // The raw markup never reaches the DOM as text either.
  expect(body.textContent).not.toContain("alert(1)");
});

it("streaming: partial Markdown does not throw, final message renders fully", async () => {
  await setup();
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // The server emits one event per stored message (no token deltas),
  // so "streaming" means successive full-message events. A partial
  // Markdown message (unclosed fence, no closing emphasis) must not
  // throw and must stay readable; the stream stub swallows handler
  // exceptions, so assert the rendered state directly.
  streamStub.emit("message", { chatId: "c1", seq: 3, role: "assistant",
    content: "# Head\n\n```js\nconst x = " });
  const partial = bodyOf(messageDivs()[2]);
  expect(partial.hasClass("chat-message-markdown")).toBeTruthy();
  // The partial fence still renders as a code block, no crash.
  expect(partial.find((n) => n.tagName === "H1")).toBeTruthy();
  expect(partial.find((n) => n.tagName === "PRE")).toBeTruthy();
  // The final, complete message arrives as its own event and renders
  // fully as Markdown.
  streamStub.emit("message", { chatId: "c1", seq: 4, role: "assistant",
    content: "# Head\n\n```js\nconst x = 1;\n```\n\n**done**" });
  // A replayed seq is deduped: no duplicate message divs.
  streamStub.emit("message", { chatId: "c1", seq: 4, role: "assistant",
    content: "# Head\n\n```js\nconst x = 1;\n```\n\n**done**" });
  const messages = messageDivs();
  expect(messages).toHaveLength(4);
  const body = bodyOf(messages[3]);
  expect(body.hasClass("chat-message-markdown")).toBeTruthy();
  // The final state is fully rendered Markdown.
  expect(body.find((n) => n.tagName === "H1")).toBeTruthy();
  expect(body.find((n) => n.tagName === "STRONG")).toBeTruthy();
  expect(body.find((n) => n.tagName === "PRE")).toBeTruthy();
});

it("user messages stay plain text, not Markdown", async () => {
  await setup();
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("message", { chatId: "c1", seq: 3, role: "user",
    content: "# not a heading **not bold**" });
  const body = bodyOf(messageDivs()[2]);
  // The plain-text <pre> path: no Markdown class, no parsed nodes.
  expect(body.tagName).toBe("PRE");
  expect(body.hasClass("chat-message-markdown")).toBeFalsy();
  expect(body.find((n) => n.tagName === "H1")).toBeNull();
  expect(body.find((n) => n.tagName === "STRONG")).toBeNull();
  // The raw text is preserved verbatim.
  expect(body.textContent).toBe("# not a heading **not bold**");
});

it("tool results and tool-call prose keep their rendering paths", async () => {
  await setup();
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // A tool result: collapsible bubble, no Markdown body.
  streamStub.emit("message", { chatId: "c1", seq: 3, role: "tool",
    content: "# raw **text**" });
  const toolDiv = messageDivs()[2];
  expect(toolDiv.hasClass("chat-message-markdown")).toBeFalsy();
  expect(toolDiv.find((n) => n.hasClass("chat-message-markdown"))).toBeNull();
  // An assistant message carrying tool calls: the prose body above
  // the collapsed summaries is Markdown-rendered.
  streamStub.emit("message", { chatId: "c1", seq: 4, role: "assistant",
    content: "**checking**", tool_calls: [
      { id: "call_1", type: "function",
        function: { name: "read_file", arguments: '{"path": "a.txt"}' } }] });
  const callDiv = messageDivs()[3];
  const body = bodyOf(callDiv);
  expect(body.hasClass("chat-message-markdown")).toBeTruthy();
  expect(body.find((n) => n.tagName === "STRONG")).toBeTruthy();
});

function messageDivs() {
  return dom.getElementById("chat-messages").children;
}


// -- Markdown rendering in assistant bodies (goal MD-B) ------------------
//
// Assistant message bodies go through renderMarkdown() (markdown.js:
// marked parse -> DOMPurify sanitize) and are assigned via innerHTML —
// the only sanctioned path from message content to innerHTML. User
// messages stay plain text; tool results/calls and the compacted
// marker keep their plain-text rendering.

function bodyOf(messageDiv) {
  return messageDiv.find((n) => n.hasClass("chat-message-body"));
}


});

run();

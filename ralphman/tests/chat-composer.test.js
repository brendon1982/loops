"use strict";


// Tests for the chat composer's send path and the panel
// visibility contract: send posts the message, the send-failure
// path surfaces the server error, sending with no chat selected
// does nothing, and the panels hide via the hidden attribute
// (static/js/chat.js).

const { describe, it, expect, flush, run } =
  require("./harness.js");
const fs = require("fs");
const path = require("path");
const { CHAT_C1, CHATS, chatsFixture, messageDivs } =
  require("./chat-test-helpers.js");

describe("Chat composer: send / error / hidden contract", () => {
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

it("sending a message posts it and shows the turn-running UI", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    { method: "POST", url: /\/api\/chats\/c1\/messages$/,
      status: 202, body: { ok: true } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  dom.getElementById("chat-input").value = "how are you";
  dom.getElementById("btn-send-chat").click();
  await flush();
  await flush();
  // The POST was issued and the input cleared; the response no longer
  // carries the full chat, so nothing new is rendered yet.
  const posts = fetchMock.calls.filter((c) => c.method === "POST"
    && /\/api\/chats\/c1\/messages$/.test(c.url));
  expect(posts).toHaveLength(1);
  expect(dom.getElementById("chat-input").value).toBe("");
  // The transcript holds the two fixture messages; the thinking
  // placeholder is a third (non-message) node in the thread.
  expect(messageDivs()).toHaveLength(3);
  // Turn-running UI: Stop visible, Send disabled, and the thinking
  // placeholder inside the thread (not a line below the composer).
  expect(dom.getElementById("btn-stop-chat").hidden).toBeFalsy();
  expect(dom.getElementById("btn-send-chat").disabled).toBeTruthy();
  const thinking = acc.thinkingNodes;
  expect(thinking).toHaveLength(1);
  expect(thinking[0].textContent).toContain("Thinking...");
  // The retired status line no longer exists at all.
  expect(dom.getElementById("chat-message")).toBeFalsy();
});

it("surfaces the server's error message when the send POST fails", async () => {
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    { method: "POST", url: /\/api\/chats\/c1\/messages$/,
      status: 400, body: { error: "image too large: 12 MB exceeds the 10 MB limit" } },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  dom.getElementById("chat-input").value = "see attached";
  dom.getElementById("btn-send-chat").click();
  await flush();
  await flush();
  // The server's message is shown verbatim in an error-severity toast
  // (the retired #chat-message line is gone with its dismiss button;
  // the toast's own close button is the dismissal affordance).
  expect(acc.toastTexts).toEqual(["image too large: 12 MB exceeds the 10 MB limit"]);
  const card = acc.toastCards[0];
  expect(card.hasClass("toast")).toBeTruthy();
  expect(card.hasClass("error")).toBeTruthy();
  // The input is not cleared: the message was not sent.
  expect(dom.getElementById("chat-input").value).toBe("see attached");
  // Dismissing the toast removes the card from the stack.
  card.querySelector(".toast-close").click();
  expect(acc.toastCards).toHaveLength(0);
});

it("sending with no chat selected does nothing", async () => {
  await setup();
  await chat.refresh();
  dom.getElementById("chat-input").value = "hello?";
  dom.getElementById("btn-send-chat").click();
  await flush();
  expect(messageDivs()).toHaveLength(0);
});

it("hides the chat panels via the hidden attribute, not a CSS class", () => {
  // Regression test for the bug where `.chat-empty { display: flex; }` /
  // `.chat-thread { display: flex; }` in chat.css (loaded after
  // base.css) overrode the generic `.hidden { display: none; }` class
  // rule, so the empty state and the open thread were both visible at
  // once. The fix is to use the native `hidden` attribute instead of a
  // class: the browser default for `[hidden]` is `display: none`, and
  // no stylesheet rule can accidentally override it via load order.
  const cssDir = path.join(__dirname, "..", "static", "css");
  const files = fs.readdirSync(cssDir).filter((f) => f.endsWith(".css"));

  // No stylesheet may define a `.hidden` class rule any more.
  for (const file of files) {
    const css = fs.readFileSync(path.join(cssDir, file), "utf-8")
      .replace(/\/\*[\s\S]*?\*\//g, "");
    const re = /([^{}]+)\{([^{}]*)\}/g;
    let m;
    while ((m = re.exec(css)) !== null) {
      const selectors = m[1].split(",").map((s) => s.trim());
      for (const sel of selectors) {
        expect(/\.hidden\b/.test(sel)).toBe(false);
      }
    }
  }

  // The panels still have their plain display rules (the hidden state
  // comes from the attribute, not from CSS).
  const chatCss = fs.readFileSync(
    path.join(cssDir, "chat.css"), "utf-8");
  for (const panel of [".chat-empty", ".chat-thread"]) {
    expect(chatCss).toContain(panel);
  }
});

function messageDivs() {
  return dom.getElementById("chat-messages").children;
}


});

run();

"use strict";

// Tests for the chat view module (static/js/chat.js): chat list with
// delete, new chat, opening a chat loads its messages oldest-to-newest,
// and sending a message.

const { describe, it, expect, buildDom, installFetch, run, flush } = require("./harness.js");
const { loadClientModules } = require("./load.js");
const fs = require("fs");
const path = require("path");

const INDEX_HTML = fs.readFileSync(
  path.join(__dirname, "..", "static", "index.html"), "utf-8");

const CHATS = [
  { id: "c1", title: "First", created: 100, updated: 200 },
  { id: "c2", title: "Second", created: 300, updated: 400 },
];

const CHAT_C1 = {
  id: "c1", title: "First", created: 100, updated: 200,
  messages: [
    { seq: 1, role: "user", content: "hello" },
    { seq: 2, role: "assistant", content: "hi there" },
  ],
};

describe("Chat view", () => {
  let dom, ctx, chat, confirmModule, fetchMock;

  function setup(routes) {
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
    fetchMock = installFetch(routes || [
      { method: "GET", url: "/api/chats", body: { chats: CHATS } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    ]);
    const el = {
      chatList: dom.getElementById("chat-list"),
      chatEmpty: dom.getElementById("chat-empty"),
      chatThread: dom.getElementById("chat-thread"),
      chatTitle: dom.getElementById("chat-title"),
      chatMessages: dom.getElementById("chat-messages"),
      chatInput: dom.getElementById("chat-input"),
      chatMessage: dom.getElementById("chat-message"),
      confirmOverlay: dom.getElementById("confirm-overlay"),
      confirmMessage: dom.getElementById("confirm-message"),
      confirmOk: dom.getElementById("confirm-ok"),
      confirmCancel: dom.getElementById("confirm-cancel"),
    };
    confirmModule = ctx.createConfirmModule({ el });
    confirmModule.wire();
    chat = ctx.createChatModule({ api: ctx.api, el, confirm: confirmModule.ask });
    chat.wire();
  }

  function messageDivs() {
    return dom.getElementById("chat-messages").children;
  }

  it("renders the chat catalogue in the list", async () => {
    setup();
    await chat.refresh();
    const items = dom.getElementById("chat-list").children;
    expect(items).toHaveLength(2);
    expect(items[0].textContent).toContain("First");
    expect(items[1].textContent).toContain("Second");
  });

  it("shows an empty-state message when there are no chats", async () => {
    setup([{ method: "GET", url: "/api/chats", body: { chats: [] } }]);
    await chat.refresh();
    expect(dom.getElementById("chat-list").textContent)
      .toContain("No chats yet");
  });

  it("shows a centered 'Select a chat' message when no chat is open", async () => {
    setup();
    await chat.refresh();
    const empty = dom.getElementById("chat-empty");
    const thread = dom.getElementById("chat-thread");
    expect(empty.hidden).toBeFalsy();
    expect(empty.textContent).toContain("Select a chat");
    expect(thread.hidden).toBeTruthy();
  });

  it("hides the empty state and shows the thread when a chat is opened", async () => {
    setup();
    await chat.refresh();
    dom.getElementById("chat-list").children[0].click();
    await flush();
    expect(dom.getElementById("chat-empty").hidden).toBeTruthy();
    expect(dom.getElementById("chat-thread").hidden).toBeFalsy();
  });

  it("returns to the empty state when the open chat is deleted", async () => {
    setup([
      { method: "GET", url: "/api/chats", body: { chats: CHATS } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "DELETE", url: /\/api\/chats\/c1$/, body: { ok: true } },
      { method: "GET", url: "/api/chats", body: { chats: [CHATS[1]] } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].click();
    await flush();
    dom.getElementById("btn-delete-chat").click();
    await flush();
    // The in-app confirmation dialogue is shown, not a browser confirm().
    expect(dom.getElementById("confirm-overlay").hidden).toBeFalsy();
    dom.getElementById("confirm-ok").click();
    await flush();
    await flush();
    // Correct behavior: the empty state is visible again and the thread
    // is hidden. (The old buggy setPanelVisible produced the opposite.)
    expect(dom.getElementById("chat-empty").hidden).toBeFalsy();
    expect(dom.getElementById("chat-thread").hidden).toBeTruthy();
  });

  it("clears stale thread content when the open chat is deleted", async () => {
    setup([
      { method: "GET", url: "/api/chats", body: { chats: CHATS } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "DELETE", url: /\/api\/chats\/c1$/, body: { ok: true } },
      { method: "GET", url: "/api/chats", body: { chats: [CHATS[1]] } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].click();
    await flush();
    // The deleted chat's content is rendered before deletion.
    expect(messageDivs()).toHaveLength(2);
    expect(dom.getElementById("chat-title").textContent).toBe("First");
    dom.getElementById("btn-delete-chat").click();
    await flush();
    dom.getElementById("confirm-ok").click();
    await flush();
    await flush();
    // No ghost of the deleted chat: messages, title and message line
    // are all cleared.
    expect(messageDivs()).toHaveLength(0);
    expect(dom.getElementById("chat-title").textContent).toBe("Chat");
    expect(dom.getElementById("chat-message").textContent).toBe("");
  });

  it("refresh() re-syncs the panels with state.selected", async () => {
    // The selected chat vanishes from the list (deleted elsewhere), so a
    // refresh must drop the selection and show the empty state again.
    let listCalls = 0;
    setup([
      { method: "GET", url: "/api/chats", body: () => {
        listCalls++;
        return { chats: listCalls === 1 ? CHATS : [CHATS[1]] };
      } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].click();
    await flush();
    expect(dom.getElementById("chat-thread").hidden).toBeFalsy();
    // The chat is gone from the catalogue; refresh must reconcile.
    await chat.refresh();
    expect(chat.state.selected).toBe(null);
    expect(dom.getElementById("chat-empty").hidden).toBeFalsy();
    expect(dom.getElementById("chat-thread").hidden).toBeTruthy();
    expect(messageDivs()).toHaveLength(0);
  });

  it("cancelling the delete dialogue keeps the chat", async () => {
    setup([
      { method: "GET", url: "/api/chats", body: { chats: CHATS } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "DELETE", url: /\/api\/chats\/c1$/, body: { ok: true } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].click();
    await flush();
    dom.getElementById("btn-delete-chat").click();
    await flush();
    // The dialogue is visible and names the chat being deleted.
    expect(dom.getElementById("confirm-overlay").hidden).toBeFalsy();
    expect(dom.getElementById("confirm-message").textContent)
      .toContain("First");
    dom.getElementById("confirm-cancel").click();
    await flush();
    // No delete request was issued and the chat is still open.
    const deletes = fetchMock.calls.filter((c) => c.method === "DELETE");
    expect(deletes).toHaveLength(0);
    expect(chat.state.selected).toBe("c1");
    expect(dom.getElementById("chat-thread").hidden).toBeFalsy();
  });

  it("has a New Chat button that creates and opens a chat", async () => {
    setup([
      { method: "GET", url: "/api/chats", body: { chats: CHATS } },
      { method: "POST", url: "/api/chats",
        status: 201, body: { id: "c3", title: "New Chat" } },
      { method: "GET", url: "/api/chats/c3",
        body: { id: "c3", title: "New Chat", messages: [] } },
    ]);
    dom.getElementById("btn-new-chat").click();
    await flush();
    await flush();
    expect(chat.state.selected).toBe("c3");
    expect(dom.getElementById("chat-title").textContent).toBe("New Chat");
  });

  it("selecting a chat loads its messages oldest-to-newest", async () => {
    setup();
    await chat.refresh();
    const firstItem = dom.getElementById("chat-list").children[0];
    firstItem.click();
    await flush();
    expect(chat.state.selected).toBe("c1");
    const messages = messageDivs();
    expect(messages).toHaveLength(2);
    // Oldest first: the first message in the scroll area is the oldest.
    expect(messages[0].textContent).toContain("hello");
    expect(messages[1].textContent).toContain("hi there");
    expect(messages[0].textContent).toContain("user");
    expect(messages[1].textContent).toContain("assistant");
    // The scroll area is pinned to the bottom (newest visible).
    expect(dom.getElementById("chat-messages").scrollTop)
      .toBe(dom.getElementById("chat-messages").scrollHeight);
  });

  it("deleting a chat from the list removes it", async () => {
    // The fake fetch matches routes in order, so the list route returns
    // the post-delete catalogue after the first call.
    let listCalls = 0;
    setup([
      { method: "GET", url: "/api/chats", body: () => {
        listCalls++;
        return { chats: listCalls === 1 ? CHATS : [CHATS[1]] };
      } },
      { method: "DELETE", url: /\/api\/chats\/c1$/, body: { ok: true } },
    ]);
    await chat.refresh();
    const firstItem = dom.getElementById("chat-list").children[0];
    const deleteButton = firstItem.children.find(
      (c) => c.tagName === "BUTTON");
    expect(deleteButton).toBeTruthy();
    deleteButton.click();
    await flush();
    dom.getElementById("confirm-ok").click();
    await flush();
    await flush();
    expect(chat.state.chats).toHaveLength(1);
    expect(chat.state.chats[0].id).toBe("c2");
  });

  it("deleting the open chat clears the chat panel", async () => {
    setup([
      { method: "GET", url: "/api/chats", body: { chats: CHATS } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "DELETE", url: /\/api\/chats\/c1$/, body: { ok: true } },
      { method: "GET", url: "/api/chats", body: { chats: [CHATS[1]] } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].click();
    await flush();
    dom.getElementById("btn-delete-chat").click();
    await flush();
    dom.getElementById("confirm-ok").click();
    await flush();
    await flush();
    expect(chat.state.selected).toBe(null);
    expect(messageDivs()).toHaveLength(0);
  });

  it("sending a message posts it and re-renders the chat", async () => {
    setup([
      { method: "GET", url: "/api/chats", body: { chats: CHATS } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "POST", url: /\/api\/chats\/c1\/messages$/,
        body: {
          id: "c1", title: "First",
          messages: CHAT_C1.messages.concat([
            { seq: 3, role: "user", content: "how are you" },
            { seq: 4, role: "assistant", content: "doing well" },
          ]),
        } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].click();
    await flush();
    dom.getElementById("chat-input").value = "how are you";
    dom.getElementById("btn-send-chat").click();
    await flush();
    await flush();
    const messages = messageDivs();
    expect(messages).toHaveLength(4);
    expect(messages[2].textContent).toContain("how are you");
    expect(messages[3].textContent).toContain("doing well");
    expect(dom.getElementById("chat-input").value).toBe("");
  });

  it("sending with no chat selected does nothing", async () => {
    setup();
    await chat.refresh();
    dom.getElementById("chat-input").value = "hello?";
    dom.getElementById("btn-send-chat").click();
    await flush();
    expect(messageDivs()).toHaveLength(0);
  });

  it("hides the chat panels via CSS regardless of stylesheet order", () => {
    // Regression test for the bug where `.chat-empty { display: flex; }` /
    // `.chat-thread { display: flex; }` in components.css (loaded after
    // base.css) overrode the generic `.hidden { display: none; }` rule, so
    // the empty state and the open thread were both visible at once.
    // Class membership alone is not enough: the effective display rule for
    // the hidden panels must be `none`.
    const cssDir = path.join(__dirname, "..", "static", "css");
    const baseCss = fs.readFileSync(path.join(cssDir, "base.css"), "utf-8");
    const componentsCss = fs.readFileSync(
      path.join(cssDir, "components.css"), "utf-8");

    // Collect (selector, declarations) pairs from a stylesheet.
    function rules(css) {
      const out = [];
      css = css.replace(/\/\*[\s\S]*?\*\//g, "");
      const re = /([^{}]+)\{([^{}]*)\}/g;
      let m;
      while ((m = re.exec(css)) !== null) {
        out.push({ selector: m[1].trim(), body: m[2] });
      }
      return out;
    }

    function displayOf(css, selector) {
      // Last matching rule wins (equal specificity, later in the file).
      let display = null;
      for (const rule of rules(css)) {
        const selectors = rule.selector.split(",").map((s) => s.trim());
        if (selectors.includes(selector)) {
          const m = /display\s*:\s*([^;]+)/.exec(rule.body);
          if (m) display = m[1].trim();
        }
      }
      return display;
    }

    // Specificity of a simple selector: count of class/attribute selectors.
    function classCount(selector) {
      return (selector.match(/\.[\w-]+/g) || []).length;
    }

    // The generic hide rule exists in base.css.
    expect(displayOf(baseCss, ".hidden")).toBe("none");

    // components.css must contain hide rules for both panels whose
    // specificity is at least that of the plain display rules, so the
    // hidden state wins regardless of load order.
    for (const panel of [".chat-empty", ".chat-thread"]) {
      const plainDisplay = displayOf(componentsCss, panel);
      expect(plainDisplay).toBe("flex");
      const hiddenDisplay = displayOf(componentsCss, panel + ".hidden");
      expect(hiddenDisplay).toBe("none");
      expect(classCount(panel + ".hidden") >= classCount(panel)).toBe(true);
    }
  });

  it("shows API errors in the message line", async () => {
    setup([
      { method: "GET", url: "/api/chats", body: { chats: CHATS } },
      { method: "GET", url: "/api/chats/c1", status: 404,
        body: { error: "Chat not found" } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].click();
    await flush();
    expect(dom.getElementById("chat-message").textContent)
      .toContain("Chat not found");
  });
});

run();

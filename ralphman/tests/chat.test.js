"use strict";

// Tests for the chat view module (static/js/chat.js): chat list with
// delete, new chat, opening a chat loads its messages oldest-to-newest,
// and sending a message.

const { describe, it, expect, buildDom, installFetch, run, flush } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");
const fs = require("fs");
const path = require("path");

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

describe("Chat view", () => {
  let dom, ctx, chat, confirmDialog, fetchMock, streamStub;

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
    dom = buildDom(INDEX_HTML);
    ctx = loadClientModules();
    ctx.document = dom;
    fetchMock = installFetch(routes || [
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    ]);
    const el = {
      chatList: dom.getElementById("chat-list"),
      chatEmpty: dom.getElementById("chat-empty"),
      chatThread: dom.getElementById("chat-thread"),
      chatTitle: dom.getElementById("chat-title"),
      chatContextMeter: dom.getElementById("chat-context-meter"),
      chatMessages: dom.getElementById("chat-messages"),
      chatInput: dom.getElementById("chat-input"),
      chatMessage: dom.getElementById("chat-message"),
      btnSendChat: dom.getElementById("btn-send-chat"),
      btnDeleteChat: dom.getElementById("btn-delete-chat"),
      btnStopChat: dom.getElementById("btn-stop-chat"),
    };
    // The confirmation dialogue is a <confirm-dialog> custom element in
    // the assembled page; its internals live in its shadow root.
    confirmDialog = dom.querySelector("confirm-dialog");
    // Synchronous scroll-guard scheduler: production injects rAF, so a
    // guard re-pin lands on a timer tick; tests that apply a layout
    // delta by hand (the watch-pending banner's withBannerLayout)
    // need the re-pin to be visible right after flush(), so the seam
    // runs it synchronously.
    const scheduleScrollSync = (fn) => fn();
    // A stub event stream: records attach() calls and lets tests emit
    // events to the chat module's subscribers.
    streamStub = createStreamStub();
    chat = ctx.createChatModule({
      api: ctx.api, el,
      confirm: (message, options) => confirmDialog.ask(message, options),
      stream: streamStub,
      scheduleScroll: scheduleScrollSync,
    });
    chat.wire();
    // The view's one-time initial fetch (what the real registry's
    // onShow drives): every test gets the catalogue pre-loaded, so a
    // click-driven test sees the list a real page load would show.
    // ensureLoaded is idempotent, so a later chat.refresh() in a test
    // simply re-syncs; tests counting GET /api/chats include this
    // initial fetch in their totals.
    await chat.ensureLoaded();
  }

  function messageDivs() {
    return dom.getElementById("chat-messages").children;
  }

  it("renders the chat catalogue in the list", async () => {
    await setup();
    await chat.refresh();
    const items = dom.getElementById("chat-list").children;
    expect(items).toHaveLength(2);
    expect(items[0].textContent).toContain("First");
    expect(items[1].textContent).toContain("Second");
  });

  it("renders each chat as a keyboard-focusable button inside its li", async () => {
    await setup();
    await chat.refresh();
    const li = dom.getElementById("chat-list").children[0];
    const button = li.children[0];
    expect(button.tagName).toBe("BUTTON");
    expect(button.hasClass("item-button")).toBeTruthy();
    expect(button.text()).toContain("First");
  });

  it("renders the title and the date as separate lines in the item", async () => {
    await setup();
    await chat.refresh();
    const li = dom.getElementById("chat-list").children[0];
    const button = li.children[0];
    // The item button is the row's only child: deletion lives in the
    // chat header, not in the list row.
    // The name and the date stack in a column container inside the item
    // button: the title on the first line, the date on the second.
    const stack = button.find((c) => c.hasClass("chat-item-stack"));
    expect(stack).toBeTruthy();
    const title = stack.find((c) => c.hasClass("chat-item-title"));
    const meta = stack.find((c) => c.hasClass("meta"));
    expect(title).toBeTruthy();
    expect(meta).toBeTruthy();
    // Title first, date second (the two-line order).
    expect(stack.children[0]).toBe(title);
    expect(stack.children[1]).toBe(meta);
    expect(title.textContent).toBe("First");
    // The date is the formatted updated timestamp, not the raw epoch.
    expect(meta.textContent).toBeTruthy();
    expect(meta.textContent).not.toBe("200");
    // The item button is the li's only child — no per-row delete.
    expect(li.children).toHaveLength(1);
  });

  it("sets the full-name tooltip on each chat list item button", async () => {
    await setup();
    await chat.refresh();
    const items = dom.getElementById("chat-list").children;
    // The tooltip lives on the whole item button (not just the title
    // span), so hovering anywhere on the item shows the full name.
    expect(items[0].children[0].title).toBe("First");
    expect(items[1].children[0].title).toBe("Second");
    // The title span itself carries no tooltip.
    const titleSpan = items[0].find((c) => c.hasClass("chat-item-title"));
    expect(titleSpan.title).toBe("");
  });

  it("opens a chat when its button is activated", async () => {
    await setup();
    await chat.refresh();
    const button = dom.getElementById("chat-list").children[0].children[0];
    button.click();
    await flush();
    expect(chat.state.selected).toBe("c1");
    expect(dom.getElementById("chat-thread").hidden).toBeFalsy();
  });

  it("marks the selected chat's li with the selected class", async () => {
    await setup();
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const li = dom.getElementById("chat-list").children[0];
    expect(li.hasClass("selected")).toBeTruthy();
  });

  it("shows an empty-state message when there are no chats", async () => {
    await setup([{ method: "GET", url: "/api/chats", body: { chats: [] } }]);
    await chat.refresh();
    expect(dom.getElementById("chat-list").textContent)
      .toContain("No chats yet");
  });

  it("shows a centered 'Select a chat' message when no chat is open", async () => {
    await setup();
    await chat.refresh();
    const empty = dom.getElementById("chat-empty");
    const thread = dom.getElementById("chat-thread");
    expect(empty.hidden).toBeFalsy();
    expect(empty.textContent).toContain("Select a chat");
    expect(thread.hidden).toBeTruthy();
  });

  it("hides the empty state and shows the thread when a chat is opened", async () => {
    await setup();
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(dom.getElementById("chat-empty").hidden).toBeTruthy();
    expect(dom.getElementById("chat-thread").hidden).toBeFalsy();
  });

  it("disables the Delete Chat button when no chat is selected", async () => {
    await setup();
    await chat.refresh();
    expect(dom.getElementById("btn-delete-chat").disabled).toBeTruthy();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(dom.getElementById("btn-delete-chat").disabled).toBeFalsy();
  });

  it("disables the Delete Chat button again when the selection is cleared", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "DELETE", url: /\/api\/chats\/c1$/, body: { ok: true } },
      { method: "GET", url: "/api/chats", body: { chats: [CHATS[1]] } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(dom.getElementById("btn-delete-chat").disabled).toBeFalsy();
    dom.getElementById("btn-delete-chat").click();
    await flush();
    confirmDialog.shadowRoot.querySelector(".modal-ok").click();
    await flush();
    await flush();
    expect(chat.state.selected).toBe(null);
    expect(dom.getElementById("btn-delete-chat").disabled).toBeTruthy();
  });

  it("returns to the empty state when the open chat is deleted", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "DELETE", url: /\/api\/chats\/c1$/, body: { ok: true } },
      { method: "GET", url: "/api/chats", body: { chats: [CHATS[1]] } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    dom.getElementById("btn-delete-chat").click();
    await flush();
    // The in-app confirmation dialogue is shown, not a browser confirm().
    expect(confirmDialog.shadowRoot.querySelector(".modal-overlay").hidden).toBeFalsy();
    confirmDialog.shadowRoot.querySelector(".modal-ok").click();
    await flush();
    await flush();
    // Correct behavior: the empty state is visible again and the thread
    // is hidden. (The old buggy setPanelVisible produced the opposite.)
    expect(dom.getElementById("chat-empty").hidden).toBeFalsy();
    expect(dom.getElementById("chat-thread").hidden).toBeTruthy();
  });

  it("clears stale thread content when the open chat is deleted", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "DELETE", url: /\/api\/chats\/c1$/, body: { ok: true } },
      { method: "GET", url: "/api/chats", body: { chats: [CHATS[1]] } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    // The deleted chat's content is rendered before deletion.
    expect(messageDivs()).toHaveLength(2);
    expect(dom.getElementById("chat-title").textContent).toBe("First");
    dom.getElementById("btn-delete-chat").click();
    await flush();
    confirmDialog.shadowRoot.querySelector(".modal-ok").click();
    await flush();
    await flush();
    // No ghost of the deleted chat: messages, title and message line
    // are all cleared.
    expect(messageDivs()).toHaveLength(0);
    expect(dom.getElementById("chat-title").textContent).toBe("Chat");
    // The message line is cleared (its textContent includes the dismiss
    // button's "×" glyph, so assert on the text span).
    expect(dom.getElementById("chat-message-text").textContent).toBe("");
  });

  it("refresh() re-syncs the panels with state.selected", async () => {
    // The selected chat vanishes from the list (deleted elsewhere), so a
    // refresh must drop the selection and show the empty state again.
    let listCalls = 0;
    await setup([
      { method: "GET", url: "/api/chats", body: () => {
        listCalls++;
        return { chats: listCalls <= 2 ? CHATS : [CHATS[1]] };
      } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(dom.getElementById("chat-thread").hidden).toBeFalsy();
    // The chat is gone from the catalogue; refresh must reconcile.
    await chat.refresh();
    expect(chat.state.selected).toBe(null);
    expect(dom.getElementById("chat-empty").hidden).toBeFalsy();
    expect(dom.getElementById("chat-thread").hidden).toBeTruthy();
    expect(messageDivs()).toHaveLength(0);
    // A dropped selection must not leave a lingering chat stream.
    expect(streamStub.closedKeys).toContain("chat:c1");
  });

  it("cancelling the delete dialogue keeps the chat", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "DELETE", url: /\/api\/chats\/c1$/, body: { ok: true } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    dom.getElementById("btn-delete-chat").click();
    await flush();
    // The dialogue is visible and names the chat being deleted.
    expect(confirmDialog.shadowRoot.querySelector(".modal-overlay").hidden).toBeFalsy();
    expect(confirmDialog.shadowRoot.getElementById("confirm-message").textContent)
      .toContain("First");
    confirmDialog.shadowRoot.querySelector(".modal-cancel").click();
    await flush();
    // No delete request was issued and the chat is still open.
    const deletes = fetchMock.calls.filter((c) => c.method === "DELETE");
    expect(deletes).toHaveLength(0);
    expect(chat.state.selected).toBe("c1");
    expect(dom.getElementById("chat-thread").hidden).toBeFalsy();
  });

  it("has a New Chat button that creates and opens a chat", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "POST", url: "/api/chats",
        status: 201, body: { id: "c3", title: "New Chat" } },
      { method: "GET", url: "/api/chats/c3",
        body: { id: "c3", title: "New Chat", messages: [] } },
    ]);
    // The catalogue's one-time initial fetch stands in for the page
    // load (what the registry's onShow drives); the click itself must
    // not trigger a second catalogue fetch.
    await chat.ensureLoaded();
    dom.getElementById("btn-new-chat").click();
    await flush();
    await flush();
    expect(chat.state.selected).toBe("c3");
    expect(dom.getElementById("chat-title").textContent).toBe("New Chat");
    // The create is applied optimistically in place: the row joined
    // the catalogue without a catalogue refetch (the only list GET is
    // the initial one from the page-load fetch).
    expect(chat.state.chats.map((c) => c.id)).toContain("c3");
    const listGets = fetchMock.calls.filter((c) => c.method === "GET"
      && c.url === "/api/chats");
    expect(listGets).toHaveLength(1);
  });

  it("selecting a chat loads its messages oldest-to-newest", async () => {
    await setup();
    await chat.refresh();
    const firstItem = dom.getElementById("chat-list").children[0];
    firstItem.children[0].click();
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

  it("re-render keeps the same list item nodes for unchanged chats", async () => {
    await setup();
    await chat.refresh();
    const before = [...dom.getElementById("chat-list").children];
    // A second refresh with the same catalogue: the keyed render must
    // reuse the existing li nodes (identity preserved), not rebuild them.
    await chat.refresh();
    const after = [...dom.getElementById("chat-list").children];
    expect(after).toHaveLength(2);
    expect(after[0]).toBe(before[0]);
    expect(after[1]).toBe(before[1]);
  });

  it("adding and removing chats reconciles the list by id", async () => {
    // The detail route covers opening c1 before deleting it through
    // the chat header. The delete is optimistic, so the list route is
    // never fetched a second time.
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "DELETE", url: /\/api\/chats\/c1$/, body: { ok: true } },
    ]);
    await chat.refresh();
    const [firstItem, secondItem] = dom.getElementById("chat-list").children;
    // Removing c1 through the chat header's Delete control: open the
    // chat first, then delete. Its li is dropped, c2's li survives.
    firstItem.children[0].click();
    await flush();
    dom.getElementById("btn-delete-chat").click();
    await flush();
    confirmDialog.shadowRoot.querySelector(".modal-ok").click();
    await flush();
    await flush();
    const items = dom.getElementById("chat-list").children;
    expect(items).toHaveLength(1);
    expect(items[0]).toBe(secondItem);
    // The optimistic delete applied in place without a refetch.
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c2"]);
    // Adding a new chat: the new li is appended, the existing one is kept.
    chat.state.chats = [{ id: "c3", title: "Third", created: 500, updated: 600 },
      ...chat.state.chats];
    chat.renderList();
    const afterAdd = dom.getElementById("chat-list").children;
    expect(afterAdd).toHaveLength(2);
    expect(afterAdd[0].dataset.chatId).toBe("c3");
    expect(afterAdd[1]).toBe(secondItem);
  });

  it("deleting a chat through the header removes it", async () => {
    // The delete applies optimistically: no second list fetch — the
    // row leaves the catalogue from the DELETE response alone.
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "DELETE", url: /\/api\/chats\/c1$/, body: { ok: true } },
    ]);
    const firstItem = dom.getElementById("chat-list").children[0];
    // Deleting happens from the chat header: open c1 first (which
    // fetches the chat detail), then click the header's Delete.
    firstItem.children[0].click();
    await flush();
    const deleteButton = dom.getElementById("btn-delete-chat");
    expect(deleteButton.disabled).toBeFalsy();
    deleteButton.click();
    await flush();
    confirmDialog.shadowRoot.querySelector(".modal-ok").click();
    await flush();
    await flush();
    expect(chat.state.chats).toHaveLength(1);
    expect(chat.state.chats[0].id).toBe("c2");
    // The optimistic delete applied in place: no catalogue refetch
    // happened (the only list GET is the initial page-load fetch).
    const listGets = fetchMock.calls.filter((c) => c.method === "GET"
      && c.url === "/api/chats");
    expect(listGets).toHaveLength(1);
  });

  it("deleting the open chat clears the chat panel", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "DELETE", url: /\/api\/chats\/c1$/, body: { ok: true } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    dom.getElementById("btn-delete-chat").click();
    await flush();
    confirmDialog.shadowRoot.querySelector(".modal-ok").click();
    await flush();
    await flush();
    expect(chat.state.selected).toBe(null);
    expect(messageDivs()).toHaveLength(0);
    // The optimistic delete closes the deleted chat's stream so no
    // EventSource lingers.
    expect(streamStub.closedKeys).toContain("chat:c1");
  });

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
    expect(messageDivs()).toHaveLength(2);
    // Turn-running UI: Stop visible, Send disabled, thinking indicator.
    expect(dom.getElementById("btn-stop-chat").hidden).toBeFalsy();
    expect(dom.getElementById("btn-send-chat").disabled).toBeTruthy();
    expect(dom.getElementById("chat-message").textContent)
      .toContain("Thinking...");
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
    // The server's message is shown verbatim on the error line, which is
    // visible (not hidden) and carries the error severity class.
    const line = dom.getElementById("chat-message");
    expect(line.textContent).toContain("image too large");
    expect(line.hasClass("error")).toBeTruthy();
    expect(line.hidden).toBeFalsy();
    // The input is not cleared: the message was not sent.
    expect(dom.getElementById("chat-input").value).toBe("see attached");
    // The dismiss button clears the line and hides it. The line's
    // textContent includes the dismiss button's "×" glyph, so assert on
    // the text span (shape-independent).
    dom.getElementById("btn-dismiss-message").click();
    await flush();
    expect(dom.getElementById("chat-message-text").textContent).toBe("");
    expect(line.hidden).toBeTruthy();
  });

  // -- Queue strip: messages queued while a turn runs ---------------------
  // A send while a turn is running enqueues on the server (the same
  // POST /messages route): the composer clears and the strip (rendered
  // from the record's `queued` list / re-fetched on events) shows the
  // queued message with a delete button. The strip hides when empty.

  function queueRows() {
    return dom.getElementById("chat-queue-rows").children;
  }

  async function openC1WithQueue(queued, extraRoutes) {
    return await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1",
        body: { ...CHAT_C1, queued } },
    ].concat(extraRoutes || []));
  }

  it("opens a chat with a non-empty queue showing the strip rows", async () => {
    await openC1WithQueue([
      { id: 1, text: "first queued", created: 1 },
      { id: 2, text: "second queued", created: 2 },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const strip = dom.getElementById("chat-queue-strip");
    expect(strip.hidden).toBeFalsy();
    const rows = queueRows();
    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).toContain("first queued");
    expect(rows[1].textContent).toContain("second queued");
    // Each row carries a delete button tagged with the message id.
    const del = rows[0].find((c) => c.hasClass("chat-queue-delete"));
    expect(del).toBeTruthy();
    expect(del.dataset.messageId).toBe("1");
  });

  it("hides the queue strip when the queue is empty", async () => {
    openC1WithQueue([]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(dom.getElementById("chat-queue-strip").hidden).toBeTruthy();
    expect(queueRows()).toHaveLength(0);
  });

  it("a send while a turn is running enqueues: composer clears, strip updates", async () => {
    openC1WithQueue([], [
      { method: "POST", url: /\/api\/chats\/c1\/messages$/,
        status: 202, body: { ok: true } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    // The turn is running (a first send set the flag).
    chat.state.turnRunning = true;
    dom.getElementById("chat-input").value = "queued while busy";
    await chat.send();
    await flush();
    await flush();
    const posts = fetchMock.calls.filter((c) => c.method === "POST"
      && /\/api\/chats\/c1\/messages$/.test(c.url));
    expect(posts).toHaveLength(1);
    expect(dom.getElementById("chat-input").value).toBe("");
    // The POST no longer re-reads the queue: the server publishes
    // `queued` on the chat's own channel and the `queued` event below
    // appends the row in place.
    const queueGets = fetchMock.calls.filter((c) => c.method === "GET"
      && /\/api\/chats\/c1\/queued$/.test(c.url));
    expect(queueGets).toHaveLength(0);
    streamStub.emit("queued", { chatId: "c1", id: 7,
      text: "queued while busy", created: 3 });
    await flush();
    const strip = dom.getElementById("chat-queue-strip");
    expect(strip.hidden).toBeFalsy();
    const rows = queueRows();
    expect(rows).toHaveLength(1);
    expect(rows[0].textContent).toContain("queued while busy");
    // No transcript message was appended for the queued send.
    expect(messageDivs()).toHaveLength(2);
  });

  it("the queue row's delete button deletes the message and re-renders", async () => {
    openC1WithQueue([{ id: 5, text: "doomed", created: 1 }], [
      { method: "DELETE", url: /\/api\/chats\/c1\/queued\/5$/,
        body: { ok: true } },
      { method: "GET", url: /\/api\/chats\/c1\/queued$/,
        body: { queued: [] } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const del = queueRows()[0].find(
      (c) => c.hasClass("chat-queue-delete"));
    del.click();
    await flush();
    await flush();
    const deletes = fetchMock.calls.filter((c) => c.method === "DELETE"
      && /\/api\/chats\/c1\/queued\/5$/.test(c.url));
    expect(deletes).toHaveLength(1);
    expect(dom.getElementById("chat-queue-strip").hidden).toBeTruthy();
    expect(queueRows()).toHaveLength(0);
  });

  it("the strip truncates long text and carries the full text in the title", async () => {
    const long = "x".repeat(300);
    await openC1WithQueue([{ id: 1, text: long, created: 1 }]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const span = queueRows()[0].find(
      (c) => c.hasClass("chat-queue-text"));
    expect(span.textContent.length < long.length).toBeTruthy();
    expect(span.title).toBe(long);
  });

  it("message events no longer re-fetch the queue strip", async () => {
    // The old discipline re-fetched /queued on every `message` event
    // (one per dispatched row). The strip is now push-driven: a
    // message event must NOT trigger a queue fetch — the row leaves
    // when the dispatcher's `queue_drained` event lands (next test).
    await openC1WithQueue([{ id: 9, text: "about to dispatch", created: 1 }]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    streamStub.emit("message", { chatId: "c1", seq: 3, role: "user",
      content: "about to dispatch" });
    await flush();
    await flush();
    // The dispatched message shows in the thread...
    const texts = Array.from(messageDivs()).map((d) => d.textContent);
    expect(texts.some((t) => t.includes("about to dispatch"))).toBeTruthy();
    // ...while the strip is untouched (still its fetched row) and NO
    // queue re-fetch happened on the message event.
    const queueGets = fetchMock.calls.filter((c) => c.method === "GET"
      && /\/api\/chats\/c1\/queued$/.test(c.url));
    expect(queueGets).toHaveLength(0);
    expect(queueRows()).toHaveLength(1);
  });

  it("queue_drained empties the strip in place", async () => {
    // The dispatcher drained the batch and published `queue_drained`
    // on the chat's own channel: the strip clears itself in place —
    // no re-fetch, no per-event message.
    await openC1WithQueue([
      { id: 9, text: "about to dispatch", created: 1 },
      { id: 10, text: "and its batch mate", created: 2 },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(queueRows()).toHaveLength(2);
    streamStub.emit("queue_drained", { chatId: "c1" });
    await flush();
    const strip = dom.getElementById("chat-queue-strip");
    expect(strip.hidden).toBeTruthy();
    expect(queueRows()).toHaveLength(0);
    const queueGets = fetchMock.calls.filter((c) => c.method === "GET"
      && /\/api\/chats\/c1\/queued$/.test(c.url));
    expect(queueGets).toHaveLength(0);
  });

  it("mid-turn injection empties the strip while the turn keeps running", async () => {
    // Both rows queue while a turn runs; the engine's boundary drain
    // pops the WHOLE queue at once and publishes ONE `queue_drained`
    // event, while the injected messages arrive as `message` events
    // mid-turn (turnRunning stays true — no turn lifecycle event
    // fires). The message events do not touch the strip any more; the
    // single drain event empties it in place, with no re-fetch.
    await openC1WithQueue([
      { id: 9, text: "mid-turn one", created: 1 },
      { id: 10, text: "mid-turn two", created: 2 },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    chat.state.turnRunning = true;
    expect(queueRows()).toHaveLength(2);
    streamStub.emit("message", { chatId: "c1", seq: 3, role: "user",
      content: "mid-turn one" });
    await flush();
    await flush();
    streamStub.emit("message", { chatId: "c1", seq: 4, role: "user",
      content: "mid-turn two" });
    await flush();
    await flush();
    // Both injected messages show in the live transcript as normal
    // user messages while the turn is still running...
    const texts = Array.from(messageDivs()).map((d) => d.textContent);
    expect(texts.some((t) => t.includes("mid-turn one"))).toBeTruthy();
    expect(texts.some((t) => t.includes("mid-turn two"))).toBeTruthy();
    expect(chat.state.turnRunning).toBeTruthy();
    // ...and one drain event emptied the strip mid-turn (no re-fetch).
    streamStub.emit("queue_drained", { chatId: "c1" });
    await flush();
    const strip = dom.getElementById("chat-queue-strip");
    expect(strip.hidden).toBeTruthy();
    expect(queueRows()).toHaveLength(0);
    const queueGets = fetchMock.calls.filter((c) => c.method === "GET"
      && /\/api\/chats\/c1\/queued$/.test(c.url));
    expect(queueGets).toHaveLength(0);
  });

  it("turn terminal events no longer re-fetch the queue strip", async () => {
    // The old discipline re-fetched /queued on every terminal turn
    // event. The strip is push-driven: the terminal event ends the
    // turn but must NOT trigger a queue fetch — the drain event does.
    await openC1WithQueue([{ id: 11, text: "stays queued", created: 1 }]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    streamStub.emit("turn_completed", { chatId: "c1" });
    await flush();
    await flush();
    const queueGets = fetchMock.calls.filter((c) => c.method === "GET"
      && /\/api\/chats\/c1\/queued$/.test(c.url));
    expect(queueGets).toHaveLength(0);
    // The terminal event leaves the strip untouched: the row stays
    // until the dispatcher's drain event lands (covered below).
    expect(queueRows()).toHaveLength(1);
    expect(queueRows()[0].textContent).toContain("stays queued");
  });

  it("the queued event appends one row in place", async () => {
    // The server's busy-send path published `queued` on the chat's
    // own channel: the strip appends exactly one row — no re-fetch,
    // no full re-render.
    await openC1WithQueue([]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(dom.getElementById("chat-queue-strip").hidden).toBeTruthy();
    streamStub.emit("queued", { chatId: "c1", id: 7,
      text: "queued while busy", created: 3 });
    await flush();
    const strip = dom.getElementById("chat-queue-strip");
    expect(strip.hidden).toBeFalsy();
    const rows = queueRows();
    expect(rows).toHaveLength(1);
    expect(rows[0].textContent).toContain("queued while busy");
    const queueGets = fetchMock.calls.filter((c) => c.method === "GET"
      && /\/api\/chats\/c1\/queued$/.test(c.url));
    expect(queueGets).toHaveLength(0);
  });

  it("a duplicate queued id does not append a second row", async () => {
    // The row append is idempotent by id: a re-delivered `queued`
    // event (or an event arriving after a recovery refresh already
    // rendered the row) must never duplicate the row.
    await openC1WithQueue([{ id: 7, text: "already here", created: 3 }]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    streamStub.emit("queued", { chatId: "c1", id: 7,
      text: "already here", created: 3 });
    await flush();
    expect(queueRows()).toHaveLength(1);
  });

  it("the queue_removed event removes one row in place", async () => {
    // The delete route published `queue_removed` on the chat's own
    // channel: the strip drops exactly that row — no re-fetch.
    await openC1WithQueue([
      { id: 5, text: "doomed", created: 1 },
      { id: 6, text: "survivor", created: 2 },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(queueRows()).toHaveLength(2);
    streamStub.emit("queue_removed", { chatId: "c1", id: 5 });
    await flush();
    const rows = queueRows();
    expect(rows).toHaveLength(1);
    expect(rows[0].textContent).toContain("survivor");
    expect(dom.getElementById("chat-queue-strip").hidden).toBeFalsy();
    const queueGets = fetchMock.calls.filter((c) => c.method === "GET"
      && /\/api\/chats\/c1\/queued$/.test(c.url));
    expect(queueGets).toHaveLength(0);
  });

  it("a queue_removed for the last row hides the strip", async () => {
    await openC1WithQueue([{ id: 5, text: "doomed", created: 1 }]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    streamStub.emit("queue_removed", { chatId: "c1", id: 5 });
    await flush();
    expect(dom.getElementById("chat-queue-strip").hidden).toBeTruthy();
    expect(queueRows()).toHaveLength(0);
    const queueGets = fetchMock.calls.filter((c) => c.method === "GET"
      && /\/api\/chats\/c1\/queued$/.test(c.url));
    expect(queueGets).toHaveLength(0);
  });

  // -- Watch parking: watch-pending waiting state -------------------------------
  // The server computes watchPending from the persisted history (a
  // dangling watch call); the UI mirrors it: waiting indicator visible,
  // composer disabled, send() a no-op. The flag is cleared on chat
  // switch and reconciled on the reconnect event.

  it("shows the waiting indicator and disables the composer when a chat opens with watchPending", async () => {
    const chatC1Pending = {
      ...CHAT_C1,
      watchPending: true,
      messages: CHAT_C1.messages.concat([
        { seq: 3, role: "assistant", content: "",
          tool_calls: [{ id: "call_w1", type: "function",
                         function: { name: "goal_watch",
                                     arguments: "{}" } }] },
      ]),
    };
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: chatC1Pending },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(chat.state.watchPending).toBeTruthy();
    expect(dom.getElementById("chat-watch-pending").hidden).toBeFalsy();
    // The Cancel watch button lives inside the <p>, so the indicator's
    // textContent spans both the prose and the button label — assert on
    // the button's visibility instead (shape-independent).
    expect(dom.getElementById("btn-cancel-watch").hidden).toBeFalsy();
    expect(dom.getElementById("btn-send-chat").disabled).toBeTruthy();
    expect(dom.getElementById("chat-input").disabled).toBeTruthy();
  });

  it("send() is a no-op while a watch is pending", async () => {
    const chatC1Pending = { ...CHAT_C1, watchPending: true };
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: chatC1Pending },
      { method: "POST", url: /\/api\/chats\/c1\/messages$/,
        status: 202, body: { ok: true } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    dom.getElementById("chat-input").value = "hello again";
    await chat.send();
    await flush();
    const posts = fetchMock.calls.filter((c) => c.method === "POST"
      && /\/api\/chats\/c1\/messages$/.test(c.url));
    expect(posts).toHaveLength(0);
    // The input is not cleared: nothing was sent.
    expect(dom.getElementById("chat-input").value).toBe("hello again");
  });

  it("the waiting indicator is hidden and the composer enabled for a normal chat", async () => {
    await setup();
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(chat.state.watchPending).toBeFalsy();
    expect(dom.getElementById("chat-watch-pending").hidden).toBeTruthy();
    expect(dom.getElementById("btn-send-chat").disabled).toBeFalsy();
    expect(dom.getElementById("chat-input").disabled).toBeFalsy();
  });

  it("clears the watch-pending state when the selection is cleared", async () => {
    const chatC1Pending = { ...CHAT_C1, watchPending: true };
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: chatC1Pending },
      { method: "GET", url: "/api/chats/c2",
        body: { ...CHATS[1], messages: [] } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(chat.state.watchPending).toBeTruthy();
    // Switching to a chat without a pending watch clears the flag and
    // re-enables the composer.
    await chat.open("c2");
    await flush();
    expect(chat.state.watchPending).toBeFalsy();
    expect(dom.getElementById("chat-watch-pending").hidden).toBeTruthy();
    expect(dom.getElementById("chat-input").disabled).toBeFalsy();
    expect(dom.getElementById("btn-send-chat").disabled).toBeFalsy();
  });

  it("the Cancel watch button posts the cancel and re-renders the record", async () => {
    const chatC1Pending = {
      ...CHAT_C1,
      watchPending: true,
      messages: CHAT_C1.messages.concat([
        { seq: 3, role: "assistant", content: "",
          tool_calls: [{ id: "call_w1", type: "function",
                         function: { name: "goal_watch",
                                     arguments: "{}" } }] },
      ]),
    };
    const chatC1Cancelled = {
      ...chatC1Pending,
      watchPending: false,
      stopFlagged: false,
      messages: chatC1Pending.messages.concat([
        { seq: 4, role: "tool", tool_call_id: "call_w1",
          content: "Watch cancelled by the user (goal_watch). The "
            + "condition will not be evaluated; you may continue." },
      ]),
    };
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: chatC1Pending },
      { method: "POST", url: /\/api\/chats\/c1\/cancel-watch$/,
        body: chatC1Cancelled },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(dom.getElementById("btn-cancel-watch").hidden).toBeFalsy();
    dom.getElementById("btn-cancel-watch").click();
    await flush();
    const cancels = fetchMock.calls.filter((c) => c.method === "POST"
      && /\/api\/chats\/c1\/cancel-watch$/.test(c.url));
    expect(cancels).toHaveLength(1);
    // The returned record re-renders: the waiting indicator and the
    // composer reset, and the synthetic tool result is visible.
    expect(chat.state.watchPending).toBeFalsy();
    expect(dom.getElementById("chat-watch-pending").hidden).toBeTruthy();
    expect(dom.getElementById("btn-cancel-watch").hidden).toBeTruthy();
    expect(dom.getElementById("chat-input").disabled).toBeFalsy();
    expect(dom.getElementById("btn-send-chat").disabled).toBeFalsy();
    // The tool result renders inside a collapsed <tool-bubble> custom
    // element (summary + detail attributes), not as plain text — assert
    // on the bubble's detail instead.
    const bubbles = dom.querySelectorAll("tool-bubble");
    const cancelled = bubbles.filter((b) => String(b.detail || "")
      .indexOf("Watch cancelled by the user") !== -1);
    expect(cancelled).toHaveLength(1);
  });

  it("the Stop button is visible while a watch is pending without a running turn", async () => {
    const chatC1Pending = { ...CHAT_C1, watchPending: true };
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: chatC1Pending },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(chat.state.turnRunning).toBeFalsy();
    expect(dom.getElementById("btn-stop-chat").hidden).toBeFalsy();
  });

  it("the Stop button is visible when the server reports stopFlagged", async () => {
    const chatC1Stopped = { ...CHAT_C1, stopFlagged: true };
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: chatC1Stopped },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(chat.state.stopFlagged).toBeTruthy();
    expect(dom.getElementById("btn-stop-chat").hidden).toBeFalsy();
  });

  it("reconciles the stopFlagged flag on the reconnect event", async () => {
    await setup();
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(dom.getElementById("btn-stop-chat").hidden).toBeTruthy();
    streamStub.emit("reconnect", {
      chatId: "c1",
      turnRunning: false,
      watchPending: false,
      stopFlagged: true,
      messages: CHAT_C1.messages,
    });
    await flush();
    expect(chat.state.stopFlagged).toBeTruthy();
    expect(dom.getElementById("btn-stop-chat").hidden).toBeFalsy();
    // A later reconnect without the flag hides the button again.
    streamStub.emit("reconnect", {
      chatId: "c1",
      turnRunning: false,
      watchPending: false,
      stopFlagged: false,
      messages: CHAT_C1.messages,
    });
    await flush();
    expect(chat.state.stopFlagged).toBeFalsy();
    expect(dom.getElementById("btn-stop-chat").hidden).toBeTruthy();
  });

  it("reconciles the watch-pending flag on the reconnect event", async () => {
    await setup();
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    // The SSE connection dropped while the chat was parked on a watch;
    // the reconnect refetch carries the server's watchPending flag.
    streamStub.emit("reconnect", {
      chatId: "c1",
      turnRunning: false,
      watchPending: true,
      messages: CHAT_C1.messages,
    });
    await flush();
    expect(chat.state.watchPending).toBeTruthy();
    expect(dom.getElementById("chat-watch-pending").hidden).toBeFalsy();
    expect(dom.getElementById("btn-send-chat").disabled).toBeTruthy();
    expect(dom.getElementById("chat-input").disabled).toBeTruthy();
    // A later reconnect without the flag clears it again.
    streamStub.emit("reconnect", {
      chatId: "c1",
      turnRunning: false,
      watchPending: false,
      messages: CHAT_C1.messages,
    });
    await flush();
    expect(chat.state.watchPending).toBeFalsy();
    expect(dom.getElementById("chat-watch-pending").hidden).toBeTruthy();
    expect(dom.getElementById("btn-send-chat").disabled).toBeFalsy();
    expect(dom.getElementById("chat-input").disabled).toBeFalsy();
  });

  it("watch_parked shows the waiting banner without a refetch", async () => {
    await setup();
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const fetchCallsBefore = fetchMock.calls.length;
    // The engine parked the turn on a watch call and published
    // `watch_parked` on the chat's channel: the banner, composer lock,
    // and Cancel watch button follow from setWatchPending — no fetch.
    streamStub.emit("watch_parked", {
      chatId: "c1", name: "goal_watch", target: "g9", until: "done",
    });
    await flush();
    expect(chat.state.watchPending).toBeTruthy();
    expect(dom.getElementById("chat-watch-pending").hidden).toBeFalsy();
    expect(dom.getElementById("btn-send-chat").disabled).toBeTruthy();
    expect(dom.getElementById("chat-input").disabled).toBeTruthy();
    // Events for OTHER chats never touch the selection.
    streamStub.emit("watch_parked", {
      chatId: "c2", name: "goal_watch", target: "g1", until: "done",
    });
    streamStub.emit("watch_parked", { chatId: "c3", name: "watch" });
    await flush();
    expect(chat.state.watchPending).toBeTruthy();
    // The banner appeared without any refetch of the chat record.
    expect(fetchMock.calls.length).toBe(fetchCallsBefore);
  });

  it("watch_resumed clears the waiting banner without a refetch", async () => {
    await setup();
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const fetchCallsBefore = fetchMock.calls.length;
    // The engine parks the turn, then delivers the fired subscription
    // and publishes `watch_resumed` on the chat's channel: the banner
    // and composer lock clear the moment the result lands — no chat
    // swap, reconnect, or refetch needed.
    streamStub.emit("watch_parked", {
      chatId: "c1", name: "goal_watch", target: "g9", until: "done",
    });
    await flush();
    expect(dom.getElementById("chat-watch-pending").hidden).toBeFalsy();
    streamStub.emit("watch_resumed", {
      chatId: "c1", name: "goal_watch", target: "g9", until: "done",
    });
    await flush();
    expect(chat.state.watchPending).toBeFalsy();
    expect(dom.getElementById("chat-watch-pending").hidden).toBeTruthy();
    expect(dom.getElementById("btn-send-chat").disabled).toBeFalsy();
    expect(dom.getElementById("chat-input").disabled).toBeFalsy();
    // The banner cleared without any refetch of the chat record.
    expect(fetchMock.calls.length).toBe(fetchCallsBefore);
  });

  it("watch_resumed for another chat does not clear the banner", async () => {
    await setup();
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    streamStub.emit("watch_parked", {
      chatId: "c1", name: "goal_watch", target: "g9", until: "done",
    });
    await flush();
    // The delivery fired for OTHER chats: the selection's banner stays.
    streamStub.emit("watch_resumed", {
      chatId: "c2", name: "goal_watch", target: "g1", until: "done",
    });
    streamStub.emit("watch_resumed", { chatId: "c3", name: "watch" });
    await flush();
    expect(chat.state.watchPending).toBeTruthy();
    expect(dom.getElementById("chat-watch-pending").hidden).toBeFalsy();
    expect(dom.getElementById("btn-send-chat").disabled).toBeTruthy();
    expect(dom.getElementById("chat-input").disabled).toBeTruthy();
  });

  it("a delivered watch result renders from its message event without a refetch", async () => {
    // The dispatcher appends the fired subscription's tool result and
    // publishes a `message` event for it on the chat's own channel.
    // The parked chat is idle (no turn running), so the client's
    // turn-running reconcile never covers it: the event must render
    // the result in the open view with no swap, reconnect, or refetch.
    await setup();
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const fetchCallsBefore = fetchMock.calls.length;
    // The parked state first (as the incident played out).
    streamStub.emit("watch_parked", {
      chatId: "c1", name: "goal_watch", target: "g9", until: "done",
    });
    await flush();
    // The delivery appends the tool result and publishes it as a
    // message event — seq 3, right after the fetched record's seq 2.
    streamStub.emit("message", { chatId: "c1", seq: 3, role: "tool",
      content: "goal_watch fired: card g9 reached done", tool_call_id: "w1" });
    await flush();
    await flush();
    // The result shows in the thread — appended in place, not via a
    // re-render from a fetched record. Tool results render inside a
    // collapsed <tool-bubble> (summary + detail attributes), so assert
    // on the bubble's detail instead of the wrapper's text.
    expect(messageDivs()).toHaveLength(3);
    const bubbles = dom.querySelectorAll("tool-bubble");
    const fired = bubbles.filter((b) => String(b.detail || "")
      .indexOf("goal_watch fired") !== -1);
    expect(fired).toHaveLength(1);
    // No refetch happened: the event is the only delivery.
    expect(fetchMock.calls.length).toBe(fetchCallsBefore);
    // Events for OTHER chats never touch the selection.
    streamStub.emit("message", { chatId: "c2", seq: 9, role: "tool",
      content: "someone else's watch fired", tool_call_id: "w2" });
    await flush();
    await flush();
    expect(messageDivs()).toHaveLength(3);
    expect(fetchMock.calls.length).toBe(fetchCallsBefore);
  });

  it("renders messages as stream events arrive, deduped by seq", async () => {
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
    // The turn's messages arrive one at a time on the event stream.
    streamStub.emit("message", { chatId: "c1", seq: 3, role: "user",
      content: "how are you" });
    streamStub.emit("message", { chatId: "c2", seq: 9, role: "user",
      content: "other chat" });
    streamStub.emit("message", { chatId: "c1", seq: 4, role: "assistant",
      content: "doing well" });
    // A replayed seq is deduped, not appended twice.
    streamStub.emit("message", { chatId: "c1", seq: 4, role: "assistant",
      content: "doing well" });
    const messages = messageDivs();
    expect(messages).toHaveLength(4);
    expect(messages[2].textContent).toContain("how are you");
    expect(messages[3].textContent).toContain("doing well");
  });

  it("turn lifecycle events drive the Stop button and message line", async () => {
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
    expect(dom.getElementById("btn-stop-chat").hidden).toBeFalsy();
    // turn_cancelled hides the Stop button and reports the cancellation.
    streamStub.emit("turn_cancelled", { chatId: "c1" });
    await flush();
    expect(dom.getElementById("btn-stop-chat").hidden).toBeTruthy();
    expect(dom.getElementById("chat-message").textContent)
      .toContain("stopped");
    expect(chat.state.turnRunning).toBeFalsy();
    // The cancellation line clears after a short delay.
    await new Promise((resolve) => setTimeout(resolve, 3100));
    await flush();
    expect(dom.getElementById("chat-message-text").textContent).toBe("");
    // A new turn shows the Stop button again; turn_error reports failure.
    dom.getElementById("chat-input").value = "again";
    dom.getElementById("btn-send-chat").click();
    await flush();
    await flush();
    expect(dom.getElementById("btn-stop-chat").hidden).toBeFalsy();
    streamStub.emit("turn_error", { chatId: "c1", error: "boom" });
    await flush();
    expect(dom.getElementById("btn-stop-chat").hidden).toBeTruthy();
    expect(dom.getElementById("chat-message").textContent)
      .toContain("boom");
    expect(chat.state.turnRunning).toBeFalsy();
  });

  it("clears the thinking indicator when the turn completes", async () => {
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
    expect(dom.getElementById("chat-message").textContent)
      .toContain("Thinking...");
    // The turn finished: the composer message line is cleared.
    streamStub.emit("turn_completed", { chatId: "c1" });
    await flush();
    expect(dom.getElementById("chat-message-text").textContent).toBe("");
    expect(chat.state.turnRunning).toBeFalsy();
    expect(dom.getElementById("btn-stop-chat").hidden).toBeTruthy();
    expect(dom.getElementById("btn-send-chat").disabled).toBeFalsy();
  });

  it("keeps turn_error messages visible until the next user action", async () => {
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
    streamStub.emit("turn_error", { chatId: "c1", error: "boom" });
    await flush();
    expect(dom.getElementById("chat-message").textContent)
      .toContain("boom");
    // The error line persists past the cancellation-line delay window.
    await new Promise((resolve) => setTimeout(resolve, 3100));
    expect(dom.getElementById("chat-message").textContent)
      .toContain("boom");
    // Sending a new message clears it.
    dom.getElementById("chat-input").value = "again";
    dom.getElementById("btn-send-chat").click();
    await flush();
    await flush();
    expect(dom.getElementById("chat-message").textContent)
      .toContain("Thinking...");
  });

  it("reconciles messages and turn UI on the reconnect event", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "POST", url: /\/api\/chats\/c1\/messages$/,
        status: 202, body: { ok: true } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    // A turn is in flight: the thinking indicator is showing.
    dom.getElementById("chat-input").value = "how are you";
    dom.getElementById("btn-send-chat").click();
    await flush();
    await flush();
    expect(dom.getElementById("chat-message").textContent)
      .toContain("Thinking...");
    // The SSE connection dropped mid-turn and reconnected: the stream
    // refetched the chat and dispatches "reconnect" with the refetched
    // messages (including the turn's messages) and the server's
    // authoritative turnRunning flag.
    streamStub.emit("reconnect", {
      chatId: "c1",
      turnRunning: false,
      messages: [
        { seq: 1, role: "user", content: "hello" },
        { seq: 2, role: "assistant", content: "hi there" },
        { seq: 3, role: "user", content: "how are you" },
        { seq: 4, role: "assistant", content: "doing well" },
      ],
    });
    await flush();
    // Messages are re-rendered from the refetch, deduped by seq.
    const messages = messageDivs();
    expect(messages).toHaveLength(4);
    expect(messages[3].textContent).toContain("doing well");
    // The turn UI is reconciled: no running turn clears the indicator,
    // the Stop button and the disabled Send button.
    expect(chat.state.turnRunning).toBeFalsy();
    expect(dom.getElementById("chat-message-text").textContent).toBe("");
    expect(dom.getElementById("btn-stop-chat").hidden).toBeTruthy();
    expect(dom.getElementById("btn-send-chat").disabled).toBeFalsy();
  });

  it("reconnect with a running turn keeps the turn UI", async () => {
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
    // The turn is still running server-side: the reconnect refetch says
    // so, and the turn UI must stay as-is.
    streamStub.emit("reconnect", {
      chatId: "c1",
      turnRunning: true,
      messages: [
        { seq: 1, role: "user", content: "hello" },
        { seq: 2, role: "assistant", content: "hi there" },
        { seq: 3, role: "user", content: "how are you" },
      ],
    });
    await flush();
    expect(chat.state.turnRunning).toBeTruthy();
    expect(dom.getElementById("btn-stop-chat").hidden).toBeFalsy();
    expect(dom.getElementById("btn-send-chat").disabled).toBeTruthy();
    expect(dom.getElementById("chat-message").textContent)
      .toContain("Thinking...");
  });

  it("ignores reconnect events for other chats", async () => {
    await setup();
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    streamStub.emit("reconnect", {
      chatId: "c2",
      turnRunning: false,
      messages: [{ seq: 1, role: "user", content: "other chat" }],
    });
    await flush();
    // The open chat's messages are untouched.
    const messages = messageDivs();
    expect(messages).toHaveLength(2);
    expect(messages[0].textContent).toContain("hello");
  });

  it("reconciles the context meter on the reconnect event", async () => {
    // After a dropped SSE connection the meter must reconcile
    // from the refetched record instead of keeping a stale value.
    await setup();
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    // A live event set the meter mid-turn...
    streamStub.emit("context_usage", {
      chatId: "c1", promptTokens: 42000, completionTokens: 0,
      contextWindow: 128000, percent: 33,
    });
    expect(contextMeter().textContent)
      .toBe("Context: 42k / 128k (33%)");
    // ...the connection dropped and reconnected: the reconnect payload
    // carries the refetched record's stored usage, and the meter shows it.
    streamStub.emit("reconnect", {
      chatId: "c1",
      turnRunning: false,
      messages: CHAT_C1.messages,
      contextUsage: { promptTokens: 64000, contextWindow: 128000,
                      percent: 50 },
    });
    await flush();
    expect(contextMeter().hidden).toBeFalsy();
    expect(contextMeter().textContent)
      .toBe("Context: 64k / 128k (50%)");
  });

  it("hides the context meter on reconnect when the record has no usage", async () => {
    // A reconnect for a chat whose stored record carries no usage hides
    // the meter (same discipline as the chat-open path: no ghost values).
    await setup();
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    streamStub.emit("context_usage", {
      chatId: "c1", promptTokens: 42000, completionTokens: 0,
      contextWindow: 128000, percent: 33,
    });
    expect(contextMeter().hidden).toBeFalsy();
    streamStub.emit("reconnect", {
      chatId: "c1",
      turnRunning: false,
      messages: CHAT_C1.messages,
      contextUsage: null,
    });
    await flush();
    expect(contextMeter().hidden).toBeTruthy();
  });

  it("shows a system line for duplicate ladder events", async () => {
    await setup();
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    // duplicate_warning: the model repeated a call; the turn keeps running.
    streamStub.emit("duplicate_warning", {
      chatId: "c1", command: "ls", intent: "run_command:ls", count: 2,
    });
    expect(dom.getElementById("chat-message").textContent)
      .toContain("Repeated tool call detected: ls");
    // duplicate_blocked: the call was not executed.
    streamStub.emit("duplicate_blocked", {
      chatId: "c1", command: "ls", intent: "run_command:ls", count: 3,
    });
    expect(dom.getElementById("chat-message").textContent)
      .toContain("Duplicate tool call blocked: ls");
    // Events for another chat are ignored.
    streamStub.emit("duplicate_blocked", {
      chatId: "c2", command: "rm", intent: "run_command:rm", count: 3,
    });
    expect(dom.getElementById("chat-message").textContent)
      .toContain("Duplicate tool call blocked: ls");
  });

  it("the Stop button asks the server to cancel the running turn", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "POST", url: /\/api\/chats\/c1\/messages$/,
        status: 202, body: { ok: true } },
      { method: "POST", url: /\/api\/chats\/c1\/stop$/,
        body: { ok: true, stopping: true } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    dom.getElementById("chat-input").value = "how are you";
    dom.getElementById("btn-send-chat").click();
    await flush();
    await flush();
    dom.getElementById("btn-stop-chat").click();
    await flush();
    const stops = fetchMock.calls.filter((c) => c.method === "POST"
      && /\/api\/chats\/c1\/stop$/.test(c.url));
    expect(stops).toHaveLength(1);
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

  it("keeps the view pinned to the bottom while at the bottom", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const area = dom.getElementById("chat-messages");
    // Simulate a scrollable thread: content taller than the viewport,
    // pinned to the bottom. Each appended message bubble is 60px tall,
    // so the fake DOM grows scrollHeight on append like a real browser.
    area.clientHeight = 100;
    area.scrollHeight = 300;
    area.scrollTop = 200;
    area._childHeight = 60;
    streamStub.emit("message", { chatId: "c1", seq: 3, role: "assistant",
      content: "streaming" });
    // The new message grew the content by 60px and the view followed it
    // to the new bottom.
    expect(area.scrollHeight).toBe(360);
    expect(area.scrollTop).toBe(area.scrollHeight);
  });

  it("does not move the scroll position when the user scrolled up", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const area = dom.getElementById("chat-messages");
    // The user scrolled up to read history: far from the bottom.
    area.clientHeight = 100;
    area.scrollHeight = 300;
    area.scrollTop = 50;
    area._childHeight = 60;
    streamStub.emit("message", { chatId: "c1", seq: 3, role: "assistant",
      content: "streaming" });
    // The message is appended (growing the content), but the scroll
    // position is untouched.
    expect(messageDivs()).toHaveLength(3);
    expect(area.scrollHeight).toBe(360);
    expect(area.scrollTop).toBe(50);
  });

  it("follows a tall message when the view is exactly at the bottom", async () => {
    // Regression test for the stick-to-bottom ordering bug: the
    // stickiness check must run BEFORE the DOM mutation. If it runs
    // after appendChild, the new message's own height (60px, taller than
    // the 40px bottom threshold) pushes the distance-from-bottom past
    // the threshold and the view silently unpins itself.
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const area = dom.getElementById("chat-messages");
    // Exactly at the bottom, and the incoming message is taller than
    // the stick-to-bottom threshold.
    area.clientHeight = 100;
    area.scrollHeight = 300;
    area.scrollTop = 200;
    area._childHeight = 60;
    streamStub.emit("message", { chatId: "c1", seq: 3, role: "assistant",
      content: "a tall assistant reply" });
    // The view must follow the tall message to the new bottom.
    expect(area.scrollHeight).toBe(360);
    expect(area.scrollTop).toBe(area.scrollHeight);
  });

  it("scrolls to the bottom when opening a chat even if scrolled up", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    ]);
    await chat.refresh();
    const area = dom.getElementById("chat-messages");
    // A stale scroll position from a previous view: not at the bottom.
    area.clientHeight = 100;
    area.scrollHeight = 300;
    area.scrollTop = 50;
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    // Opening a chat always lands at the bottom.
    expect(area.scrollTop).toBe(area.scrollHeight);
  });

  it("refresh() re-attaches the stream to the selected chat", async () => {
    // Regression: a board interaction replaces the single EventSource
    // with a board channel stream; when the chat view becomes active
    // again (nav.onShow("chat") calls refresh()), the stream must be
    // re-attached to the selected chat so live updates resume without
    // switching chats.
    await setup();
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    streamStub.attached.length = 0;
    await chat.refresh();
    expect(streamStub.attached).toContain("c1");
  });

  it("refresh() does not re-attach the chat stream when no chat is selected", async () => {
    await setup();
    await chat.refresh();
    // syncPanels() moves the stream to the global "chats" channel when
    // the selection is cleared; a later refresh with no
    // selection must not re-attach the chat stream.
    streamStub.attached.length = 0;
    await chat.refresh();
    expect(streamStub.attached).toEqual([]);
  });

  it("the reconciliation net clears turnRunning when the server has no running turn", async () => {
    // Safety net for a missed terminal event (e.g. the server's event bus
    // dropped the subscriber): the UI thinks a turn is running, but the
    // server says it is not. The periodic reconcile must clear the
    // thinking indicator and re-enable Send.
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
    expect(chat.state.turnRunning).toBeTruthy();
    expect(dom.getElementById("chat-message").textContent)
      .toContain("Thinking...");
    // The turn finished server-side but the terminal event never arrived
    // (bus queue drop). The reconcile refetch reports the truth.
    await chat.reconcile();
    await flush();
    const gets = fetchMock.calls.filter((c) => c.method === "GET"
      && c.url === "/api/chats/c1");
    // The open refetch plus the reconcile refetch.
    expect(gets.length).toBe(2);
    expect(chat.state.turnRunning).toBeFalsy();
    expect(dom.getElementById("chat-message-text").textContent).toBe("");
    expect(dom.getElementById("btn-stop-chat").hidden).toBeTruthy();
    expect(dom.getElementById("btn-send-chat").disabled).toBeFalsy();
  });

  it("the reconciliation net keeps the turn UI when the server says a turn is running", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      // The reconcile refetch reports the turn still running server-side.
      { method: "GET", url: "/api/chats/c1",
        body: Object.assign({}, CHAT_C1, { turnRunning: true }) },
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
    // The turn is genuinely still running: the reconcile must not touch
    // the turn UI.
    await chat.reconcile();
    await flush();
    expect(chat.state.turnRunning).toBeTruthy();
    expect(dom.getElementById("chat-message").textContent)
      .toContain("Thinking...");
    expect(dom.getElementById("btn-send-chat").disabled).toBeTruthy();
  });

  it("the reconciliation net does nothing when no turn is running", async () => {
    await setup();
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const getsBefore = fetchMock.calls.filter((c) => c.method === "GET"
      && c.url === "/api/chats/c1").length;
    await chat.reconcile();
    await flush();
    // No chat is running a turn: the net must not poll the server.
    const getsAfter = fetchMock.calls.filter((c) => c.method === "GET"
      && c.url === "/api/chats/c1").length;
    expect(getsAfter).toBe(getsBefore);
    expect(chat.state.turnRunning).toBeFalsy();
  });

  it("chat_updated renames the list item title in place", async () => {
    // Deep-copy the fixtures: the chat_updated handler mutates the chat
    // records in state.chats, and the fetch mock hands out the very same
    // objects, so a shared fixture would leak the rename into later tests.
    await setup([
      { method: "GET", url: "/api/chats",
        body: { chats: chatsFixture().map((c) => ({ ...c })) } },
      { method: "GET", url: "/api/chats/c1",
        body: { ...CHAT_C1, messages: CHAT_C1.messages.map((m) => ({ ...m })) } },
    ]);
    await chat.refresh();
    // The server renamed chat c1 (classifier or chat_rename tool) and
    // published chat_updated on its channel.
    streamStub.emit("chat_updated", { chatId: "c1", title: "Renamed" });
    // The list item's title is updated in place: no full re-render, so
    // the list keeps its DOM nodes (no flicker).
    const items = dom.getElementById("chat-list").children;
    expect(items).toHaveLength(2);
    expect(items[0].find((c) => c.hasClass("chat-item-title")).textContent)
      .toBe("Renamed");
    expect(items[1].find((c) => c.hasClass("chat-item-title")).textContent)
      .toBe("Second");
    // The module's state carries the new title too.
    expect(chat.state.chats[0].title).toBe("Renamed");
    // The tooltip is kept in sync with the in-place rename, without a
    // list re-render.
    expect(items[0].children[0].title).toBe("Renamed");
    expect(items[1].children[0].title).toBe("Second");
  });

  it("chat_updated renames the list item without throwing in the browser DOM", async () => {
    // The real stream swallows handler exceptions and logs them via
    // console.error (events.js dispatch); the stub mirrors that. The
    // harness's FakeElement is deliberately more permissive than a real
    // browser (it carries test helpers like .find()/.hasClass()), so a
    // handler that calls a method a real Element lacks would pass here
    // and only break in production. To close that gap, every node in
    // the chat list is wrapped in a Proxy whose `get` throws for
    // properties a real Element does not have (find/hasClass/findAll/
    // text/...), so the handler throws exactly as it would in a browser.
    // This test captures the console.error the stream logs and asserts
    // the rename still landed in the DOM.
    await setup([
      { method: "GET", url: "/api/chats",
        body: { chats: chatsFixture().map((c) => ({ ...c })) } },
      { method: "GET", url: "/api/chats/c1",
        body: { ...CHAT_C1, messages: CHAT_C1.messages.map((m) => ({ ...m })) } },
    ]);
    await chat.refresh();
    // Methods a real Element does not have: calling them on a node
    // returned by a query method must throw, like in a browser.
    const nonElementMethods = new Set([
      "find", "findAll", "hasClass", "text", "fullText",
    ]);
    const strict = (node) => new Proxy(node, {
      get(target, prop) {
        if (typeof prop === "string" && nonElementMethods.has(prop)) {
          throw new TypeError(
            "browser-breaking call: Element has no '" + prop + "'");
        }
        return target[prop];
      },
    });
    const list = dom.getElementById("chat-list");
    const originals = Array.from(list.children);
    list._children = originals.map(strict);
    const errors = [];
    const realError = console.error;
    console.error = (...args) => { errors.push(args); };
    try {
      streamStub.emit("chat_updated", { chatId: "c1", title: "Renamed" });
    } finally {
      console.error = realError;
      list._children = originals;
    }
    // The handler must not have thrown: zero swallowed errors...
    expect(errors).toHaveLength(0);
    // ...and the list item's title must be updated in place.
    const items = dom.getElementById("chat-list").children;
    expect(items[0].find((c) => c.hasClass("chat-item-title")).textContent)
      .toBe("Renamed");
  });

  it("chat_updated updates the open chat's header title", async () => {
    // Deep-copied fixtures: see the previous test's comment.
    await setup([
      { method: "GET", url: "/api/chats",
        body: { chats: chatsFixture().map((c) => ({ ...c })) } },
      { method: "GET", url: "/api/chats/c1",
        body: { ...CHAT_C1, messages: CHAT_C1.messages.map((m) => ({ ...m })) } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(dom.getElementById("chat-title").textContent).toBe("First");
    streamStub.emit("chat_updated", { chatId: "c1", title: "Renamed" });
    expect(dom.getElementById("chat-title").textContent).toBe("Renamed");
    // The list item is updated in place as well.
    expect(dom.getElementById("chat-list").children[0]
      .find((c) => c.hasClass("chat-item-title")).textContent)
      .toBe("Renamed");
  });

  it("chat_updated for another chat leaves the open header alone", async () => {
    // Deep-copied fixtures: see the first chat_updated test's comment.
    await setup([
      { method: "GET", url: "/api/chats",
        body: { chats: chatsFixture().map((c) => ({ ...c })) } },
      { method: "GET", url: "/api/chats/c1",
        body: { ...CHAT_C1, messages: CHAT_C1.messages.map((m) => ({ ...m })) } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    streamStub.emit("chat_updated", { chatId: "c2", title: "Other Renamed" });
    // The open chat's header is untouched; only c2's list item changes.
    expect(dom.getElementById("chat-title").textContent).toBe("First");
    expect(dom.getElementById("chat-list").children[1]
      .find((c) => c.hasClass("chat-item-title")).textContent)
      .toBe("Other Renamed");
    expect(dom.getElementById("chat-list").children[0]
      .find((c) => c.hasClass("chat-item-title")).textContent)
      .toBe("First");
    // The open chat's own state is untouched too.
    expect(chat.state.chats[0].title).toBe("First");
  });

  // -- context meter ------------------------------------------------------

  function contextMeter() {
    return dom.getElementById("chat-context-meter");
  }

  it("renders the context meter from a context_usage event", async () => {
    await setup();
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    // The engine publishes the usage of every model call on the bus.
    streamStub.emit("context_usage", {
      chatId: "c1", promptTokens: 42000, completionTokens: 300,
      contextWindow: 128000, percent: 33,
    });
    expect(contextMeter().hidden).toBeFalsy();
    // Compact formatting: k for thousands, server-computed percent.
    expect(contextMeter().textContent)
      .toBe("Context: 42k / 128k (33%)");
    // Neutral below the warn threshold: no severity class.
    expect(contextMeter().hasClass("warn")).toBeFalsy();
    expect(contextMeter().hasClass("danger")).toBeFalsy();
    // A later event updates the meter in place: the same node is kept
    // (no re-render, no scroll jump).
    const node = contextMeter();
    streamStub.emit("context_usage", {
      chatId: "c1", promptTokens: 96000, completionTokens: 100,
      contextWindow: 128000, percent: 75,
    });
    expect(contextMeter()).toBe(node);
    expect(contextMeter().textContent)
      .toBe("Context: 96k / 128k (75%)");
    // Events for other chats are ignored.
    streamStub.emit("context_usage", {
      chatId: "c2", promptTokens: 1000, completionTokens: 0,
      contextWindow: 128000, percent: 1,
    });
    expect(contextMeter().textContent)
      .toBe("Context: 96k / 128k (75%)");
  });

  it("updates the meter from a context_usage frame through the real event stream", async () => {
    // Regression: the meter tests above emit via streamStub
    // directly, bypassing events.js — which is why the missing
    // context_usage listener in KNOWN_EVENTS was never caught. This test
    // wires the REAL createEventStream (with a fake EventSource) to the
    // chat module, so a frame delivered to the stream reaches
    // renderContextMeter through the production wiring.
    await setup();
    const sources = [];
    ctx.EventSource = class FakeEventSource {
      constructor(url) {
        this.url = url;
        this.listeners = {};
        this.closed = false;
        sources.push(this);
      }
      addEventListener(type, handler) {
        (this.listeners[type] = this.listeners[type] || []).push(handler);
      }
      close() { this.closed = true; }
      fire(type, payload) {
        const event = { data: JSON.stringify(payload) };
        for (const fn of (this.listeners[type] || []).slice()) fn(event);
      }
    };
    const stream = ctx.createEventStream({ api: ctx.api });
    // The keyed renderer reuses child nodes by _domKey across renders,
    // so this second module would otherwise inherit the first module's
    // <li> nodes — whose click closures drive the FIRST module. Clear
    // the list container so the second module builds fresh nodes with
    // its own closures (test mechanics only; no assertion changes).
    const listContainer = dom.getElementById("chat-list");
    for (const child of [...listContainer.children]) {
      listContainer.removeChild(child);
    }
    chat = ctx.createChatModule({
      api: ctx.api, el: {
        chatList: dom.getElementById("chat-list"),
        chatEmpty: dom.getElementById("chat-empty"),
        chatThread: dom.getElementById("chat-thread"),
        chatTitle: dom.getElementById("chat-title"),
        chatContextMeter: dom.getElementById("chat-context-meter"),
        chatMessages: dom.getElementById("chat-messages"),
        chatInput: dom.getElementById("chat-input"),
        chatMessage: dom.getElementById("chat-message"),
        btnSendChat: dom.getElementById("btn-send-chat"),
        btnDeleteChat: dom.getElementById("btn-delete-chat"),
        btnStopChat: dom.getElementById("btn-stop-chat"),
      },
      confirm: (message, options) => confirmDialog.ask(message, options),
      stream,
    });
    chat.wire();
    await chat.refresh();
    // No chat selected yet: the stream attached to the global "chats"
    // channel, so one EventSource already exists.
    expect(sources).toHaveLength(1);
    expect(sources[0].url).toBe("/api/events?channel=chats");
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    // Opening the chat opened an independent chat stream; the global
    // "chats" channel stream stays live alongside it (multi-stream
    // registry: attaching never replaces or closes other streams).
    expect(sources).toHaveLength(2);
    expect(sources[0].closed).toBeFalsy();
    expect(sources[1].url).toBe("/api/events?chatId=c1");
    // A context_usage frame arrives on the SSE stream: the meter updates
    // in place, no chat switch needed.
    sources[1].fire("context_usage", {
      chatId: "c1", promptTokens: 42000, completionTokens: 300,
      contextWindow: 128000, percent: 33,
    });
    expect(contextMeter().hidden).toBeFalsy();
    expect(contextMeter().textContent)
      .toBe("Context: 42k / 128k (33%)");
  });

  it("colours the context meter by threshold", async () => {
    await setup();
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    // 69%: still neutral (below the ~70% warn threshold).
    streamStub.emit("context_usage", {
      chatId: "c1", promptTokens: 88320, completionTokens: 0,
      contextWindow: 128000, percent: 69,
    });
    expect(contextMeter().hasClass("warn")).toBeFalsy();
    expect(contextMeter().hasClass("danger")).toBeFalsy();
    // 70%: amber.
    streamStub.emit("context_usage", {
      chatId: "c1", promptTokens: 89600, completionTokens: 0,
      contextWindow: 128000, percent: 70,
    });
    expect(contextMeter().hasClass("warn")).toBeTruthy();
    expect(contextMeter().hasClass("danger")).toBeFalsy();
    // 85%: red (the danger class replaces the warn one).
    streamStub.emit("context_usage", {
      chatId: "c1", promptTokens: 108800, completionTokens: 0,
      contextWindow: 128000, percent: 85,
    });
    expect(contextMeter().hasClass("danger")).toBeTruthy();
    expect(contextMeter().hasClass("warn")).toBeFalsy();
    // Back below the thresholds: neutral again (no stale class).
    streamStub.emit("context_usage", {
      chatId: "c1", promptTokens: 12800, completionTokens: 0,
      contextWindow: 128000, percent: 10,
    });
    expect(contextMeter().hasClass("warn")).toBeFalsy();
    expect(contextMeter().hasClass("danger")).toBeFalsy();
  });

  it("renders the context meter from the refetched chat record on open", async () => {
    // The chat record carries the latest stored usage plus the
    // configured window (chat_api.get_chat), so the meter is correct
    // after a refresh or an SSE reconnect, not only after a live event.
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: {
        id: "c1", title: "First", created: 100, updated: 200,
        messages: CHAT_C1.messages,
        contextUsage: {
          promptTokens: 42000, completionTokens: 300,
          contextWindow: 128000, percent: 33,
        },
      } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(contextMeter().hidden).toBeFalsy();
    expect(contextMeter().textContent)
      .toBe("Context: 42k / 128k (33%)");
    // A live event afterwards overrides the reconciled value.
    streamStub.emit("context_usage", {
      chatId: "c1", promptTokens: 64000, completionTokens: 0,
      contextWindow: 128000, percent: 50,
    });
    expect(contextMeter().textContent)
      .toBe("Context: 64k / 128k (50%)");
  });

  it("hides the context meter when usage is unknown", async () => {
    // A new chat (or an endpoint that omits usage) carries no
    // contextUsage: the meter stays hidden — no zeros, no "0%".
    await setup();
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(contextMeter().hidden).toBeTruthy();
    expect(contextMeter().textContent).toBe("");
    // A usage event shows it; switching to a chat without usage hides
    // it again (no ghost of the previous chat's numbers).
    streamStub.emit("context_usage", {
      chatId: "c1", promptTokens: 42000, completionTokens: 0,
      contextWindow: 128000, percent: 33,
    });
    expect(contextMeter().hidden).toBeFalsy();
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: "/api/chats/c2", body: {
        id: "c2", title: "Second", created: 300, updated: 400,
        messages: [],
      } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[1].children[0].click();
    await flush();
    expect(contextMeter().hidden).toBeTruthy();
    expect(contextMeter().textContent).toBe("");
  });

  // -- per-message token readout ------------------------------------------

  function usageReadouts() {
    const out = [];
    for (const div of messageDivs()) {
      out.push(...div.findAll((node) => node.hasClass("chat-message-usage")));
    }
    return out;
  }

  it("renders a right-aligned token readout on the role line", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: {
        id: "c1", title: "First", created: 100, updated: 200,
        messages: [
          { seq: 1, role: "user", content: "hello" },
          { seq: 2, role: "assistant", content: "hi there",
            usage: {
              prompt_tokens: 5800, completion_tokens: 67,
              total_tokens: 5867,
              prompt_tokens_details: { cached_tokens: 4096 },
            } },
        ],
      } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const divs = messageDivs();
    // The readout lives on the role-label line, after the label.
    const line = divs[1].find((node) => node.hasClass("chat-message-role-line"));
    expect(line).toBeTruthy();
    const readout = line.find((node) => node.hasClass("chat-message-usage"));
    expect(readout).toBeTruthy();
    // Compact counts plus the cached suffix (a subset of the prompt).
    expect(readout.textContent).toBe("5.8k in / 67 out \u00b7 4.1k cached");
    // The exact raw numbers are on the tooltip for debugging.
    expect(readout.title).toContain("5800");
    expect(readout.title).toContain("67");
    expect(readout.title).toContain("4096");
    // The user message carries no usage: no readout at all.
    expect(divs[0].find((node) => node.hasClass("chat-message-usage")))
      .toBe(null);
  });

  it("renders no readout when usage is absent or malformed", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: {
        id: "c1", title: "First", created: 100, updated: 200,
        messages: [
          { seq: 1, role: "assistant", content: "old chat, pre-migration" },
          { seq: 2, role: "assistant", content: "garbage",
            usage: { prompt_tokens: "lots", completion_tokens: null } },
        ],
      } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    // No badge, no zeros, no placeholder — nothing at all.
    expect(usageReadouts()).toHaveLength(0);
    for (const div of messageDivs()) {
      expect(div.textContent).not.toContain("in /");
    }
  });

  it("omits the cached suffix when cached_tokens is zero", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: {
        id: "c1", title: "First", created: 100, updated: 200,
        messages: [
          { seq: 1, role: "assistant", content: "no cache",
            usage: {
              prompt_tokens: 1200, completion_tokens: 34,
              total_tokens: 1234,
              prompt_tokens_details: { cached_tokens: 0 },
            } },
        ],
      } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const readouts = usageReadouts();
    expect(readouts).toHaveLength(1);
    expect(readouts[0].textContent).toBe("1.2k in / 34 out");
    expect(readouts[0].textContent).not.toContain("cached");
  });

  it("renders the readout on live message events identically", async () => {
    await setup();
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    streamStub.emit("message", { chatId: "c1", seq: 3, role: "assistant",
      content: "live", usage: {
        prompt_tokens: 900, completion_tokens: 12,
        total_tokens: 912,
      } });
    const divs = messageDivs();
    const readouts = usageReadouts();
    expect(readouts).toHaveLength(1);
    expect(readouts[0].textContent).toBe("900 in / 12 out");
    // The readout sits on the role line of the live message.
    const line = divs[divs.length - 1]
      .find((node) => node.hasClass("chat-message-role-line"));
    expect(line.find((node) => node.hasClass("chat-message-usage")))
      .toBe(readouts[0]);
  });

  it("shows API errors in the message line", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", status: 404,
        body: { error: "Chat not found" } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(dom.getElementById("chat-message").textContent)
      .toContain("Chat not found");
  });

  // -- drag-and-drop reordering --------------------------------------------

  function chatItems() {
    return [...dom.getElementById("chat-list").children];
  }

  function positionCalls() {
    return fetchMock.calls.filter((c) => c.method === "POST"
      && /\/position$/.test(String(c.url)));
  }

  it("chat list items are draggable", async () => {
    await setup();
    await chat.refresh();
    for (const li of chatItems()) {
      expect(li.draggable).toBe(true);
    }
  });

  it("dragstart records the in-flight drag and sets effectAllowed", async () => {
    await setup();
    await chat.refresh();
    const dataTransfer = {};
    const event = { dataTransfer, preventDefault() {} };
    chatItems()[0].listeners.dragstart[0](event);
    // deepStrictEqual compares prototypes too, and the module runs in a
    // vm context: compare the fields instead of the object identity.
    expect(chat.state.dragging.id).toBe("c1");
    expect(dataTransfer.effectAllowed).toBe("move");
    chatItems()[0].listeners.dragend[0](event);
    expect(chat.state.dragging).toBe(null);
  });

  it("dragover over another item shows the drop indicator", async () => {
    await setup();
    await chat.refresh();
    const list = dom.getElementById("chat-list");
    const [first, second] = chatItems();
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    first.listeners.dragstart[0](dragEvent);
    // Hover the lower half of the second item: indicator below it.
    list.listeners.dragover[0]({
      dataTransfer: {}, preventDefault() {}, target: second,
      clientY: 20,
    });
    expect(second.hasClass("chat-drop-below")).toBeTruthy();
    expect(first.hasClass("chat-drop-above")).toBeFalsy();
    // Hover the upper half: the indicator moves above the item.
    list.listeners.dragover[0]({
      dataTransfer: {}, preventDefault() {}, target: second,
      clientY: 2,
    });
    expect(second.hasClass("chat-drop-above")).toBeTruthy();
    expect(second.hasClass("chat-drop-below")).toBeFalsy();
    // dragend clears the indicator and the in-flight record.
    first.listeners.dragend[0](dragEvent);
    expect(second.hasClass("chat-drop-above")).toBeFalsy();
    expect(chat.state.dragging).toBe(null);
  });

  it("dropping on another slot calls reorderChat once with a midpoint", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "POST", url: /\/api\/chats\/c1\/position$/,
        body: { id: "c1", position: 2.5 } },
    ]);
    await chat.refresh();
    const list = dom.getElementById("chat-list");
    const [first, second] = chatItems();
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    first.listeners.dragstart[0](dragEvent);
    // No API call during the drag itself.
    list.listeners.dragover[0]({
      dataTransfer: {}, preventDefault() {}, target: second,
      clientY: 20,
    });
    expect(positionCalls()).toHaveLength(0);
    // Drop below the second item: past the end -> last position + 1.
    list.listeners.drop[0]({
      dataTransfer: {}, preventDefault() {}, target: second,
      clientY: 20,
    });
    await flush();
    const calls = positionCalls();
    expect(calls).toHaveLength(1);
    expect(JSON.parse(calls[0].options.body)).toEqual({ position: 3 });
    // The indicator is cleared and the drag record is gone.
    expect(second.hasClass("chat-drop-below")).toBeFalsy();
    expect(chat.state.dragging).toBe(null);
  });

  it("dropping between two chats uses the midpoint position", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "POST", url: /\/api\/chats\/c1\/position$/,
        body: { id: "c1", position: 1.5 } },
    ]);
    await chat.refresh();
    const list = dom.getElementById("chat-list");
    const [first, second] = chatItems();
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    first.listeners.dragstart[0](dragEvent);
    // Drop above the second item: between c1 (1) and c2 (2) -> 1.5.
    list.listeners.drop[0]({
      dataTransfer: {}, preventDefault() {}, target: second,
      clientY: 2,
    });
    await flush();
    const calls = positionCalls();
    expect(calls).toHaveLength(1);
    expect(JSON.parse(calls[0].options.body)).toEqual({ position: 1.5 });
  });

  it("dropping a chat back in its own slot makes no API call", async () => {
    await setup();
    await chat.refresh();
    const list = dom.getElementById("chat-list");
    const [first] = chatItems();
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    first.listeners.dragstart[0](dragEvent);
    // Hover the dragged item itself: no indicator, and the drop is a
    // no-op (no reorder call).
    list.listeners.dragover[0]({
      dataTransfer: {}, preventDefault() {}, target: first,
      clientY: 20,
    });
    expect(first.hasClass("chat-drop-above")).toBeFalsy();
    expect(first.hasClass("chat-drop-below")).toBeFalsy();
    list.listeners.drop[0]({
      dataTransfer: {}, preventDefault() {}, target: first,
      clientY: 20,
    });
    await flush();
    expect(positionCalls()).toHaveLength(0);
    expect(chat.state.dragging).toBe(null);
  });

  it("a failed reorder shows the error and refreshes", async () => {
    let listCalls = 0;
    await setup([
      { method: "GET", url: "/api/chats", body: () => {
        listCalls++;
        return { chats: chatsFixture() };
      } },
      { method: "POST", url: /\/api\/chats\/c1\/position$/,
        status: 400, body: { error: "Position must be a number." } },
    ]);
    const list = dom.getElementById("chat-list");
    const [first, second] = chatItems();
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    first.listeners.dragstart[0](dragEvent);
    list.listeners.drop[0]({
      dataTransfer: {}, preventDefault() {}, target: second,
      clientY: 20,
    });
    await flush();
    await flush();
    expect(dom.getElementById("chat-message").textContent)
      .toContain("Position must be a number.");
    expect(dom.getElementById("chat-message").hasClass("error")).toBeTruthy();
    // The failure path refreshed the catalogue (two list calls total).
    expect(listCalls).toBe(2);
  });

  // -- optimistic in-place reorder on drop ---------------------------------

  it("a successful drop reorders the list optimistically without a refetch", async () => {
    let listCalls = 0;
    await setup([
      { method: "GET", url: "/api/chats", body: () => {
        listCalls++;
        return { chats: chatsFixture() };
      } },
      { method: "POST", url: /\/api\/chats\/c1\/position$/,
        body: { id: "c1", position: 3 } },
    ]);
    const list = dom.getElementById("chat-list");
    const [first, second] = chatItems();
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    first.listeners.dragstart[0](dragEvent);
    // Drop below the second item: past the end -> position 3. The
    // harness's fake elements have no layout, so the drop indicator
    // defaults to "above" for a low clientY; fire a dragover at the
    // item's lower half (clientY >= 12) so the drop lands below it,
    // exactly as a browser drop on the lower half would.
    list.listeners.dragover[0]({
      dataTransfer: {}, preventDefault() {}, target: second,
      clientY: 20,
    });
    expect(second.hasClass("chat-drop-below")).toBeTruthy();
    list.listeners.drop[0]({
      dataTransfer: {}, preventDefault() {}, target: second,
      clientY: 20,
    });
    await flush();
    // The list re-rendered in the new order immediately, with no stream
    // event and no refetch: the dragging tab does not wait for delivery.
    const items = chatItems();
    expect(items).toHaveLength(2);
    expect(items[0].dataset.chatId).toBe("c2");
    expect(items[1].dataset.chatId).toBe("c1");
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c2", "c1"]);
    expect(chat.state.chats.find((c) => c.id === "c1").position).toBe(3);
    expect(listCalls).toBe(1);
  });

  it("the optimistic update is idempotent with chat_reordered", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "POST", url: /\/api\/chats\/c1\/position$/,
        body: { id: "c1", position: 3 } },
    ]);
    await chat.refresh();
    const list = dom.getElementById("chat-list");
    const [first, second] = chatItems();
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    first.listeners.dragstart[0](dragEvent);
    // Drop below the second item (see the dragover note in the test
    // above: the harness has no layout, so clientY >= 12 means "below").
    list.listeners.dragover[0]({
      dataTransfer: {}, preventDefault() {}, target: second,
      clientY: 20,
    });
    list.listeners.drop[0]({
      dataTransfer: {}, preventDefault() {}, target: second,
      clientY: 20,
    });
    await flush();
    await flush();
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c2", "c1"]);
    // The server's chat_reordered event arrives with the same position
    // (the global channel delivers it cross-tab): applying it again
    // must not corrupt the order.
    streamStub.emit("chat_reordered", { chatId: "c1", position: 3 });
    const items = chatItems();
    expect(items).toHaveLength(2);
    expect(items[0].dataset.chatId).toBe("c2");
    expect(items[1].dataset.chatId).toBe("c1");
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c2", "c1"]);
  });

  it("a failed reorder snaps the list back to the server order", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "POST", url: /\/api\/chats\/c1\/position$/,
        status: 400, body: { error: "Position must be a number." } },
    ]);
    await chat.refresh();
    const list = dom.getElementById("chat-list");
    const [first, second] = chatItems();
    const dragEvent = { dataTransfer: {}, preventDefault() {} };
    first.listeners.dragstart[0](dragEvent);
    list.listeners.drop[0]({
      dataTransfer: {}, preventDefault() {}, target: second,
      clientY: 20,
    });
    await flush();
    await flush();
    // The optimistic update never ran (the API rejected the reorder), and
    // the refresh reconciled the list against the server's order.
    const items = chatItems();
    expect(items).toHaveLength(2);
    expect(items[0].dataset.chatId).toBe("c1");
    expect(items[1].dataset.chatId).toBe("c2");
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c1", "c2"]);
    expect(dom.getElementById("chat-message").hasClass("error")).toBeTruthy();
  });

  it("chat_reordered reorders the list in place", async () => {
    await setup();
    await chat.refresh();
    // The server moved c2 before c1 and published the new position.
    streamStub.emit("chat_reordered", { chatId: "c2", position: 0.5 });
    const items = chatItems();
    expect(items).toHaveLength(2);
    expect(items[0].dataset.chatId).toBe("c2");
    expect(items[1].dataset.chatId).toBe("c1");
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c2", "c1"]);
  });

  // -- cross-tab delivery via the global "chats" channel -------------------

  it("attaches the global chats channel when no chat is selected", async () => {
    await setup();
    await chat.refresh();
    // No chat selected: the single EventSource must be attached to the
    // global "chats" channel so chat_reordered events from other tabs
    // reach the list. attach(null) would leave it closed.
    expect(streamStub.attachedChannels).toContain("chats");
    expect(streamStub.attached).not.toContain(null);
  });

  it("chat_reordered on the global channel re-sorts the list", async () => {
    await setup();
    await chat.refresh();
    // The stream is attached to the global "chats" channel (no chat
    // selected) and another tab reordered c2: the event arrives on the
    // live channel and the list re-sorts without a refresh.
    expect(streamStub.attachedChannels).toContain("chats");
    streamStub.emit("chat_reordered", { chatId: "c2", position: 0.5 });
    const items = chatItems();
    expect(items).toHaveLength(2);
    expect(items[0].dataset.chatId).toBe("c2");
    expect(items[1].dataset.chatId).toBe("c1");
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c2", "c1"]);
  });

  // -- catalogue events: chat_created / chat_deleted ------------------------
  // Creation and deletion are push-driven on the global "chats"
  // channel: the handlers patch state.chats in place (no refetch), and
  // the initial GET /api/chats happens once per page load (ensureLoaded).

  it("ensureLoaded fetches the catalogue once per page load", async () => {
    await setup();
    await chat.ensureLoaded();
    await chat.ensureLoaded();
    const listGets = fetchMock.calls.filter((c) => c.method === "GET"
      && c.url === "/api/chats");
    expect(listGets).toHaveLength(1);
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c1", "c2"]);
  });

  it("chat_created inserts the chat in place without a refetch", async () => {
    await setup();
    // Another tab created a chat and published its record on the
    // global "chats" channel: the row inserts in position order.
    streamStub.emit("chat_created", {
      chatId: "c0", title: "Zeroth", position: 0.5,
    });
    const items = chatItems();
    expect(items).toHaveLength(3);
    expect(items[0].dataset.chatId).toBe("c0");
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c0", "c1", "c2"]);
    const listGets = fetchMock.calls.filter((c) => c.method === "GET"
      && c.url === "/api/chats");
    expect(listGets).toHaveLength(1);
  });

  it("chat_created is ignored for a chat already in the catalogue", async () => {
    await setup();
    await chat.refresh();
    // The creating tab applied the record optimistically; the server's
    // event may still arrive — applying it again must not duplicate.
    streamStub.emit("chat_created",
      { chatId: "c1", title: "Renamed", position: 1 });
    expect(chatItems()).toHaveLength(2);
    expect(chat.state.chats.find((c) => c.id === "c1").title)
      .toBe("First");
  });

  it("chat_deleted removes the row in place without a refetch", async () => {
    await setup();
    // Another tab deleted c1: its row leaves the list, no refetch.
    streamStub.emit("chat_deleted", { chatId: "c1" });
    const items = chatItems();
    expect(items).toHaveLength(1);
    expect(items[0].dataset.chatId).toBe("c2");
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c2"]);
    const listGets = fetchMock.calls.filter((c) => c.method === "GET"
      && c.url === "/api/chats");
    expect(listGets).toHaveLength(1);
  });

  it("chat_deleted on the selected chat drops the selection and closes its stream", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    expect(chat.state.selected).toBe("c1");
    // The open chat was deleted elsewhere: the selection drops, the
    // panels reset, and the chat's EventSource is closed (no lingering
    // stream).
    streamStub.emit("chat_deleted", { chatId: "c1" });
    expect(chat.state.selected).toBe(null);
    expect(dom.getElementById("chat-empty").hidden).toBeFalsy();
    expect(dom.getElementById("chat-thread").hidden).toBeTruthy();
    expect(messageDivs()).toHaveLength(0);
    expect(streamStub.closedKeys).toContain("chat:c1");
    // The "chats" channel stream is never touched by a chat deletion.
    expect(streamStub.closedKeys).not.toContain("channel:chats");
  });

  it("chat_deleted ignores an unknown chatId", async () => {
    await setup();
    await chat.refresh();
    streamStub.emit("chat_deleted", { chatId: "nope" });
    expect(chatItems()).toHaveLength(2);
    expect(chat.state.chats.map((c) => c.id)).toEqual(["c1", "c2"]);
  });

  it("chat_created / chat_deleted handlers guard a missing chatId", async () => {
    await setup();
    await chat.refresh();
    streamStub.emit("chat_created", { title: "No id" });
    streamStub.emit("chat_deleted", {});
    expect(chatItems()).toHaveLength(2);
  });

  it("selecting a chat keeps the chats channel live alongside the chat stream", async () => {
    // Multi-stream registry: attaching the chat stream is keyed by
    // chat:<id> and never touches the "chats" channel stream (and vice
    // versa). Both stay live so chat-list events (rename/reorder from
    // other tabs) keep reaching the list while a chat is open.
    await setup();
    await chat.refresh();
    expect(streamStub.attachedChannels).toContain("chats");
    await chat.open("c1");
    // With a chat selected the chat stream is live, so the per-chat
    // events (messages, turn state) keep flowing — and the chats
    // channel stream survives next to it.
    expect(streamStub.attached).toContain("c1");
    expect(streamStub.attachedChannels).toContain("chats");
    expect(streamStub.closedChannels).not.toContain("chats");
  });

  it("attaching the chat stream never closes another view's board channel", async () => {
    // Simultaneous live listeners: the board view holds its permanent
    // channel=board stream while the chat view is visible. The chat
    // view's attach() must not disturb it (no detach/reattach on view
    // switch — the registry keys every attachment independently).
    await setup();
    await chat.refresh();
    // Stand in for the board view's permanent attachment.
    streamStub.attachChannel("board");
    await chat.open("c1");
    expect(streamStub.attached).toContain("c1");
    expect(streamStub.attachedChannels).toContain("board");
    expect(streamStub.closedChannels).not.toContain("board");
    // A later refresh (view switch back to chat) re-attaches the chat
    // key as a no-op; the board stream is still untouched.
    await chat.refresh();
    expect(streamStub.attachedChannels).toContain("board");
    expect(streamStub.closedChannels).not.toContain("board");
  });

  // -- connection pile-up: closing the previous chat's stream on switch ----
  //
  // The registry keys every attachment independently and an attach() never
  // closes another key, so the chat view owns the bound: switching to a
  // different chat closes the previous chat:<id> stream. Without it every
  // visited chat keeps an EventSource alive until the browser's
  // per-origin connection cap (~6 on HTTP/1.x) stalls new requests —
  // including REST calls.

  it("closing a chat switch closes only the previous chat key", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: "/api/chats/c2",
        body: { id: "c2", title: "Second", created: 300, updated: 400,
                messages: [] } },
    ]);
    await chat.refresh();
    await chat.open("c1");
    expect(streamStub.attached).toEqual(["c1"]);
    // Switch to another chat: the previous chat's stream is closed and
    // exactly one chat stream is live afterwards.
    await chat.open("c2");
    expect(streamStub.closedKeys).toEqual(["chat:c1"]);
    expect(streamStub.attached).toEqual(["c2"]);
    // The global "chats" channel stream is never closed by a chat
    // switch: it is a single-key stream that must stay live.
    expect(streamStub.attachedChannels).toContain("chats");
    expect(streamStub.closedChannels).not.toContain("chats");
  });

  it("re-selecting the same chat does not close its stream", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    ]);
    await chat.refresh();
    await chat.open("c1");
    await chat.open("c1");
    expect(streamStub.closedKeys).toEqual([]);
    expect(streamStub.attached).toEqual(["c1"]);
  });

  it("deselecting the open chat closes its stream", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "DELETE", url: /\/api\/chats\/c1$/, body: { ok: true } },
      { method: "GET", url: "/api/chats",
        body: { chats: [{ ...CHATS[1] }] } },
    ]);
    await chat.refresh();
    await chat.open("c1");
    expect(streamStub.attached).toEqual(["c1"]);
    dom.getElementById("btn-delete-chat").click();
    await flush();
    confirmDialog.shadowRoot.querySelector(".modal-ok").click();
    await flush();
    await flush();
    // The selection is gone (deleted chat): its stream must not linger,
    // and the global "chats" channel takes over the list events.
    expect(chat.state.selected).toBe(null);
    expect(streamStub.closedKeys).toEqual(["chat:c1"]);
    expect(streamStub.attached).toEqual([]);
    expect(streamStub.attachedChannels).toContain("chats");
    expect(streamStub.closedChannels).not.toContain("chats");
  });

  it("refresh() drops the stale chat stream when the selection vanishes", async () => {
    // The selected chat is deleted in another tab: the next refresh
    // drops the selection and must close the stale chat stream, so the
    // deleted chat's EventSource does not linger.
    let listCalls = 0;
    await setup([
      { method: "GET", url: "/api/chats", body: () => {
        listCalls++;
        return { chats: listCalls === 1 ? chatsFixture() : [{ ...CHATS[1] }] };
      } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
    ]);
    await chat.refresh();
    await chat.open("c1");
    expect(streamStub.attached).toEqual(["c1"]);
    await chat.refresh();
    expect(chat.state.selected).toBe(null);
    expect(streamStub.closedKeys).toEqual(["chat:c1"]);
    expect(streamStub.attached).toEqual([]);
  });

  it("a chat switch never closes the board or chats channel streams", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: "/api/chats/c2",
        body: { id: "c2", title: "Second", created: 300, updated: 400,
                messages: [] } },
    ]);
    await chat.refresh();
    // Stand in for the board view's permanent attachment.
    streamStub.attachChannel("board");
    await chat.open("c1");
    await chat.open("c2");
    // Only the chat: key was closed; the single-key channel streams
    // (board, chats) stay live across the switch.
    expect(streamStub.closedKeys).toEqual(["chat:c1"]);
    expect(streamStub.closedChannels).toEqual([]);
    expect(streamStub.attachedChannels).toContain("board");
    expect(streamStub.attachedChannels).toContain("chats");
  });

  it("a chat switch through the real registry leaves one live chat stream", async () => {
    // End-to-end through events.js's registry (fake EventSource): clicking
    // through two chats opens one chat stream at a time and closes the
    // previous one's EventSource, so the connection count stays bounded
    // (the browser's ~6-per-origin cap is what the pile-up exhausted).
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: "/api/chats/c2",
        body: { id: "c2", title: "Second", created: 300, updated: 400,
                messages: [] } },
    ]);
    const sources = [];
    ctx.EventSource = class FakeEventSource {
      constructor(url) {
        this.url = url;
        this.closed = false;
        sources.push(this);
      }
      addEventListener() {}
      close() { this.closed = true; }
    };
    const stream = ctx.createEventStream({ api: ctx.api });
    chat = ctx.createChatModule({
      api: ctx.api, el: {
        chatList: dom.getElementById("chat-list"),
        chatEmpty: dom.getElementById("chat-empty"),
        chatThread: dom.getElementById("chat-thread"),
        chatTitle: dom.getElementById("chat-title"),
        chatContextMeter: dom.getElementById("chat-context-meter"),
        chatMessages: dom.getElementById("chat-messages"),
        chatInput: dom.getElementById("chat-input"),
        chatMessage: dom.getElementById("chat-message"),
        btnSendChat: dom.getElementById("btn-send-chat"),
        btnDeleteChat: dom.getElementById("btn-delete-chat"),
        btnStopChat: dom.getElementById("btn-stop-chat"),
      },
      confirm: (message, options) => confirmDialog.ask(message, options),
      stream,
    });
    chat.wire();
    await chat.refresh();
    await chat.open("c1");
    await chat.open("c2");
    const chatStreams = sources.filter((s) => /chatId=/.test(s.url));
    expect(chatStreams.map((s) => s.url))
      .toEqual(["/api/events?chatId=c1", "/api/events?chatId=c2"]);
    // Exactly one chat stream is live; the first one was closed on switch.
    expect(chatStreams[0].closed).toBeTruthy();
    expect(chatStreams[1].closed).toBeFalsy();
    // The global "chats" channel stream (and only it) stays live.
    expect(sources.filter((s) => !s.closed).map((s) => s.url))
      .toEqual(["/api/events?channel=chats", "/api/events?chatId=c2"]);
  });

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

  // -- lazy windowed rendering --------------------------------------------
  //
  // The full transcript stays in state.allMessages, but only the last
  // CHAT_WINDOW_SIZE (100) messages are rendered initially; older
  // chunks are prepended on scroll-up (rAF-throttled scroll handler,
  // chat-window.js) with a scroll-position delta restore. The window
  // only grows — no DOM trimming.

  // A chat with `count` alternating user/assistant messages, seqs 1..count.
  function bigChatFixture(count) {
    const messages = [];
    for (let i = 1; i <= count; i++) {
      messages.push({ seq: i, role: i % 2 === 1 ? "user" : "assistant",
        content: "message " + i });
    }
    return { id: "c1", title: "First", created: 100, updated: 200,
      messages };
  }

  // Fires a scroll event on the message container and lets the
  // rAF-throttled handler run (the vm context's requestAnimationFrame
  // is a setTimeout stand-in, so a real timer tick — not the
  // setImmediate-based flush() — must elapse).
  async function scrollArea(area) {
    area.dispatchEvent({ type: "scroll" });
    await new Promise((resolve) => setTimeout(resolve, 0));
  }

  it("renders only the latest window of a long chat, pinned to the bottom", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: bigChatFixture(250) },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const area = dom.getElementById("chat-messages");
    // Only the last 100 messages are in the DOM; the full transcript is
    // retained in state for the prepend path.
    expect(messageDivs()).toHaveLength(100);
    expect(chat.state.allMessages).toHaveLength(250);
    expect(chat.state.renderedFrom).toBe(150);
    // The oldest rendered message is seq 151 (window start), the newest
    // is seq 250 — oldest-to-newest within the window.
    expect(messageDivs()[0].textContent).toContain("message 151");
    expect(messageDivs()[99].textContent).toContain("message 250");
    // The view lands at the bottom.
    expect(area.scrollTop).toBe(area.scrollHeight);
  });

  it("prepends the previous chunk on scroll-up without moving the view", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: bigChatFixture(250) },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const area = dom.getElementById("chat-messages");
    // Simulate a scrollable thread: each message bubble is 60px tall.
    area._childHeight = 60;
    area.clientHeight = 100;
    // The user scrolled up near the top of the loaded window (inside
    // the 600px prepend margin) but is far from the bottom.
    area.scrollTop = 300;
    const prevHeight = area.scrollHeight;
    await scrollArea(area);
    // The previous 100-message chunk was prepended in order.
    expect(messageDivs()).toHaveLength(200);
    expect(messageDivs()[0].textContent).toContain("message 51");
    expect(chat.state.renderedFrom).toBe(50);
    // The scroll position was restored by delta: the content above the
    // viewport grew by 100*60px and scrollTop grew by the same amount,
    // so the same messages stay under the viewport.
    expect(area.scrollHeight).toBe(prevHeight + 100 * 60);
    expect(area.scrollTop).toBe(300 + 100 * 60);
  });

  it("repeated scroll-ups load chunks until the oldest message, then stop", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: bigChatFixture(250) },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const area = dom.getElementById("chat-messages");
    area._childHeight = 60;
    area.clientHeight = 100;
    // First prepend: the full previous window (100 messages).
    area.scrollTop = 100;
    await scrollArea(area);
    expect(messageDivs()).toHaveLength(200);
    expect(chat.state.renderedFrom).toBe(50);
    // Second prepend: only the remaining 50 messages; the window is
    // exhausted and renderedFrom reaches 0.
    area.scrollTop = 100;
    await scrollArea(area);
    expect(messageDivs()).toHaveLength(250);
    expect(messageDivs()[0].textContent).toContain("message 1");
    expect(chat.state.renderedFrom).toBe(0);
    // History exhausted: the scroll listener is detached, so further
    // scrolls do nothing.
    const height = area.scrollHeight;
    area.scrollTop = 0;
    await scrollArea(area);
    expect(messageDivs()).toHaveLength(250);
    expect(area.scrollHeight).toBe(height);
  });

  it("does not prepend while scrolled away from the top", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: bigChatFixture(250) },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const area = dom.getElementById("chat-messages");
    area._childHeight = 60;
    area.clientHeight = 100;
    // Inside the loaded window but beyond the 600px prepend margin.
    area.scrollTop = 2000;
    await scrollArea(area);
    expect(messageDivs()).toHaveLength(100);
    expect(chat.state.renderedFrom).toBe(150);
  });

  it("a live message while scrolled up appends without yanking the view", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: bigChatFixture(250) },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const area = dom.getElementById("chat-messages");
    area._childHeight = 60;
    area.clientHeight = 100;
    // The fake DOM grows scrollHeight only when children are appended
    // (by _childHeight at append time), so setting _childHeight AFTER
    // the render does not retroactively grow it. Recompute it manually
    // so the geometry matches a real browser: 100 messages * 60px.
    area.scrollHeight = 100 * 60;
    // The user is scrolled up reading history (far from the bottom).
    // scrollHeight is 6000, so 300 is far from the bottom
    // (6000 - 300 - 100 >> the 40px stick threshold). The fake DOM does
    // not clamp scrollTop, so the assignment sticks.
    area.scrollTop = 300;
    streamStub.emit("message", { chatId: "c1", seq: 251, role: "assistant",
      content: "streaming" });
    // The new message appends at the bottom; the scroll position is
    // untouched (stick-to-bottom does not fire away from the bottom).
    expect(messageDivs()[100].textContent).toContain("streaming");
    expect(area.scrollTop).toBe(300);
    // Scrolling back down shows it: the retained transcript grew too.
    expect(chat.state.allMessages).toHaveLength(251);
    expect(chat.state.allMessages[250].seq).toBe(251);
  });

  it("a reconnect refetch resets the window to the latest messages", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: bigChatFixture(250) },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const area = dom.getElementById("chat-messages");
    area._childHeight = 60;
    area.clientHeight = 100;
    // Prepend one chunk so renderedFrom is no longer at the window end.
    area.scrollTop = 100;
    await scrollArea(area);
    expect(chat.state.renderedFrom).toBe(50);
    // The reconnect refetch re-renders the full list: the window resets
    // to the latest 100 and the view re-pins to the bottom.
    const messages = bigChatFixture(250).messages;
    streamStub.emit("reconnect", { chatId: "c1", messages, turnRunning: false });
    expect(messageDivs()).toHaveLength(100);
    expect(chat.state.renderedFrom).toBe(150);
    expect(messageDivs()[0].textContent).toContain("message 151");
    expect(area.scrollTop).toBe(area.scrollHeight);
  });

  it("switching chats mid-scroll-up leaves no stale chunks", async () => {
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: bigChatFixture(250) },
      { method: "GET", url: "/api/chats/c2", body: CHAT_C1 },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const area = dom.getElementById("chat-messages");
    area._childHeight = 60;
    area.clientHeight = 100;
    // Prepend one chunk of c1's history.
    area.scrollTop = 100;
    await scrollArea(area);
    expect(messageDivs()).toHaveLength(200);
    // Switch to c2 (2 messages): the thread is rebuilt from scratch.
    dom.getElementById("chat-list").children[1].children[0].click();
    await flush();
    expect(chat.state.selected).toBe("c2");
    expect(messageDivs()).toHaveLength(2);
    expect(chat.state.allMessages).toHaveLength(2);
    expect(chat.state.renderedFrom).toBe(0);
    // The detached scroll listener means a stray scroll event on the
    // new (short) thread cannot prepend anything.
    area.scrollTop = 0;
    await scrollArea(area);
    expect(messageDivs()).toHaveLength(2);
  });

  it("a prepended tool bubble restores its expansion state", async () => {
    const toolMessages = [];
    for (let i = 1; i <= 150; i++) {
      toolMessages.push(i % 2 === 0
        ? { seq: i, role: "user", content: "question " + i }
        : { seq: i, role: "tool", content: "result " + i });
    }
    await setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: {
        id: "c1", title: "First", created: 100, updated: 200,
        messages: toolMessages,
      } },
    ]);
    await chat.refresh();
    dom.getElementById("chat-list").children[0].children[0].click();
    await flush();
    const area = dom.getElementById("chat-messages");
    area._childHeight = 60;
    area.clientHeight = 100;
    // Prepend the previous chunk (seqs 1..50 land in the DOM).
    area.scrollTop = 100;
    await scrollArea(area);
    expect(messageDivs()).toHaveLength(150);
    // The oldest prepended message is seq 1 (a tool result bubble).
    // The fake DOM does not upgrade custom elements on fragment insert
    // (a real browser would), so upgrade it explicitly here.
    const first = messageDivs()[0];
    const bubble = first.find((c) => c.tagName === "TOOL-BUBBLE");
    expect(bubble).toBeTruthy();
    dom.customElements.upgrade(bubble);
    expect(bubble.expanded).toBeFalsy();
    // Expanding it records the seq in expandedSeqs; the expansion
    // survives a full re-render (reconnect refetch) because the
    // expandedSeqs contract is intact for prepended messages.
    bubble.click();
    expect(bubble.expanded).toBeTruthy();
    expect(chat.state.expandedSeqs.has(1)).toBeTruthy();
    streamStub.emit("reconnect", { chatId: "c1", messages: toolMessages,
      turnRunning: false });
    // The refetch re-renders the latest 100 (seqs 51..150); seq 1 is
    // outside the window, so expand a bubble inside it instead (seq 51,
    // a tool result).
    const inWindow = messageDivs()[0].find(
      (c) => c.tagName === "TOOL-BUBBLE");
    dom.customElements.upgrade(inWindow);
    inWindow.click();
    expect(chat.state.expandedSeqs.has(51)).toBeTruthy();
    // Prepend again: the re-rendered bubble for seq 51 is rebuilt from
    // the retained transcript and restores its expansion.
    area.scrollTop = 100;
    await scrollArea(area);
    const rebuilt = messageDivs()[0].find(
      (c) => c.tagName === "TOOL-BUBBLE");
    expect(rebuilt.expanded).toBeTruthy();
  });

  // -- Watch-pending banner and stick-to-bottom scroll ----------------------
  // The chat is parked on a watch (chat parks on a watch of a feature or
  // goal): the engine publishes watch_parked and setWatchPending(true)
  // shows the waiting banner. The banner #chat-watch-pending is a
  // SIBLING of the scroll container #chat-messages inside .chat-scroll,
  // a fixed-height flex column; #chat-messages is flex: 1; min-height: 0.
  // Showing the banner therefore SHRINKS #chat-messages's clientHeight
  // by the banner's box height while scrollTop is untouched — a pure
  // layout shift no script causes. Before the scroll guard existed
  // (dom.js createScrollBottomGuard), a bottom-pinned view rode the
  // banner's height above the bottom and stayed unpinned, so the next
  // streamed message was not followed either.
  //
  // The harness's fake DOM ignores CSS (no automatic reflow), so the
  // test applies the browser's layout delta by hand at the moment the
  // banner toggles: clientHeight changes by the banner's box height.
  describe("watch-pending banner does not unpin a bottom-pinned view", () => {
    // Layout the fake DOM would never compute on its own (it ignores
    // CSS), so the wrapper applies it by hand:
    //   - AREA_HEIGHT: the container's clientHeight with the banner
    //     hidden.
    //   - BANNER_HEIGHT: the banner's box height when shown (the
    //     wrapper fires the recorded ResizeObserver alongside the
    //     delta, like a browser). .chat-watch-pending is padding
    //     6px+6px + 1px border top+bottom + the 0.8rem line box
    //     (~15px), plus the Cancel-watch button that pairs with it
    //     (un-hidden by the same toggle). Its text wraps on a narrow
    //     chat column, so the line + button stack: ~30px of content
    //     + 12px padding + 2px border ≈ 44px. That exceeds
    //     SCROLL_BOTTOM_THRESHOLD (40px), so without a re-pin the
    //     pinned view is pushed OUT of the "at the bottom" band and
    //     the next streamed message is not followed either.
    //
    // Baseline fire: a real browser delivers one observer callback
    // right after observe() (initial observation), which is what
    // records the container's pre-banner height as the guard's
    // baseline. Tests fire that initial callback (fireBaseline())
    // after setting up the pinned geometry and before any toggle, so
    // the guard compares against the correct pre-change height.
    const AREA_HEIGHT = 100;
    const BANNER_HEIGHT = 44;
    // A 300px-tall transcript in a 100px window: pinned at scrollTop
    // 200. Bubbles are 60px each so appends grow scrollHeight by 60.
    function pinToBottom(area) {
      area._childHeight = 60;
      area.clientHeight = AREA_HEIGHT;
      area.scrollHeight = 300;
      area.scrollTop = 200;
      fireBaseline(area);
    }

    // The browser's initial observer callback after observe(): lets
    // the guard record the pre-change clientHeight as its baseline.
    function fireBaseline(area) {
      if (area._resizeObserver) area._resizeObserver.fire();
    }

    // The banner's hidden-attribute toggle, wrapped with the layout
    // consequence a real browser computes at the exact moment the
    // attribute flips: clientHeight changes by the banner's box
    // height; scrollHeight and scrollTop are untouched. The wrapper
    // is the seam the fix hooks: after the hand-applied delta lands,
    // it fires the container's ResizeObserver (harness seam — the
    // fake records it on the element during observe()), which is the
    // hook the production scroll guard (dom.js createScrollBottom-
    // Guard) uses to re-pin a view that was at the bottom beforehand.
    function withBannerLayout(banner, area, fn) {
      const before = banner.hidden;
      fn();
      if (banner.hidden !== before) {
        area.clientHeight = banner.hidden
          ? AREA_HEIGHT
          : AREA_HEIGHT - BANNER_HEIGHT;
        if (area._resizeObserver) area._resizeObserver.fire();
      }
    }

    async function setupPinnedChat() {
      await setup([
        { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
        { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      ]);
      await chat.refresh();
      dom.getElementById("chat-list").children[0].children[0].click();
      await flush();
      const area = dom.getElementById("chat-messages");
      pinToBottom(area);
      return area;
    }

    it("keeps the view pinned to the bottom when the banner appears on watch_parked", async () => {
      const area = await setupPinnedChat();
      expect(ctx.isAtBottom(area)).toBeTruthy();
      const banner = dom.getElementById("chat-watch-pending");
      // The production path: the engine parks the turn on a watch and
      // publishes watch_parked; setWatchPending(true) shows the banner.
      // The emit runs inside the layout wrapper so the container-height
      // delta lands at the exact moment the attribute flips — which is
      // when a browser recomputes the flex layout.
      withBannerLayout(banner, area, () => {
        streamStub.emit("watch_parked", {
          chatId: "c1", name: "goal_watch", target: "g9", until: "done",
        });
      });
      expect(banner.hidden).toBeFalsy();
      // The view must remain at the bottom of the (now shorter)
      // container: the guard re-pins on the container resize, so the
      // distance from the bottom is zero rather than BANNER_HEIGHT px
      // above it (the old break).
      const distanceFromBottom = area.scrollHeight - area.scrollTop
        - area.clientHeight;
      if (distanceFromBottom !== 0) {
        throw new Error(
          "watch-pending banner unpinned the bottom-pinned view: distance "
          + "from bottom is " + distanceFromBottom + "px after the banner "
          + "appeared (threshold " + ctx.SCROLL_BOTTOM_THRESHOLD
          + "px); no code re-pins on the banner's layout shift");
      }
    });

    it("keeps the view pinned when the banner appears on chat open with a parked chat", async () => {
      // The same break on the other production entry point: opening a
      // chat whose server record carries watchPending=true shows the
      // banner through open()'s setWatchPending(chat.watchPending),
      // right after renderMessages's land-at-bottom.
      await setup([
        { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
        { method: "GET", url: "/api/chats/c1", body: {
          ...CHAT_C1, watchPending: true,
        } },
      ]);
      await chat.refresh();
      const banner = dom.getElementById("chat-watch-pending");
      const area = dom.getElementById("chat-messages");
      // The open click drives the real path: open() fetches the
      // record, renderMessages lands the view at the bottom, and
      // setWatchPending(chat.watchPending) shows the banner.
      dom.getElementById("chat-list").children[0].children[0].click();
      await flush();
      // First assert the production trigger: the open path really
      // shows the banner for a parked record.
      expect(banner.hidden).toBeFalsy();
      // The fake DOM does not run flex layout, so apply by hand what
      // the browser computes once the banner is visible: the
      // container's clientHeight shrinks by the banner's box height
      // while scrollTop is untouched. Start from a browser-
      // consistent pinned view (renderMessages left the view at the
      // bottom; the fake DOM's scrollBottom does not clamp, so
      // normalize to the real-browser pinned position first).
      area._childHeight = 60;
      area.clientHeight = AREA_HEIGHT;
      area.scrollHeight = 300;
      area.scrollTop = 300 - AREA_HEIGHT;
      // The guard's initial-observation baseline (pre-banner height)
      // lands before the delta, like the browser's observe() callback.
      fireBaseline(area);
      area.clientHeight = AREA_HEIGHT - BANNER_HEIGHT;
      // Fire the resize seam like withBannerLayout does: a browser
      // notifies the scroll guard of the container resize the moment
      // the banner becomes visible.
      if (area._resizeObserver) area._resizeObserver.fire();
      await flush();
      const distanceFromBottom = area.scrollHeight - area.scrollTop
        - area.clientHeight;
      if (distanceFromBottom !== 0) {
        throw new Error(
          "opening a parked chat unpinned the bottom-pinned view: "
          + "distance from bottom is " + distanceFromBottom + "px after "
          + "the banner appeared (threshold "
          + ctx.SCROLL_BOTTOM_THRESHOLD + "px)");
      }
    });

    it("follows the next streamed message after the banner appeared", async () => {
      const area = await setupPinnedChat();
      const banner = dom.getElementById("chat-watch-pending");
      // Banner appears on watch_parked, with its layout delta applied
      // at the toggle moment (see the wrapper comment above).
      withBannerLayout(banner, area, () => {
        streamStub.emit("watch_parked", {
          chatId: "c1", name: "goal_watch", target: "g9", until: "done",
        });
      });
      // The chat can still emit while parked (tool progress lands as
      // message events). A view that was pinned before the banner
      // appeared must still be followed.
      streamStub.emit("message", { chatId: "c1", seq: 3, role: "assistant",
        content: "progress while parked" });
      await flush();
      // appendMessage re-pins only when isAtBottom was true at append
      // time. With the re-pin on the banner toggle the view is still
      // at the bottom, so the append is followed; this assertion pins
      // the contract end-to-end (before the fix the banner's 44px
      // displacement exceeded the 40px threshold and the append never
      // re-pinned).
      if (area.scrollTop !== area.scrollHeight) {
        throw new Error(
          "streamed message not followed after the watch-pending banner "
          + "appeared: scrollTop is " + area.scrollTop + ", bottom is "
          + area.scrollHeight + " (the banner's layout shift unpinned "
          + "the view and no re-pin restored it)");
      }
    });

    it("keeps the view pinned when the banner hides again", async () => {
      // Open the chat already parked (server record carries
      // watchPending=true), so the Cancel-watch button is wired up
      // from the start — that is the production hide path this test
      // exercises.
      await setup([
        { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
        { method: "GET", url: "/api/chats/c1", body: {
          ...CHAT_C1, watchPending: true,
        } },
        { method: "POST", url: /\/api\/chats\/c1\/cancel-watch$/,
          body: { ...CHAT_C1, watchPending: false } },
      ]);
      await chat.refresh();
      const banner = dom.getElementById("chat-watch-pending");
      const area = dom.getElementById("chat-messages");
      // The open click runs the real path: renderMessages lands the
      // view at the bottom, setWatchPending(true) shows the banner.
      dom.getElementById("chat-list").children[0].children[0].click();
      await flush();
      expect(banner.hidden).toBeFalsy();
      // Normalize to a browser-consistent pinned position with the
      // banner's height ALREADY accounted for (the open path showed
      // the banner; the fake DOM's scrollBottom does not clamp), then
      // record the guard's baseline, like the chat-open test above.
      area._childHeight = 60;
      area.clientHeight = AREA_HEIGHT - BANNER_HEIGHT;
      area.scrollHeight = 300;
      area.scrollTop = 300 - (AREA_HEIGHT - BANNER_HEIGHT);
      fireBaseline(area);
      // Hiding the banner GROWS the container's clientHeight back.
      // The guard's invariant: a view pinned before the layout change
      // stays pinned after it — in BOTH directions. Without the
      // re-pin the view would be left BANNER_HEIGHT px BELOW the
      // (moved) bottom: a downward jump.
      // The real production hide path: the user clicks Cancel watch,
      // the server answers with watchPending=false, and
      // setWatchPending(false) hides the banner. The hide is an async
      // round-trip, so the layout consequence cannot be wrapped around
      // the click synchronously (the attribute has not flipped yet at
      // the wrapper's post-click check). Instead: run the click, let
      // the handler complete, then apply by hand what the browser
      // computes once the attribute flips — the same pattern as the
      // chat-open test above.
      dom.getElementById("btn-cancel-watch").click();
      await flush();
      if (!banner.hidden) {
        throw new Error("Cancel watch did not hide the watch-pending banner");
      }
      // The browser's layout consequence of the hide, applied by hand
      // (the fake DOM does not run flex layout): clientHeight grows
      // back by the banner's height, then the guard's resize seam
      // fires — exactly like the chat-open test does for the show.
      area.clientHeight = AREA_HEIGHT;
      if (area._resizeObserver) area._resizeObserver.fire();
      await flush();
      const distanceFromBottom = area.scrollHeight - area.scrollTop
        - area.clientHeight;
      if (distanceFromBottom !== 0) {
        throw new Error(
          "hiding the watch-pending banner unpinned the view: distance "
          + "from bottom is " + distanceFromBottom + "px after the banner "
          + "disappeared (threshold " + ctx.SCROLL_BOTTOM_THRESHOLD
          + "px)");
      }
    });

    it("does not yank a scrolled-up view when the banner appears", async () => {
      const area = await setupPinnedChat();
      // Scroll up to read history: the view sits well inside the
      // at-bottom threshold band before the layout change.
      area.scrollTop = 60;
      fireBaseline(area);
      const banner = dom.getElementById("chat-watch-pending");
      withBannerLayout(banner, area, () => {
        streamStub.emit("watch_parked", {
          chatId: "c1", name: "goal_watch", target: "g9", until: "done",
        });
      });
      expect(banner.hidden).toBeFalsy();
      // Stick-to-bottom semantics: pinning is only applied if the
      // view was at the bottom BEFORE the change. A scrolled-up view
      // keeps its absolute position — the guard must not move it.
      if (area.scrollTop !== 60) {
        throw new Error(
          "banner layout shift yanked a scrolled-up view: scrollTop "
          + "moved from 60 to " + area.scrollTop
          + " (pinning must only apply to a view that was at the "
          + "bottom before the change)");
      }
    });

    it("keeps a pinned view pinned when the queue strip toggles", async () => {
      const area = await setupPinnedChat();
      const strip = dom.getElementById("chat-queue-strip");
      // Audit finding: #chat-queue-strip is a SIBLING BELOW
      // .chat-scroll (outside the scroll container), so toggling it
      // does NOT change #chat-messages's clientHeight — the guard
      // cannot be triggered by it. Proven here: the toggle runs with
      // no resize fire on the area, and the pinned view stays put.
      streamStub.emit("queued", { chatId: "c1", id: 7,
        text: "queued while busy", created: 3 });
      await flush();
      expect(strip.hidden).toBeFalsy();
      if (area._resizeObserver) area._resizeObserver.fire();
      await flush();
      const distanceFromBottom = area.scrollHeight - area.scrollTop
        - area.clientHeight;
      if (distanceFromBottom !== 0) {
        throw new Error(
          "queue-strip toggle unpinned the view: distance from bottom "
          + "is " + distanceFromBottom + "px (the strip lives outside "
          + "the scroll container and must not affect the pin)");
      }
    });

    it("keeps a pinned view pinned when the attachment tray toggles", async () => {
      const area = await setupPinnedChat();
      const tray = dom.getElementById("chat-attachment-tray");
      // The vm context has no FileReader; the attachments module
      // resolves it lazily inside addFile, so install a synchronous
      // stub (same pattern as chat-attachments.test.js).
      if (!ctx.FileReader) {
        ctx.FileReader = class {
          readAsDataURL(file) {
            this.result = "data:" + file.type + ";base64," + file.data;
            if (this.onload) this.onload();
          }
        };
      }
      // Audit finding: #chat-attachment-tray is also a sibling BELOW
      // .chat-scroll (outside the scroll container), so toggling it
      // does NOT change #chat-messages's clientHeight either. Drive
      // the real production path: drop an image file on the chat
      // thread (chat-attachments.js onDrop).
      const dt = { types: ["Files"],
        files: [{ name: "dropped.png", type: "image/png", data: "abc123" }] };
      dom.getElementById("chat-thread").dispatchEvent({ type: "drop",
        dataTransfer: dt, preventDefault() {} });
      await flush();
      expect(tray.hidden).toBeFalsy();
      if (area._resizeObserver) area._resizeObserver.fire();
      await flush();
      const distanceFromBottom = area.scrollHeight - area.scrollTop
        - area.clientHeight;
      if (distanceFromBottom !== 0) {
        throw new Error(
          "attachment-tray toggle unpinned the view: distance from "
          + "bottom is " + distanceFromBottom + "px (the tray lives "
          + "outside the scroll container and must not affect the pin)");
      }
    });
  });
});

run();

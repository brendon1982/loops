"use strict";


// Tests for the chat list surface: catalogue rendering,
// keyboard-focusable items, selection, empty states, delete and
// new-chat flows, and list reconciliation (static/js/chat-list.js
// and the list/CRUD paths of static/js/chat.js).

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, CHATS, chatsFixture, messageDivs } =
  require("./chat-test-helpers.js");
const runsHelpers = require("./runs-test-helpers.js");

describe("Chat list: rendering, selection, empty states, delete/new", () => {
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
  // The name and the date stack in the shared two-line column inside the
  // item button: the title on the first line, the date on the second.
  // `chat-item-stack` is the chat-scope hook alongside the shared class;
  // the shared `.item-stack` (lists.css) supplies the column layout.
  const stack = button.find((c) => c.hasClass("chat-item-stack"));
  expect(stack).toBeTruthy();
  expect(stack.hasClass("item-stack")).toBeTruthy();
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
  // The li carries the item button plus the three-dots flyout trigger
  // (chat-list.js): still no per-row delete control or text.
  expect(li.children).toHaveLength(2);
  const rowMenu = li.children[1];
  expect(rowMenu.hasClass("chat-row-menu-button")).toBeTruthy();
  expect(li.text()).not.toContain("Delete");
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
  // No ghost of the deleted chat: messages, title and the thinking
  // placeholder are all cleared.
  expect(messageDivs()).toHaveLength(0);
  expect(dom.getElementById("chat-title").textContent).toBe("Chat");
  expect(acc.thinkingNodes).toHaveLength(0);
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

// The chat list and the runs list share the same two-line stack class
// (lists.css .item-stack); a structural lock so a future extraction or
// rename cannot silently drop the shared layout from one surface.
describe("Shared item-stack class: chat list and runs list", () => {
  it("both the chat list item and the runs list item carry item-stack", async () => {
    // The chat list item's stack span carries the shared .item-stack
    // class alongside the chat-scope hook (chat-item-stack).
    await require("./chat-test-helpers.js").setup();
    await acc.chat.refresh();
    const chatButton = dom.getElementById("chat-list")
      .children[0].children[0];
    const chatStack = chatButton.find((c) => c.hasClass("item-stack"));
    expect(chatStack).toBeTruthy();

    // The runs list item's stack span carries the same shared class.
    const runsHandles = runsHelpers.setup([{
      method: "GET", url: "/api/runs",
      body: { runs: [{
        id: "20261207-180000-000000--abc123def456", iterations: [1],
        modified: 1,
      }] },
    }]);
    await runsHandles.runs.refresh();
    const runButton = runsHelpers.runRows()[0].children[0];
    const runStack = runButton.find((c) => c.hasClass("item-stack"));
    expect(runStack).toBeTruthy();
    runsHelpers.afterEachHook();
  });
});

function messageDivs() {
  return dom.getElementById("chat-messages").children;
}


});

run();

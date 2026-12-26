"use strict";


// Tests for the subagent family's share of the parked chat state:
// subagent_parked / subagent_resumed drive the SAME waiting banner as
// the watch family (the UI state is parkable-set driven, not
// family-driven), and the stop affordances cover a subagent-parked
// chat exactly like a watch-parked one (static/js/chat.js watch
// wiring). Split out of chat-watch.test.js by area — same split
// protocol as the other per-area chat test modules.

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, CHATS, chatsFixture } =
  require("./chat-test-helpers.js");

describe("Chat watch: subagent family parked state", () => {
  let setup = require("./chat-test-helpers.js").setup;
  // Per-boot accessors: setup() refills the backing state on every
  // call, so read these inside each test (not at import time).
  const acc = require("./chat-test-helpers.js");
  let dom = acc.dom, ctx = acc.ctx, chat = acc.chat;
  let confirmDialog = acc.confirmDialog, fetchMock = acc.fetchMock,
    streamStub = acc.streamStub;
  const _setup = setup;
  setup = (routes) => {
    const p = _setup(routes);
    // Refresh synchronously: _setup() reassigns the backing state
    // before its first await, so callers see the new module even
    // without awaiting setup.
    dom = acc.dom; ctx = acc.ctx; chat = acc.chat;
    confirmDialog = acc.confirmDialog; fetchMock = acc.fetchMock;
    streamStub = acc.streamStub;
    return p;
  };

it("subagent_parked shows the waiting banner", async () => {
  await setup();
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  // The parked event shows the banner and the cancel affordance via
  // setWatchPending; the composer stays usable (a parked send queues).
  streamStub.emit("subagent_parked", { chatId: "c1" });
  await flush();
  expect(chat.state.watchPending).toBeTruthy();
  expect(dom.getElementById("chat-watch-pending").hidden).toBeFalsy();
  expect(dom.getElementById("btn-cancel-watch").hidden).toBeFalsy();
  expect(dom.getElementById("chat-input").disabled).toBeFalsy();
  // Events for OTHER chats never touch the selection.
  streamStub.emit("subagent_parked", { chatId: "c2" });
  await flush();
  expect(chat.state.watchPending).toBeTruthy();
});

it("subagent_resumed clears the waiting banner", async () => {
  await setup();
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  streamStub.emit("subagent_parked", { chatId: "c1" });
  await flush();
  expect(dom.getElementById("chat-watch-pending").hidden).toBeFalsy();
  // The delivery answered the parked batch: the banner clears.
  streamStub.emit("subagent_resumed", { chatId: "c1" });
  await flush();
  expect(chat.state.watchPending).toBeFalsy();
  expect(dom.getElementById("chat-watch-pending").hidden).toBeTruthy();
  // A foreign chat's event never clears the selection's state.
  streamStub.emit("subagent_parked", { chatId: "c1" });
  await flush();
  streamStub.emit("subagent_resumed", { chatId: "c2" });
  await flush();
  expect(chat.state.watchPending).toBeTruthy();
});

it("stop affordances cover a subagent-parked chat", async () => {
  // A chat record parked on a subagent call carries the same
  // watchPending flag (the server's parkable-set check): the Stop
  // button is visible without a running turn, exactly like the watch
  // family.
  const chatC1Pending = { ...CHAT_C1, watchPending: true };
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: chatC1Pending },
  ]);
  await chat.refresh();
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  expect(chat.state.watchPending).toBeTruthy();
  expect(dom.getElementById("btn-stop-chat").hidden).toBeFalsy();
  expect(dom.getElementById("btn-cancel-watch").hidden).toBeFalsy();
});

it("the cancel button posts the cancel and phrases a subagent termination", async () => {
  // The parked chat called a subagent; Stop posts the same
  // cancel-watch endpoint (the server handles both families). The
  // synthetic result wording comes from the server; the client's
  // status line names the terminated family.
  const subagentCall = {
    id: "call_s1", type: "function",
    function: { name: "subagent", arguments: '{"brief": "Audit it."}' },
  };
  const chatC1Pending = {
    ...CHAT_C1,
    watchPending: true,
    messages: CHAT_C1.messages.concat([
      { seq: 3, role: "assistant", content: "", tool_calls: [subagentCall] },
    ]),
  };
  const chatC1Cancelled = {
    ...chatC1Pending,
    watchPending: false,
    stopFlagged: false,
    messages: chatC1Pending.messages.concat([
      { seq: 4, role: "tool", tool_call_id: "call_s1",
        content: "Subagent terminated by the user. You may continue." },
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
  // The record re-renders: banner and affordances reset, and the
  // synthetic termination result is visible.
  expect(chat.state.watchPending).toBeFalsy();
  expect(dom.getElementById("chat-watch-pending").hidden).toBeTruthy();
  const bubbles = dom.querySelectorAll("tool-bubble");
  const terminated = bubbles.filter((b) => String(b.detail || "")
    .indexOf("Subagent terminated by the user") !== -1);
  expect(terminated).toHaveLength(1);
});

});

run();

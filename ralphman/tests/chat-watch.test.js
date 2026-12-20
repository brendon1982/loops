"use strict";


// Tests for watch parking: the watch-pending waiting state,
// cancel watch, the Stop button, watch_parked / watch_resumed
// events, and delivered watch results (static/js/chat.js watch
// wiring).

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, CHATS, chatsFixture, messageDivs } =
  require("./chat-test-helpers.js");

describe("Chat watch: pending state, cancel, park/resume events", () => {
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

it("shows the waiting indicator and keeps the composer usable when a chat opens with watchPending", async () => {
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
  // A parked chat is NOT busy-locked: the composer stays usable so
  // sends join the queue instead of being rejected.
  expect(dom.getElementById("btn-send-chat").disabled).toBeFalsy();
  expect(dom.getElementById("chat-input").disabled).toBeFalsy();
});

it("send() enqueues while a watch is pending", async () => {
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
  expect(posts).toHaveLength(1);
  // The parked send takes the busy path: the composer clears and the
  // `queued` strip row arrives via event, not a refetch.
  expect(dom.getElementById("chat-input").value).toBe("");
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
  // The composer stays usable while parked: sends enqueue.
  expect(dom.getElementById("btn-send-chat").disabled).toBeFalsy();
  expect(dom.getElementById("chat-input").disabled).toBeFalsy();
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
  // `watch_parked` on the chat's channel: the banner and Cancel
  // watch button follow from setWatchPending — no fetch. The
  // composer stays usable (a parked send enqueues).
  streamStub.emit("watch_parked", {
    chatId: "c1", name: "goal_watch", target: "g9", until: "done",
  });
  await flush();
  expect(chat.state.watchPending).toBeTruthy();
  expect(dom.getElementById("chat-watch-pending").hidden).toBeFalsy();
  expect(dom.getElementById("btn-send-chat").disabled).toBeFalsy();
  expect(dom.getElementById("chat-input").disabled).toBeFalsy();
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
  // clears the moment the result lands — no chat swap, reconnect, or
  // refetch needed.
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
  expect(dom.getElementById("btn-send-chat").disabled).toBeFalsy();
  expect(dom.getElementById("chat-input").disabled).toBeFalsy();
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

function messageDivs() {
  return dom.getElementById("chat-messages").children;
}


// -- Parked state: the subagent family drives the SAME waiting state -------
// The waiting state is parkable-set driven, not watch-family driven:
// the subagent family's push notifications drive the identical banner.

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

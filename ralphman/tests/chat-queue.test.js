"use strict";


// Tests for the queue strip: messages queued while a turn runs,
// mid-turn injection, queue_drained / queued / queue_removed
// events, and the strip's truncation and delete controls
// (static/js/chat-queue.js).

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, CHATS, chatsFixture, messageDivs } =
  require("./chat-test-helpers.js");

describe("Chat queue strip: enqueue, drain, remove, truncate", () => {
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

function messageDivs() {
  return dom.getElementById("chat-messages").children;
}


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


});

run();

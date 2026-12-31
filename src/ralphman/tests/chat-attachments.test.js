"use strict";

// Tests for the chat attachment experience (static/js/chat-attachments.js
// plus its wiring in chat.js / chat-messages.js / api.js): the pending
// tray, the three attach paths (paperclip file input, drag-and-drop onto
// the chat pane, clipboard paste), the lightbox preview, the send
// payload, and the in-thread thumbnails on sent user bubbles.

const { describe, it, expect, buildDom, installFetch, run, flush } = require("./harness.js");
const { loadClientModules, assembleIndexHtml } = require("./load.js");

const INDEX_HTML = assembleIndexHtml();

const CHATS = [
  { id: "c1", title: "First", created: 100, updated: 200, position: 1 },
  { id: "c2", title: "Second", created: 300, updated: 400, position: 2 },
];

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

// A user message carrying one image attachment (the shape the server
// persists and returns in the history).
const CHAT_C1_WITH_ATTACHMENT = {
  id: "c1", title: "First", created: 100, updated: 200,
  messages: [
    { seq: 1, role: "user", content: "look at this",
      attachments: [{ name: "shot.png", mime: "image/png", data: "abc123" }] },
    { seq: 2, role: "assistant", content: "nice" },
  ],
};

describe("Chat attachments", () => {
  let dom, ctx, chat, fetchMock;

  function setup(routes) {
    ctx = loadClientModules();
    // Install the toast timer shim BEFORE buildDom so the <toast-host>
    // upgrade picks it up; no real timer is ever waited on
    // (chat-test-helpers.js pattern).
    const toastTimers = require("./chat-test-helpers.js").makeToastTimerShim();
    ctx.window._toastScheduler = toastTimers.schedule;
    ctx.window._toastCanceller = toastTimers.cancel;
    dom = buildDom(INDEX_HTML);
    ctx.document = dom;
    // The vm context has no FileReader; the module resolves it lazily
    // inside addFile, so installing the stub before booting is enough.
    // readAsDataURL is synchronous: onload fires immediately with a
    // deterministic data URL derived from the fake file's fields.
    ctx.FileReader = class {
      readAsDataURL(file) {
        this.result = "data:" + file.type + ";base64," + file.data;
        if (this.onload) this.onload();
      }
    };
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
      btnSendChat: dom.getElementById("btn-send-chat"),
      btnDeleteChat: dom.getElementById("btn-delete-chat"),
      btnStopChat: dom.getElementById("btn-stop-chat"),
    };
    chat = ctx.createChatModule({
      api: ctx.api, el,
      confirm: (message, options) => Promise.resolve(true),
      stream: { attach() {}, attachChannel() {}, subscribe() {},
                unsubscribe() {}, close() {} },
    });
    chat.wire();
  }

  // -- helpers ---------------------------------------------------------------

  function tray() { return dom.getElementById("chat-attachment-tray"); }
  function overlay() { return dom.getElementById("chat-drop-overlay"); }
  function lightbox() { return dom.getElementById("chat-lightbox"); }
  function lightboxImg() { return dom.getElementById("chat-lightbox-img"); }
  function fileInput() { return dom.getElementById("chat-file-input"); }

  function fakeImage(name, type, data) {
    return { name: name || "shot.png", type: type || "image/png",
             data: data || "abc123" };
  }

  // Attaches one image through the paperclip path: the file input's
  // files list is set directly (the fake DOM has no file picker) and a
  // change event is dispatched.
  function attachViaFileInput(file) {
    const input = fileInput();
    input.files = [file];
    input.dispatchEvent({ type: "change" });
  }

  function trayChips() {
    return tray().querySelectorAll(".chat-attachment-chip");
  }

  function toastHost() { return dom.querySelector("toast-host"); }
  function toastCards() {
    const host = toastHost();
    return host ? host.shadowRoot.querySelector(".toast-stack").children : [];
  }
  function toastTexts() {
    return Array.prototype.map.call(toastCards(), (card) =>
      card.querySelector(".toast-text").textContent);
  }

  function sendPosts() {
    return fetchMock.calls.filter((c) => c.method === "POST"
      && /\/api\/chats\/c1\/messages$/.test(c.url));
  }

  async function openChat(id) {
    await chat.refresh();
    const index = id === "c1" ? 0 : 1;
    dom.getElementById("chat-list").children[index].children[0].click();
    await flush();
  }

  // -- paperclip path ---------------------------------------------------------

  it("the paperclip button opens the file picker", async () => {
    setup();
    let clicks = 0;
    fileInput().addEventListener("click", () => { clicks++; });
    dom.getElementById("btn-attach-file").click();
    expect(clicks).toBe(1);
  });

  it("picking an image adds a tray chip and resets the input value", async () => {
    setup();
    await openChat("c1");
    attachViaFileInput(fakeImage("photo.png"));
    expect(tray().hidden).toBeFalsy();
    const chips = trayChips();
    expect(chips).toHaveLength(1);
    expect(chips[0].querySelector(".chat-attachment-name").textContent)
      .toBe("photo.png");
    // The input's value is reset so picking the same file twice still
    // fires change.
    expect(fileInput().value).toBe("");
  });

  it("rejects a non-image file with a clear message", async () => {
    setup();
    await openChat("c1");
    attachViaFileInput({ name: "notes.txt", type: "text/plain", data: "x" });
    const card = toastCards()[0];
    expect(card.querySelector(".toast-text").textContent)
      .toContain("notes.txt");
    expect(card.hasClass("error")).toBeTruthy();
    // Nothing was attached: the tray stays hidden.
    expect(tray().hidden).toBeTruthy();
  });

  it("removing a chip empties the tray and hides it", async () => {
    setup();
    await openChat("c1");
    attachViaFileInput(fakeImage("a.png"));
    attachViaFileInput(fakeImage("b.png"));
    expect(trayChips()).toHaveLength(2);
    // Remove the first chip; the second survives and the tray stays up.
    trayChips()[0].querySelector(".chat-attachment-remove").click();
    expect(trayChips()).toHaveLength(1);
    expect(tray().hidden).toBeFalsy();
    expect(trayChips()[0].querySelector(".chat-attachment-name").textContent)
      .toBe("b.png");
    // Removing the last chip hides the tray.
    trayChips()[0].querySelector(".chat-attachment-remove").click();
    expect(tray().hidden).toBeTruthy();
  });

  // -- lightbox ----------------------------------------------------------------

  it("clicking a tray thumbnail opens the lightbox; click and Escape close it", async () => {
    setup();
    await openChat("c1");
    attachViaFileInput(fakeImage("shot.png", "image/png", "abc123"));
    // Open via the tray thumbnail.
    trayChips()[0].querySelector(".chat-attachment-thumb").click();
    expect(lightbox().hidden).toBeFalsy();
    expect(lightboxImg().src).toBe("data:image/png;base64,abc123");
    // Clicking the overlay closes it.
    lightbox().click();
    expect(lightbox().hidden).toBeTruthy();
    // Reopen, then close with Escape (the listener lives on the document).
    trayChips()[0].querySelector(".chat-attachment-thumb").click();
    expect(lightbox().hidden).toBeFalsy();
    dom.getElementById("chat-input").keydown("Escape");
    expect(lightbox().hidden).toBeTruthy();
  });

  // -- drag-and-drop -------------------------------------------------------------

  it("dragging files over the chat pane shows the drop overlay", async () => {
    setup();
    await openChat("c1");
    const dt = { types: ["Files"], files: [] };
    dom.getElementById("chat-thread").dispatchEvent(
      { type: "dragenter", dataTransfer: dt, preventDefault() {} });
    expect(overlay().hidden).toBeFalsy();
    // dragleave hides it again.
    dom.getElementById("chat-thread").dispatchEvent(
      { type: "dragleave", dataTransfer: dt, preventDefault() {} });
    expect(overlay().hidden).toBeTruthy();
  });

  it("a drag without files does not show the overlay", async () => {
    setup();
    await openChat("c1");
    dom.getElementById("chat-thread").dispatchEvent(
      { type: "dragenter", dataTransfer: { types: ["text/plain"] },
        preventDefault() {} });
    expect(overlay().hidden).toBeTruthy();
  });

  it("dropping image files attaches them and hides the overlay", async () => {
    setup();
    await openChat("c1");
    const dt = { types: ["Files"], files: [fakeImage("dropped.png")] };
    const thread = dom.getElementById("chat-thread");
    thread.dispatchEvent({ type: "dragenter", dataTransfer: dt,
                           preventDefault() {} });
    expect(overlay().hidden).toBeFalsy();
    thread.dispatchEvent({ type: "drop", dataTransfer: dt,
                           preventDefault() {} });
    expect(overlay().hidden).toBeTruthy();
    expect(trayChips()).toHaveLength(1);
    expect(trayChips()[0].querySelector(".chat-attachment-name").textContent)
      .toBe("dropped.png");
  });

  // -- clipboard paste -------------------------------------------------------------

  it("pasting an image into the composer attaches it", async () => {
    setup();
    await openChat("c1");
    let prevented = false;
    dom.getElementById("chat-input").dispatchEvent({
      type: "paste",
      clipboardData: { items: [
        { kind: "file", type: "image/png", getAsFile: () => fakeImage("pasted.png") },
      ] },
      preventDefault() { prevented = true; },
    });
    expect(prevented).toBe(true);
    expect(trayChips()).toHaveLength(1);
    expect(trayChips()[0].querySelector(".chat-attachment-name").textContent)
      .toBe("pasted.png");
  });

  it("pasting text leaves the paste to the browser", async () => {
    setup();
    await openChat("c1");
    let prevented = false;
    dom.getElementById("chat-input").dispatchEvent({
      type: "paste",
      clipboardData: { items: [
        { kind: "string", type: "text/plain" },
        { kind: "file", type: "text/plain", getAsFile: () => ({ name: "x.txt" }) },
      ] },
      preventDefault() { prevented = true; },
    });
    expect(prevented).toBe(false);
    expect(tray().hidden).toBeTruthy();
  });

  // -- send integration -------------------------------------------------------------

  it("sending posts the text and the pending attachments together", async () => {
    setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "POST", url: /\/api\/chats\/c1\/messages$/,
        status: 202, body: { ok: true } },
    ]);
    await openChat("c1");
    attachViaFileInput(fakeImage("shot.png", "image/png", "abc123"));
    dom.getElementById("chat-input").value = "see attached";
    dom.getElementById("btn-send-chat").click();
    await flush();
    await flush();
    const posts = sendPosts();
    expect(posts).toHaveLength(1);
    const body = JSON.parse(posts[0].options.body);
    expect(body.text).toBe("see attached");
    expect(body.attachments).toEqual([
      { name: "shot.png", mime: "image/png", data: "abc123" },
    ]);
    // The textarea and the tray clear together on success.
    expect(dom.getElementById("chat-input").value).toBe("");
    expect(tray().hidden).toBeTruthy();
  });

  it("an attachment with no text still sends", async () => {
    setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "POST", url: /\/api\/chats\/c1\/messages$/,
        status: 202, body: { ok: true } },
    ]);
    await openChat("c1");
    attachViaFileInput(fakeImage("only.png", "image/png", "zzz"));
    dom.getElementById("btn-send-chat").click();
    await flush();
    await flush();
    const posts = sendPosts();
    expect(posts).toHaveLength(1);
    const body = JSON.parse(posts[0].options.body);
    expect(body.text).toBe("");
    expect(body.attachments).toHaveLength(1);
  });

  it("an empty composer with no attachments is a no-op", async () => {
    setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "POST", url: /\/api\/chats\/c1\/messages$/,
        status: 202, body: { ok: true } },
    ]);
    await openChat("c1");
    dom.getElementById("btn-send-chat").click();
    await flush();
    await flush();
    expect(sendPosts()).toHaveLength(0);
  });

  it("a failed send keeps the attachments pending", async () => {
    setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "POST", url: /\/api\/chats\/c1\/messages$/,
        status: 400, body: { error: "image too large" } },
    ]);
    await openChat("c1");
    attachViaFileInput(fakeImage("big.png"));
    dom.getElementById("chat-input").value = "see attached";
    dom.getElementById("btn-send-chat").click();
    await flush();
    await flush();
    // The server's error is surfaced as a toast and the composer keeps
    // both the text and the pending attachment.
    expect(toastTexts()).toContain("image too large");
    expect(dom.getElementById("chat-input").value).toBe("see attached");
    expect(trayChips()).toHaveLength(1);
  });

  it("a plain text send omits the attachments field", async () => {
    setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "POST", url: /\/api\/chats\/c1\/messages$/,
        status: 202, body: { ok: true } },
    ]);
    await openChat("c1");
    dom.getElementById("chat-input").value = "just text";
    dom.getElementById("btn-send-chat").click();
    await flush();
    await flush();
    const posts = sendPosts();
    expect(posts).toHaveLength(1);
    const body = JSON.parse(posts[0].options.body);
    expect(body.text).toBe("just text");
    expect(body.attachments).toBeUndefined();
  });

  // -- in-thread rendering -------------------------------------------------------------

  it("renders thumbnails on sent user bubbles and opens the lightbox", async () => {
    setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1_WITH_ATTACHMENT },
    ]);
    await openChat("c1");
    const thumbs = dom.getElementById("chat-messages")
      .querySelectorAll(".chat-message-attachment-thumb");
    expect(thumbs).toHaveLength(1);
    expect(thumbs[0].src).toBe("data:image/png;base64,abc123");
    // Clicking a bubble thumbnail opens the shared lightbox.
    thumbs[0].click();
    expect(lightbox().hidden).toBeFalsy();
    expect(lightboxImg().src).toBe("data:image/png;base64,abc123");
  });

  // -- chat switching -------------------------------------------------------------

  it("switching chats clears the pending tray", async () => {
    setup([
      { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
      { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
      { method: "GET", url: "/api/chats/c2",
        body: { id: "c2", title: "Second", created: 300, updated: 400,
                messages: [] } },
    ]);
    await openChat("c1");
    attachViaFileInput(fakeImage("pending.png"));
    expect(tray().hidden).toBeFalsy();
    // Opening another chat starts with an empty tray.
    await openChat("c2");
    expect(tray().hidden).toBeTruthy();
    expect(trayChips()).toHaveLength(0);
  });
});

run();

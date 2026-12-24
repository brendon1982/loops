"use strict";

// Tests for the chat view's scroll pinning when the thread starts
// hidden (static/js/chat-actions.js open path, chat-panels.js
// setPanelVisible): the very first open on a fresh page load — the
// thread panel still carries the `hidden` attribute behind the
// "Select a chat" empty state — must still end with the transcript
// pinned to the bottom.

const { describe, it, expect, flush, run } =
  require("./harness.js");
const { CHAT_C1, chatsFixture } =
  require("./chat-test-helpers.js");

describe("Chat hidden-thread open: pin-to-bottom behavior", () => {
  let setup = require("./chat-test-helpers.js").setup;
  // Per-boot accessors: setup() (chat-test-helpers.js) refills these
  // getters' backing state on every call; reading them inside each
  // test (not at import time) is what keeps them in sync with boot.
  const acc = require("./chat-test-helpers.js");
  let dom = acc.dom, ctx = acc.ctx, chat = acc.chat;
  const _setup = setup;
  setup = (routes) => {
    const p = _setup(routes);
    // Refresh synchronously: _setup() reassigns the backing state
    // before its first await, so callers that do not await setup
    // still see the new module before touching the DOM (matches
    // the original single-file semantics).
    dom = acc.dom; ctx = acc.ctx; chat = acc.chat;
    return p;
  };

// Geometry model shared by the hidden-open regression below:
// modelHiddenGeometry() makes the messages container's scrollability
// depend on the thread panel's `hidden` attribute, the way a real
// browser's does — a display:none subtree performs no layout and
// cannot scroll: while hidden the container reports clientHeight 0 and
// every scrollTop write is silently discarded (the scroll position
// cannot move without a layout box); the unhide restores the real
// viewport (clientHeight 100) and a write clamps to the largest offset
// the content allows (scrollHeight - clientHeight, floored at 0),
// exactly like a browser's scrollTop setter. scrollHeight itself stays
// the real field so the fake DOM's per-child accounting (each bubble
// 60px through _childHeight) keeps working — a hidden subtree reports
// its true content extent once shown.
function modelHiddenGeometry(thread, area) {
  // Shadow the hidden-driven fields: the real values live in shadow
  // fields, the public getters report the hidden-adjusted ones.
  Object.defineProperty(area, "clientHeight", {
    configurable: true,
    get() { return thread._hidden ? 0 : this._rawClientHeight; },
    set(v) { this._rawClientHeight = v; },
  });
  let realScrollTop = 0;
  Object.defineProperty(area, "scrollTop", {
    configurable: true,
    get() { return thread._hidden ? 0 : realScrollTop; },
    set(v) {
      if (thread._hidden) return; // display:none cannot scroll.
      realScrollTop = Math.max(0,
        Math.min(v, area.scrollHeight - area.clientHeight));
    },
  });
  const applyVisibility = (hidden) => {
    thread._hidden = Boolean(hidden);
    if (!thread._hidden) {
      // The unhide restores the real viewport; the scroll position
      // re-clamps against the now-scrollable content.
      area.clientHeight = 100;
      area.scrollTop = realScrollTop;
    }
  };
  // The unhide paths: setHidden() (dom.js) goes through
  // toggleAttribute("hidden", ...), and a direct `hidden =` write goes
  // through the setter — both funnel into applyVisibility.
  Object.defineProperty(thread, "hidden", {
    configurable: true,
    get() { return thread._hidden; },
    set: applyVisibility,
  });
  const origToggle = Object.getPrototypeOf(thread).toggleAttribute;
  thread.toggleAttribute = function (name, force) {
    if (name !== "hidden") return origToggle.call(this, name, force);
    const on = force === undefined ? !this._hidden : Boolean(force);
    applyVisibility(on);
    return on;
  };
  // Start hidden: the model boots against the fresh page load —
  // #chat-thread carries the hidden attribute ("Select a chat" empty
  // state), the messages container is not scrollable yet, and every
  // rendered bubble contributes 60px.
  area._childHeight = 60;
  applyVisibility(true);
}

it("the first open on a fresh page load pins the thread to the bottom even though the thread starts hidden", async () => {
  // Regression: the very first open runs while #chat-thread still
  // carries the `hidden` attribute (the "Select a chat" empty state
  // shows). A bottom-pin applied before the unhide writes scrollTop
  // against a display:none container — a silent no-op the browser
  // discards — and the view lands at the TOP of the loaded window once
  // syncPanels unhides the thread. Invariant: a bottom-pin must never
  // be applied to a hidden scroll container — show the thread, then
  // pin.
  await setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: CHAT_C1 },
  ]);
  await chat.refresh();
  modelHiddenGeometry(dom.getElementById("chat-thread"),
    dom.getElementById("chat-messages"));
  // The first chat opens on a fresh page load (the thread panel is
  // still hidden behind the empty state).
  dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
  const area = dom.getElementById("chat-messages");
  // The unhide landed (syncPanels showed the thread) ...
  expect(dom.getElementById("chat-thread").hidden).toBeFalsy();
  // ... the visible thread has real geometry: two 60px bubbles
  // rendered into a 100px-tall viewport.
  expect(area.children).toHaveLength(2);
  expect(area.clientHeight).toBe(100);
  // ... and the view ends pinned at the bottom of the loaded window
  // (scrollHeight 120 - clientHeight 100), not left at the top.
  expect(area.scrollHeight).toBe(120);
  expect(area.scrollTop).toBe(20);
});

});

run();
"use strict";

// Shared fixtures and helpers for the chat-message-menu test files
// (chat-message-menu, chat-message-menu-contextmenu). Extracted from
// the former monolithic test file following the per-area split
// precedent (see chat-status-test-helpers.js): every split file boots
// the chat module the same way and shares the four-shape transcript
// used by the affordance, seating and right-click coverage.

const { flush } = require("./harness.js");
const acc = require("./chat-test-helpers.js");
const { chatsFixture } = require("./chat-test-helpers.js");

// Per-boot accessors: setup() (chat-test-helpers.js) refills the
// helpers' backing state on every call; reading them inside each test
// (not at import time) is what keeps them in sync with boot. Each
// split file runs in its own child process, so module-level state is
// per-file safe.

// A four-shape transcript: a user message (with usage), an assistant
// prose reply, an assistant message carrying tool calls, and a tool
// result — every bubble shape the builder supports, so the affordance
// tests cover them all in one boot.
const SHAPES_CHAT = {
  id: "c1", title: "First", created: 100, updated: 200,
  messages: [
    { seq: 1, role: "user", content: "list files",
      usage: { prompt_tokens: 5800, completion_tokens: 67 } },
    { seq: 2, role: "assistant", content: "Sure, running now." },
    { seq: 3, role: "assistant", content: "",
      tool_calls: [
        { id: "call_1", function: {
          name: "run_command",
          arguments: JSON.stringify({ command: "ls -la" }),
        } },
      ] },
    { seq: 4, role: "tool", tool_call_id: "call_1",
      content: "total 0\n-rw-r--r-- 1 a a 0 Dec 8 10:00 f.txt" },
  ],
};

// Boot a four-shape transcript open in c1.
async function openShapes() {
  await acc.setup([
    { method: "GET", url: "/api/chats", body: { chats: chatsFixture() } },
    { method: "GET", url: "/api/chats/c1", body: SHAPES_CHAT },
  ]);
  await acc.chat.refresh();
  acc.dom.getElementById("chat-list").children[0].children[0].click();
  await flush();
}

// The message wrappers of the open transcript.
function messageDivs() {
  return acc.dom.getElementById("chat-messages").children;
}

// The dots affordance of one wrapper. `children` is an HTMLCollection
// in a browser (no array methods), so the search goes through an
// explicit array copy — the same code shape works in the browser.
function dotsOf(wrapper) {
  return Array.from(wrapper.children)
    .find((c) => c.hasClass("chat-message-dots")) || null;
}

// The open menu panel (appended to the transcript container) and its
// option labels, in order.
function openMenu() {
  return acc.dom.getElementById("chat-messages")
    .querySelector(".chat-message-menu");
}
function menuLabels() {
  const menu = openMenu();
  if (!menu) return null;
  return menu.querySelectorAll(".chat-message-menu-item")
    .map((el) => el.textContent);
}

// Fire the document-level click handlers directly: the harness's
// element click() bubbles ancestors but never dispatches to the
// document, so an outside click is simulated by invoking the doc
// listeners the way a real document-level click would.
function docClick(target) {
  for (const fn of acc.dom.listeners.click || []) fn({ target });
}

// Right-click one element (the shim's events are plain objects, so
// the coordinates are set by hand when given; production contextmenu
// events carry them natively). Returns the event so tests can assert
// defaultPrevented — the native-menu suppression signal.
function contextmenuAt(el, x, y) {
  const event = { type: "contextmenu", defaultPrevented: false };
  if (x !== undefined) event.clientX = x;
  if (y !== undefined) event.clientY = y;
  event.preventDefault = () => { event.defaultPrevented = true; };
  el.dispatchEvent(event);
  return event;
}

// The <tool-bubble> host inside one wrapper (null when the shape has
// none). The bubble is nested one level deeper than the wrapper's
// direct children (inside the collapsible container), so the search
// goes through a recursive querySelector by tag name. Custom elements
// are upgraded on insert in the harness, so the node carries the
// TOOL-BUBBLE tag name the production guard checks.
function toolBubbleOf(wrapper) {
  return wrapper.querySelector("tool-bubble") || null;
}

// The collapsible call-bubble divs (the chat-message-collapsible
// children) of one assistant-with-tool-calls wrapper, in call order.
// `children` is an HTMLCollection in a browser, so the search goes
// through an explicit array copy.
function callBubbleDivs(wrapper) {
  return Array.from(wrapper.children)
    .filter((c) => c.hasClass("chat-message-collapsible"));
}

// The dots affordance of one element (null when it carries none):
// a direct-child scan — the dots span is always the first child of
// the bubble/wrapper it decorates.
function dotsIn(el) {
  for (const child of Array.from(el.children)) {
    if (child.hasClass("chat-message-dots")) return child;
  }
  return null;
}

module.exports = {
  acc,
  SHAPES_CHAT,
  openShapes,
  messageDivs,
  dotsOf,
  openMenu,
  menuLabels,
  docClick,
  contextmenuAt,
  toolBubbleOf,
  callBubbleDivs,
  dotsIn,
};

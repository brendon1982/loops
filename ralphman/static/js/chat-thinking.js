"use strict";

// The chat's turn-running placeholder: an ephemeral bubble inside the
// message thread (#chat-messages) that shows "Thinking..." while the
// selected chat's turn is running. Extracted from chat.js's message
// line so the indicator never resizes the scroll container: it lives
// INSIDE the thread, where its height is part of the scrollable
// content (the pre-retirement status line below the composer toggled
// the thread's geometry and broke stick-to-bottom pinning).
//
// The placeholder is EPHEMERAL UI, never transcript data: it is never
// pushed onto state.allMessages and never goes through the seq
// tracker. The module is constructed once per chat view with the
// thread element; visibility is module state (the open chat's turn
// drives it), and the DOM node is the visible artifact.
//
// Closure dependencies are explicit parameters:
//   el — the chat module's element map; only el.chatMessages (the
//        scroll container the placeholder is appended to) is used.
//
// h / isAtBottom-adjacent helpers live in dom.js (loaded before this
// file); toast.js is unrelated. Loaded before chat-messages.js /
// chat.js in foot.html / tests/load.js.

function createChatThinkingModule(deps) {
  const { el } = deps;

  // The placeholder node is built lazily and reused: showing/hiding is
  // an attach/detach on the thread, never a rebuild.
  let node = null;

  function buildNode() {
    // A regular bubble (the .chat-message family) so the placeholder
    // follows the transcript's bubble conventions; the modifier class
    // carries the "pending, not content" styling (italic, muted).
    return h("div", { class: "chat-message chat-message-thinking" },
      h("span", { class: "chat-message-thinking-text",
        text: "Thinking..." }));
  }

  // Show the placeholder: append it to the thread (idempotent — the
  // DOM node is the visible artifact) and follow it like any other
  // content, so the first real message of the turn lands on a
  // bottom-pinned view.
  function showThinking() {
    if (!node) node = buildNode();
    const kids = el.chatMessages.children;
    if (kids && kids[kids.length - 1] === node) return;
    el.chatMessages.appendChild(node);
    scrollBottom(el.chatMessages);
  }

  // Hide the placeholder: detach it from the thread. Idempotent — a
  // hidden placeholder costs nothing, and re-showing later re-attaches
  // the same node.
  function hideThinking() {
    if (!node) return;
    const kids = el.chatMessages.children;
    for (let i = 0; i < (kids ? kids.length : 0); i++) {
      if (kids[i] === node) {
        el.chatMessages.removeChild(node);
        return;
      }
    }
  }

  // True while the placeholder is attached to the thread. Index loop,
  // not Array.indexOf: the DOM `children` collection is HTMLCollection
  // (no indexOf method).
  function isShowing() {
    if (!node) return false;
    const kids = el.chatMessages.children;
    for (let i = 0; i < (kids ? kids.length : 0); i++) {
      if (kids[i] === node) return true;
    }
    return false;
  }

  // Re-append the placeholder after a full re-render (renderMessages
  // clears the thread): a turn that was running keeps its indicator
  // across reconnect / reconcile refetches. A no-op while hidden, so
  // an idle chat re-rendering never grows a ghost placeholder.
  function render() {
    if (node && !isShowing()) el.chatMessages.appendChild(node);
  }

  return { showThinking, hideThinking, render, isShowing };
}

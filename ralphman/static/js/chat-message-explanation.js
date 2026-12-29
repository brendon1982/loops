"use strict";

// The ephemeral command-explanation readout: the bubble-like card the
// per-message menu's "Explain" action renders under a run_command
// tool-call bubble once the server's one-shot explain endpoint answers
// (api.explainCommand).
//
// Ephemeral by design: the readout is DOM only — nothing is persisted,
// no transcript write, no SSE event — and it is gone on chat re-open
// (a full re-render rebuilds the thread from the stored messages).
//
// Plain browser script (no modules): loaded after the registry
// (chat-message-tool-actions.js, whose explanationContextText it
// reads) in foot.html / tests/load.js. Factory style like the other
// view modules: createChatMessageExplanationModule(deps) returns the
// module's functions; chat.js constructs it once and passes the render
// seam to the message menu (chat-message-menu.js).
//
// Closure dependencies are explicit parameters (board-helpers
// convention):
//   el — the chat module's element map; chatMessages (the transcript
//        scroll container) is the render host. The container is a
//        flex column with a gap, so an inserted readout spaces itself
//        like every other bubble without extra margins.

function createChatMessageExplanationModule(deps) {
  const { el } = deps;

  // Render one explanation under the tool-call bubble wrapper: a
  // label row ("Explaining <command>" when the command is known, else
  // the plain "Explanation" label — the uppercase micro-heading idiom,
  // chat.css) over the text rendered as Markdown (renderMarkdown is the
  // only sanctioned path from model text to innerHTML). A wrapper that
  // is no longer in the transcript (a stale menu action after a
  // re-render) renders nothing.
  function renderExplanation(message, wrapper, toolCallId, text) {
    if (!message || !wrapper || !el.chatMessages
        || wrapper.parentNode !== el.chatMessages) {
      return;
    }
    const existing = wrapper.nextSibling;
    if (existing && existing.nodeType === 1
        && existing.getAttribute
        && existing.getAttribute("data-explanation-of") === toolCallId) {
      el.chatMessages.removeChild(existing);
    }
    const context = explanationContextText(message);
    const card = h("div", {
      class: "chat-message chat-message-explanation",
      dataset: { explanationOf: toolCallId },
    });
    card.appendChild(h("div", {
      class: "chat-message-explanation-label",
      text: context ? "Explaining " + context : "Explanation",
    }));
    const body = h("div", { class: "chat-message-explanation-body" });
    body.innerHTML = renderMarkdown(text || "");
    card.appendChild(body);
    // Seat the readout directly after its bubble; the transcript's
    // tail when the wrapper somehow has no next sibling.
    if (wrapper.nextSibling) {
      el.chatMessages.insertBefore(card, wrapper.nextSibling);
    } else {
      el.chatMessages.appendChild(card);
    }
  }

  return { renderExplanation };
}

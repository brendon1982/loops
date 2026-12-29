"use strict";

// The ephemeral command-explanation readout: the bubble-like card the
// run_command call's "Explain" action renders under that call's bubble
// once the server's one-shot explain endpoint answers
// (api.explainCommand).
//
// Ephemeral by design: the readout is DOM only — nothing is persisted,
// no transcript write, no SSE event — and it is gone on chat re-open
// (a full re-render rebuilds the thread from the stored messages).
//
// Plain browser script (no modules): loaded after the registry
// (chat-message-tool-actions.js) in foot.html / tests/load.js. Factory
// style like the other view modules: createChatMessageExplanationModule()
// returns the module's functions; chat.js constructs it once and passes
// the render seam to the message menu (chat-message-menu.js).

function createChatMessageExplanationModule() {

  // Render one explanation under the explained call's bubble div (the
  // per-call context's anchor, chat-messages.js decorateCallBubble): a
  // label row ("Explaining <command>" when the command is known, else
  // the plain "Explanation" label — the uppercase micro-heading idiom,
  // chat.css) over the text rendered as Markdown (renderMarkdown is the
  // only sanctioned path from model text to innerHTML). A bubble that
  // is no longer in the transcript (a stale menu action after a
  // re-render) renders nothing.
  function renderExplanation(call, anchor, text) {
    if (!call || !anchor || !anchor.parentNode) {
      return;
    }
    const callId = String(toolCallIdOf(call) || "");
    const existing = anchor.nextSibling;
    if (existing && existing.nodeType === 1
        && existing.getAttribute
        && existing.getAttribute("data-explanation-of") === callId) {
      anchor.parentNode.removeChild(existing);
    }
    const { name, args, command } = normalizeToolCall(call);
    // The label context: the command (args or the board shape's
    // out-of-band hint) when known, else the plain tool name.
    const context = command
      || (name !== "tool" && args && typeof args === "object"
        && typeof args.command === "string" ? args.command : "");
    const card = h("div", {
      class: "chat-message chat-message-explanation",
      dataset: { explanationOf: callId },
    });
    card.appendChild(h("div", {
      class: "chat-message-explanation-label",
      text: context ? "Explaining " + context : "Explanation",
    }));
    const body = h("div", { class: "chat-message-explanation-body" });
    body.innerHTML = renderMarkdown(text || "");
    card.appendChild(body);
    // Seat the readout directly after the call's bubble div within
    // the bubble's parent, so it lands under the right bubble.
    anchor.parentNode.insertBefore(card, anchor.nextSibling);
  }

  return { renderExplanation };
}


"use strict";

// The ephemeral command-explanation readout: the bubble-like card the
// run_command call's "Explain" action renders under that call's bubble
// once the server's one-shot explain endpoint answers
// (api.explainCommand). While the request is in flight the same module
// seats a placeholder card ("Analyzing…", renderPendingExplanation)
// so the click has immediate visible feedback; the readout replaces
// the placeholder on success and failure removes it.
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

  // The label context of one call: the command (args or the board
  // shape's out-of-band hint) when known, else the plain tool name.
  function explanationContextOf(call) {
    const { name, args, command } = normalizeToolCall(call);
    return command
      || (name !== "tool" && args && typeof args === "object"
        && typeof args.command === "string" ? args.command : "");
  }

  // True when ``node`` is the explanation card of ``callId``: an
  // element carrying the matching data-explanation-of key on either
  // channel (a real browser reflects dataset writes as attributes;
  // the fake-DOM test harness keeps them separate) — the same
  // two-channel read toolNameOfWrapper uses.
  function isExplanationCardOf(node, callId) {
    if (!node || !node.parentNode) return false;
    const fromAttr = typeof node.getAttribute === "function"
      ? node.getAttribute("data-explanation-of") : null;
    const fromDataset = node.dataset ? node.dataset.explanationOf : null;
    const value = fromAttr !== null && fromAttr !== undefined
      ? fromAttr : fromDataset;
    return value !== null && value !== undefined
      && String(value) === callId;
  }

  // Remove the explanation card of ``callId`` seated directly after
  // the anchor, if any (the readout's and the placeholder's shared
  // seat — a resolved answer replaces the placeholder in place, never
  // stacks a second card).
  function removeCardUnder(anchor, callId) {
    const existing = anchor.nextSibling;
    if (isExplanationCardOf(existing, callId)) {
      anchor.parentNode.removeChild(existing);
    }
  }

  // The card shell both the readout and the pending placeholder share:
  // the bubble-family card class, the data-explanation-of key, and the
  // label row ("Explaining <command>" when the command is known, else
  // the plain "Explanation" label — the uppercase micro-heading
  // idiom, chat.css).
  function buildExplanationCard(call, callId) {
    const context = explanationContextOf(call);
    const card = h("div", {
      class: "chat-message chat-message-explanation",
      dataset: { explanationOf: callId },
    });
    card.appendChild(h("div", {
      class: "chat-message-explanation-label",
      text: context ? "Explaining " + context : "Explanation",
    }));
    return card;
  }

  // Render one explanation under the explained call's bubble div (the
  // per-call context's anchor, chat-messages.js decorateCallBubble):
  // the shared card shell over the text rendered as Markdown
  // (renderMarkdown is the only sanctioned path from model text to
  // innerHTML). A bubble that is no longer in the transcript (a stale
  // menu action after a re-render) renders nothing. A placeholder
  // card left by an in-flight request (same key, same seat) is
  // removed first — the readout replaces it in place.
  function renderExplanation(call, anchor, text) {
    if (!call || !anchor || !anchor.parentNode) {
      return;
    }
    const callId = String(toolCallIdOf(call) || "");
    removeCardUnder(anchor, callId);
    const card = buildExplanationCard(call, callId);
    const body = h("div", { class: "chat-message-explanation-body" });
    body.innerHTML = renderMarkdown(text || "");
    card.appendChild(body);
    // Seat the readout directly after the call's bubble div within
    // the bubble's parent, so it lands under the right bubble.
    anchor.parentNode.insertBefore(card, anchor.nextSibling);
  }

  // Render the in-flight placeholder: the same card shape as the
  // readout (same key, same seat — renderExplanation replaces it)
  // with a muted "Analyzing…" body (the pending class, chat.css).
  // The Explain action calls this right before the request and
  // removePendingExplanation if it fails; while the request is in
  // flight this card IS the pending marker.
  function renderPendingExplanation(call, anchor) {
    if (!call || !anchor || !anchor.parentNode) {
      return;
    }
    const callId = String(toolCallIdOf(call) || "");
    removeCardUnder(anchor, callId);
    const card = buildExplanationCard(call, callId);
    const body = h("div", {
      class: "chat-message-explanation-body pending",
      text: "Analyzing\u2026",
    });
    card.appendChild(body);
    anchor.parentNode.insertBefore(card, anchor.nextSibling);
  }

  // Remove the placeholder a pending request left under the anchor —
  // but only a PENDING one: a resolved readout sitting there (same
  // key, no pending class) is left alone, so a failed repeat request
  // never destroys a completed answer.
    function removePendingExplanation(call, anchor) {
    if (!anchor || !anchor.parentNode) return;
    const callId = String(toolCallIdOf(call) || "");
    const existing = anchor.nextSibling;
    if (!isExplanationCardOf(existing, callId)) return;
    const body = existing.querySelector(".chat-message-explanation-body");
    if (body && body.classList.contains("pending")) {
      anchor.parentNode.removeChild(existing);
    }
  }



  return { renderExplanation, renderPendingExplanation,
    removePendingExplanation };
}




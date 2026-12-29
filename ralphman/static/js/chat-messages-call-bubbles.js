"use strict";

// The per-call affordances for tool-call bubbles nested inside an
// assistant wrapper (chat-messages.js buildMessageNode): a decorated
// bubble carries the resolved tool name, and — only when the tool
// action registry (chat-message-tool-actions.js callToolActions)
// yields an action for THAT ONE call — its own three-dots affordance
// and right-click menu. Those per-call menus carry only the call's
// registry rows (no "Branch from here"); a call with no matching
// action gets no affordance at all, so the native right-click stays
// and no dead surface renders.
//
// Plain browser script (no modules): loaded after chat-messages.js in
// foot.html / tests/load.js. decorateCallBubble is called from the
// messages module's factory closure (createChatMessagesModule passes
// deps in); the contextmenu handler reads deps.onMessageMenu — the
// same seam the message-level affordances use (chat-messages-bubble-
// parts.js buildDotsAffordance).

// Decorate one tool-call bubble nested inside an assistant wrapper:
// stamp the resolved tool name on the bubble div (what the menu's
// per-call actions match on), and — only when the registry yields an
// action for this call — the per-call affordances: the dots icon
// (leading child, opening the per-call menu) and a contextmenu
// handler scoped to this call. The handler suppresses the native menu
// and stops propagation, so the wrapper's handler never sees the
// event. A call without a usable id (or without any registry action)
// gets no dots and no handler — the native right-click stays, and no
// dead affordance renders.
function decorateCallBubble(deps, message, call, bubbleDiv) {
  const { name: toolName } = normalizeToolCall(call);
  if (bubbleDiv.dataset) bubbleDiv.dataset.toolName = toolName;
  if (call === null || typeof call !== "object"
      || call.id === undefined || call.id === null) return;
  if (!hasToolCallAction(deps, message, call)) return;
  const bubble = bubbleDiv.children[0];
  if (bubble && bubble.dataset) {
    bubble.dataset.toolCallId = String(call.id);
  }
  const context = { call, toolName, bubbleDiv };
  bubbleDiv.insertBefore(
    buildDotsAffordance(deps, message, context), bubbleDiv.children[0]);
  bubbleDiv.addEventListener("contextmenu", (event) => {
    // A decorated call bubble NEVER falls back to the native menu,
    // even if the per-call menu turns out to carry no rows: the
    // affordance is rendered only when the registry has an action,
    // so an empty open is a never-reached race, and re-opening the
    // same dots (toggle-close) must not surface the native menu.
    if (event.preventDefault) event.preventDefault();
    if (event.stopPropagation) event.stopPropagation();
    const point = (typeof event.clientX === "number"
                   && typeof event.clientY === "number")
      ? { x: event.clientX, y: event.clientY } : null;
    if (deps.onMessageMenu) {
      deps.onMessageMenu(point || bubbleDiv, message, bubbleDiv,
        context);
    }
  });
}

// True when the registry yields at least one type-specific action
// for one tool call (chat-message-tool-actions.js callToolActions):
// the per-call affordance renders only when there is something to
// open — a call with no matching action gets no dots and no
// context-menu override.
function hasToolCallAction(deps, message, call) {
  try {
    return callToolActions(deps, message, call).length > 0;
  } catch (err) {
    // The registry must never take the thread down; a builder that
    // throws degrades to "no action for this call".
    logClientError("chat tool-action registry", err);
    return false;
  }
}
"use strict";

// Chat message-thread rendering (goal CS4): appendMessage, renderMessages
// and the bubble/body builders, extracted from chat.js. Factory style
// (like the other view modules): createChatMessagesModule(deps) returns
// the module's functions; chat.js constructs it once and passes
// appendMessage / renderMessages through to the stream module and the
// open path.
//
// Closure dependencies are explicit parameters (board-helpers
// convention):
//   el        — the chat module's element map (chatMessages is the
//               scroll container the messages are appended to).
//   state     — the chat module's state object, passed by reference.
//               state.seqTracker is the seen-seq set for dedupe on
//               replay (dom.js createSeqTracker); state.expandedSeqs is
//               the per-chat expansion state for collapsible tool
//               bubbles, keyed by message seq. The fields are NOT
//               duplicated here — syncPanels/open in chat.js reset and
//               clear them on the shared object.
//   callbacks — none needed: isAtBottom/scrollBottom/SCROLL_BOTTOM_THRESHOLD
//               are dom.js globals (stick-to-bottom, 40px threshold)
//               and are called directly.
//
// Lazy windowing: renderMessages keeps the full transcript in
// state.allMessages but renders only the last CHAT_WINDOW_SIZE messages
// (chat-window.js); older chunks are prepended on scroll-up by the
// chat-window module, which reuses buildMessageNode below so a prepended
// message renders identically to an appended one.
//
// buildRoleLine / buildUsageReadout / toolResultSummary /
// resolveToolName live in chat-helpers.js; toolCallSummary /
// toolCallDetail live in tool-bubble.js; renderMarkdown lives in
// markdown.js; h, clear, textNode, isAtBottom and scrollBottom live
// in dom.js; the bubble-chrome builders (buildCollapsibleBubble,
// markCompacted, buildDotsAffordance, buildAttachmentThumbs) live in
// chat-messages-bubble-parts.js (all loaded before this file).

function createChatMessagesModule(deps) {
  const { el, state, window: windowModule } = deps;

  // -- tool-call / tool-result bubbles ------------------------------------
  // Tool activity stays visible but collapsed by default: each bubble is
  // a <tool-bubble> custom element (static/js/tool-bubble.js) showing a
  // one-line summary with a toggle to reveal the full payload. The
  // shared formatting helpers (toolCallSummary, toolCallDetail) live in
  // tool-bubble.js; the chat-specific result summary (toolResultSummary)
  // lives in chat-helpers.js; the collapsed-bubble builder itself
  // (buildCollapsibleBubble) lives in chat-messages-bubble-parts.js.

  // Build the message body element. Assistant prose is rendered as
  // Markdown: renderMarkdown() (markdown.js) parses with marked and
  // sanitizes with DOMPurify, so assigning its output to innerHTML is
  // the sanctioned path — raw message.content must never reach
  // innerHTML directly. User messages stay plain text (the user types
  // what they mean; no Markdown interpretation). Tool results, tool
  // calls and the compacted marker keep their plain-text rendering
  // elsewhere in appendMessage().
  function buildMessageBody(message) {
    if (message.role === "assistant") {
      const div = h("div", { class: "chat-message-body chat-message-markdown" });
      div.innerHTML = renderMarkdown(message.content || "");
      return div;
    }
    return textNode("chat-message-body", message.content || "");
  }

  // True when a right-click event originated inside one of the
  // message's nested collapsible tool bubbles (a call bubble inside
  // an assistant wrapper, or the tool-result wrapper) — the areas
  // whose right-click keeps the native menu. Only consulted for the
  // assistant-with-tool-calls wrapper: its DECORATED call bubbles
  // (the ones with registry actions) carry their own contextmenu
  // handler that stops propagation, so what reaches this guard is an
  // event on an UNDECORATED call bubble (a tool with no registry
  // action) or on a <tool-bubble> host.
  //
  // Two event shapes are covered. The fake DOM's dispatchEvent keeps
  // event.target at the source node; a real browser retargets a
  // shadow-root event to the <tool-bubble> host. Either way the
  // collapsible child that contains the target (or, under retargeting,
  // the host's own collapsible parent) identifies the origin — a plain
  // containment walk covers both (the fake DOM has no closest()).
  function isToolBubbleEvent(event) {
    const target = event && event.target;
    if (!target) return false;
    // The walk covers the target itself: a right-click that lands
    // directly ON a collapsible call bubble (the shim dispatches with
    // the source node as target) is an event inside that bubble — a
    // real browser retargets a shadow-root event to the <tool-bubble>
    // host, whose collapsible parent the same walk catches.
    for (let node = target; node; node = node.parentNode) {
      if (String(node.className || "")
          .indexOf("chat-message-collapsible") !== -1) {
        return true;
      }
    }
    return false;
  }

  // Build the wrapper div for one message WITHOUT appending it: the
  // shared node builder used by both the append path (appendMessage)
  // and the prepend path (chat-window.js), so a prepended message
  // renders identically to an appended one (tool bubbles, compacted
  // markers, markdown bodies).
  function buildMessageNode(message) {
    let div;
    if (message.role === "assistant" && Array.isArray(message.tool_calls)
        && message.tool_calls.length > 0) {
      // Assistant message carrying tool calls: the wrapper carries the
      // role label; prose (if any) renders above one collapsed summary
      // line per call. The inner bubbles get no role label of their own
      // so the label is not repeated once per tool call.
      div = h("div", { class: "chat-message chat-message-assistant" });
      if (message.content) {
        div.appendChild(buildMessageBody(message));
      }
      for (const call of message.tool_calls) {
        const bubbleDiv = buildCollapsibleBubble(
          state, message, null, toolCallSummary(call), toolCallDetail(call));
        div.appendChild(bubbleDiv);
        decorateCallBubble(deps, message, call, bubbleDiv);
      }
      div.insertBefore(buildRoleLine(message, message.role),
        div.children[0]);
    } else if (message.role === "tool") {
      div = buildCollapsibleBubble(
        state, message, "tool result", toolResultSummary(message.content),
        message.content || "");
      // The wrapper carries the tool_call_id so the
      // compaction_recorded handler can find this bubble in place.
      if (message.tool_call_id !== undefined) {
        div.dataset.toolCallId = message.tool_call_id;
      }
      // The wrapper also carries the tool NAME when the retained
      // transcript resolves the matching assistant tool_calls entry
      // (the tool row never carries the name itself): the per-message
      // menu's type-specific actions (chat-message-tool-actions.js)
      // detect the tool from it.
      const toolName = resolveToolName(state.allMessages, message.tool_call_id);
      if (toolName) {
        div.dataset.toolName = toolName;
      }
    } else {
      div = h("div", { class: "chat-message chat-message-" + message.role },
        buildRoleLine(message, message.role),
        buildMessageBody(message));
      // A user message carrying image attachments renders its
      // thumbnails below the body; clicking one opens the shared
      // lightbox (chat-attachments.js). No download button in v1.
      if (message.role === "user" && Array.isArray(message.attachments)
          && message.attachments.length > 0) {
        div.appendChild(buildAttachmentThumbs(deps, message.attachments));
      }
    }
    // Message-level bubbles (every shape EXCEPT the per-call tool
    // bubbles nested inside an assistant wrapper — those are decorated
    // by chat-messages-call-bubbles.js) get the overflow affordance. It
    // leads the children so its absolute placement (top-right of the
    // wrapper) reads against the first content row.
    div.insertBefore(buildDotsAffordance(deps, message), div.children[0]);
    // Right-click anywhere on the bubble opens the SAME per-message menu
    // the dots open, anchored at the cursor (the chat-list row idiom:
    // the native context menu is suppressed). Per-call tool bubbles
    // inside an assistant wrapper carry their OWN contextmenu handler
    // (decorateCallBubble) that stops propagation at the bubble, so an
    // event on a decorated call bubble never reaches this handler and
    // the wrapper's menu keeps its message-level actions only. A call
    // bubble whose tool has no registry action keeps the native menu:
    // it is never decorated (no handler), the event falls through to
    // this guard, and the native menu stands. The tool-result wrapper
    // (message.role "tool") also keeps the native menu; the wrapper's
    // prose/role-line area stays on the menu path. Without cursor
    // coordinates (the shim/test case) the menu falls back to the
    // wrapper-node anchor.
    div.addEventListener("contextmenu", (event) => {
      if (message.role === "tool") return;
      // A right-click that originated inside a nested tool bubble
      // keeps the native menu. <tool-bubble> attaches an OPEN shadow
      // root, so the event reaches the wrapper with its target
      // retargeted to the host element; checking for the host tag in
      // the ancestor chain is the workable test (the walk — no
      // closest() — keeps it testable against the fake DOM, which has
      // none; tagName is compared case-insensitively, the harness
      // uppercases it). Decorated call bubbles stop propagation, so
      // only UNDECORATED call bubbles (a tool with no registry
      // action) reach this guard.
      if (message.tool_calls && Array.isArray(message.tool_calls)
          && isToolBubbleEvent(event)) return;
      if (event.preventDefault) event.preventDefault();
      const point = (typeof event.clientX === "number"
                     && typeof event.clientY === "number")
        ? { x: event.clientX, y: event.clientY } : null;
      if (deps.onMessageMenu) {
        deps.onMessageMenu(point || div, message, div);
      }
    });
    // The wrapper carries the seq so the compaction_recorded handler
    // can find this bubble in place (the dropped-set flagging marks by
    // seq across every role).
    if (message.seq !== undefined) {
      div.dataset.messageSeq = message.seq;
    }
    // The wrapper keeps a direct reference to its message object so
    // the per-message menu's action registry (chat-message-tool-actions.js)
    // can read fields the wrapper's attributes do not carry (the tool
    // calls, the attachments). Never rendered; DOM-only.
    div.__message = message;
    // The server's authoritative ``compacted`` flag (set on every row
    // the API view stripped — tool results, fully-dropped assistant
    // bubbles, image-stripped user messages, truncate-mode pre-cutoff
    // rows) gets the same compacted treatment on every wrapper.
    if (message.compacted) {
      markCompacted(div);
    }
    return div;
  }

  // Append one message to the thread, skipping seqs already rendered.
  // Live appends also grow the retained transcript (state.allMessages)
  // so the window module's prepend path can slice older chunks from it;
  // a live message is always newer than the rendered window, so it lands
  // at the end and renderedFrom stays valid.
  function appendMessage(message) {
    if (!state.seqTracker.shouldProcess(message)) return;
    // A compaction recorded before this bubble rendered is remembered
    // in pendingCompactedIds / pendingCompactedSeqs; flag the message
    // now so buildMessageNode renders the marker with the bubble.
    if (message.role === "tool" && message.tool_call_id !== undefined
        && pendingCompactedIds.has(message.tool_call_id)) {
      message.compacted = true;
    }
    if (message.seq !== undefined
        && pendingCompactedSeqs.has(message.seq)) {
      message.compacted = true;
    }
    state.allMessages.push(message);
    const div = buildMessageNode(message);
    // Stick-to-bottom: decide whether to follow *before* appending. The
    // new message's own height would otherwise push the distance-from-
    // bottom past the threshold and unpin a view that was already at the
    // bottom. Scrolling up to read history during a streaming turn must
    // not be interrupted.
    const stick = isAtBottom(el.chatMessages);
    el.chatMessages.appendChild(div);
    if (stick) scrollBottom(el.chatMessages);
    // The thinking placeholder trails the newest content: a visible
    // placeholder is moved AFTER this message (reanchor is idempotent
    // and never scrolls — a hidden placeholder is never attached).
    if (deps.thinking) deps.thinking.reanchor();
  }

  // Full re-render (open a chat, reconnect / reconcile refetch,
  // cancelWatch): retain the whole transcript in state.allMessages and
  // render only the LAST CHAT_WINDOW_SIZE messages (oldest-to-newest
  // within the window). Resets the seen-seq set so the re-render starts
  // fresh. Older chunks are prepended on scroll-up by the chat-window
  // module.
  //
  // Scroll outcome is driven by ``opts.follow`` (default true):
  //   - follow (chat open, cancelWatch): always land at the bottom,
  //     regardless of where the scroll position was before. The caller
  //     must show the scroll container first: a bottom-pin applied to
  //     a hidden container is a silent no-op (a display:none subtree
  //     cannot scroll) — show the thread, then pin.
  //   - { follow: false } (the reconcile net and reconnect refetch,
  //     which fire while the user may be reading history): a view
  //     that was at the bottom before the rebuild (within the 40px
  //     threshold) lands pinned at the bottom; a scrolled-up view
  //     keeps the same distance from the bottom, clamped to the new
  //     scroll extent.
  function renderMessages(messages, opts) {
    const follow = !opts || opts.follow !== false;
    // Scroll-neutral mode: sample the distance from the bottom
    // BEFORE the clear shrinks the content (clear / append are both
    // scroll-height-changing in the real DOM), so the same content
    // stays visible across the rebuild.
    const distanceBefore = follow ? 0
      : el.chatMessages.scrollHeight - el.chatMessages.scrollTop
        - el.chatMessages.clientHeight;
    clear(el.chatMessages);
    state.seqTracker.reset();
    // Copy: the caller may hand over a cached record (the reconnect
    // refetch reuses the open() fetch), and live appends push onto this
    // array — mutating the caller's array would corrupt it.
    state.allMessages = messages.slice();
    // The fetched record carries the authoritative ``compacted``
    // flags, so the pre-render pending sets are no longer needed.
    pendingCompactedIds.clear();
    pendingCompactedSeqs.clear();
    const start = Math.max(0, messages.length - CHAT_WINDOW_SIZE);
    state.renderedFrom = start;
    // Render the window directly instead of via appendMessage: the
    // transcript is already retained above, and appendMessage would
    // push each window message onto state.allMessages a second time
    // (seqTracker was just reset, so dedupe would not catch it).
    // shouldProcess still records each seq so live dedupe works.
    for (let i = start; i < messages.length; i++) {
      const message = messages[i];
      if (!state.seqTracker.shouldProcess(message)) continue;
      el.chatMessages.appendChild(buildMessageNode(message));
    }
    // A running turn's placeholder re-attaches after the clear: the
    // indicator is ephemeral UI (never transcript data), so the
    // re-render must restore it at the tail of the rebuilt window
    // whenever a turn is running (both modes).
    if (deps.thinking) deps.thinking.render();
    if (follow) {
      scrollBottom(el.chatMessages);
    } else if (distanceBefore > SCROLL_BOTTOM_THRESHOLD) {
      // Scroll-neutral rebuild: restore the pre-rebuild distance from
      // the bottom, clamped to the new scroll extent like a browser's
      // scrollBottom (scrollTop cannot exceed scrollHeight -
      // clientHeight). Same content stays in view.
      el.chatMessages.scrollTop = Math.max(0, el.chatMessages.scrollHeight
        - el.chatMessages.clientHeight - distanceBefore);
    } else {
      // Was at the bottom (or the geometry is not scrollable yet):
      // land pinned, same as the follow mode. Clamped like the guard's
      // re-pin: scrollTop cannot exceed scrollHeight - clientHeight in
      // a real browser, so pinning blind to scrollHeight would overshoot.
      el.chatMessages.scrollTop = Math.max(0, el.chatMessages.scrollHeight
        - el.chatMessages.clientHeight);
    }
    // Re-arm the scroll-up prepend listener (it detaches itself once the
    // history is exhausted; addEventListener is idempotent anyway).
    windowModule.attach();
  }

  // Rows compacted while their bubble had not rendered yet
  // (compaction-before-render): the compaction_recorded event can
  // arrive before the message is appended (the message event is still
  // in flight). The ids / seqs are remembered here so appendMessage
  // can flag the message before it builds the node; the marker then
  // renders with the bubble. Cleared on every full render / chat
  // switch (the server's ``compacted`` flag is authoritative from then
  // on).
  const pendingCompactedIds = new Set();
  const pendingCompactedSeqs = new Set();

  // Mark one compaction's dropped rows in place: flag the matching
  // messages in the retained transcript (state.allMessages) so a later
  // full re-render (reconnect / reconcile / chat open) stays
  // consistent, and apply the marker DOM treatment to the rendered
  // bubbles via their data-tool-call-id / data-message-seq attributes.
  // No re-render: the bubbles update where they are. Idempotent on
  // both paths.
  //
  // ``payload`` is the server's ``compaction_recorded`` event: the
  // legacy ``toolCallIds`` (the recorded tool-result ids — drives the
  // tool-row marking and the compaction-before-render pending set)
  // plus the additive dropped-set keys from the server's shared
  // derivation: ``droppedSeqs`` (EVERY row the next refetch flags, by
  // seq — mode-aware, so live marking equals the refetch flag set)
  // and ``droppedToolCallIds`` (assistant entries included; the server
  // flags fully-dropped assistants by seq, already covered by
  // ``droppedSeqs``). Old payloads without the new keys degrade to
  // the legacy tool-result marking only.
  function markCompactedSet(payload) {
    payload = payload || {};
    const ids = new Set(payload.toolCallIds || []);
    const seqs = new Set((payload.droppedSeqs || []).map(Number));
    if (ids.size === 0 && seqs.size === 0) return;
    for (const id of ids) pendingCompactedIds.add(id);
    for (const seq of seqs) pendingCompactedSeqs.add(seq);
    for (const message of state.allMessages) {
      if (message.role === "tool" && message.tool_call_id !== undefined
          && ids.has(message.tool_call_id)) {
        message.compacted = true;
      }
      if (message.seq !== undefined && seqs.has(message.seq)) {
        message.compacted = true;
      }
    }
    // `children` is an HTMLCollection in a browser: not for-of-able,
    // so copy it into an array first.
    for (const child of [...el.chatMessages.children]) {
      if (!child.dataset) continue;
      if (child.dataset.toolCallId !== undefined
          && ids.has(child.dataset.toolCallId)) {
        markCompacted(child);
      }
      if (child.dataset.messageSeq !== undefined
          && seqs.has(Number(child.dataset.messageSeq))) {
        markCompacted(child);
      }
    }
  }

  // Strip-layout guard: strips inside .chat-scroll (the chat's
  // watch-pending banner) toggle their hidden attribute, which shrinks
  // or grows the container's clientHeight while scrollTop is untouched.
  // The scroll guard (dom.js createScrollBottomGuard) re-pins a view
  // that was at the bottom BEFORE the change; a scrolled-up view keeps
  // its position (browser scroll anchoring).
  // deps.scheduleScroll is the deferral seam (chat.js injects rAF;
  // tests pass a synchronous scheduler); without it the guard falls
  // back to rAF when available.
  const scrollGuard = createScrollBottomGuard(el.chatMessages, deps.scheduleScroll);

  return { appendMessage, renderMessages, buildMessageNode,
    markCompactedSet, startScrollGuard: scrollGuard.start };
}
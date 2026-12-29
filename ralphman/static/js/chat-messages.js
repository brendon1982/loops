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
// in dom.js (all loaded before this file).

function createChatMessagesModule(deps) {
  const { el, state, window: windowModule, openLightbox } = deps;

  // The per-message overflow affordance: a floating three-vertical-dots
  // icon at every bubble's top-right corner (chat.css .chat-message-dots:
  // absolute, top-right, vertically centred in the first content row;
  // full-opacity muted at rest — matching the sidebar row trigger —
  // lit on bubble hover). The icon markup is a trusted
  // constant string shared by every bubble, rendered via the html: prop
  // (the icon() contract — never a direct h() child). It opens the
  // per-message menu (chat-message-menu.js) via the deps.onMessageMenu
  // seam — the same menu right-clicking the bubble opens at the cursor;
  // the click stops at the icon so it never participates in the
  // document-level menu dismissal.
  const dotsMenuIcon = icon("ellipsis-vertical");

  // -- tool-call / tool-result bubbles ------------------------------------
  // Tool activity stays visible but collapsed by default: each bubble is
  // a <tool-bubble> custom element (static/js/tool-bubble.js) showing a
  // one-line summary with a toggle to reveal the full payload. The
  // shared formatting helpers (toolCallSummary, toolCallDetail) live in
  // tool-bubble.js; the chat-specific result summary (toolResultSummary)
  // lives in chat-helpers.js.

  // Build a collapsed bubble: a <tool-bubble> element inside a wrapper
  // div that carries the view's bubble chrome. roleLabel is optional:
  // pass null to omit the role label (used for tool-call bubbles nested
  // inside an assistant wrapper that already carries the role label).
  function buildCollapsibleBubble(message, roleLabel, summaryText, detailText) {
    const div = document.createElement("div");
    div.className = "chat-message chat-message-" + message.role
      + " chat-message-collapsible chat-message-collapsible-"
      + message.role;
    if (roleLabel) {
      // Tool messages never carry usage, so the readout is a no-op
      // here; buildRoleLine keeps the role line consistent anyway.
      div.appendChild(buildRoleLine(message, roleLabel));
    }
    // Append first, then configure via the appendChild return value: the
    // browser upgrades the element on insertion, and the returned node is
    // the upgraded one, so the property writes land on the live element.
    const bubble = div.appendChild(document.createElement("tool-bubble"));
    bubble.summary = summaryText;
    bubble.detail = detailText;
    // Restore the user's expansion state for this message (if any) so a
    // full re-render (e.g. the reconnect refetch) does not collapse
    // bubbles the user had opened.
    if (message.seq !== undefined && state.expandedSeqs.has(message.seq)) {
      bubble.expanded = true;
    }
    // Track the expansion per message seq so a full re-render can
    // restore it. The element dispatches "toggle" on every change;
    // messages without a seq cannot be tracked.
    if (message.seq !== undefined) {
      bubble.addEventListener("toggle", () => {
        if (bubble.expanded) state.expandedSeqs.add(message.seq);
        else state.expandedSeqs.delete(message.seq);
      });
    }
    return div;
  }

  // Apply the compacted treatment to one tool-result bubble: the
  // marker class plus a one-line "compacted" label (the result
  // was stripped from the API view, the model sees a summary instead;
  // the transcript stays whole). Idempotent: a repeated
  // delivery never adds a second marker.
  function markCompacted(div) {
    if (div.classList.contains("chat-message-compacted")) return;
    div.classList.add("chat-message-compacted");
    const marker = document.createElement("div");
    marker.className = "chat-message-compacted-marker";
    marker.textContent = "compacted";
    div.appendChild(marker);
  }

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

  // True when a right-click event originated on a tool-call or
  // tool-result bubble: that area keeps the native context menu (the
  // tool-bubble context menu is reserved for future work).
  // <tool-bubble> attaches an OPEN shadow root, so the event reaches
  // this wrapper with its target retargeted to the host element —
  // checking for the host tag in the ancestor chain is the workable
  // test; the inner summary button is never visible to the wrapper.
  // The walk (no closest()) keeps the check testable against the fake
  // DOM, which has no closest(); tagName is compared case-insensitively
  // (the harness uppercases it).
  function isToolBubbleEvent(event) {
    for (let node = event && event.target; node; node = node.parentNode) {
      if (node.tagName
          && String(node.tagName).toLowerCase() === "tool-bubble") {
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
          message, null, toolCallSummary(call), toolCallDetail(call));
        div.appendChild(bubbleDiv);
        // The wrapper carries the call's id on the bubble's own
        // dataset so the per-message menu's "Explain" action
        // (chat-message-tool-actions.js) can resolve the call id from
        // the wrapper without re-walking the message. A call without
        // an id is skipped — the menu then offers no Explain row.
        if (call && call.id !== undefined && call.id !== null
            && bubbleDiv.children[0] && bubbleDiv.children[0].dataset) {
          bubbleDiv.children[0].dataset.toolCallId = String(call.id);
        }
      }
      div.insertBefore(buildRoleLine(message, message.role),
        div.children[0]);
    } else if (message.role === "tool") {
      div = buildCollapsibleBubble(
        message, "tool result", toolResultSummary(message.content),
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
        div.appendChild(buildAttachmentThumbs(message.attachments));
      }
    }
    // Every bubble shape gets the overflow affordance. It leads the
    // children so its absolute placement (top-right of the wrapper)
    // reads against the first content row. Tool-call bubbles nested
    // inside an assistant wrapper do NOT get their own: they share the
    // message's seq, and buildCollapsibleBubble is also that wrapper's
    // nested builder — only the message-level wrappers reach here.
    div.insertBefore(buildDotsAffordance(message), div.children[0]);
    // Right-click anywhere on the bubble opens the SAME per-message menu
    // the dots open, anchored at the cursor (the chat-list row idiom:
    // the native context menu is suppressed). Tool-call and tool-result
    // bubbles keep the native menu (reserved for a future tool-bubble
    // context menu): the guard is on the wrapper so one handler covers
    // every shape. A tool-result wrapper IS its bubble (message.role
    // "tool"); an assistant-with-tool-calls wrapper nests its tool
    // bubbles as children, so isToolBubbleEvent checks the ancestor
    // chain from the event target and leaves the prose/role-line area
    // of that wrapper on the menu path. Without cursor coordinates (the
    // shim/test case) the menu falls back to the wrapper-node anchor.
    div.addEventListener("contextmenu", (event) => {
      if (message.role === "tool" || isToolBubbleEvent(event)) return;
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

  // Build the dots affordance for one bubble wrapper: an icon-only
  // span (aria-label + title; the svg is aria-hidden) that opens the
  // per-message menu. The click stops at the icon: it must not toggle
  // a collapsible bubble or reach the document-level menu dismissal
  // handler (the menu's own outside-click listener is what closes it).
  function buildDotsAffordance(message) {
    const dots = h("span", {
      class: "chat-message-dots",
      title: "Message actions",
      html: dotsMenuIcon,
      on: { click: (event) => {
        if (event && event.stopPropagation) event.stopPropagation();
        // The wrapper rides along so the menu's per-tool action
        // registry (chat-message-tool-actions.js) can read the
        // wrapper's annotations (the dots node is the anchor, not the
        // wrapper).
        if (deps.onMessageMenu) {
          const wrapper = dots.parentNode || null;
          deps.onMessageMenu(dots, message, wrapper);
        }
      } },
    });
    // h()'s plain-property path cannot set aria-label (the hyphenated
    // key would land as an own property, not an attribute); set it the
    // way the partial does.
    dots.setAttribute("aria-label", "Message actions");
    return dots;
  }

  // Build the thumbnail strip for one user message's attachments: one
  // clickable <img> per attachment (data URL from mime + base64 data),
  // each opening the shared lightbox. The strip is omitted when the
  // message carries no attachments.
  function buildAttachmentThumbs(attachments) {
    const strip = h("div", { class: "chat-message-attachments" });
    for (const attachment of attachments) {
      strip.appendChild(h("img", {
        class: "chat-message-attachment-thumb",
        src: "data:" + (attachment.mime || "") + ";base64," + (attachment.data || ""),
        alt: attachment.name || "attachment",
        title: attachment.name || "attachment",
        on: { click: () => openLightbox(attachment) },
      }));
    }
    return strip;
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
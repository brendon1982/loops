"use strict";

// Per-message bubble CHROME builders shared by the chat message
// modules: the collapsed tool-call / tool-result bubble (with the
// per-seq expansion-state tracking), the three-dots overflow
// affordance, the user-attachment thumbnail strip, and the
// compacted-bubble marker treatment.
//
// Plain browser script (no modules): loaded after chat-helpers.js in
// foot.html / tests/load.js, before chat-messages.js. Top-level
// declarations are shared across plain-script files in the same
// context; the builder functions read module globals that the host
// page loaded before them:
//   h / textNode — dom.js; buildRoleLine — chat-helpers.js;
//   icon — icons.js. The dots affordance calls deps.onMessageMenu at
//   CLICK time (chat.js injects the seam), so nothing here depends on
//   the menu modules' load order.

// The per-message overflow affordance: a floating three-vertical-dots
// icon at every bubble's top-right corner (chat.css .chat-message-dots:
// absolute, top-right, vertically centred in the first content row;
// full-opacity muted at rest — matching the sidebar row trigger —
// lit on bubble hover). The icon markup is a trusted constant string
// shared by every bubble, rendered via the html: prop (the icon()
// contract — never a direct h() child). It opens the per-message menu
// (chat-message-menu.js) via the deps.onMessageMenu seam — the same
// menu right-clicking the bubble opens at the cursor; the click stops
// at the icon so it never participates in the document-level menu
// dismissal. A per-call seat (a tool-call bubble with registry
// actions, see chat-messages-call-bubbles.js) reuses the same icon
// with the per-call menu.
const dotsMenuIcon = icon("ellipsis-vertical");

// Build a collapsed bubble: a <tool-bubble> element inside a wrapper
// div that carries the view's bubble chrome. roleLabel is optional:
// pass null to omit the role label (used for tool-call bubbles nested
// inside an assistant wrapper that already carries the role label).
// state.expandedSeqs is the caller's per-chat expansion-state set
// (keyed by message seq), passed by reference so a toggle survives
// the closure.
function buildCollapsibleBubble(state, message, roleLabel, summaryText,
    detailText) {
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

// Build the dots affordance for one bubble: an icon-only span
// (aria-label + title; the svg is aria-hidden) that opens a menu.
// The default (no toolCallContext) is the per-MESSAGE menu; a
// per-call context ({call, toolName, bubbleDiv}) opens the
// per-call menu — only the registry actions for that ONE call — via
// the same deps.onMessageMenu seam. The click stops at the icon: it
// must not toggle a collapsible bubble or reach the document-level
// menu dismissal handler (the menu's own outside-click listener is
// what closes it).
function buildDotsAffordance(deps, message, toolCallContext) {
  const perCall = Boolean(toolCallContext);
  const label = perCall ? "Tool actions" : "Message actions";
  const dots = h("span", {
    class: "chat-message-dots",
    title: label,
    html: dotsMenuIcon,
    on: { click: (event) => {
      if (event && event.stopPropagation) event.stopPropagation();
      // The wrapper rides along so the menu's per-tool action
      // registry (chat-message-tool-actions.js) can read the
      // wrapper's annotations (the dots node is the anchor, not the
      // wrapper). A per-call seat carries the call context instead.
      if (deps.onMessageMenu) {
        const wrapper = dots.parentNode || null;
        deps.onMessageMenu(dots, message, wrapper,
          perCall ? toolCallContext : null);
      }
    } },
  });
  // h()'s plain-property path cannot set aria-label (the hyphenated
  // key would land as an own property, not an attribute); set it the
  // way the partial does.
  dots.setAttribute("aria-label", label);
  return dots;
}

// Build the thumbnail strip for one user message's attachments: one
// clickable <img> per attachment (data URL from mime + base64 data),
// each opening the shared lightbox (deps.openLightbox — the chat
// module's seam into chat-attachments.js). The strip is omitted when
// the message carries no attachments.
function buildAttachmentThumbs(deps, attachments) {
  const strip = h("div", { class: "chat-message-attachments" });
  for (const attachment of attachments) {
    strip.appendChild(h("img", {
      class: "chat-message-attachment-thumb",
      src: "data:" + (attachment.mime || "") + ";base64," + (attachment.data || ""),
      alt: attachment.name || "attachment",
      title: attachment.name || "attachment",
      on: { click: () => deps.openLightbox(attachment) },
    }));
  }
  return strip;
}
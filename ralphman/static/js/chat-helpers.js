"use strict";

// Shared helpers for chat.js (goal CS1): the chat-specific pure
// functions and element-parameterised builders that carry no closure
// state. Plain browser script (no modules): loaded before chat.js in
// foot.html / tests/load.js, so its top-level function declarations are
// visible to chat.js in the shared scope.
//
// Closure dependencies are explicit parameters:
//   sortChats(chats) / dropPosition(chats, dragId, targetId, below) /
//     chatTitle(chats, id) — the chat catalogue is
//     the module's state.chats, passed in rather than closed over.
//   renderContextMeter(meterEl, usage) — the header meter element
//     (el.chatContextMeter), passed in rather than closed over.
//   resolveToolName(messages, toolCallId) — the retained transcript
//     (state.allMessages), passed in rather than closed over.

// truncate and formatTokens live in format.js; parseUsage lives in
// tool-bubble.js; h and setHidden live in dom.js (all loaded before
// this file).

const SUMMARY_MAX = 120;

// One-line summary for a tool result: first line of the output, with a
// line count when the result spans multiple lines.
function toolResultSummary(content) {
  const text = String(content || "");
  // Avoid splitting the whole payload: one indexOf scan for the first
  // line, and a cheap charCode count for the line total only when the
  // result actually spans multiple lines.
  const nl = text.indexOf("\n");
  let summary;
  if (nl === -1) {
    summary = truncate(text || "(empty result)", SUMMARY_MAX);
  } else {
    const first = text.slice(0, nl);
    summary = truncate(first || "(empty result)", SUMMARY_MAX);
    let count = 1;
    for (let i = 0; i < text.length; i++) {
      if (text.charCodeAt(i) === 10) count++;
    }
    summary += " (" + count + " lines)";
  }
  return "\u2713 " + summary;
}

// Sort the catalogue into display order (position, then id) — the
// server's ORDER BY contract (chats.py list_chats). Chats without a
// position keep their relative order after the positioned ones.
function sortChats(chats) {
  chats.sort((a, b) => {
    const pa = a.position, pb = b.position;
    if (typeof pa !== "number" && typeof pb !== "number") return 0;
    if (typeof pa !== "number") return 1;
    if (typeof pb !== "number") return -1;
    if (pa !== pb) return pa - pb;
    return a.id < b.id ? -1 : (a.id > b.id ? 1 : 0);
  });
}

// Midpoint position between the neighbours of the drop slot, or past
// the end when dropped below the last chat (mirrors board.js's
// endPosition). `below` flips the slot when the indicator was on the
// item's lower half.
function dropPosition(chats, dragId, targetId, below) {
  const index = chats.findIndex((c) => c.id === dragId);
  let targetIndex = targetId
    ? chats.findIndex((c) => c.id === targetId)
    : chats.length;
  if (targetIndex === -1) targetIndex = chats.length;
  if (below) targetIndex += 1;
  // Dropping back into the dragged chat's own slot is a no-op: the
  // slot is unchanged when the target is the dragged item itself,
  // or when the slot below it is the dragged item's own slot.
  if (targetIndex === index) return null;
  // The slot below the dragged item is its own slot: dropping there
  // changes nothing. (The harness's fake elements have no identity
  // against the rendered nodes, so compare by chat id.)
  if (targetIndex === index + 1 && targetId === dragId) return null;
  const before = chats[targetIndex - 1];
  const after = chats[targetIndex];
  if (before && after) return (before.position + after.position) / 2;
  if (after) return after.position - 1;
  if (before) return before.position + 1;
  return 1;
}

// Build the per-message token readout from a raw OpenAI-style usage
// dict. The string and tooltip come from the shared formatUsageText /
// usageTooltip helpers (tool-bubble.js), so the chat, runs, and goal
// dialog readouts all render identically. Returns null when usage is
// absent or malformed (non-numeric counts): never zeros, never
// garbage — the same discipline as the context meter.
function buildUsageReadout(usage) {
  const parsed = parseUsage(usage);
  if (!parsed) return null;
  const readout = h("span", { class: "chat-message-usage",
    text: formatUsageText(parsed) });
  // Exact raw numbers on hover for debugging individual tool calls.
  readout.title = usageTooltip(parsed);
  return readout;
}

// Resolve the tool NAME of a tool-call id from the retained
// transcript: the assistant message carrying tool_calls whose entry
// id matches. Tool rows never carry the name themselves, so this is the
// only place the name can come from; null when no matching call is
// found (a result whose call was never retained) or the shape is odd.
// chat-messages.js stamps the resolved name on the tool-result
// wrapper for the per-message menu's type-specific actions.
function resolveToolName(messages, toolCallId) {
  if (toolCallId === undefined || !Array.isArray(messages)) return null;
  for (const message of messages) {
    if (!message || message.role !== "assistant"
        || !Array.isArray(message.tool_calls)) continue;
    for (const call of message.tool_calls) {
      if (call && call.id === toolCallId) {
        return normalizeToolCall(call).name;
      }
    }
  }
  return null;
}

// Build the role-label line: the label on the left, and — when the
// message carries usage — a right-aligned token readout on the same
// line. The line is a flex row so the readout sits flush
// right without disturbing the label's own styling.
function buildRoleLine(message, label) {
  return h("div", { class: "chat-message-role-line" },
    h("div", { class: "chat-message-role", text: label }),
    buildUsageReadout(message.usage));
}

// -- context meter ------------------------------------------------------
// A compact "Context: 42k / 128k (33%)" readout in the chat header.
// The meter is hidden whenever usage is unknown (new chat, endpoint
// that omits usage): never zeros, never "0%".

// Colour thresholds as a fraction of the context window: neutral
// below CONTEXT_WARN_AT, amber from there, red from CONTEXT_DANGER_AT.
const CONTEXT_WARN_AT = 0.7;
const CONTEXT_DANGER_AT = 0.85;

// Render the meter from a usage record: {promptTokens, contextWindow,
// percent} — the shape of both the live `context_usage` event and the
// `contextUsage` field on the chat record (reconciliation).
// The percent is recomputed from the counts when absent so a record
// without one still renders correctly.
function renderContextMeter(meter, usage) {
  if (!meter) return;
  const prompt = usage && Number(usage.promptTokens);
  const window = usage && Number(usage.contextWindow);
  if (!(prompt > 0) || !(window > 0)) {
    // Unknown usage: hide the meter entirely (no zeros).
    setHidden(meter, true);
    meter.textContent = "";
    meter.classList.remove("warn", "danger");
    return;
  }
  const percent = usage.percent !== undefined && usage.percent !== null
    ? Number(usage.percent)
    : Math.round(prompt * 100 / window);
  meter.textContent = "Context: " + formatTokens(prompt) + " / "
    + formatTokens(window) + " (" + percent + "%)";
  meter.classList.remove("warn", "danger");
  if (percent >= CONTEXT_DANGER_AT * 100) {
    meter.classList.add("danger");
  } else if (percent >= CONTEXT_WARN_AT * 100) {
    meter.classList.add("warn");
  }
  setHidden(meter, false);
}

// Set a chat list item's title text and its native tooltip together.
// The tooltip lives on the whole item button (not just the title span)
// so hovering anywhere on the item shows the full name; the text is
// ellipsised by CSS, so the tooltip is the only way to read long names.
function setItemTitle(button, titleSpan, title) {
  const text = title || "Chat";
  titleSpan.textContent = text;
  button.title = text;
}

function chatTitle(chats, id) {
  const chat = chats.find((c) => c.id === id);
  return (chat && chat.title) || "Chat";
}

// -- header-button icon table ------------------------------------------------
// Static button markup for the chat view's icon-adorned controls: a
// table of [button, markup, position] built from icon() constants (no
// user data — the trusted-markup innerHTML rule in dom.js). Extracted
// from chat.js so the chat view modules share one icon-painting path;
// callers pass their own element map (and any extra entries, e.g. the
// subagents header button the chat-subagents module owns). Icon-only
// buttons keep their aria-label + title in the partial; the svg itself
// is aria-hidden.
function buildIconButtonTable(el, extra) {
  const table = [
    // New Chat: plus icon before the label (the partial owns the text).
    [el.btnNewChat, icon("plus"), "afterbegin"],
    // Send: paper-airplane icon after the label.
    [el.btnSendChat, icon("paper-airplane"), "beforeend"],
    // Stop: stop icon after the label.
    [el.btnStopChat, icon("stop"), "beforeend"],
    // Delete Chat: icon-only compact trash button (the partial owns
    // the aria-label, title and disabled state).
    [el.btnDeleteChat, icon("trash"), "afterbegin"],
    // Attach: paperclip inside the input area (the partial owns the
    // positioning; only the glyph is markup).
    [el.btnAttachFile, icon("paper-clip"), "afterbegin"],
  ];
  return extra ? table.concat([extra]) : table;
}

// The icon table entries are [button, markup, prepend]; prepend
// says whether the icon goes before (true) or after (false) the
// button's existing label text. The .icon guard keeps a re-wire
// from duplicating an icon; the innerHTML string concat is safe
// here because the parsed label is plain text (a text node serialises
// without markup), and every markup string is a trusted constant.
function paintButtonIcons(table) {
  for (const [button, markup, prepend] of table || []) {
    if (!button || button.querySelector(".icon")) continue;
    button.innerHTML = prepend ? markup + button.innerHTML
      : button.innerHTML + markup;
  }
}

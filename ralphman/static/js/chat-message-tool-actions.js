"use strict";

// The chat message menu's per-tool action registry: the tool-name ->
// actions layer the overflow menus (chat-message-menu.js) consult —
// the per-CALL menus (the dots/right-click on one tool-call bubble
// inside an assistant wrapper) carry ONLY these rows, and the
// tool-RESULT wrapper's message-level menu interleaves them with its
// fixed entries. Kept separate from the menu module so the menu's
// open/close machinery never touches tool specifics, and so future
// tools drop in here as new registry entries without touching the
// menu or the builder.
//
// Two entry points:
//   callToolActions(deps, message, call)    per-call rows — the call
//     object IS the context, so no wrapper walk and no wrong-call id
//     pairing is possible
//   messageToolActions(deps, message)       the result-wrapper path:
//     the registry builders match the wrapper's annotations
//
// An action builder receives the menu's deps (the same object the
// menu module was constructed with) and the message whose menu is
// being built, and returns a row descriptor or null (null = "no row
// for this message"):
//
//   { label, run }               a menu row; clicking it closes the
//                                menu and runs ``run`` (the per-call
//                                Explain is one)
//   { label, items: [...] }      a labelled group; each item is
//                                { label, run } and renders as its own
//                                row under the label
//
// Plain browser script (no modules): loaded after tool-bubble.js
// (normalizeToolCall) and before chat-message-menu.js in
// foot.html / tests/load.js. Top-level pure helpers only.

// The tool names this registry knows actions for (run_command also
// drives chat-messages.js's per-call affordance detection via
// callToolActions).
const MESSAGE_TOOL_ACTION_NAMES = { runCommand: "run_command", readImage: "read_image" };

// The tool_call_id of one tool-call entry: the OpenAI-shape id or the
// board shape's nested function.id (the two shapes normalizeToolCall
// merges). Null when the entry carries neither.
function toolCallIdOf(call) {
  if (!call || typeof call !== "object") return null;
  const id = call.id !== undefined && call.id !== null ? call.id
    : (call.function && call.function.id);
  return id === undefined || id === null ? null : String(id);
}

// The tool name a tool-result message's call made: the wrapper carries
// the resolved name as its ``data-tool-name`` attribute (set by
// chat-messages.js buildMessageNode from the retained transcript's
// matching assistant tool_calls entry — tool rows never carry the name
// themselves). Null when the wrapper carries none or no matching call
// resolved one.
function toolNameOfWrapper(div) {
  if (!div) return null;
  // The wrapper carries the name on its dataset (chat-messages.js
  // buildMessageNode sets div.dataset.toolName); a real browser also
  // reflects it as the data-tool-name attribute, so both channels are
  // consulted.
  if (div.dataset && div.dataset.toolName) return div.dataset.toolName;
  if (typeof div.getAttribute === "function") {
    return div.getAttribute("data-tool-name") || null;
  }
  return null;
}

// The per-tool action builders, keyed by tool name. A builder returns
// the row descriptor (or null) for ONE message whose tool name matches
// the key; the menu tries every builder and drops nulls.
//
// read_image results: "View image" as a group header over one row per
// attachment — the shared thumbnail-strip pattern (chat-messages.js
// user bubbles) compressed into the menu, each row opening the shared
// lightbox (chat-attachments.js) on that attachment. Snapshot-first:
// the persisted attachments win whenever there are usable ones.
// Path fallback: when the result carries no attachments (the provider
// dropped the images — chat_engine/tool_batch.py's deliberate drop)
// but the matching assistant call's arguments carry a path, one row
// opens the guarded image route for that path (deps.openLightboxUrl).
// Null when neither source yields anything.
function readImageMenuAction(deps, message) {
  if (toolNameOfWrapper(message.__menuWrapper) !== MESSAGE_TOOL_ACTION_NAMES.readImage) {
    return null;
  }
  const attachments = message.attachments;
  if (Array.isArray(attachments) && attachments.length) {
    const items = [];
    for (const attachment of attachments) {
      if (!attachment || typeof attachment !== "object") continue;
      items.push({
        label: attachment.name || "image",
        run: () => deps.openLightbox(attachment),
      });
    }
    if (items.length) return { label: "View image", items };
  }
  // No usable snapshot: fall back to the call's path argument.
  const path = readImagePathOfResult(deps, message);
  if (!path || typeof deps.openLightboxUrl !== "function") return null;
  return {
    label: "View image",
    items: [{
      label: path.split("/").pop() || "image",
      run: () => deps.openLightboxUrl(
        "/api/chat-image?path=" + encodeURIComponent(path), path),
    }],
  };
}

// The path argument of the assistant read_image call a tool-result
// message answers (the wrapper's ``data-tool-call-id`` dataset, set by
// chat-messages.js buildMessageNode): the retained transcript
// (deps.state.allMessages, the same source resolveToolName reads) is
// searched for the assistant message whose tool_calls carry that id
// with name read_image, and its arguments' path is returned. Null
// when no matching call exists or carries no usable path — the menu
// row then stays hidden (the best-effort contract).
function readImagePathOfResult(deps, message) {
  const wrapper = message && message.__menuWrapper;
  const toolCallId = wrapper && wrapper.dataset
    ? wrapper.dataset.toolCallId : null;
  if (!toolCallId) return null;
  const messages = (deps.state && deps.state.allMessages) || [];
  for (const entry of messages) {
    if (!entry || entry.role !== "assistant") continue;
    for (const call of entry.tool_calls || []) {
      const normalized = normalizeToolCall(call);
      if (normalized.name !== MESSAGE_TOOL_ACTION_NAMES.readImage) continue;
      if (String(call.id || (call.function && call.function.id) || "")
          !== String(toolCallId)) continue;
      const args = normalized.args;
      if (args && typeof args === "object"
          && typeof args.path === "string" && args.path.trim()) {
        return args.path;
      }
    }
  }
  return null;
}

// The per-call action descriptors for ONE tool-call entry: the
// context is the call object itself, so the action is built for
// exactly the call whose bubble opened the menu — a wrong-target id
// pairing is structurally impossible. (Today only run_command has a
// call-side action; the read_image result action lives on the
// result-wrapper path in readImageMenuAction.)
function callToolActions(deps, message, call) {
  const actions = [];
  const { name } = normalizeToolCall(call);
  if (name === MESSAGE_TOOL_ACTION_NAMES.runCommand) {
    const action = explainCallAction(deps, call);
    if (action) actions.push(action);
  }
  return actions;
}

// run_command calls: "Explain" — POSTs the call's tool_call_id to the
// server's one-shot explain endpoint (api.explainCommand) and renders
// the returned explanation as an ephemeral readout under that call's
// bubble. The click immediately seats the "Analyzing…" placeholder
// card (chat-message-explanation.js) so the in-flight state is
// visible; success replaces it with the readout, failure removes it
// and surfaces the server's message through the error toast. The menu
// closes on activation, so a second click on the same call is
// impossible — no in-flight locking needed.
function explainCallAction(deps, call) {
  const toolCallId = toolCallIdOf(call);
  if (toolCallId === null) return null;
  const chatId = deps.state.selected;
  if (!chatId) return null;
  return {
    label: "Explain",
    run: async () => {
      const anchor = call.__menuContext && call.__menuContext.bubbleDiv;
      deps.renderPendingExplanation(call, anchor);
      try {
        const data = await deps.api.explainCommand(chatId, toolCallId);
        if (data && typeof data.explanation === "string") {
          deps.renderExplanation(call, anchor, data.explanation);
        }
      } catch (err) {
        deps.removePendingExplanation(call, anchor);
        logClientError("chat explain-command", err);
        toast(err.message, "error");
      }
    },
  };
}

// The per-tool action descriptors for one tool-RESULT wrapper's menu
// (empty when no registered builder matches the wrapper's
// annotations). ``message.__menuWrapper`` is the wrapper node the menu
// is building for (set by the menu module before consulting the
// registry; never rendered).
function messageToolActions(deps, message) {
  const actions = [];
  for (const build of MESSAGE_TOOL_ACTIONS) {
    const action = build(deps, message);
    if (action) actions.push(action);
  }
  return actions;
}

// The result-wrapper registry in menu order. A future tool adds its
// name here plus a builder; nothing else needs to change.
const MESSAGE_TOOL_ACTIONS = [
  readImageMenuAction,
];

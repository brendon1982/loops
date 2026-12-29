"use strict";

// The chat message menu's per-tool action registry: the tool-name ->
// actions layer the per-message overflow menu (chat-message-menu.js)
// consults between its fixed options and the type-specific ones. Kept
// separate from the menu module so the menu's open/close machinery
// never touches tool specifics, and so future tools drop in here as
// new registry entries without touching the menu or the builder.
//
// An action builder receives the menu's deps (the same object the
// menu module was constructed with) and the message whose menu is
// being built, and returns a row descriptor or null (null = "no row
// for this message"):
//
//   { label, run }               a menu row; clicking it closes the
//                                menu and runs ``run``
//   { label, items: [...] }      a labelled group; each item is
//                                { label, run } and renders as its own
//                                row under the label
//
// Plain browser script (no modules): loaded after tool-bubble.js
// (normalizeToolCall) and before chat-message-menu.js in
// foot.html / tests/load.js. Top-level pure helpers only.

// The tool names this registry knows actions for. Both entries are
// also consumed by chat-messages.js's wrapper annotations, so a tool
// added here grows its detection there too.
const MESSAGE_TOOL_ACTION_NAMES = { runCommand: "run_command", readImage: "read_image" };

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

// The call id of a tool-CALL message's bubble wrapper (an assistant
// wrapper carrying tool_calls): the dataset id of the wrapper's first
// annotated <tool-bubble> descendant. chat-messages.js buildMessageNode
// stamps each call's bubble with its call id in build order, so the
// first annotated bubble is the first call. The id lives in the
// dataset because the bubbles are plain nodes, never elements with
// attributes. The walk descends the subtree (the annotated bubble
// sits below the wrapper's direct children, inside the collapsible
// bubble), but each level is copied with an explicit index loop:
// `children` is an HTMLCollection in a real browser — no array
// methods, no Symbol.iterator — so neither array methods on it nor
// Array.from()/spread of it are portable across the browser and the
// test shim.
function callIdOfToolCallWrapper(div) {
  if (!div || !div.children) return null;
  const queue = [];
  for (let i = 0; i < div.children.length; i++) queue.push(div.children[i]);
  while (queue.length) {
    const node = queue.shift();
    if (node.dataset
        && String(node.tagName).toLowerCase() === "tool-bubble"
        && node.dataset.toolCallId !== undefined) {
      return node.dataset.toolCallId;
    }
    if (node.children && node.children.length) {
      queue.push.apply(queue, Array.from(node.children));
    }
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

// run_command calls: "Explain" — POSTs the call's tool_call_id to the
// server's one-shot explain endpoint (api.explainCommand) and renders
// the returned explanation as an ephemeral readout under the call's
// bubble. While the request is in flight the row is disabled (the menu
// closes on activation, so a second click is impossible; the disabled
// state is the pending marker). Success renders
// chat-message-explanation.js's readout; failure surfaces the
// server's message through the error toast.
function explainCommandAction(deps, message) {
  const div = message.__menuWrapper;
  if (div && String(div.className || "").indexOf("chat-message-assistant") === -1) {
    return null;
  }
  const toolCallId = callIdOfToolCallWrapper(div);
  if (toolCallId === null) return null;
  let hasRunCommand = false;
  for (const call of message.tool_calls || []) {
    if (normalizeToolCall(call).name === MESSAGE_TOOL_ACTION_NAMES.runCommand) {
      hasRunCommand = true;
      break;
    }
  }
  if (!hasRunCommand) return null;
  const chatId = deps.state.selected;
  if (!chatId) return null;
  return {
    label: "Explain",
    run: async () => {
      try {
        const data = await deps.api.explainCommand(chatId, toolCallId);
        if (data && typeof data.explanation === "string") {
          deps.renderExplanation(message, div, toolCallId, data.explanation);
        }
      } catch (err) {
        logClientError("chat explain-command", err);
        toast(err.message, "error");
      }
    },
  };
}

// The registry in menu order. A future tool adds its name here plus a
// builder; nothing else needs to change.
const MESSAGE_TOOL_ACTIONS = [
  readImageMenuAction,
  explainCommandAction,
];

// The per-tool action descriptors for one message (empty when no
// registered builder matches). ``message.__menuWrapper`` is the
// wrapper node the menu is building for (set by the menu module
// before consulting the registry; never rendered).
function messageToolActions(deps, message) {
  const actions = [];
  for (const build of MESSAGE_TOOL_ACTIONS) {
    const action = build(deps, message);
    if (action) actions.push(action);
  }
  return actions;
}

// The context line of one explanation readout: the explained command
// for a run_command call, else a generic label. Kept dumb (string in,
// string out) so the readout module stays render-only.
function explanationContextText(message) {
  for (const call of (message && message.tool_calls) || []) {
    const { name, args, command } = normalizeToolCall(call);
    if (name === MESSAGE_TOOL_ACTION_NAMES.runCommand) {
      return command || (args && args.command) || "";
    }
  }
  return "";
}

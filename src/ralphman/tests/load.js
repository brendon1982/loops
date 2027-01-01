"use strict";

// Loads the client-side modules (plain browser scripts) into this context
// so tests can exercise them without a browser.

const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { FakeElement, FakeNode, sharedCustomElements,
        FakeResizeObserver } = require("./harness.js");
const { createShimWindow } = require("./dom-shim.js");

const STATIC_JS = path.join(__dirname, "..", "static", "js");
const STATIC_DIR = path.join(__dirname, "..", "static");

// Assembles static/control_plane.html the same way control_plane.py's
// index render does (same partial markers):
function assembleControlHtml() {
  const template = fs.readFileSync(
    path.join(STATIC_DIR, "control_plane.html"), "utf-8");
  return template.replace(/<!--\s*partial:\s*([^\s>]+?)\s*-->/g, (match, name) => {
    if (name.includes("..") || name.includes("/") || name.includes("\\")) {
      throw new Error("Invalid partial name: " + name);
    }
    return fs.readFileSync(path.join(STATIC_DIR, "partials", name), "utf-8");
  });
}

// Assembles static/index.html the same way server.py `_render_index` does:
// each `<!-- partial: NAME -->` marker is replaced with the contents of
// static/partials/NAME. Tests must see the assembled page, not the skeleton.
function assembleIndexHtml() {
  const template = fs.readFileSync(path.join(STATIC_DIR, "index.html"), "utf-8");
  return template.replace(/<!--\s*partial:\s*([^\s>]+?)\s*-->/g, (match, name) => {
    if (name.includes("..") || name.includes("/") || name.includes("\\")) {
      throw new Error("Invalid partial name: " + name);
    }
    return fs.readFileSync(path.join(STATIC_DIR, "partials", name), "utf-8");
  });
}

function loadClientModules(files) {
  const context = {
    console,
    // Resolve fetch lazily so installFetch() can swap it after load.
    fetch: (...args) => globalThis.fetch(...args),
    document: null,   // tests install their own fake DOM before booting
    // Minimal fake location so nav.js can sync the active view to the URL
    // hash. Tests can override `hash` before booting to simulate deep links.
    // `hostname` feeds workspaces.js's URL builder (it falls back to the
    // loopback host when empty).
    location: { hash: "", hostname: "" },
    // Minimal fake window: main.js registers a pagehide listener on it to
    // close the event stream. Tests can inspect `window.listeners`.
    window: {
      listeners: {},
      addEventListener(type, handler) {
        (this.listeners[type] = this.listeners[type] || []).push(handler);
      },
      // Records window.open(url, target) calls; tests assert on `opened`.
      opened: [],
      open(url, target) {
        this.opened.push({ url, target });
        return null;
      },
      // The switcher navigates via window.location.assign; record the
      // calls so tests can assert on the navigated URL.
      location: {
        hostname: "",
        assigned: [],
        assign(url) { this.assigned.push(url); },
      },
    },
    // Tests install their own fake EventSource before booting main.js;
    // the default throws so a stray stream creation is loud, not silent.
    EventSource: class { constructor() { throw new Error("EventSource not stubbed"); } },
    createElement: (tag) => new FakeElement(tag),
    // `const` declarations in vm scripts do not become context properties,
    // so expose the modules the tests need explicitly.
    __exports: {},
    setInterval: () => 0,
    clearInterval: () => {},
    // Real timers: the modules under test use setTimeout for short UI
    // delays (e.g. the chat's "Turn stopped." line clearing itself), and
    // tests assert on the state before and after those delays. Running
    // callbacks synchronously would make such delays untestable.
    setTimeout: (fn, ms) => setTimeout(fn, ms),
    clearTimeout: (id) => clearTimeout(id),
    // confirm/alert are deliberately NOT provided: the app must use the
    // in-app confirmation dialogue instead of the browser dialogs.
    // Minimal custom element registry shared across contexts (like the
    // real one per window), so a class defined by one loaded confirm.js
    // upgrades <confirm-dialog> elements in every test's fake DOM.
    customElements: sharedCustomElements(),
    // rAF stand-in: the chat window's scroll handler is rAF-throttled
    // (chat-window.js). Running the callback on a real timer keeps the
    // throttle observable in tests (a second scroll in the same tick is
    // still swallowed) without blocking.
    requestAnimationFrame: (fn) => setTimeout(fn, 0),
    // ResizeObserver seam (harness.js FakeResizeObserver): the scroll
    // guard (dom.js createScrollBottomGuard) observes the chat scroll
    // container. The fake DOM ignores CSS, so tests apply layout
    // deltas by hand and then fire the observer explicitly through
    // the seam the fake records on the observed element
    // (area._resizeObserver.fire()); nothing fires on a hidden timer.
    ResizeObserver: FakeResizeObserver,
  };
  // The element class extends HTMLElement; the vm context has no such
  // global, so provide a minimal base class.
  context.HTMLElement = FakeElement;
  // The client's isNode() guard checks `value instanceof Node`; the vm
  // context has no Node global, so provide a minimal base class that
  // every fake node (elements, text nodes, fragments) inherits from.
  context.Node = FakeNode;
  // Minimal CustomEvent so elements can dispatch events (e.g. the
  // <tool-bubble> "toggle" event). The fake DOM's dispatchEvent only
  // needs `type` and the bubbling/composed flags.
  context.CustomEvent = class CustomEvent {
    constructor(type, opts) {
      this.type = type;
      this.bubbles = !!(opts && opts.bubbles);
      this.composed = !!(opts && opts.composed);
      if (opts && opts.detail !== undefined) this.detail = opts.detail;
    }
  };
  // Vendored browser libraries (marked + DOMPurify), loaded before the
  // client modules — mirroring the <script> order in foot.html. DOMPurify's
  // UMD factory resolves its window via `typeof window > 'u' ? null : window`,
  // so it needs a real-ish window global; the dom-shim provides one. The
  // vendor files are run unmodified in a nested context whose global IS the
  // shim window, then their globals are copied into the main context.
  const shimWin = createShimWindow();
  const vendorCtx = vm.createContext(shimWin);
  const VENDOR_JS = path.join(STATIC_JS, "vendor");
  for (const file of ["marked.umd.js", "purify.min.js"]) {
    const code = fs.readFileSync(path.join(VENDOR_JS, file), "utf-8");
    vm.runInContext(code, vendorCtx, { filename: file });
  }
  context.marked = vm.runInContext("marked", vendorCtx);
  context.DOMPurify = vm.runInContext("DOMPurify", vendorCtx);
  vm.createContext(context);
  // The default is the workspace server's full module set (foot.html),
  // minus workspaces.js: the switcher is control-plane-only now. Callers
  // pass an explicit file list to mirror another page's script tags
  // (e.g. control_foot.html for the control plane's page).
  const MODULES = files || ["api.js", "dom.js", "stylized-field.js", "icons.js", "status-modes.js", "config.js", "format.js", "markdown.js", "registry.js", "window-list.js", "confirm.js", "toast.js",
                      "tool-bubble.js", "log-renderer.js", "log-explain.js", "log-image.js", "log-call-menu.js", "nav.js", "events.js",
                      "chat-helpers.js", "popover-position.js", "popover-menu-dismiss.js", "chat-status-list.js", "chat-status.js", "chat-list.js", "chat-stream.js", "chat-window.js", "chat-thinking.js", "chat-messages-bubble-parts.js", "chat-messages.js", "chat-messages-call-bubbles.js", "chat-message-tool-actions.js", "chat-message-menu.js", "chat-message-explanation.js", "chat-attachments.js", "chat-queue.js", "chat-panels.js", "chat-actions.js", "chat-subagents.js", "chat-subagents-live.js", "chat-subagents-header.js", "chat-subagents-result.js", "chat.js", "board-helpers.js", "board-dialog-scroll.js", "board-feature-history.js", "board-action-menu.js",
                      "board-action-wiring.js", "board-goal-dialog.js",
                      "board-goal-events.js", "board-goal-detail.js", "board-goal-edit.js",
                      "board-feature-dialog.js", "instance-indicator.js", "workspace-name.js",
                      "workspace-switcher.js",
                      "board-card-flyout.js", "board-cards.js", "board-system.js", "board-stream.js",
                      "board-archive-list.js", "board-archive.js",
                      "board.js",
                      "runs-list-items.js", "runs.js", "events-view.js",
                      "prompts-view-helpers.js", "prompts-text.js", "prompts-diff.js", "prompts-view.js", "health-view.js",
                      "settings-validation.js", "settings-policy.js", "settings-skills.js", "settings.js", "app-boot-views.js"];
  for (const file of MODULES) {
    const code = fs.readFileSync(path.join(STATIC_JS, file), "utf-8");
    vm.runInContext(code, context, { filename: file });
  }
  // Export the top-level symbols the loaded modules actually declare.
  // The candidate list below covers every module's public surface;
  // names belonging to modules NOT in this run (e.g. the chat modules
  // when only the control plane's script set loads) are filtered out by
  // checking the declaration in the source files, so a partial load
  // never throws "X is not defined".
  const CANDIDATES = ["api", "h", "renderList", "renderListInto", "clear", "setTemplate", "byId",
    "StylizedFieldElement",
    "isNode", "logClientError", "icon", "statusModeLabel",
    "domSetMessage", "isAtBottom", "scrollBottom", "SCROLL_BOTTOM_THRESHOLD", "textNode", "renderEmpty", "makeToggle", "setHidden",
    "createConfirmElement", "createToastHostElement", "toast", "ToolBubbleElement",
    "formatTokens", "formatDurationSeconds", "formatDate", "truncate", "metaLine",
    "setAppConfig", "appConfigFromSettings", "getDateFormat",
    "renderMarkdown", "marked", "DOMPurify",
    "toolCallHint", "toolCallSummary", "toolCallDetail", "parseUsage", "formatUsageText", "usageTooltip",
    "setToolIconCatalog", "toolIconFor",
    "buildLogEventNode", "logNoteText", "logEventLabel", "logEventBody",
    "createLogExplainModule",
    "createLogImageModule",
    "createLogCallMenuModule",
    "logImageCallPath",
    "createNavModule", "createEventStream", "createChatModule", "createChatListModule", "createChatStreamModule", "createWindowListModule", "createChatWindowModule", "createChatMessagesModule", "createChatThinkingModule", "createChatAttachmentsModule", "createChatQueueModule",
    "createBoardModule", "createBoardActionMenuModule", "createBoardActionWiringModule", "createRunsModule", "createEventsViewModule", "createHealthViewModule", "createPromptsViewModule",
    "wordDiff", "splitWords", "splitSections", "renderPromptsDiff", "renderPromptsStructure",
    "renderPromptsRendered", "promptsBaseInfo", "promptsTabLabel", "promptsKindLabel",
    "provenanceLabel", "createWorkspacesModule", "createSettingsModule", "validateSettings", "findSettingsProblem",
    "createWorkspacesFormModule", "findWorkspaceFormProblem", "findToolPolicyProblem",
    "createChatActionsModule", "createChatPanelsModule", "createChatStatusModule", "createChatStatusListModule", "createChatSubagentsModule", "createSubagentsLiveModule", "positionAnchoredPopover",
    "createChatMessageExplanationModule", "messageToolActions", "callToolActions",
    "createPopoverMenuDismissModule",
    "decorateCallBubble", "toolCallIdOf",
    "registerView", "getViewRegistry", "createInstanceIndicatorModule",
    "createAppBootViewsModule",
    "createWorkspaceNameModule", "createWorkspaceSwitcherModule"];
  const declared = new Set();
  const declRe = /^\s*(?:async\s+)?(?:function\*?|class|const|let|var)\s+([A-Za-z_$][\w$]*)/gm;
  for (const file of MODULES) {
    const code = fs.readFileSync(path.join(STATIC_JS, file), "utf-8");
    let m;
    while ((m = declRe.exec(code)) !== null) declared.add(m[1]);
  }
  const present = CANDIDATES.filter((name) => declared.has(name));
  vm.runInContext("Object.assign(__exports, { " +
    present.join(", ") + " });", context);
  return Object.assign(context, context.__exports);
}

module.exports = { loadClientModules, STATIC_JS, STATIC_DIR, assembleIndexHtml,
  assembleControlHtml, FakeResizeObserver };

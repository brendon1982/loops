"use strict";

// <tool-bubble> — a collapsed one-line bubble that expands to show a
// full payload, shared by the chat view (chat.js) and the logs view
// (runs.js).
//
// Public API (properties, not attributes — payloads can be large):
//   summary   (string)  the one-line summary shown when collapsed
//   detail    (string)  the full payload shown when expanded
//   expanded  (boolean) reflects and controls the expansion state
//
// Expansion tracking: the element dispatches a "toggle" CustomEvent
// (bubbles: true) whenever the expansion state changes — including
// programmatic changes via the `expanded` setter. Callers that need to
// track expansion (chat.js does, per message seq) listen for "toggle"
// and read `expanded` after the fact; that is the documented contract.
//
// Styling: the bubble's layout lives inside its shadow DOM. Host pages
// theme it with CSS custom properties:
//   --tool-bubble-summary-color        summary text colour
//                                      (default: var(--muted))
//   --tool-bubble-summary-hover-color  summary hover colour
//                                      (default: var(--text))
// and with ::part("summary") / ::part("detail") for anything else. The
// host element itself is display:block; the surrounding bubble chrome
// (background, border, padding) stays with the wrapper markup each view
// provides, so the two views keep their own visual language.
//
// Tool-call summary icons: toolCallSummary prefixes the summary with the
// server's per-tool icon from the catalog fetched at boot
// (setToolIconCatalog, loaded by main.js from /api/tool-icons). The map
// is held in a module global and read synchronously; before the fetch
// lands (or when it fails) every summary renders with the wrench
// fallback, and so does any tool name the catalog has never seen.

const TOOL_BUBBLE_TEMPLATE = `
<style>
  :host { display: block; }
  [hidden] { display: none !important; }

  button {
    display: block;
    width: 100%;
    margin: 3px 0 0;
    padding: 0;
    border: none;
    background: none;
    color: var(--tool-bubble-summary-color, var(--muted));
    font-family: ui-monospace, Consolas, monospace;
    font-size: 0.8rem;
    line-height: 1.45;
    text-align: left;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    cursor: pointer;
  }

  button:hover {
    color: var(--tool-bubble-summary-hover-color, var(--text));
  }

  button:focus {
    outline: 1px solid var(--accent);
    outline-offset: 2px;
  }

  pre {
    margin: 3px 0 0;
    font-family: ui-monospace, Consolas, monospace;
    font-size: 0.8rem;
    line-height: 1.45;
    white-space: pre-wrap;
    word-break: break-word;
    max-height: 300px;
    overflow: auto;
  }
</style>
<button part="summary" type="button" aria-expanded="false"></button>
<pre part="detail" hidden></pre>
`;

class ToolBubbleElement extends HTMLElement {
  constructor() {
    super();
    const root = this.attachShadow({ mode: "open" });
    // Static, trusted markup (no user data interpolated); dom.js is
    // loaded before this file, so setTemplate is available here.
    setTemplate(root, TOOL_BUBBLE_TEMPLATE);
    const button = root.querySelector("button");
    const detail = root.querySelector("pre");
    // The summary is a real <button>, so Enter/Space activate it
    // natively. The keydown handler makes the toggle explicit and
    // preventDefault() suppresses the native click, so the toggle fires
    // exactly once per activation.
    button.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        this.toggle();
      }
    });
    button.addEventListener("click", () => this.toggle());
    // Clicking anywhere else on the bubble also toggles. Clicks that
    // originated on the summary button are ignored: its own handler
    // already toggled and the click bubbles up here.
    this.addEventListener("click", (event) => {
      if (typeof event.composedPath === "function"
          && event.composedPath()[0] === button) return;
      this.toggle();
    });
    this._button = button;
    this._detail = detail;
    this._expanded = false;
    // Lazy detail hydration: the payload string is held here and only
    // written into the <pre> on the first expansion (collapsed bubbles
    // never show it, so large payloads stay out of the DOM until asked
    // for). _hydrated tracks whether the <pre> holds the current text.
    this._detailText = "";
    this._hydrated = false;
  }

  get summary() { return this._button.textContent; }
  set summary(value) {
    this._button.textContent = String(value == null ? "" : value);
  }

  get detail() { return this._detailText; }
  set detail(value) {
    this._detailText = String(value == null ? "" : value);
    // If the bubble is already expanded, keep the visible <pre> in sync
    // so the content never goes stale (call sites normally set detail
    // before expanded, but the invariant must hold either way). When
    // collapsed, mark the <pre> stale so the next expansion re-hydrates.
    if (this._expanded) {
      this._detail.textContent = this._detailText;
      this._hydrated = true;
    } else {
      this._hydrated = false;
    }
  }

  get expanded() { return this._expanded; }
  set expanded(value) {
    this._expanded = Boolean(value);
    // Hydrate on first expand: write the stored payload into the <pre>
    // once, then unhide. Collapsing does not clear the <pre>, so
    // re-expanding is free.
    if (this._expanded && !this._hydrated) {
      this._detail.textContent = this._detailText;
      this._hydrated = true;
    }
    this._detail.hidden = !this._expanded;
    this._button.setAttribute("aria-expanded", this._expanded ? "true" : "false");
    this.dispatchEvent(new CustomEvent("toggle", { bubbles: true }));
  }

  toggle() { this.expanded = !this._expanded; }
}

if (typeof customElements !== "undefined"
    && typeof customElements.define === "function") {
  customElements.define("tool-bubble", ToolBubbleElement);
}

// -- shared formatting helpers ---------------------------------------------
// These were byte-identical between chat.js and runs.js before the
// extraction; they live here so both views share one implementation.
// The genuinely view-specific summaries (chat's content-based
// toolResultSummary, runs' command/exit-code-based one) stay local to
// each view.

const TOOL_SUMMARY_MAX = 120;

// truncate lives in format.js (loaded before this file).

// The wrench: the fallback icon for any tool name the catalog has not
// mapped (an unknown name, or a render before the catalog has landed).
const TOOL_ICON_FALLBACK = "\ud83d\udd27";

// name -> icon, from the server's /api/tool-icons catalog. Empty until
// setToolIconCatalog runs (boot fetch); every lookup falls back to the
// wrench meanwhile, so pre-load renders are well-defined.
let toolIconCatalogMap = {};

// Install the server's icon catalog (name -> emoji string). Malformed
// entries are skipped; the catalog replaces the previous one wholesale.
// main.js calls this with the boot fetch's payload.
function setToolIconCatalog(catalog) {
  if (!catalog || typeof catalog !== "object") return;
  const next = {};
  for (const name of Object.keys(catalog)) {
    const icon = catalog[name];
    if (typeof icon === "string" && icon) next[name] = icon;
  }
  toolIconCatalogMap = next;
}

// The icon for a tool name: the catalog's entry, else the wrench.
function toolIconFor(name) {
  return toolIconCatalogMap[name] || TOOL_ICON_FALLBACK;
}

// Normalize the two tool-call shapes into one:
//   OpenAI-style (chat.js, runs.js): { function: { name, arguments } }
//   board event shape (board-helpers.js): { name, arguments, command }
// `arguments` may be a JSON string or an already-parsed object; it is
// returned parsed when possible, raw otherwise. `command` is the board
// shape's out-of-band command hint (run_command events carry it outside
// the args); it is undefined for the OpenAI shape.
function normalizeToolCall(call) {
  const fn = (call && call.function) || {};
  const name = fn.name || (call && call.name) || "tool";
  let args = fn.arguments !== undefined ? fn.arguments : (call && call.arguments);
  if (typeof args === "string") {
    try { args = JSON.parse(args); } catch (err) { /* keep raw */ }
  }
  const command = call && typeof call.command === "string" ? call.command : null;
  return { name, args, command };
}

// Short argument hint for a tool call: the command for run_command,
// the path for file tools, otherwise a compact JSON of the arguments.
// `command` (optional) overrides the hint when given — the board's
// run_command events carry the command outside the args.
function toolCallHint(name, args, command) {
  if (typeof command === "string" && command) return command;
  if (!args || typeof args !== "object") return "";
  if (name === "run_command" && typeof args.command === "string") {
    return args.command;
  }
  for (const key of ["path", "file_path", "filename"]) {
    if (typeof args[key] === "string") return args[key];
  }
  try {
    return JSON.stringify(args);
  } catch (err) {
    return "";
  }
}

// One collapsed line per tool call: "<icon> name \u2014 hint", where
// <icon> is the server-mapped icon for the tool (toolIconFor; the
// wrench fallback for an unknown name or a pre-catalog render).
function toolCallSummary(call) {
  const { name, args, command } = normalizeToolCall(call);
  const hint = toolCallHint(name, args, command);
  return toolIconFor(name) + " " + name
    + (hint ? " \u2014 " + truncate(hint, TOOL_SUMMARY_MAX) : "");
}

// Parse an OpenAI-style usage dict into {prompt, completion, cached}
// numbers, or null when the input is missing/unusable. Shared by every
// per-message token readout (chat, runs, goal dialog):
// see formatUsageText for the single canonical string.
//
// Guard behaviour: every call site guarded identically — a missing or
// non-object usage, or a prompt/completion count that is not a number
// >= 0 (Number("lots") is NaN, Number(null) is 0 but null is rejected
// by the >= 0 check only because NaN/undefined fail; null coerces to 0
// and passes, matching today's behaviour at all sites) — yields null.
// `cached` is read from prompt_tokens_details.cached_tokens and
// defaults to 0 when the details block or the field is absent.
function parseUsage(usage) {
  if (!usage || typeof usage !== "object") return null;
  const prompt = Number(usage.prompt_tokens);
  const completion = Number(usage.completion_tokens);
  if (!(prompt >= 0) || !(completion >= 0)) return null;
  const details = usage.prompt_tokens_details;
  const cached = details ? Number(details.cached_tokens) : 0;
  return { prompt, completion, cached };
}

// The single canonical token-count string for a parsed usage dict:
// "5.8k in / 67 out", plus a "· 5.8k cached" suffix when the prompt
// tokens included cached ones. Every per-message readout (chat, runs,
// goal dialog) renders this exact string — one format across all
// surfaces, so a user who learns one learns all.
// Counts are compacted via formatTokens; the cached suffix is omitted
// when zero.
function formatUsageText(parsed) {
  const { prompt, completion, cached } = parsed;
  let text = formatTokens(prompt) + " in / " + formatTokens(completion)
    + " out";
  if (cached > 0) text += " \u00b7 " + formatTokens(cached) + " cached";
  return text;
}

// The raw-number tooltip shared by every readout: exact counts for
// debugging individual tool calls, hidden behind the compact display.
function usageTooltip(parsed) {
  const { prompt, completion, cached } = parsed;
  return "prompt: " + prompt + ", completion: " + completion
    + ", cached: " + (cached > 0 ? cached : 0);
}

// Full payload shown when a tool-call bubble is expanded.
function toolCallDetail(call) {
  const { name, args } = normalizeToolCall(call);
  let detail;
  try {
    detail = typeof args === "string" ? args : JSON.stringify(args, null, 2);
  } catch (err) {
    detail = "";
  }
  return "tool_call: " + name + "\n" + (detail || "");
}
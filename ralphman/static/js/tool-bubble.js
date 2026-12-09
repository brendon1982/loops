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
    root.innerHTML = TOOL_BUBBLE_TEMPLATE;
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
  }

  get summary() { return this._button.textContent; }
  set summary(value) {
    this._button.textContent = String(value == null ? "" : value);
  }

  get detail() { return this._detail.textContent; }
  set detail(value) {
    this._detail.textContent = String(value == null ? "" : value);
  }

  get expanded() { return this._expanded; }
  set expanded(value) {
    this._expanded = Boolean(value);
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

function truncateText(text, max) {
  text = String(text).replace(/\s+/g, " ").trim();
  return text.length > max ? text.slice(0, max - 1) + "\u2026" : text;
}

// Short argument hint for a tool call: the command for run_command,
// the path for file tools, otherwise a compact JSON of the arguments.
function toolCallHint(name, args) {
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

// One collapsed line per tool call: "\ud83d\udd27 name \u2014 hint".
function toolCallSummary(call) {
  const fn = call.function || {};
  const name = fn.name || "tool";
  let args = fn.arguments;
  if (typeof args === "string") {
    try { args = JSON.parse(args); } catch (err) { /* keep raw */ }
  }
  const hint = toolCallHint(name, args);
  return "\ud83d\udd27 " + name + (hint ? " \u2014 " + truncateText(hint, TOOL_SUMMARY_MAX) : "");
}

// Full payload shown when a tool-call bubble is expanded.
function toolCallDetail(call) {
  const fn = call.function || {};
  let args = fn.arguments;
  if (typeof args === "string") {
    try { args = JSON.stringify(JSON.parse(args), null, 2); } catch (err) { /* raw */ }
  } else if (args !== undefined && args !== null) {
    try { args = JSON.stringify(args, null, 2); } catch (err) { /* raw */ }
  }
  return "tool_call: " + (fn.name || "tool") + "\n" + (args || "");
}
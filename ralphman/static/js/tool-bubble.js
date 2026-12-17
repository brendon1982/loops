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
// Animation: toggling expands the detail area via a grid-template-rows
// 0fr -> 1fr transition (with a matching opacity fade) and rotates the
// summary's chevron 180deg. The chevron is an inline SVG copy of the
// vendored Heroicons "chevron-down" outline symbol rather than an
// external <use href="/svg/vendor/..."> reference: the sprite symbols
// carry no presentation attributes, and the app's icon paint
// (.icon-outline fill/stroke rules in css/base.css) is document-level
// CSS that does NOT cross the shadow boundary, so an external
// reference here would render unpainted. The inline copy carries its
// own stroke attributes and stays pure decoration (aria-hidden), and
// is sized in em so it scales with the summary text (the shared .icon
// class is document-level CSS and cannot reach into the shadow root).
// Everything animates only when prefers-reduced-motion does not
// request reduced motion.

const TOOL_BUBBLE_TEMPLATE = `
<style>
  :host { display: block; }
  [hidden] { display: none !important; }

  button {
    display: flex;
    align-items: center;
    gap: 0.35em;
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
    cursor: pointer;
  }

  /* The summary text truncates inside the flex row while the chevron
     stays pinned to the trailing edge. */
  .label {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  button:hover {
    color: var(--tool-bubble-summary-hover-color, var(--text));
  }

  button:focus {
    outline: 1px solid var(--accent);
    outline-offset: 2px;
  }

  .chevron {
    flex-shrink: 0;
    /* Matches the .icon default sizing (css/base.css), which cannot
       apply across the shadow boundary. */
    width: 1.2em;
    height: 1.2em;
    transition: transform 0.2s ease;
  }

  :host([expanded]) .chevron {
    transform: rotate(180deg);
  }

  /* The detail wrapper animates the expansion: grid-template-rows
     0fr -> 1fr grows the row to the content height smoothly (the inner
     <pre> is clamped to min-height:0 so it can shrink to nothing). The
     opacity fade keeps the payload from popping in. No JS timers: the
     collapse is the same transition run in reverse. */
  .detail-wrap {
    display: grid;
    grid-template-rows: 0fr;
    opacity: 0;
    transition: grid-template-rows 0.2s ease, opacity 0.2s ease;
  }

  :host([expanded]) .detail-wrap {
    grid-template-rows: 1fr;
    opacity: 1;
  }

  pre {
    min-height: 0;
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
<button part="summary" type="button" aria-expanded="false"><span class="label"></span><svg class="chevron" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m19.5 8.25-7.5 7.5-7.5-7.5"/></svg></button>
<div class="detail-wrap"><pre part="detail"></pre></div>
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
    // The summary text lives in a dedicated span so the chevron sits
    // beside it in the flex row; the getter/setter keep their contract
    // against the text only (no icon markup leaks in).
    const label = root.querySelector(".label");
    // Clicking anywhere else on the bubble also toggles. Clicks that
    // originated on the summary button are ignored: its own handler
    // already toggled and the click bubbles up here.
    this.addEventListener("click", (event) => {
      if (typeof event.composedPath === "function"
          && event.composedPath()[0] === button) return;
      this.toggle();
    });
    this._button = button;
    this._label = label;
    this._detail = detail;
    // Reflect the expansion state so the shadow CSS (and its
    // transitions) key off the same state the `expanded` property
    // reports. Seed from any author-provided `expanded` attribute
    // (attribute parsing happens before upgrade); the default false
    // matches the collapsed template markup, so a collapsed start
    // needs no attribute write and never animates in. Starting
    // expanded suppresses transitions for the first toggle so the
    // initial paint shows the open state without animating.
    this._expanded = this.hasAttribute("expanded");
    if (this._expanded) this._suppressFirstTransition = true;
    // The user's reduced-motion preference, read once. Absent
    // matchMedia (old/odd host) means "no preference": animate.
    this._reducedMotion = typeof window !== "undefined"
      && typeof window.matchMedia === "function"
      && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    // Lazy detail hydration: the payload string is held here and only
    // written into the <pre> on the first expansion (collapsed bubbles
    // never show it, so large payloads stay out of the DOM until asked
    // for). _hydrated tracks whether the <pre> holds the current text.
    this._detailText = "";
    this._hydrated = false;
  }

  get summary() { return this._label.textContent; }
  set summary(value) {
    this._label.textContent = String(value == null ? "" : value);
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
    // before the wrapper reveals it, so the transition never animates
    // an empty box. Collapsing does not clear the <pre>, so re-expanding
    // is free — including a re-collapse mid-animation.
    if (this._expanded && !this._hydrated) {
      this._detail.textContent = this._detailText;
      this._hydrated = true;
    }
    // The wrapper is always rendered; visibility and the chevron angle
    // come from the :host([expanded]) CSS rules, which transition. The
    // <pre> itself is no longer toggled with `hidden` — the 0fr row is
    // what collapses it. The attribute is presence-based: its absence
    // is what selects the collapsed rules (a literal "false" value
    // would still match [expanded]).
    if (this._expanded) this.setAttribute("expanded", "");
    else this.removeAttribute("expanded");
    if (this._suppressFirstTransition) {
      this._suppressFirstTransition = false;
      // Force a style flush with transitions suppressed, then clear
      // the suppression so later toggles animate; the clear itself
      // must not animate.
      this.style.transition = "none";
      void this.offsetHeight;
      this.style.transition = "";
    }
    // prefers-reduced-motion: make the state change instantaneous by
    // suppressing the shadow transitions until the next frame. The
    // override is inert once the new state is committed, so later
    // toggles animate again (with the preference still set, every
    // toggle takes this path and stays instant).
    if (this._reducedMotion) {
      const style = this._motionStyle ||
        (this._motionStyle = this.shadowRoot.appendChild(document.createElement("style")));
      style.textContent =
        ".detail-wrap, .chevron { transition: none !important; }";
      if (typeof requestAnimationFrame === "function") {
        requestAnimationFrame(() => { style.textContent = ""; });
      } else {
        style.textContent = "";
      }
    }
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

// One collapsed line per tool call: "\ud83d\udd27 name \u2014 hint".
function toolCallSummary(call) {
  const { name, args, command } = normalizeToolCall(call);
  const hint = toolCallHint(name, args, command);
  return "\ud83d\udd27 " + name + (hint ? " \u2014 " + truncate(hint, TOOL_SUMMARY_MAX) : "");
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
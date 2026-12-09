# Goal: Extract the collapsible tool bubble into a `<tool-bubble>` web component

The chat view (`ralphman/static/js/chat.js`) and the logs view
(`ralphman/static/js/runs.js`) each contain their own implementation of
a collapsed one-line bubble that expands to show a full payload:
`buildCollapsibleBubble()` in chat.js and `buildCollapsible()` in
runs.js, plus near-duplicate summary/detail formatting helpers
(`toolCallSummary`, `toolCallDetail`, `toolResultSummary` exist in both
files with small variations). Extracting the bubble into a shared
native custom element `<tool-bubble>` removes the duplication and gives
both views one component to style and extend.

## What to build

1. **A new custom element `<tool-bubble>`** in a new file
   `ralphman/static/js/tool-bubble.js`, defined with
   `customElements.define` and loaded by the existing script wiring
   (follow however `main.js` currently loads the other modules).

   - The element renders a summary line (a real `<button>` for
     keyboard access) and a hidden `<pre>` body; clicking the bubble or
     pressing Enter/Space on the summary toggles expansion, with
     `aria-expanded` kept in sync. This is the behaviour both current
     implementations have.
   - Public API: properties (not attributes — payloads can be large)
     for `summary` (string) and `detail` (string), plus an `expanded`
     boolean property reflecting/controlling expansion state. The
     element dispatches no events beyond native click/keydown; callers
     that need to track expansion (chat.js does, per message seq) can
     listen for a custom `toggle` event or read `expanded` after the
     fact — pick one and document it.
   - Expansion state lives **inside** the element. chat.js currently
     tracks it externally in `state.expandedSeqs` so a full re-render
     (reconnect refetch) can restore it; keep that external tracking
     working — the element's `expanded` property is what chat.js reads
     and writes to restore state.
   - Styling: use shadow DOM with the bubble's own layout inside, but
     expose the visual hooks the two views need (severity/role
     variants, summary colour) via CSS custom properties or `::part`
     so `chat.css` and `lists.css`/`runs` styles can still theme each
     view's bubbles differently. Do not merge the two views' visual
     languages — they differ (chat bubbles vs. event list items with
     kind/step meta); the element should support the union of what both
     need, with the rest left to the host page's styling.

2. **Migrate chat.js.** Replace `buildCollapsibleBubble()` with
   `<tool-bubble>` instances. Keep `toolCallSummary`/`toolCallDetail`/
   `toolResultSummary` in chat.js (or move the shared ones into
   tool-bubble.js if they end up identical — see below). The
   assistant-wrapper logic (role label placement, prose above the
   bubbles) stays in chat.js; only the bubble itself moves.

3. **Migrate runs.js.** Replace `buildCollapsible()` with
   `<tool-bubble>` instances. The event-list-specific chrome (kind
   label, step meta, ▸/▾ toggle glyph) must be preserved — either as
   slots/parts on the element or as wrapper markup runs.js keeps.
   `buildEventBubble()` (the non-collapsible bubble) is **out of
   scope** — leave it alone.

4. **Dedupe the formatting helpers.** `toolCallSummary` and
   `toolCallDetail` are near-identical in both files; `toolResultSummary`
   differs (chat summarises the content, runs summarises command + exit
   code + first line). Move the identical ones into tool-bubble.js (or
   a small shared helper module it exports) and keep the genuinely
   different ones local to each view. Do not force the different
   summaries into one function.

## Constraints

- Native web components only: `customElements.define`, shadow DOM, no
  libraries, no build step.
- No visual regression: both views must look as they do today. The
  chat thread and the logs event list are styled by different CSS
  files; the element must not impose one view's look on the other.
- No behaviour change: seq dedupe, stick-to-bottom scrolling,
  expansion-state restoration on reconnect refetch, and the logs
  filter box must all keep working.
- Keep the element small; no configuration framework.

## Definition of done

- `ralphman/static/js/tool-bubble.js` exists and defines
  `<tool-bubble>`; it is loaded by the app.
- `buildCollapsibleBubble()` is gone from chat.js and
  `buildCollapsible()` is gone from runs.js; both use the element.
- The duplicated summary/detail helpers are deduped as described.
- Manual check: in the chat view, send a message that triggers a tool
  call — bubble collapses/expands, expansion survives a reconnect
  refetch; in the logs view, open a run — event bubbles still show
  kind/step meta and expand correctly.
- All existing tests pass (root suite and `ralphman` suite).

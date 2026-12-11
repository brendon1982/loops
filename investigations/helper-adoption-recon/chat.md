# chat.js — helper adoption findings

## Summary
chat.js is a heavy helper consumer (renderList, createSeqTracker,
domSetMessage, isAtBottom/scrollBottom, formatDate, truncate,
formatTokens) and the refactor's adoptions there are complete. Remaining
opportunities: leftover `innerHTML = ""` wipes, hand-rolled hidden
toggles, h()-able builders, and a usage-readout near-duplication shared
with runs.js.

## Opportunities
- **Location**: `renderMessages` (~L701-702), `syncPanels` (~L423).
- **What it does now**: `el.chatMessages.innerHTML = ""`.
- **Helper that fits**: `clear(el.chatMessages)` (dom.js).
- **Risk/effort**: trivial.

- **Location**: `setTurnRunning` (~L198), `renderContextMeter`
  (~L373, ~L389), `setPanelVisible` (~L394-395).
- **What it does now**: `toggleAttribute("hidden", bool)` hand-rolled.
- **Helper that fits**: `setHidden(node, bool)` (dom.js).
- **Risk/effort**: trivial.

- **Location**: `renderList` empty branch (~L595-601).
- **What it does now**: `clear()` + hand-built `<li class="empty">`.
- **Helper that fits**: `renderEmpty` emits `<pre>`, not `<li>` — needs
  a list-item variant ("new helper needed": `renderEmptyItem` or a tag
  option on renderEmpty). Same gap in runs.js and goals.js.
- **Risk/effort**: small; CSS depends on the `<li class="empty">` tag.

- **Location**: `buildChatItem` (~L612-664), `buildRoleLine`
  (~L268-283), `buildUsageReadout` (~L285-303), `appendMessage`
  (~L305-345) message-body branches.
- **What it does now**: createElement chains.
- **Helper that fits**: `h()` (dom.js). buildChatItem keeps refs
  (title, meta) for update — h() handles that. appendMessage's
  `<pre class="chat-message-body">` branches are literally
  `textNode("chat-message-body", ...)` candidates.
- **Risk/effort**: small cosmetic churn.

- **Location**: `buildUsageReadout` (~L285-303) vs runs.js
  `buildUsageMeta` (~L340-353).
- **What it does now**: both parse an OpenAI-style usage dict
  (`prompt_tokens`/`completion_tokens`, guard non-numeric) and format
  with `formatTokens`. Chat adds a cached suffix and a hover title;
  runs uses ↑/↓ arrows.
- **Helper that fits**: near-duplication — a shared
  `parseUsage(usage)` returning `{prompt, completion, cached}` or null
  would cover both ("new helper needed", small). The rendered strings
  differ enough to stay per-view.
- **Risk/effort**: small; needs-design on where it lives (tool-bubble.js
  already hosts the shared toolCall* formatters and is loaded by both).

- **Location**: `reconcile` (~L177-193) and the try/catch+stale-check
  shape in `open` (~L719-744).
- **What it does now**: fetch → check `state.selected !== id` → apply,
  with catch handling — the same shape `loadGuarded` (board-helpers.js)
  encapsulates.
- **Helper that fits**: `loadGuarded(fetcher, apply, isStale)` — but it
  lives in board scope; move it to dom.js first (see board-helpers.md)
  before chat adopts it. reconcile's catch-and-retry semantics differ
  slightly (it returns silently on transient failure), so only `open`
  is a clean fit.
- **Risk/effort**: small; depends on the loadGuarded relocation.

- **Location**: `setMessage` wrapper (~L715-717).
- **What it does now**: one-line wrapper over `domSetMessage(el.chatMessage, ...)`.
- **Helper that fits**: already the right pattern (same as
  board-helpers' board wrapper). No change.

## Non-candidates
- `toolResultSummary` (~L216-227): chat-specific (content-based, line
  counts); runs.js has a different one (command/exit-code-based). The
  refactor deliberately kept them local — correct.
- `buildCollapsibleBubble` (~L230-266): tool-bubble custom element with
  role-line chrome and seq tracking; not a makeToggle candidate.
- `sortChats`/drag-and-drop block (~L455-590): mirrors board.js DnD but
  the position math is list-shape-specific; a shared DnD helper would be
  a large new abstraction, not worth it for two consumers.
- `setItemTitle`/`updateListItemTitle` (~L666-687): chat-title
  fallback ("Chat") logic, one-off.
- `renderContextMeter` percent thresholds (~L366-391): chat-only
  semantics.

## Suggested goal slice
With runs.js/goals.js: the "dom.js consistency sweep" (clear/setHidden/
renderEmptyItem). The shared `parseUsage` helper is a small standalone
goal touching chat.js + runs.js + tool-bubble.js. loadGuarded adoption
rides the board-helpers relocation goal.
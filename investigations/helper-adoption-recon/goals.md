# goals.js — helper adoption findings

## Summary
goals.js uses renderList, clear, byId and domSetMessage (via a boolean
wrapper). Small file, small findings: the list-empty placeholder gap
(shared with chat/runs), hidden toggles, and h()-able builders.

## Opportunities
- **Location**: `render` empty branch (~L47-53).
- **What it does now**: `clear()` + hand-built `<li class="empty">`.
- **Helper that fits**: `renderEmpty` emits `<pre>`; needs the
  list-item variant ("new helper needed": `renderEmptyItem` or a tag
  option). Shared with chat.js and runs.js — one helper, three
  consumers.
- **Risk/effort**: small; CSS targets `.empty` in lists.

- **Location**: `openEditor` (~L103), `closeEditor` (~L109).
- **What it does now**: `el.editorPanel.hidden = false/true`.
- **Helper that fits**: `setHidden(node, bool)` (dom.js).
- **Risk/effort**: trivial.

- **Location**: `buildGoalItem` (~L63-87).
- **What it does now**: createElement chain for li/button/name/meta.
- **Helper that fits**: `h()` (dom.js); keeps `name`/`meta` refs for
  update, which h() supports.
- **Risk/effort**: trivial cosmetic churn.

- **Location**: `setMessage` (~L113-115).
- **What it does now**: boolean-shaped wrapper over `domSetMessage`.
- **Helper that fits**: already adopted; optional cleanup to call
  domSetMessage directly (same optional item as settings.js).
- **Risk/effort**: trivial; churn-only.

- **Location**: `formatSize` (~L89-92).
- **What it does now**: local byte formatter.
- **Helper that fits**: none today; would be a format.js `formatBytes`
  ("new helper needed") only if a second consumer appears.
- **Risk/effort**: trivial; leave.

## Non-candidates
- `NEW_GOAL_TEMPLATE` (~L6-13): content, not code.
- `open`/`save`/`remove` (~L117-162): API + confirm flows, no helper
  match (loadGuarded's stale-guard shape does not apply — no selection
  race here beyond what save() already handles).
- `renderList` keyed contract usage: already correct.

## Suggested goal slice
goals.js rides the "dom.js consistency sweep" (renderEmptyItem,
setHidden) plus the optional setMessage-wrapper cleanup. Nothing else.
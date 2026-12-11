# dom.js — helper adoption findings

## Summary
dom.js is the generic DOM layer and is well adopted (renderList, clear,
byId, domSetMessage, isAtBottom/scrollBottom, textNode, renderEmpty,
makeToggle, setHidden are all used across views). The real findings are
leftover hand-rolled spots in *consumers* that dom.js already covers —
recorded here as the adoption gaps, with per-module detail in the
consumer files.

## Opportunities
- **Location**: `chat.js` `renderMessages` (~L701-702) and `syncPanels`
  (~L423); `board-goal-dialog.js` `renderFilteredEvents` (~L104) and
  `sync` (~L544-545); `board-pipeline.js` `renderFeaturePipeline`
  (~L184); `runs.js` `renderEvents` (~L444).
- **What it does now**: `container.innerHTML = ""` for a full wipe.
- **Helper that fits**: `clear(container)`. Adoption is a one-line
  substitution each. (innerHTML = "" also drops text nodes and event
  listeners on removed children; clear() only removes element children —
  behaviour is equivalent for these containers, which only ever hold
  element children.)
- **Risk/effort**: trivial. Tests may assert on innerHTML writes; check
  the chat/board test doubles before switching.

- **Location**: `chat.js` `renderList` empty branch (~L595-601),
  `runs.js` `renderRunList` empty branch (~L47-53), `goals.js` `render`
  empty branch (~L47-53).
- **What it does now**: `clear(container)` then hand-build
  `<li class="empty">text</li>` and append.
- **Helper that fits**: `renderEmpty(container, className, text)` — but
  it emits a `<pre>`, not an `<li>`, and these are `<ul>` lists. Adoption
  needs either a new `renderEmptyItem(container, className, text)`
  variant or a `tag` option on renderEmpty ("new helper needed" if the
  list-empty case is adopted).
- **Risk/effort**: small; CSS targets `.empty` inside lists, so the tag
  must stay `<li>`.

- **Location**: `chat.js` `setTurnRunning` (~L198), `renderContextMeter`
  (~L373/389), `setPanelVisible` (~L394-395); `nav.js` `show` (~L23);
  `runs.js` `openRun`/`openIteration`/`closeRun` (~L111/117/193/516) and
  `buildIterationItem` update (~L172-175); `goals.js` `openEditor`/
  `closeEditor` (~L103/109); `board-goal-dialog.js` `renderIterationRail`
  (~L133/136).
- **What it does now**: `node.toggleAttribute("hidden", bool)` or
  `node.hidden = bool` hand-rolled.
- **Helper that fits**: `setHidden(node, bool)`. Trivial substitution;
  board.js already uses setHidden for its equivalents (setRunning,
  dialog show/hide), so this is a missed-adoption consistency sweep.
- **Risk/effort**: trivial. Note `toggleAttribute("hidden", false)` and
  `hidden = false` are equivalent; no behavioural change.

- **Location**: `board-goal-dialog.js` `renderGoalTags` (~L313-360),
  `renderGoalLinks` (~L395-420), `renderGoalComments` (~L424-455),
  `renderGoalProgress` (~L282-300); `runs.js` `buildRunItem` (~L63-89),
  `buildIterationItem` (~L149-181); `goals.js` `buildGoalItem`
  (~L63-87); `chat.js` `buildChatItem` (~L612-664), `buildRoleLine`
  (~L268-283), `buildUsageReadout` (~L285-303); `settings.js`
  `buildPipelineRow` (~L235-337).
- **What it does now**: long createElement/className/appendChild chains
  where `h(tag, props, ...children)` would halve the lines.
- **Helper that fits**: `h()`. board.js `buildFeatureCard` and
  board-pipeline.js already demonstrate the target style. Adoption is
  mechanical per builder; the `update()` closures still need node
  references, so builders that keep mutable refs (chat item title/meta,
  runs iteration tokens) convert cleanly, while settings'
  `buildPipelineRow` (many refs + elDocument injection) is the weakest
  candidate.
- **Risk/effort**: small-to-medium churn per builder; no behaviour
  change. settings.js must keep using `elDocument.createElement` (its
  injected-document contract), which `h()` does not support — either
  leave settings alone or extend `h()` with a document option ("new
  helper needed" variant).

## Non-candidates
- `domSetMessage` itself: fully adopted by chat/goals/settings wrappers
  and board-helpers `setMessage`; nothing left to convert.
- `makeToggle` in `tool-bubble.js` (shadow DOM button/pre) and
  `runs.js` `buildCollapsible` (tool-bubble element + glyph chrome):
  different mechanics (custom element, ▸/▾ glyph, collapsed class), not
  worth forcing into makeToggle.
- `confirm.js` overlay `hidden` toggling: shadow-DOM internals, one-off.

## Suggested goal slice
One "dom.js consistency sweep" goal: innerHTML→clear, hidden→setHidden
across chat/runs/goals/nav/board-goal-dialog, plus the optional
`renderEmptyItem` list variant. The `h()` builder conversions are a
separate, larger cosmetic goal (see INDEX.md).
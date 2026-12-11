# Goal H5: Cosmetic h() sweep across view builders

Last goal of the helper-adoption series (H1–H5), from
`investigations/helper-adoption-recon/` (dom.md, board.md, chat.md,
runs.md, goals.md, board-helpers.md, board-goal-dialog.md). Pure
churn — do it last so it doesn't collide with the behavioural goals.

## Background

`h(tag, props, ...children)` in dom.js halves the lines of
createElement/className/appendChild chains. `board.js`
`buildFeatureCard` and `board-pipeline.js` already demonstrate the
target style. The recon listed the remaining builders; all conversions
are mechanical with no behaviour change. Builders that keep mutable
refs for `update()` closures convert cleanly — h() returns the nodes.

## What to build

Convert the following builders to `h()`:

- **board-helpers.js**: `buildGoalRow` (~L115-183, keeps title/column/
  failed/moveButton refs), `buildHistoryRow` (~L185-207),
  `buildEventWrapper` (~L315-324), `buildCollapsible` (~L372-401).
  While in `buildHistoryRow`, also replace the hand-rolled
  `" · "` concatenation with `metaLine(...)` (format.js) — tests
  assert the exact joined text, and metaLine produces the identical
  string.
- **board.js**: `buildFeatureCard` (~L277-343) outer div + child list.
- **chat.js**: `buildChatItem` (~L612-664), `buildRoleLine`
  (~L268-283), `buildUsageReadout` (~L285-303), and `appendMessage`'s
  `<pre class="chat-message-body">` branches (~L305-345) — these are
  literally `textNode("chat-message-body", ...)` candidates.
- **runs.js**: `buildRunItem` (~L63-89), `buildIterationItem`
  (~L149-181), `buildEventBubble` (~L311-338).
- **goals.js**: `buildGoalItem` (~L63-87).
- **board-goal-dialog.js**: `renderGoalTags` (~L313-360),
  `renderGoalLinks` (~L395-420), `renderGoalComments` (~L424-455) —
  the rows carry dataset/click wiring that h() supports. Also replace
  the hand-rolled meta line in `renderGoalComments` (~L439) with
  `metaLine(comment.author || "?", formatDate(comment.created))`.
- **board-pipeline.js**: extract a local `runLineText(run)` used by
  both `buildPipelineRun` (~L207-209) and `updateRunLine`
  (~L384-385) — the two copies of the `"Round N — status · summary"`
  string must stay in sync; join with `metaLine`.

## Explicitly excluded (do not touch)

- `settings.js` `buildPipelineRow` (~L235-337): h() uses the global
  `document`, but settings.js deliberately supports an injected
  `deps.document` for tests (the contract is tested). Leave as-is
  unless h() gains a document option — that is a separate decision,
  not this goal.
- `runs.js` `buildCollapsible` (~L269-309): name collision with
  board-helpers' same-named function but different chrome (tool-bubble
  element + ▸/▾ glyph); do not merge or convert.
- `tool-bubble.js` shadow-DOM builders: custom-element mechanics.

## Constraints

- No behaviour or DOM-structure changes; rendered output identical.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- All listed builders use `h()` (and `metaLine`/`runLineText` where
  noted); the excluded builders are untouched; the suite is green.
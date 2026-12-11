# Progress — helper-adoption recon

## Done (complete)
- Read all 20 production files under `ralphman/static/js/` plus targeted
  greps (`·`, `hidden`, `aria-expanded`, `untitled`, `innerHTML`,
  `createElement`, helper call sites).
- Wrote all 19 per-module findings files in
  `investigations/helper-adoption-recon/` (one per production JS file)
  plus `INDEX.md` (module table with opportunity counts and top
  opportunity, plus 5 suggested future refactor goals in dependency
  order and a "deliberately not scheduled" list).
- Verified `git status ralphman/` is clean — no production files
  modified.

## Key findings recap
- Trivial sweep items: `innerHTML=""`→`clear` (chat, board-goal-dialog,
  board-pipeline, runs, feeder), hidden→`setHidden` (chat, runs, goals,
  board, settings, board-goal-dialog rail), hand-rolled `" · "`→
  `metaLine` (board-goal-dialog comments, board-pipeline run lines,
  board-helpers buildHistoryRow).
- New helpers needed: `renderEmptyItem` (list-empty variant, shared by
  chat/runs/goals), shared `parseUsage` (chat/runs, home tool-bubble.js),
  multi-container renderList variant (board.js renderBoard).
- Relocations: `createSeqTracker` + `loadGuarded` should move from
  board-helpers.js to dom.js; then adopt loadGuarded in runs/chat.
- Needs-design, deferred: runs.js event-label/note-text table
  unification (schemas differ), shared edit-form helper, shared DnD.
- Clean/no-opportunity modules: format, tool-bubble, api, registry,
  confirm, nav, board-feature-dialog (one deferred item).

## State
Goal fully achieved. Workspace ready to commit.
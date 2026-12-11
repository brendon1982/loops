# Goal 72: Extract shared formatting utilities into format.js

Depends on nothing. Goals 73–76 build on this file's existence but do
not depend on its exact contents; only goal 74 (dom.js) and goal 75
(board-helpers) consume these helpers directly.

## Context

The board client-side code was recently split into
`ralphman/static/js/` (board.js, board-helpers.js, board-goal-dialog.js,
board-feature-dialog.js, board-pipeline.js, plus dom.js). The audit
found several pure formatting helpers duplicated verbatim across
views. This goal creates the shared home for them.

Plain browser scripts, no modules, no build step: every file is a
classic script loaded in order (see `tests/load.js` and the foot
partial in `ralphman/static/partials/`), so top-level function
declarations are shared globals.

## What to build

1. **New file `ralphman/static/js/format.js`** with these pure
   functions (no DOM access):

   - `formatTokens(count)` — compact token count: 1234 → "1.2k",
     128000 → "128k". Move the verbatim copy from
     `board-pipeline.js` (~line 116), `chat.js` (~line 346) and
     `runs.js` (~line 37); delete all three local copies and their
     "duplicated here because chat.js keeps its copy private"
     comments.
   - `formatDurationSeconds(seconds)` — "12s" / "1m 5s" / "2h 5m".
     Move out of `board.js` (~line 598). Remove it from the
     `boardHelpers` bag that board.js hands to the pipeline and goal
     dialog modules, and from their destructuring.
   - `formatDate(epochSeconds)` — move out of `board-helpers.js`
     (~line 23). Also used by `chat.js`.
   - `truncate(text, max)` — move out of `board-helpers.js`
     (~line 18), keeping its null-safety (`String(text || "")`).
     Absorb `tool-bubble.js`'s `truncateText` (~line 142): delete
     `truncateText` and repoint its callers (runs.js, tool-bubble.js)
     at `truncate`.
   - `metaLine(...parts)` — new one-liner: joins the non-empty parts
     with " · " (U+00B7). Adopt in `board-goal-dialog.js`
     (`iterationEntryText`), `board-pipeline.js` (`stepMetaText`,
     `updateStepLine`).

2. **Load order**: add `format.js` to `tests/load.js` and to the foot
   partial (search `ralphman/static/partials/` for the script tags
   listing dom.js / board-helpers.js). `format.js` must load before
   every consumer (board-helpers.js, board.js, chat.js, runs.js,
   tool-bubble.js).

3. **Tests**: add `ralphman/tests/format.test.js` covering each
   function (including the boundary cases the old copies handled:
   null/undefined text in truncate, 0 and <1000 in formatTokens,
   falsy epoch in formatDate). Update existing tests only if they
   referenced the deleted local copies.

## Constraints

- Pure functions only in format.js — no DOM, no globals beyond the
  function declarations themselves.
- Behaviour must be byte-identical to the copies being replaced
  (same output strings, same edge cases).
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- `format.js` exists and is loaded everywhere the helpers are used;
  `formatTokens`, `formatDurationSeconds`, `formatDate`, `truncate`
  and `truncateText` each exist in exactly one place; `metaLine` is
  adopted at the three call sites; format.test.js passes and the full
  suite is green.
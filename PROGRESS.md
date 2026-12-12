# Progress — Goal 89 (board render hardening + client-side error logging)

## Status: COMPLETE

## Done

- **dom.js**: `isNode(value)` (`value instanceof Node`) and
  `logClientError(context, err)` (`console.error("[board] " + context, err)`).
  `h()`'s child loop skips (and logs via `logClientError`) non-Node
  children instead of throwing a DOMException.
- **board-goal-dialog.js**: `appendEvent` and `renderFilteredEvents` guard
  `buildEventNode` results with `isNode` — log + skip on a non-Node.
  `logClientError` added to every catch: iterations load, history load,
  add/remove tag, add comment, dialog render (`open`), save edit.
- **board-pipeline.js**: `appendPipelineEvent` guards with `isNode`
  (log + skip). `logClientError` added to: pipeline load, attention
  resolve, transcript load, pipeline reload, feature history load.
- **board.js**: `logClientError` added to every `setMessage(err.message,
  "error")` catch: move feature, start/stop system, stop feature, board
  refresh, stop goal.
- **board-feature-dialog.js**: `logClientError` added to open (render),
  save edit, move goal catches.
- **Test harness**: `harness.js` defines `class FakeNode {}` with
  `FakeElement extends FakeNode` (exported); the constructor calls
  `super()` first (required by Node ≥ 16 for derived classes — without
  it every fake element threw "Must call super constructor...").
  `load.js` exposes `Node` (as `context.Node = FakeNode`) and exports
  `isNode` / `logClientError` from the vm context.
- **New tests** (all passing):
  - `dom.test.js`: `h()` skips + logs a non-Node child (context names
    the tag); null/undefined children stay silent; `isNode` accepts
    fake nodes and rejects plain values; `logClientError` prefixes
    "[board] " + context and passes the error through.
  - `board-goal-dialog.test.js`: a live `card_event` whose builder
    returns a non-Node is skipped and logged ("goal dialog event
    append"); a following well-formed event still appends.
  - `board-pipeline.test.js`: same for `appendPipelineEvent` via a
    `pipeline_event` SSE emit ("pipeline event append").

## Verification

- `node ralphman/tests/run-all.js`: 19/19 files, 0 failed.
- `python run_tests.py`: VERDICT PASS — python 150 modules / 1938
  tests / 0 failures; js 19 files / 0 failed.
- Every `setMessage(err.message, "error")` catch in the four board
  modules is preceded by a `logClientError` call (verified by grep).
- `setMessage("")` clear-on-success paths untouched.

## Manual verification note (for the commit)

Select a card whose pipeline was interrupted by a server restart (the
scenario that triggered the original DOMException) and confirm no
DOMException banner appears; if any render path fails, the full stack
trace lands in the browser console with a "[board] <context>" prefix.
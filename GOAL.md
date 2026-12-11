# Goal H2: Relocate generic helpers out of board scope, adopt loadGuarded in runs/chat

Second goal of the helper-adoption series (H1–H5), from
`investigations/helper-adoption-recon/` (board-helpers.md, runs.md,
chat.md). Depends on H1 landing first (H1 touches the same files'
render paths; keep the sweeps from colliding).

## Background

`board-helpers.js` is the shared *board* scope, but two of its helpers
have zero board dependencies and are already used (or should be used)
outside the board:

- `createSeqTracker` (~L56): its own doc comment says it is shared by
  the goal dialog, pipeline transcripts *and the chat message list* —
  and `chat.js` does use it (`state.seqTracker`). Today the dependency
  direction is backwards: a view depending on the board scope.
- `loadGuarded(fetcher, apply, isStale)` (~L78): pure async control
  flow (fetch → stale-check → apply → catch). `runs.js`
  `openRun`/`openIteration` and `chat.js` `open` hand-roll the same
  shape.

## What to build

1. **Move `createSeqTracker` and `loadGuarded` from
   `board-helpers.js` to `dom.js`.** dom.js loads first (check
   `foot.html`/template partials and `tests/load.js` load order — both
   already load dom.js before board-helpers.js, so this is
   load-order safe). Update the doc comments; no call-site changes
   needed for existing board/chat consumers (shared-scope globals).

2. **Adopt `loadGuarded` in `runs.js`**:
   - `openRun` (~L106-137) and `openIteration` (~L189-208) with
     `isStale = () => state.selectedRun !== id` (and the iteration
     equivalent).
   - Adaptation required: runs' error path shows the error in the
     config pane, whereas `loadGuarded` applies null on failure.
     Either extend `loadGuarded` with an optional `onError` callback
     or keep a thin catch in runs — pick one, justify it in the
     completion comment. Do not change the visible error behaviour.

3. **Adopt `loadGuarded` in `chat.js` `open`** (~L719-744) — a clean
   fit. Do **not** convert `reconcile` (~L177-193): its
   catch-and-retry semantics differ (it returns silently on transient
   failure), so it is not a clean fit — leave it.

4. **Tests**: update `runs.test.js` / `chat.test.js` stubs if they
   assert on the fetch/stale-check internals; add a `loadGuarded`
   error-path case to `dom.test.js` covering whatever adaptation you
   chose in step 2.

## Constraints

- Pure relocation + adoption; no behaviour changes to the board views.
- Do not move `displayName` (its `"(untitled)"` fallback is board
  copy) or `setMessage` (board-specific by design).
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- `createSeqTracker` and `loadGuarded` live in dom.js; board-helpers
  no longer defines them; chat/runs no longer depend on board-helpers
  for them.
- `runs.js` openRun/openIteration and `chat.js` open use `loadGuarded`
  with unchanged visible behaviour; the suite is green.
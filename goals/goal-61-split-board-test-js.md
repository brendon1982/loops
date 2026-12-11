# Goal 61: Split board.test.js to mirror the new board modules

Depends on goals 57-60 (the board.js split is complete). Final step of
the board.js split (goals 57-61). Test-only change
(`ralphman/tests/`). No source or behavior changes.

## Why

`ralphman/tests/board.test.js` is 1,642 lines with 92 `it()` cases in a
single `describe("Board view")` block (lines ~122-1663). After the source
split, the test file is the next oversized artifact — the loop hits the
same step-exhaustion problem reading it. Split it to mirror the new
module structure so no single test file is oversized.

## Current structure (verified)

- `board.test.js`: 1,642 lines, 92 `it()` cases, one `describe` block.
- Shared setup at the top (~100 lines): `feature()`, `goal()`, `FEATURES`
  fixtures, and the `loadClientModules` / `assembleIndexHtml` boot
  helpers plus stream stubs.
- Test infrastructure is already modular: `harness.js` (fake DOM, fetch
  stubs, `sharedCustomElements`) and `load.js` (loads the client modules
  into a vm context, mirroring how `server.py` assembles index.html).
- `run-all.js` discovers every `*.test.js` file automatically, so new
  files are picked up with no runner changes.
- The 92 cases cluster along the same seams as the source split (sampled
  titles): board rendering / columns / drag-and-drop / system controls /
  SSE re-render; feature dialog (description, edit form, goal list, stop);
  pipeline (rendering, transcripts, pipeline SSE, history); goal dialog
  (events, iteration rail, history, tags, links, comments, editing).

## What to build

1. **Extract shared fixtures** from the top of `board.test.js`
   (`feature()`, `goal()`, `FEATURES`, the boot/stream-stub helpers) into
   `ralphman/tests/board-fixtures.js` (or similar), required by the split
   test files. Keep the fixtures identical.

2. **Split the cases** into files along the existing seams, e.g.:
   - `board-render.test.js` — columns, feature cards, goal rows,
     drag-and-drop, system controls, SSE re-render.
   - `board-feature-dialog.test.js` — feature dialog: description, edit
     form, goal list, stop.
   - `board-pipeline.test.js` — pipeline rendering, transcripts, pipeline
     SSE events, history.
   - `board-goal-dialog.test.js` — goal dialog: events, iteration rail,
     history, tags, links, comments, editing.

   Adjust the file names / groupings to match the actual case clusters.
   Each new file requires `board-fixtures.js` and the shared harness.

3. **Migrate every case** — do not lose or weaken any test. The total
   `it()` count across the new files must equal 92 (no additions
   required, none allowed to be dropped).

4. **Delete `board.test.js`** once its cases are fully migrated.

5. **Verify**: `cd ralphman && node tests/run-all.js` — all test files
   pass. Also check `ralphman/tests/test_module_split.py` (a Python smoke
   test for the earlier server.py split): if it references any JS file
   names, confirm it still passes; otherwise it is unaffected.

## Constraints

- Pure reorganization — no test logic changes. Every original assertion
  must survive verbatim.
- Do not modify `harness.js` or `load.js` beyond what the fixtures
  extraction requires.
- Follow existing test style and comment conventions.

## Definition of done

- `board.test.js` is gone; its 92 cases live in the new per-module test
  files plus a shared `board-fixtures.js`.
- `cd ralphman && node tests/run-all.js` fully green, with the same total
  pass count as before the split (12 files -> the new file count, all
  passing).
- No assertion lost or weakened (diff the migrated cases against the
  original if in doubt).
# Goal 80: Clean the golden-file reference from the live V2 prompt row

Goal 79 cleans the code-side prompt defaults. This goal cleans the
**live** prompt the V2 scheduler actually uses: the `loop_config` row
(id=1) in `ralphman/data/board.db`.

The row currently contains one golden-file reference, in step 2 of
the "Work in small, verifiable steps" list:

    2. Pick the smallest next action that advances GOAL.md.

Everything else in the row is already correct (the progress record is
described as living in the goal database, updated via
`progress_update`).

Depends on goal 79 (so the DB row and the code defaults end up
consistent).

## What to do

### 1. Update the row

The row is user-owned (it differs from `LEGACY_LOOP_PROMPT`, so the
seed logic in `ralphman/board/cards.py::_seed_loop_config` will never
replace it) — update it directly. Recommended: a small one-off Python
script using `tools.sqlite_conn` (or plain `sqlite3`) that:

1. Reads the current prompt from `loop_config` where `id = 1`.
2. Replaces the exact substring
   `advances GOAL.md.` with `advances the goal.`
   (assert exactly one occurrence before writing; abort if the text
   is not found or occurs more than once).
3. Writes the updated prompt back with a fresh `updated` timestamp.

Do not rewrite or reformat any other part of the row.

### 2. Verify

- Re-read the row and confirm: no occurrence of `GOAL.md`,
  `PROGRESS.md`, or `PROMPT.md` remains; the replacement line reads
  "Pick the smallest next action that advances the goal."
- Confirm the row still differs from `LEGACY_LOOP_PROMPT` (so the
  seed logic keeps treating it as user-owned).
- Run the full test suite via `run_tests.py` (or
  `run_tests_parallel.py`) before completing.

## Out of scope

- `LEGACY_LOOP_PROMPT` and the seed logic — unchanged.
- The code-side defaults (goal 79).
- Anything under `ralph/` (frozen V1).

## Constraints

- The database edit is a single-row, single-substring update; no
  schema changes, no other tables touched.
- No commit is needed for the database change itself (the DB is not
  in git); commit only if goal 79's code changes are still uncommitted
  in the working tree and this goal had to touch code (it should not).
- If the server is running, the change takes effect on the next loop
  run — `resolve_loop_instructions` reads the row per run.

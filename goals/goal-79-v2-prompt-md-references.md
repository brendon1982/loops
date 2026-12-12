# Goal 79: Remove golden-file (.md) references from the V2 runner prompts

The V2 runner's prompts still reference workspace markdown files
(`GOAL.md`, `PROGRESS.md`) that no longer exist in the V2 world: the
goal text comes from the board and the progress record lives in the
goal database. The references mislead the model into looking for a
golden file system. This goal cleans the **code-side** prompt text.
(The live database prompt row is cleaned separately in goal 80.)

Runner V1 (`ralph/`) shares no prompt text with V2 and is frozen —
do not touch anything under `ralph/`.

## What to do

### 1. `shared/prompts.py` — `DEFAULT_PROMPT`

In the "Work in small, verifiable steps" list, step 2 currently reads:

    2. Pick the smallest next action that advances GOAL.md.

Change it to:

    2. Pick the smallest next action that advances the goal.

Leave every other line of `DEFAULT_PROMPT` untouched — the progress
record wording is already correct ("stored in the goal database, not
a file").

### 2. `ralphman/settings/defaults.py` — the `loopPrompt` default

The `"loopPrompt"` entry in `DEFAULTS` (around line 253) contains the
same line:

    "2. Pick the smallest next action that advances GOAL.md.\n"

Change it to:

    "2. Pick the smallest next action that advances the goal.\n"

**Do NOT touch `LEGACY_LOOP_PROMPT`** (around line 306). It is the
verbatim pre-goal-18 prompt text used by `_seed_loop_config` to
recognise un-customised `loop_config` rows; changing it would break
the seed logic. Its "advances GOAL.md" line stays as-is.

### 3. `ralphman/loop/context.py` — `build_system_prompt`

The run-context section currently emits:

    "## GOAL.md",
    (goal or "(GOAL.md is missing or empty)").strip(),

Change the heading to `## Goal` and the fallback to
`(goal or "(goal is missing or empty)")`. The `## Progress record`
heading and its fallback are already correct — leave them.

### 4. `ralphman/loop/steps.py` — iteration kickoff message

The first user message of each iteration currently reads:

    "Begin this iteration. Inspect the current workspace, then take "
    "the next step toward GOAL.md. Use the tools for every action."

Change "toward GOAL.md" to "toward the goal". Also fix the stale
comment a few lines below ("the model updates PROGRESS.md there") to
say "the progress record" — comments only, no behavior change.

## Out of scope

- The `loop_config` row in `ralphman/data/board.db` (goal 80).
- Anything under `ralph/` (frozen V1).
- `LEGACY_LOOP_PROMPT` in `ralphman/settings/defaults.py`.
- Real-file references that are correct: the `## Project guidance`
  section (AGENTS.md etc.) and any docstrings describing the V1
  fallback paths.

## Tests

- No existing test asserts on the old strings (verified: nothing
  matches "advances GOAL" or "## GOAL.md" in the test tree), so no
  test changes are expected. If a test does fail on the new text,
  fix the code, never weaken the test.
- Run the narrowest tests first:
  `python -m unittest ralphman.loop.tests.test_context
  ralphman.loop.tests.test_engine_steps -v`
- Then run the full suite via `run_tests.py` (or
  `run_tests_parallel.py`) before completing.

## Constraints

- Pure text change: no behavior, API, or signature changes.
- Test count unchanged; all tests must pass.
- Commit only when the goal is fully achieved and verified, with a
  concise message naming the four changed locations.

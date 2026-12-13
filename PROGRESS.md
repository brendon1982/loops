# Progress

## Iteration 1 — investigation only

Mapped the prompt-resolution surface. Key findings (still valid):

1. Board DB `loop_config` id=1 holds the stale six-tool prompt (no
   `code_outline` mention); it wins in `resolve_loop_instructions`.
2. Seed logic (`ralphman/board/cards.py::_seed_loop_config`) only
   replaced rows verbatim-equal to `settings.LEGACY_LOOP_PROMPT`
   (four-tool text).
3. `DEFAULTS["loopPrompt"]` said "eleven tools" and omitted
   `progress_update`; the live `ralphman/data/settings.json` carried the
   same stale text.
4. `shared/prompts.py::DEFAULT_PROMPT` is already correct (twelve tools,
   code-tools paragraph).

## Iteration 2 — implementation (mostly done, one test bug remains)

### Done and verified this iteration

- `ralphman/settings/defaults.py`: `DEFAULTS["loopPrompt"]` now says
  "You have twelve tools", lists `progress_update`, and adds the
  progress-record rules. New `STALE_LOOP_PROMPTS` tuple holds the
  verbatim six-tool stale text (verified: it matches the live board DB
  row exactly — `db.strip() == STALE_LOOP_PROMPTS[0].strip()` is True).
- `ralphman/settings/__init__.py`: re-exports `STALE_LOOP_PROMPTS`
  (import + `__all__`).
- `ralphman/board/cards.py`: `_seed_loop_config` now replaces the row
  when its stripped text is in `_stale_loop_prompts()`; the old
  `_legacy_loop_prompt` helper was replaced by `_stale_loop_prompts()`
  (frozenset of stripped stale texts, empty frozenset on import
  failure). Two indentation glitches from the structural edits were
  fixed; module imports cleanly.
- `ralphman/data/settings.json`: `loopPrompt` replaced with the new
  twelve-tool default (it was a persisted copy of the old default).
- End-to-end check passed: a temp board seeded with the stale six-tool
  text, reopened, gets replaced with the current default (twelve tools,
  `code_outline` present).
- `ralphman/tests/test_board_seed.py`: added
  `test_stale_six_tool_row_is_replaced_on_seed` and
  `test_custom_prompt_without_code_tools_is_never_replaced`; adjusted
  the legacy test.

### Remaining bug (next iteration's first task)

`test_legacy_default_row_is_replaced_on_seed` FAILS: after seeding a
temp board with `LEGACY_LOOP_PROMPT` (four-tool text) and reopening,
the row is NOT replaced. Root cause identified: `STALE_LOOP_PROMPTS`
contains ONLY the six-tool text — the four-tool `LEGACY_LOOP_PROMPT`
was dropped when the helper was rewritten. Fix: make
`_stale_loop_prompts()` include `LEGACY_LOOP_PROMPT` as well, e.g.
build the frozenset from `STALE_LOOP_PROMPTS` plus
`LEGACY_LOOP_PROMPT` (or add the legacy text to the tuple in
`defaults.py`). Then rerun `python -m unittest ralphman.tests.test_board_seed`.

Note: the seed tests pass an explicit `loop_prompt` on reopen because
the test environment has no settings store reachable, so the default
falls back to the module default (the four-tool legacy text) — that is
why the tests use "Current default." explicitly.

### Still to do after the fix

- Run the full suite: `python run_tests.py`.
- Check `ralphman/tests/test_settings_validation.py` and
  `test_scheduler_service.py` for assertions on prompt text / tool
  counts; add the "resolve_loop_instructions returns a current DB row"
  case if missing.
- Verify the real board DB row gets replaced on the next board open
  (`SELECT prompt FROM loop_config WHERE id=1` mentions twelve tools /
  code_outline). The live row currently still holds the six-tool text;
  it will be replaced when the app next opens the board with the fixed
  seed logic (or update it directly if the suite requires it).
- Update PROGRESS.md, then commit.

## Iteration 3 — seed fix done; two full-suite failures remain

### Done and verified this iteration

- Fixed the legacy-replacement bug: `STALE_LOOP_PROMPTS` in
  `ralphman/settings/defaults.py` now starts with `LEGACY_LOOP_PROMPT`
  (the four-tool text) followed by the six-tool text, so
  `_stale_loop_prompts()` recognises both. `test_board_seed`: all 7
  tests pass (the six-tool test now selects its stale text by content
  — `"You have six tools" in text` — instead of index 0).
- Added `test_current_db_row_wins` to
  `ralphman/tests/test_scheduler_service.py` (a current DB row is
  returned as-is by `resolve_loop_instructions`).
  `test_scheduler_service` + `test_settings_validation`: 49 tests OK.
- Fixed a pre-existing import bug in
  `ralphman/tests/test_consumer_shutdown_pipeline.py`: it imported
  `consumer_shutdown_helpers` without putting the tests directory on
  `sys.path` (sibling tests do); added the `sys.path.insert` line.
  The module now imports and runs (3 tests).

### Remaining full-suite failures (next iteration's tasks)

`python run_tests.py`: 2122 tests, 2 failures:

1. `tests/test_file_size_guardrail`: `ralphman/settings/defaults.py`
   is now 509 lines (limit 500) because of the added stale-prompt text.
   Fix: trim comments/docstrings in that file (e.g. the `STALE_LOOP_PROMPTS`
   comment block and the `LEGACY_LOOP_PROMPT` comment) to get under 500.
   Do NOT move tests or add allowlist entries.
2. `test_consumer_shutdown_pipeline::test_shutdown_mid_classification_leaves_job_retryable`:
   the final assertion (event still queued after shutdown) fails in the
   full suite but a standalone debug repro of the exact scenario shows
   the event IS still queued (`read_events` returns the row both after
   the cursor and from seq 0). Suspect cross-test interference or a
   timing race in the full-suite run (the module also prints the
   "abandoning" stderr line). Next step: run the module alone
   (`python -m unittest ralphman.tests.test_consumer_shutdown_pipeline`)
   — it failed there too on the first run after the import fix, so
   re-run it a few times to check flakiness; if it fails consistently,
   instrument the test (print `read_events` output and the consumer
   cursor) to see whether the cursor advanced past the event (i.e. the
   abandoned thread acked after the gate opened) or the event was
   pruned/never visible.

### Still to do after those fixes

- Re-run `python run_tests.py` until green.
- Verify the real board DB row gets replaced on the next board open
  (`SELECT prompt FROM loop_config WHERE id=1` mentions twelve tools /
  `code_outline`); the live row still holds the six-tool text and will
  be replaced by the fixed seed logic on the next board open.
- Update PROGRESS.md, then commit.

## Iteration 4 — guardrail fixed; remaining failure is pre-existing flake

### Done and verified this iteration

- File-size guardrail fixed: moved `LEGACY_LOOP_PROMPT` and
  `STALE_LOOP_PROMPTS` verbatim into a new module
  `ralphman/settings/stale_prompts.py` (130 lines); `defaults.py`
  imports them (package-qualified and bare fallback, matching the
  existing `DEFAULT_PROGRESS_STEPS` import pattern) and is now 386
  lines. `tests/test_file_size_guardrail` passes. No other module
  referenced the constants except `test_settings_validation.py`
  (via `loop_settings.LEGACY_LOOP_PROMPT`, still re-exported through
  `ralphman/settings/__init__.py` — unchanged).
- `test_consumer_shutdown_pipeline` now passes standalone (3/3 OK);
  the iteration-3 failure did not reproduce.
- Targeted suites all green: `test_file_size_guardrail`,
  `test_board_seed`, `test_settings_validation`, `test_settings_parity`
  (53 tests OK).

### Remaining full-suite failure — PRE-EXISTING FLAKE, not caused by this goal

`python run_tests.py` (run 3x): the only failure is
`ralphman/tests/test_board_sse::test_card_channel_receives_polled_goal_db_events`
(SSE card_event not seen within 10s). Verified via `git stash` that the
BASE commit (without any of this goal's changes) fails the same test
the same way — it is a pre-existing timing flake under parallel load
(passes standalone 3/3). Investigation so far: the poll-and-publish
path (`board_api/cards.py::_card_poll_loop`, `sse.py::serve_sse`,
`events.py` bus) looks correct; `BoardStore._board()` opens a fresh
connection per call so no WAL visibility issue; suspect the test's
`_wait_subscribed` returns as soon as the subscriber count is >= 1,
which happens BEFORE `_subscribe_card_channel` takes the high-water
mark under `_card_poll_lock` — a slow thread could then have the mark
taken AFTER the test writes its event row, so the poller never sees it.

### Next iteration's tasks

1. Fix the flake (test-side, minimal): in
   `test_board_sse.py::_wait_subscribed` (or the card test), also wait
   until `board_api._card_watch` contains the card id before writing
   the event row — that closes the subscribe/high-water race. Then
   re-run `python run_tests.py` until green (the flake may need a few
   runs to confirm).
2. Verify the real board DB row gets replaced on the next board open
   (`SELECT prompt FROM loop_config WHERE id=1` mentions twelve tools /
   `code_outline`); the live row still holds the six-tool text and
   will be replaced by the fixed seed logic on the next board open.
3. Update PROGRESS.md, then commit.

## Iteration 5 — flake fixed, all verification done, committed

### Done and verified this iteration

- Fixed the pre-existing `test_board_sse` card-channel flake
  (test-side, as planned): in
  `test_card_channel_receives_polled_goal_db_events` and
  `test_card_channel_merges_board_base_layer`, the test now waits until
  `board_api._card_watch` contains the card id before writing the event
  row. This closes the subscribe/high-water race: previously
  `_wait_subscribed` returned as soon as the subscriber count hit 1,
  which happens BEFORE `_subscribe_card_channel` takes the high-water
  mark under `_card_poll_lock` — a slow thread could take the mark
  AFTER the test wrote its row, so the poller skipped it forever.
  `test_board_sse` passes 3/3 standalone runs.
- Full suite green: `python run_tests.py` — python 2122 tests,
  0 failures; js 19 files, 0 failed. VERDICT: PASS.
- Real board DB verified: opening `ralphman/data/board.db` with the
  fixed seed logic replaced the stale six-tool row —
  `SELECT prompt FROM loop_config WHERE id=1` now mentions
  "twelve tools", `code_outline`, and `progress_update`, and no longer
  contains "You have six tools". Reopening is idempotent (row
  unchanged), so the current default is not treated as stale.

## Current state

- Goal fully achieved and verified; changes committed.
- Changed files: `ralphman/settings/defaults.py`,
  `ralphman/settings/stale_prompts.py` (new),
  `ralphman/settings/__init__.py`, `ralphman/board/cards.py`,
  `ralphman/data/settings.json`, `ralphman/data/board.db`,
  `ralphman/tests/test_board_seed.py`,
  `ralphman/tests/test_scheduler_service.py`,
  `ralphman/tests/test_consumer_shutdown_pipeline.py`,
  `ralphman/tests/test_board_sse.py`, `GOAL.md`, `PROGRESS.md`,
  deleted `goals/15-fix-stale-loop-prompt.md`.
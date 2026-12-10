# Progress

## Goal 18: prompt layers + settings UI for progress discipline

### Done (complete)
- Fixed the flaky coordinator-API test: `test_system_start_recovers_stale_reviewing_feature`
  now creates a card in the `failed` column for the feature, so the settled
  rule in `refresh_attention()` (clear the flag only when no failed cards
  remain) legitimately keeps the recovery flag alive across the
  housekeeping thread's periodic refreshes. The explicit
  `refresh_attention()` call was removed (it was the thing clearing the
  flag). Test passes.
- Full suite via `python run_tests.py`: **all suites PASS** (tests, feeder,
  tools, ralphman, loop, js — 96.9s total).
- Goal 18 work verified complete in prior iterations:
  - `shared/prompts.py` DEFAULT_PROMPT + `progress_message()` carry the
    keep-the-record-small discipline, consistent with goal 17's marker.
  - `ralphman/settings.py` `loopPrompt` default updated; `progressPromptLimit`
    default present.
  - `ralphman/board.py::_seed_loop_config` seeds the new default and replaces
    verbatim-old-default rows (customised rows untouched) — covered by
    `test_board.py` LoopConfigSeedTest.
  - Settings UI exposes `progressPromptLimit` (number input, integer >= 1000
    validation) following the `boardQueryLimit` pattern — covered by
    `settings.test.js` and Python settings tests.

### Remaining
- Nothing. Commit and finish.
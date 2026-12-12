# Goal 63: Extract settings validation-test helper — COMPLETE

## What was done

- Added `expectRejected(settingEl, badValue, expectedMessage, { noPost })`
  helper inside the `describe("Settings view")` block in
  `ralphman/tests/settings.test.js`, right after the `afterEach` hook.
  It performs setup → refresh → set bad value → save → assert `false` +
  error message, with an optional no-POST assertion.
- Converted the 16 blocks flagged by `dup_lint.py` (group hash
  `567537d6e308fac0`, lines ~655-877) to one-liner calls of the helper:
  base URL, max output, max tokens, context window, poll interval, kill
  grace timeout, taskkill timeout, max write size, max edit hunks, board
  query limit, board search limit, search context lines, search max
  matches, search line max chars, progress prompt limit, compact at
  percent.
- Left the 4-member group (`5efb125ed2805c03`: max pipeline rounds,
  empty loop prompt, progress steps, chat duplicate stop) alone — those
  blocks include the no-POST assertion and were not part of the flagged
  16-member group; converting them was optional and they remain valid.
  (The helper supports `noPost` if a future pass wants them converted.)
- No production code touched; no assertions weakened.

## Verification

- `node ralphman/tests/run-all.js`: 18/18 files passed; settings.test.js
  67 passed / 0 failed — identical count to pre-refactor (verified via
  git stash comparison).
- `python dup_lint.py`: the 16-member group `567537d6e308fac0` (and its
  shape-pass twin `a95c7c484e88d620`) is gone.
- `python run_tests.py --python-only`: VERDICT PASS, 1825 tests, 0 failures.
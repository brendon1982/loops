# Progress

## Current state

- Goal complete. All four list migrations are in place and verified:
  - `chat.js` sidebar list → keyed `renderList()` by chat id.
  - `runs.js` run list and iteration list → keyed `renderList()` by
    run id / iteration number; `openRun()` no longer wipes
    `iterationList.innerHTML` (the keyed reconcile handles stale
    removal).
  - `goals.js` goal file list → keyed `renderList()` by file name.
  - `settings.js` pipeline steps → keyed `renderList()` by step key;
    add/remove/reorder reconcile correctly.
- No `innerHTML = ""` remains in the migrated render paths; the only
  remaining occurrences are the explicitly out-of-scope message/event
  threads in chat.js and runs.js.
- Tests: all four module test files extended with identity-preservation
  and add/remove/reorder assertions (chat 24, runs 27, goals 17,
  settings 45 — all passing).
- Final verification: `python run_tests.py` → 12/12 test files passed.

## Done this iteration

- Ran the final full-suite verification: total PASS (12/12 JS test
  files, including the four extended module test files).
- Confirmed harness.js needed no further changes (its fixes were
  committed in earlier iterations).
- Committed the goal work (four view migrations, four extended test
  files, GOAL/PROGRESS updates, removal of the completed goal file)
  and, separately, the unrelated untracked future-goal drafts in
  goals/.

## Next step

- None — goal achieved and committed.
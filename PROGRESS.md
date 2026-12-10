# Progress: speed up HTTP-server and scheduler test modules

## This iteration's changes (uncommitted, latest)

1. **Implemented the DependencyGatingTest fix** (previous iteration's
   "next step" item 1): `test_blocked_card_skipped_in_favour_of_lower_
   priority_eligible` now creates a permanent `backlog` blocker card
   linked `blocked -> blocker` via `depends_on`, so the blocked card
   stays blocked after `dep` completes (mirrors the
   `test_all_blocked_scheduler_stays_idle` fixture). No assertion
   changes. Verified: the single test passes 5/5 consecutive runs; the
   full `test_scheduler` module passed 18+ consecutive runs after the
   fix (the earlier `'failed' != 'todo'` failure is gone).
2. **Found a NEW, separate pre-existing flake** in
   `StopTest.test_stop_cancels_running_loop_and_waits` (~10-15% of
   module runs): `IndexError: list index out of range` at
   `cancel_event = runner.calls[0][1]` (test_scheduler.py:283).
   Root cause diagnosed via throwaway repro scripts (200-iteration
   loops, ~13% repro rate, `sys._current_frames()` dumps):
   - The test waits on `scheduler.current_card_id == card["id"]`, but
     `_run_card` sets `_current_card_id` under the lock **before**
     `_run_in_worker` starts the worker thread. The main thread can
     therefore observe `current_card_id` and index `runner.calls[0]`
     before `FakeRunner.__call__` has appended to `calls` — a pure
     test-side race between two threads with no synchronization.
   - Two observed interleavings: (a) worker alive and already inside
     `cancel_event.wait(10)` but `calls` append not yet visible to the
     main thread's check; (b) scheduler thread stuck in
     `worker.start()` -> `_started.wait()` while the worker is already
     running. Both leave `runner.calls` empty at the moment the test
     reads it.
   - This is NOT caused by any change in this goal's work; it is a
     latent race in the test that the old fixed sleeps happened to
     mask. Production code is correct.

## Previous iteration's changes (uncommitted)

1. **test_coordinator FIXED (verified, 3 consecutive green runs)**:
   dropped `journal_mode="OFF"` entirely per the previous iteration's
   recommendation — the store is back on the WAL default, the
   `PipelineEventSink.__init__` patch and the now-unused
   `sinks_module` import are removed. The two race guards added earlier
   were kept. 20 tests OK in ~5.2-5.7s per run (no regression vs the
   5.28s baseline; the module's cost is sqlite churn, not the
   server/sleep patterns).
2. **New seam test file `ralphman/tests/test_agent_sinks.py`**:
   `JournalModeSeamTest` for `PipelineEventSink` — default (no arg)
   keeps WAL across construction/emit/events; explicit `"OFF"` is not
   WAL and leaves no `-wal`/`-shm` sidecars. 2 tests OK. (Note:
   `BoardStore` has no `close()`; the first draft wrongly called it.)
3. **Six-module timing re-run** (`investigations/time_six_modules.py`):
   TOTAL **12.93s** vs ~26.2s baseline — target (< ~15s) met:
   ```
   test_coordinator      5.35  OK (20)
   test_board_api        2.79  OK (37)
   test_features_api     1.58  OK (33)
   test_scheduler        1.16  OK (19)
   test_pipeline_api     0.96  OK (17)
   test_chat_endpoints   0.72  OK (18)
   test_coordinator_api  0.37  OK (5)
   ```
4. **Full suite run exposed a latent race in test_scheduler** (see
   below): `python -m unittest discover -s ralphman/tests` ran 576
   tests with 1 failure —
   `DependencyGatingTest.test_blocked_card_skipped_in_favour_of_lower_priority_eligible`
   (`'failed' != 'todo'`).

## Open issue: test_scheduler flaky test — ROOT CAUSE FOUND (fix not yet written)

**Diagnosis (this iteration, via throwaway repro scripts)**: the test
is **not** a race and the `_wait_idle` timeout is not mysterious —
the blocked card is picked **deterministically, every time** (verified
across 15+ repro runs). Sequence:

1. `dep` (position 2.0) is picked first and completes → `done`.
2. On the very next poll the scheduler picks the `blocked` card
   (position 1.0) — `blocked_cards()` returns `[]` at that point
   because the link `blocked -> dep` is still present and `dep` is
   `done`, so the dependency IS satisfied. The test's premise is
   wrong: "blocked" only means *blocked while the dependency is not
   done*; once the dep completes, the card is eligible and the
   scheduler correctly runs it.
3. The runner's second scripted result is `"wait"`, so the worker
   blocks on `cancel_event.wait(10)`; the scheduler thread is stuck
   in `worker.join()` (confirmed via `sys._current_frames()`), which
   is why `_wait_idle` never sees an idle cycle and times out.
4. `stop()` then cancels the wait → runner returns `stopped` →
   `_apply_result` moves the card to `failed` → the final
   `assertEqual(..., "todo")` fails with `'failed' != 'todo'`.

The old fixed `time.sleep(0.15)` masked all of this: the assertion
ran before the scheduler had time to pick the card after the dep
completed. The pre-existing test was simply asserting a window, not
the gating behaviour it claims to test.

**Fix direction (not yet implemented)**: keep the test's intent
("a blocked card is skipped in favour of a lower-position eligible
one") but make the blocked state *permanent* so the card is never
eligible after the dep completes — e.g. give the blocked card a
second `depends_on` link to a card that stays in `todo`/`backlog`
(never done), so `blocked_cards()` keeps reporting it forever.
Then `_wait_idle` will succeed (the scheduler really is idle after
dep completes) and the final `todo` assertion holds deterministically.
No assertion changes needed — only the fixture setup changes (an
extra link), which is test-side only. Verify the sibling
`test_all_blocked_scheduler_stays_idle` pattern (it already uses a
never-done `outside` card the same way).

## Final iteration (this one) — StopTest race FIXED, goal complete

1. **StopTest race fixed (test-side only, no assertion changes)**:
   both `test_stop_cancels_running_loop_and_waits` and the sibling
   `test_stop_current_cancels_loop_and_scheduler_keeps_running` now
   wait on `scheduler.current_card_id == card["id"] and runner.calls`
   instead of `current_card_id` alone. `FakeRunner.calls` is appended
   under a lock inside `__call__`, so once the wait observes a non-empty
   `calls`, `runner.calls[0][1]` (and `stop_current()`'s view of
   `_cancel_event`) is safe to read. All subsequent assertions unchanged.
2. **Verification**:
   - `test_scheduler` module: 10 consecutive green runs (flake was
     ~10-15% per run before the fix).
   - Full suite: `python -m unittest discover -s ralphman/tests -p
     "test_*.py"` — 576 tests, OK.
   - `investigations/time_six_modules.py`: TOTAL **12.93s** vs ~26.2s
     baseline (target < ~15s met), all modules OK.
3. Committed all workspace changes.

Running totals (per-module unittest timings):
- test_board_api 6.40 -> ~2.5-2.8, test_features_api 4.60 -> ~1.5,
  test_pipeline_api 2.60 -> ~1.0, test_coordinator_api 0.98 -> ~0.4,
  test_chat_endpoints 2.28 -> ~0.7-0.9, test_scheduler 4.02 -> ~1.2
  (but currently 1 flaky test, see above), test_coordinator 5.28 ->
  ~5.3 (WAL default kept, all 20 pass).
- Six-module TOTAL: 12.93s vs 26.17s baseline — target met.
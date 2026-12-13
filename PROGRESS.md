# Progress — Goal 3: network-guard rollout

## Done (previous iterations)

1. **`shared/network_guard.py`** — single implementation of the blocking
   function; blocks non-loopback `socket.create_connection` only
   (loopback exemption documented in its docstring).
2. **`tests/network_guard.py`** — re-exports `setUpModule`/`tearDownModule`
   from `shared.network_guard`; keeps the `ralph`-dependent
   `NetworkGuardTests` self-test.
3. Guard verified to fire (scratch script: non-loopback → AssertionError,
   loopback → real connection attempted) and `tests.test_network_guard` OK.
4. Per-module installation complete: `from shared.network_guard import
   setUpModule, tearDownModule  # noqa: F401` inserted into every test
   module of `ralphman/tests/` and `shared/tests/` (100 modules), with
   explicit repo-root `sys.path.insert` where needed.

## Done this iteration

- **File-size guardrail fixed.** Split `test_chat_engine_compaction.py`
  (was 501 lines, limit 500): moved the `compaction_recorded`-event tests
  (`_compact_turn_responses`,
  `test_compaction_recorded_event_published_on_success`,
  `test_compaction_recorded_event_not_published_on_refusal`) into a new
  `ralphman/tests/test_chat_engine_compaction_events.py` (114 lines) with
  the same guard import and header. Original file now 419 lines. Both
  modules pass (12 tests total, count unchanged).
- **Deleted the one-off `_insert_guard.py` script** (was untracked).
- **Investigated intermittent full-suite failures** (`test_board_sse`,
  `test_consumer_watchdog`, `test_consumer_shutdown_dispatcher`,
  `test_coordinator_scheduling`): confirmed **pre-existing flakiness**,
  not caused by the guard — the baseline (all changes stashed) also
  fails intermittently (observed `test_board_sse` +
  `test_coordinator_scheduling` failing on the clean baseline;
  `test_consumer_watchdog` failing on the baseline too). The flaky
  modules' diffs are the 2-line guard import only; they pass in
  isolation repeatedly.
- **Final full-suite run: VERDICT: PASS** — 165 modules, 2064 tests,
  0 failures; JS suite 19 files, 0 failed. Test count unchanged from
  baseline (2064).

## Status

Goal complete. All acceptance criteria met:

- Exactly one implementation of the blocking function
  (`shared/network_guard.py`), installed per-module in every
  `ralphman/tests/` and `shared/tests/` module that can reach the
  network.
- Loopback-serving test modules keep working via the guard's documented
  loopback exemption.
- Full suite green, test count unchanged (2064).

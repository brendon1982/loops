# Close-out: DB-template runtime win and template strategy documentation

Companion to the template-harness commits (pre-migrated template per test
class, one copy per test). This note records the before/after numbers and
the reasoning behind them.

## Baseline (captured during the investigation)

`run_tests.py --sequential`, in-process profiled:

| Suite | Time |
|---|---|
| tests | 2.4 s |
| tools | 15.5 s |
| ralphman | 123.2 s |
| loop | 2.9 s |

The combined profile had `sqlite3.Connection.execute` at ~140k calls /
15.0 s, with `migrations` + `sqlite_conn.connect` dominating the project
frames: the per-test migration run was the dominant cost.

## After the template harnesses landed

`run_tests.py --python-only --sequential` (clean run, repeated for
stability):

| Suite | Before | After (run 1) | After (run 2) | Tests |
|---|---|---|---|---|
| tests | 2.4 s | 2.22 s | 2.42 s | 323 |
| tools | 15.5 s | 14.40 s | 17.63 s | 637 |
| ralphman | 123.2 s | 117.16 s | 115.76 s | 1165 |
| loop | 2.9 s | 2.99 s | 3.19 s | 124 |
| total | 144.0 s | 136.76 s | 138.99 s | |

All four suites green on both runs (exit 0). The win is concentrated in
the ralphman suite (the board-store-heavy API and endpoint tests); tools
time varies run-to-run. The comparison is run-to-run, not a controlled
profile diff — the profile evidence for *where* the time went is above.

## Segfault investigation (resolved as non-reproducible)

An earlier full ralphman run crashed with exit 139 during interpreter
teardown. Findings:

- `test_shutdown_drain.py` alone: 21 consecutive clean runs — not the
  crasher.
- Full-suite runs after the harness changes: repeatedly clean; the crash
  did not reproduce.
- The teardown noise in failing runs (hundreds of "no such table:
  event_cursors" / "unable to open database file" lines) traced to leaked
  daemon threads (chat-store flush timer, watch_dispatcher) hitting
  template databases that were already removed. `paths.configure()`
  stops leaked consumers when they are assigned to `paths` attributes;
  the residual risk is tests that construct dispatchers without
  registering them. No production code changed; no fix was landed because
  the crash did not reproduce with `faulthandler` enabled.

## Documentation

The strategy is distilled in `docs/test-db-templates.md`: mixin
selection, the `journal_mode` seam and its concurrency exception,
isolation rules, and the guardrail/allowlist-only-shrinks policy.

## Scaffolding

The throwaway profiling scripts used for the baseline
(`profile_aggregate.py`, `profile_by_testmodule.py`, `profile_tests.py`,
`profile_top.py`, `profile_top_project.py`) are kept under
`investigations/` per repo convention. The bulky `.pstats` dumps and
`harness.log` under `investigations/profile/` were deleted — the
aggregated numbers above are all the note needs.
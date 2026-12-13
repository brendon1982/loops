# Goal 1 — Sandbox `paths` in the consumer-watchdog tests

## Problem

`ralphman/tests/test_consumer_watchdog.py` is the one test module that
never sandboxes `paths` at all. Its `setUp` builds a temp board db and
an `events_log`, but it never calls `paths.configure()` and never
snapshots/restores the `paths` module attributes.

That matters because the module starts real production services:

1. `ConsumerWatchdog` threads are started in several tests. The
   watchdog's `_work_once` calls `run_stuck_chat_sweep()`, which
   resolves `paths.get_chat_store()` — a lazy constructor that builds a
   `ChatStore` against the **real** `ralphman/data/chats.db` when
   `paths` has not been reconfigured.
2. The sweep publishes `chat.classify` jobs through the **default**
   durable log. In this module the default log is the test's temp log,
   so jobs from the *production* catalogue land in the test process.
3. The test's own consumers are built with `classify_fn=None` (see the
   companion goal on boundary injection), so a job consumed in the test
   process runs the **real** `chat_classifier.classify_chat` — a real
   HTTP call to the baseUrl in the real `settings.json`.

This violates the AGENTS.md rule that no test may read or write the
real `ralphman/data/` directory, and it is the most plausible source of
the historical log pollution (sqlite `OperationalError` tracebacks
through consumer threads, classifier failures inside test processes).

## What to do

### 1. Sandbox `paths` in the watchdog test base

In `ralphman/tests/test_consumer_watchdog.py`, make the test base
follow the same isolation pattern as the other service test bases:

- Snapshot every mutable `paths` attribute with the `paths_snapshot`
  helper (`snapshot_paths` / `restore_paths`, or `PathsSnapshotMixin`)
  in `setUp`, restore in `tearDown`.
- Call `paths.configure(root=<tmpdir>, data_dir=<tmpdir>/data,
  journal_mode="OFF")` so any lazily-resolved store, settings store,
  or log path lands in the temp dir.
- Set the default event log on **every** `events_log` module object
  production code can bind (top-level `events_log` and the
  package-qualified `ralphman.events_log` twin) — the sweep's publish
  goes through the dual-import pattern, so setting only one alias is
  not enough. See `coordinator_helpers.py` for the pattern.

### 2. Verify the sweep can no longer reach production state

After sandboxing, confirm by inspection (and by a targeted test run)
that:

- `run_stuck_chat_sweep()` inside the watchdog tests resolves the
  temp-dir chat store, not `ralphman/data/chats.db`.
- No test in the module can publish to or read from the real
  `ralphman/data/` directory.

If a test's assertions depend on the watchdog sweep finding a stuck
chat, seed that stuck chat in the **temp** store instead.

### 3. Run the tests

- Narrowest first: `python -m unittest tests.test_consumer_watchdog`
  (from `ralphman/`).
- Then the full suite (`python run_tests.py`) — it must pass with the
  same test count as before. No test may be deleted, skipped, or
  weakened.

## Acceptance criteria

- `test_consumer_watchdog.py` sandboxes `paths` per test and restores
  it in teardown; no production `ralphman/data/` path is reachable
  from any test in the module.
- The default event log is set on every `events_log` alias the module
  can bind.
- Full suite green, test count unchanged.

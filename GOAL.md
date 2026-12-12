# Goal 66: Extract a ThreadedService base for the consumer lifecycle

`dup_lint.py` flagged the thread-lifecycle machinery duplicated across
five modules:

- `ralphman/chat_consumer.py`
- `ralphman/pipeline_consumer.py`
- `ralphman/log_exporter.py`
- `ralphman/watch_dispatcher/core.py`
- `ralphman/scheduler.py`

Each carries near-identical copies of:

- `is_running` property (6 copies, identical): thread alive check.
- `start()` (4 copies, 56 tokens): lock, no-op when alive, clear stop
  event, spawn named daemon thread targeting `_run`.
- `stop()` (3 copies, 68 tokens): set stop event, bounded join,
  abandon-with-log when still alive, clear thread under lock.
- `_run()` (4 copies, 32 tokens): `while not stop_event.is_set():`
  try work / except pass / `stop_event.wait(interval)` and break.

This is the biggest real duplication in the repo, but it is NOT a
blind extract: the copies have legitimate per-service differences
(see step 1). Design the hooks first, then migrate.

## Budget

Maximum 10 iterations, 50 steps per iteration. Suggested pacing:
iterations 1-2 read and design, 3 write the gap-closing tests (step 2),
4 build the base class, 5-8 migrate services one at a time, 9-10 verify
and clean up. Do not migrate more than one service per iteration.

## What to do

### 1. Read all five implementations and catalog the differences

Before writing any code, list every behavioral difference between the
copies. Known ones (verify, don't assume):

- `chat_consumer.stop()` logs an abandonment message when the thread
  survives the bounded drain; `log_exporter.stop()` does not.
- `log_exporter.stop()` calls `flush_once()` after joining (final
  flush); the consumers do not.
- Thread names differ (`ralphman-chat-consumer`, etc.).
- The work function differs (`consume_once` vs `flush_once` vs the
  watch/scheduler equivalents) and poll intervals differ.
- `scheduler.py` may differ more than the others — check whether it
  even fits the pattern before forcing it in.

### 2. Close the two test gaps BEFORE migrating

The shutdown-test family (`test_consumer_shutdown_paths.py`,
`test_consumer_shutdown_dispatcher.py`, `test_consumer_shutdown_pipeline.py`,
`test_log_exporter.py`, `test_watch_dispatcher.py`, `test_shutdown_drain.py`)
covers the shared machinery well, but two branches are untested and the
refactor could break them silently:

1. **The abandonment branch.** `chat_consumer.stop()` logs "thread still
   running after the bounded drain... abandoning it" when the thread
   survives the join. No test asserts this branch fires. Add a unit
   test with a service whose `_work_once` blocks past the timeout,
   asserting `stop()` returns bounded and the abandonment is logged
   (capture stderr or the log call).
2. **Lifecycle unit tests.** No direct per-service test asserts
   "start twice is a no-op" or the `is_running` False/True/False
   sequence. Add one small lifecycle test per service being migrated
   (or one parameterized test covering all of them).

Write these tests first, watch them pass against the current code,
then migrate. They become the regression guards for the base class.
Do not weaken or replace any existing shutdown assertion.

### 3. Design the base class

Create a small base (e.g. `ralphman/threaded_service.py`) capturing
only what is truly shared:

- `__init__(self, name, poll_interval)` — lock, stop event, thread.
- `is_running` property.
- `start()` — the shared spawn logic, using a `_thread_name` and
  `self._run`.
- `stop(timeout)` — set event, bounded join, clear thread; expose
  hooks for the differences: an `_on_stopped()` hook (for the final
  flush) and an `_abandon_log()` hook or flag (for the drain message).
- `_run()` — the shared poll loop calling an abstract `_work_once()`.

Keep it under ~120 lines. If `scheduler.py` does not fit cleanly,
leave it out of this goal and say so in the commit message — a partial
migration is fine, a forced one is not.

### 4. Migrate services one at a time

For each service (chat_consumer, pipeline_consumer, log_exporter,
watch_dispatcher):

- Subclass the base; implement `_work_once()` and the hooks.
- Delete the duplicated `is_running` / `start` / `stop` / `_run`.
- Run that service's tests immediately (narrowest first).
- Keep every public method signature identical — callers and tests
  must not change.

### 5. Verify

- Full Python suite: `python run_tests.py --python-only`.
- `python dup_lint.py`: the `start()` / `stop()` / `_run()` /
  `is_running` groups should shrink to the base class (one group) or
  disappear.
- Check the shutdown-drain tests (`ralphman/tests/test_shutdown_drain.py`)
  still pass — they exercise the stop semantics directly.

## Constraints

- No behavior changes: the bounded-drain abandonment, the final flush,
  thread names, and poll intervals must all behave exactly as before.
- Public API unchanged: every existing method signature and import
  path keeps working.
- Test count may only grow (the step-2 gap-closing tests); never
  shrink. Do not weaken the shutdown-drain assertions.
- If a service resists the base class after two attempts, leave it
  un-migrated and report why rather than contorting the design.

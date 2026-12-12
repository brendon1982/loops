# Goal 77 progress — failure logging audit

## Iteration 4 (latest) — COMPLETE

- **Added the two optional debug-level tests**:
  - `ralphman/tests/test_board_api_common.py` (new file):
    `PublishTransitionLoggingTest` patches `common.events_log.publish_transition`
    to raise and asserts `_publish_goal_transition` / `_publish_feature_transition`
    swallow (no exception escapes) and emit a DEBUG record on
    `ralphman.board_api` naming the id, with `exc_info` carrying the error.
  - `test_chat_classifier.py`: `test_vanished_chat_logs_debug_and_returns_false`
    — `maybe_classify_chat(store, "no-such-chat")` returns False and logs a
    DEBUG record on `ralphman.chat-classifier` (hyphen in the name).
  - Both tests must `setLevel(logging.DEBUG)` on the logger: the default
    effective level (WARNING) filters DEBUG before any handler sees it.
- **Fixed a pre-existing flaky test** in `test_board_sse.py`
  (`test_feature_channel_merges_board_base_layer`): it waited only for the
  feature overlay event, then asserted on the mirrored board event — which
  is published second and could race the assertion. The wait predicate now
  requires both `event: pipeline_step` and `"channel": "board"` in the
  stream. (This failure appeared under full-suite load only; the module
  passes standalone.)
- **Full suite verified**: `python run_tests.py` — python 146 modules /
  1905 tests, js 18 files, 0 failures. Ran the full suite 11+ times
  consecutively: all PASS (one earlier `test_coordinator_scheduling`
  failure did not reproduce in ~10 standalone runs or any subsequent
  full-suite run; treated as a load flake outside goal 77's scope).
- Committed.

## Iteration 3

- **Fixed the flaky flush-timer test** in
  `ralphman/tests/test_chats_messages.py`
  (`test_flush_timer_logs_and_survives_a_failing_flush`). Root cause:
  the test started the timer thread *before* entering `assertLogs`, so
  the first WARNING was emitted outside the capture, and the second
  warning could land after the context exited (the loop exits as soon
  as `len(calls) >= 2`, which races the log emit). Fix: dropped
  `assertLogs` entirely; attach a plain `logging.Handler` collector to
  the `ralphman.chats.messages` logger before starting the timer, wait
  for ≥2 flush calls, then assert on `LogRecord.getMessage()` and
  `record.exc_info[1]` text. Verified deterministic: 40/40 consecutive
  passes of `python -m unittest ralphman.tests.test_chats_messages -k
  flush_timer` (was ~1-in-3 before).
- **In progress when the iteration ended**: adding the two optional
  debug-level tests. Recon done:
  - `_publish_goal_transition` test: import `board_api._common` (the
    module object `_common` does `import events_log` on — patch
    `events_log.publish_transition` on that module object with
    `unittest.mock.patch` to raise), call
    `board_api._common._publish_goal_transition("x")`, assert a DEBUG
    record on logger `ralphman.board_api` via a handler collector and
    that no exception propagates. Natural home: a new small test class
    in `test_board_api_cards.py` or a new `test_board_api_common.py`
    (harness in `board_api_helpers.py` puts `ralphman/` on sys.path).
  - classifier vanished-chat test: in `test_chat_classifier.py`, call
    `chat_classifier.maybe_classify_chat(paths.get_chat_store(),
    "nonexistent-id")` with a handler collector on logger
    `ralphman.chat-classifier` (note the hyphen in the logger name);
    assert it returns False and a DEBUG record is emitted. The
    classifier module used by the test is
    `chat_consumer.chat_classifier` (aliased at the top of the file).
- **Not yet done**: write those two tests, run the FULL suite
  (`python run_tests.py`, all suites incl. JS if node available — only
  the ralphman python suite has been run so far), then commit.

## Iteration 2

- **Fixed a real SyntaxError** in `ralphman/turns.py`: the previous
  iteration placed `logger = logging.getLogger(...)` above
  `from __future__ import annotations`, breaking the module import.
  Moved the logger below the imports. All edited modules now import
  cleanly (verified with `python -c "import ..."` from the repo root
  with `ralphman/` on sys.path).
- **Full ralphman suite passed** (`python run_tests.py --python-only
  ralphman`): 89 modules, 925 tests, 0 failures — before adding the
  new tests.
- **Tests written and passing** (verified individually):
  - `test_turns.py`: 3 new tests — failing `on_complete` callback,
    worker crash (ERROR + state/error behavior kept), failing
    `on_error` publisher. All use `assertLogs("ralphman.turns")`.
  - `test_scheduler.py`: new `HookLoggingTest` — raising eligibility
    hook logs warning with card id and returns False; raising
    order_key hook logs warning and falls back to `(position, id)`.
  - `test_coordinator_rollup.py`: new `HookLoggingTest` —
    `on_card_done` / `on_card_failed` with a card whose feature was
    deleted underneath it (create_card validates feature ids, so the
    feature is created then `DELETE FROM features`) → warning logged
    with the feature id, no crash.
  - `test_chats_messages.py`: `test_flush_timer_logs_and_survives_a_failing_flush`
    — patched `_flush_commits` to raise, ran `_flush_timer_loop` in a
    thread, asserted ≥2 flush attempts (retry kept), thread alive, and
    a WARNING record. **FLAKY**: passes ~1 in 3 runs; the failure is
    `"flush exploded" in line` being False — the WARNING message
    itself ("flush failed, will retry next tick") is always present,
    but the exc_info traceback text is sometimes missing from
    `logs.output`. Next iteration must diagnose (likely a logging
    race/format issue with `exc_info` in `assertLogs` output, or the
    second flush attempt racing the assertLogs exit) and make it
    deterministic — e.g. assert only on the message text, or capture
    records via a handler instead of `assertLogs`.
- Note: `assertLogs` `logs.output` lines are formatted strings, not
  LogRecord objects — earlier `record.getMessage()` attempts were
  replaced with substring checks on the line.

## Done in iteration 1

### 1. Silent-swallow sites converted (logging added, control flow unchanged)

- `ralphman/turns.py` — added module logger `ralphman.turns`:
  - `_fire_completions` callback failure: `logger.warning(... chat_id, exc_info=True)`
  - turn worker crash: `logger.error("turn worker for chat %s crashed", exc_info=True)`
    (state/error behavior kept)
  - `on_error` publisher failure: `logger.warning(... chat_id, exc_info=True)`
  - Added a logging-discipline note to the module docstring.
- `ralphman/chats/messages.py` — logger `ralphman.chats.messages`; flush timer
  swallow now logs `logger.warning(..., exc_info=True)` (retry behavior kept).
- `ralphman/scheduler.py` — `_eligible` and `_order_key` hook failures now log
  `logger.warning` naming the card id with `exc_info=True` (return
  False / position fallback kept).
- `ralphman/board_api/_common.py` — logger `ralphman.board_api`;
  `_publish_goal_transition` and `_publish_feature_transition` best-effort
  swallows now log at **debug** with `exc_info=True`.
- `ralphman/coordinator/feature_state.py` — logger `ralphman.coordinator`;
  `reset_lagging_cursors` hygiene logs at debug; `on_card_done` /
  `on_card_failed` store swallows log `logger.warning` with the feature id;
  also the attention-note `get_feature` swallow (line ~267) logs warning.
- `ralphman/log_exporter.py` — logger `ralphman.log-exporter`; per-goal-db
  flush failure logs warning with the goal db path (retry kept).
- `ralphman/chat_api.py` — logger `ralphman.chat-api`; compaction-lookup
  swallow logs at debug.
- `ralphman/chat_classifier.py` — logger `ralphman.chat-classifier`;
  vanished-chat `get_chat` swallow logs at debug.
- `ralphman/chat_consumer.py` — `_settings` fallback logs at debug.
- `ralphman/board/cards.py` — logger `ralphman.board`; the three seeding
  fallback swallows (`_legacy_loop_prompt`, `_default_loop_prompt` x2) log
  at debug.

Audited and deliberately NOT converted (rollback-then-re-raise, not
swallows): `agent/sinks.py`, `loop/sinks.py`, `loop/progress_store.py`,
`chats/store.py`, `events_log/store.py` (all re-raise after rollback).
Thread-death sites (`board_api/cards.py`, `coordinator/core.py`,
`scheduler.py` run loop, `threaded_service.py`) already log critical.

### 2. AGENTS.md

Added a "Failure-logging discipline (goal 77)" section: never swallow
without logging; best-effort → debug with `exc_info=True`; unexpected →
warning/error with `exc_info=True` and the identifying id; logging never
changes control flow; rollback-then-re-raise paths need no record.

## Not done yet (next iteration)

1. **Fix the flaky flush-timer test** in `test_chats_messages.py`
   (see above) — this is the only known failing item.
2. Optionally add debug-level tests for `_publish_goal_transition`
   (patch `events_log.publish_transition` to raise; note it is a
   module-level function in `events_log/default.py`, so patch
   `events_log.publish_transition`) and the classifier vanished-chat
   path.
3. Run the FULL suite (`python run_tests.py`, all suites incl. JS if
   node available) — only the ralphman python suite has been run.
4. Commit only after everything passes.

### Original test plan (iteration 1, mostly done now)

1. **Tests** — plan:
   - `ralphman/tests/test_turns.py`: use `self.assertLogs("ralphman.turns",
     level="WARNING")` around (a) a failing `on_complete` callback, (b) a
     worker exception (assert ERROR record + existing state assertions),
     (c) a failing `on_error` publisher.
   - `ralphman/tests/test_scheduler.py` (SelectionTest): call
     `scheduler._eligible(card)` / `scheduler._order_key(card)` directly
     with a raising hook; `assertLogs("ralphman.scheduler", "WARNING")`;
     keep return-value assertions (False / position tuple).
   - `ralphman/tests/test_coordinator_rollup.py` (or a new small test):
     `on_card_done` / `on_card_failed` with a card whose `feature_id` does
     not exist → `assertLogs("ralphman.coordinator", "WARNING")` and the
     existing no-crash behavior.
   - `ralphman/tests/test_chats_messages.py`: patch `store._flush_commits`
     to raise, set `_pending_writes = 1`, run `store._flush_timer_loop()`
     in a thread, set `_closed` after the first warning, `assertLogs`
     WARNING; assert the timer thread survives.
   - `ralphman/tests/test_log_exporter.py`: card with a bogus `goal_db`
     path → `assertLogs("ralphman.log-exporter", "WARNING")`,
     `flush_once()` still returns 0.
   - Optional debug-level tests for `_publish_goal_transition` (patch
     `events_log.publish_transition` to raise) and the classifier
     vanished-chat path.
2. Run the full suite (`run_tests.py` / `run_tests_parallel.py`) — NOT yet
   run this iteration; the edited modules have not been import-checked
   beyond the edits themselves.
3. Commit only after tests pass.

## State

All edits are uncommitted in the working tree. `git status` also shows
pre-existing modifications to GOAL.md/PROGRESS.md and a deleted
`goals/goal-77-failure-logging-audit.md` from before this iteration.
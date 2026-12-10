# Progress

## Iteration 3 — COMPLETE

Full Python suite passes (`python run_tests.py --python-only` → all
suites PASS: tests, feeder, tools, ralphman, loop). Goal 13 is done.

Note: the first full-suite run showed one failure in
`ralphman/tests/test_scheduler.py::StopTest::test_stop_cancels_running_loop_and_waits`
(`runner.calls[0][1]` IndexError). This is a pre-existing flaky race:
the scheduler sets `current_card_id` before the runner records the
call, so `wait_for(current_card_id)` can return before `runner.calls`
is populated. The scheduler code is untouched by goal 13; the test
passes in isolation and on a full-suite re-run. Not fixed here (out of
scope for this goal).

### Final state of the goal-13 deliverables

1. **Migration 11** (`ralphman/migrations/board_migrations.py`):
   `pipeline_runs`, `pipeline_steps`, `pipeline_events`,
   `goal_proposals` + 5 indexes; appended to `BOARD_SCHEMA` (v11).
   Step-up test from v10 passes.
2. **Review registry** (`tools/review_registry.py`): exactly the four
   core tools; `make_execute_tool` / `make_tool_metadata` like the
   other registries. No board tools, no progress_update.
3. **Shared helper** (`ralphman/loop/engine.py`): `resolve_shell`
   extracted and reused by the agent runner; loop tests unaffected.
4. **Agent runner** (`ralphman/agent/runner.py`): `run_agent(...)` →
   `AgentResult(status, error, iterations, steps, final)`; bounded by
   iteration/step caps; no promise tags / progress record / stuck
   machinery; reuses shared normalization, shell detection, cancel
   polling, chat client, and the `EventSink` protocol.
5. **Pipeline event sink** (`ralphman/agent/sinks.py`):
   `PipelineEventSink` writes `pipeline_events` in board.db with
   `SqliteEventSink`-style idempotency; `set_step`, `events(after_seq)`.
6. **Tests**: board migrations (18), RegistrySplitTests (11), agent
   runner + sinks (21) — all pass; full suite green.

### Acceptance criteria

- [x] Pipeline tables exist via append-only migration; step-up tests pass.
- [x] Bounded agent run works end-to-end with a fake chat client,
      logging events to board.db.
- [x] Review registry contains only the four core tools.
- [x] Full Python test suite passes.

# PROGRESS — Goal 16: coordinator round wiring

## Done

- **Round header** (`ralphman/coordinator/pipeline.py` `_execute_round`):
  `progress_store.append("## Round %d" % round_number, round=round_number)`
  — the header lands in the round's own row; the store's concatenated
  view strips the duplicate header (goal 15's `_strip_round_header`),
  so the `round=None` view stays byte-identical.
- **Round threading**: `_execute_round` → `_run_step(..., round_number)`
  → `_invoke_agent(..., progress_round=...)` → agent runner.
  Consolidation deliberately passes no round (concatenated view, goal 17).
- **Runner** (`ralphman/agent/runner.py`): new `progress_round` kwarg on
  `run_agent` + `_AgentState`; the per-iteration prompt read is now
  `read_for_prompt(limit=..., round=state.progress_round)`.
- **Steps wiring** (`ralphman/agent/steps.py`): `progress_read` /
  `progress_write` callables are now round-scoped lambdas when
  `progress_round` is set (`read(round=...)` / `replace(text, round=...)`);
  `None` keeps the no-round behaviour. `tools/progress_update.py`
  untouched (store-agnostic, as the goal requires).
- **`_default_agent_runner`** (`ralphman/coordinator/defaults.py`) and
  `FakeAgentRunner` (`ralphman/tests/coordinator_helpers.py`) accept and
  record `progress_round`.
- **Tests**:
  - `test_coordinator_progress_record.py::test_record_persists_across_two_rounds`
    extended: round-2 responder writes via `round=call["progress_round"]`;
    asserts two round rows (round 1's row untouched by round 2), the
    concatenated view still shows both rounds in order under headers,
    review steps carry `progress_round=1`, consolidation carries `None`.
  - `test_runner_progress.py`: new
    `test_round_scoped_wiring_reads_and_writes_only_its_round` — with
    `progress_round=2`, the `progress_update` write lands in round 2's
    row only and the prompt carries only round 2's text.

## Verified

- `python -m unittest tests.test_coordinator_progress_record
  agent.tests.test_runner_progress agent.tests.test_runner_progress_phase`
  → 8 tests OK.

## Full suite

- `python -m unittest discover -s tests -p "test_*.py"` (from
  `ralphman/`): 967 tests, 1 failure —
  `test_sse.SSEHandlerTest.test_chat_connection_receives_no_board_events`
  (`subscriber_count("board")` 1 != 0). Verified **pre-existing**:
  the identical failure reproduces on the clean tree (Goal 15 commit,
  changes stashed), and the module passes in isolation
  (`discover -p "test_s*.py"` → 185 OK). It is a cross-test event-bus
  subscriber leak, unrelated to goal 16 (no coordinator/progress code
  involved). Not fixed here — out of scope.
- All goal-16-relevant tests pass.

## Status: COMPLETE (committed)

- Committed as `816ade5` (Goal 16: coordinator round wiring).
- Goal fully achieved and verified; no further work needed for goal 16.
- Note for future iterations: `test_sse.SSEHandlerTest.
  test_chat_connection_receives_no_board_events` is a pre-existing
  flaky cross-test event-bus subscriber leak (reproduces on the clean
  tree); ignore it when judging full-suite results, or fix it as a
  separate goal.
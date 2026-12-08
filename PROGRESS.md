# Progress

## Iteration 2 (2026-12-08) — all ralph2 tests pass; goal complete

### What was done

- Fixed `test_cancel_during_tool_kills_subprocess` and
  `test_cancel_between_steps_stops_loop` in `ralph2/tests/test_engine.py`:
  both now pass their `cancel` event to `run_loop(...)` as `cancel_event`
  (the iteration-1 diagnosis was correct — the engine code was fine).
- Fixed `test_progress_phase_events`: the 2-entry `FakeChat` script
  repeats its last entry once exhausted, so the model kept re-issuing the
  same `read_file` call and tripped the duplicate ladder (stuck → blocked)
  before reaching `step_limit`. The script now has 6 distinct calls (one
  per step, distinct line ranges), so the loop reaches `step_limit` after
  the progress phase as the test intends.

### Verified

- `python -m unittest ralph2.tests.test_engine ralph2.tests.test_sinks` —
  16/16 pass.
- `python -m unittest discover -s tests -t .` — 22/22 pass (no
  regressions).
- `ralphman/tests/` Python suites — 47 + 192 pass (no regressions).
- `ralph2` imports cleanly from Python with no CLI requirement.
- `ralph/`, `ralph_feeder.py`, and `goals/` untouched (only the harness
  swapped GOAL.md/goal file for this goal).

---

## Iteration 1 (2026-12-08) — ralph2 engine built; one test fix pending

### What was done

Built the Phase-2 loop engine package `ralph2/` per
`investigations/kanban-scheduler-plan.md`:

- **`ralph2/sinks.py`** — `EventSink` protocol (`emit`, `iteration_start`,
  `iteration_finish`), `SqliteEventSink` (writes `events` rows and tracks
  `iterations` rows in the goal DB via the goal-01 schema; migrates the DB
  on construction; connection-per-write for thread safety; `events()` /
  `iterations()` read helpers), and `MemorySink` (locked in-memory list
  sink with `kinds()` / `find()` test helpers).
- **`ralph2/engine.py`** — `run_loop(goal_text, workspace, sink, settings,
  cancel_event, *, chat=..., shell=...)` plus `LoopResult`
  (`status` in `complete | failed | stopped`, `error`, `iterations`,
  `final`). Emits events: `iteration_start`, `system_prompt`,
  `model_message`, `tool_call`, `tool_result`, `duplicate_warning`,
  `duplicate_blocked`, `reflection`, `progress_phase`, `stuck`,
  `complete`, `blocked`, `no_action`, `empty_response`, `step_limit`,
  `stopped`, `error`, `max_iterations`. Cancellation: `threading.Event`
  checked between steps and passed to `tools.registry.execute_tool` as
  `cancel_check`, so a running `run_command` subprocess tree is killed.
  No filesystem logging (PROGRESS.md stuck/blocked notes are goal-file
  updates, not logs).
- **`ralph2/settings.py`** — `Settings` dataclass (same knobs as the
  `ralph/` CLI, no argparse).
- **Reuse, not copy**: imports `tools/` (registry, run_command), and from
  `ralph/`: `constants`, `context.build_system_prompt`, `duplicates`
  (ladder), `normalization`, `progress_notes`, `prompts`, and `api.chat`
  (as the default injected model client). Nothing was copied.
- **Tests** in `ralph2/tests/` (`fakes.py` scripted `FakeChat`,
  `test_engine.py`, `test_sinks.py`).

### Verified

- `python -m unittest ralph2.tests.test_sinks` — 7/7 pass (round-trip,
  paging, unicode, iteration rows, reopen).
- `python -m unittest ralph2.tests.test_engine` — 8/9 pass. The failing
  one is `test_cancel_during_tool_kills_subprocess`.

### Root cause of the failing test (diagnosed, fix identified)

The test creates its own `cancel` event but calls `run_loop(...)` without
passing it as `cancel_event`, so the engine creates a private event and
the test's `threading.Timer` sets an event the engine never sees.
Traced manually: with `cancel_event=cancel` passed explicitly, the
subprocess is killed in ~0.6s and the run returns `stopped` (verified
outside the test harness). The engine code is correct; the test call
needs `cancel_event=cancel` added.

### Next step

1. In `ralph2/tests/test_engine.py`, pass `cancel_event=cancel` in
   `test_cancel_during_tool_kills_subprocess` (and check
   `test_cancel_between_steps_stops_loop` likewise), rerun the ralph2
   suites, then run the existing suites (`tests/`, `ralphman/tests/`) to
   confirm no regressions, and commit.
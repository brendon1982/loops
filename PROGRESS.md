# Progress

## Goal: Split ralphman/loop/engine.py — DONE

`ralphman/loop/engine.py` (714 lines) was split into focused modules,
all under 500 lines:

- `ralphman/loop/engine.py` (244 lines) — run-level orchestrator:
  `LoopResult`, `STATUS_*`, `_make_default_chat`, `run_loop`, `_stopped`.
- `ralphman/loop/state.py` (93 lines) — `_RunState` dataclass and
  `resolve_shell` (shared with the agent runner).
- `ralphman/loop/steps.py` (340 lines) — iteration step loop
  (`run_iteration`), tool-call executor (`execute_calls`), truncated
  XML tool-call helpers.
- `ralphman/loop/notes.py` (80 lines) — stuck/blocked progress-record
  note writers and section-text builders.

Import updates:

- `ralphman/agent/runner.py` now imports `resolve_shell` from
  `ralphman.loop.state`.
- `ralphman/loop/__init__.py` unchanged (still re-exports
  `LoopResult`, `run_loop` from `.engine`); public entry points
  unchanged.
- `ralphman/loop/tests/test_engine_steps.py` board-path spy now patches
  `ralphman.loop.steps.execute_tool` (the module that binds the name);
  comment updated accordingly.

Guardrail:

- Removed `ralphman/loop/engine.py` from the ALLOWLIST in
  `tests/test_file_size_guardrail.py`.

Verification:

- `ralphman/loop/tests/` — 75 tests OK.
- `tests/` (incl. file-size guardrail) — 38 tests OK.
- Full suite via `run_tests.py` — 106 modules, 1556 tests, 0 failures
  (one earlier `test_board_sse` failure was a flake; the module passes
  in isolation and the full re-run is green).

Pure refactor: no behavior or API changes.

## Next step

None — the goal is fully achieved and verified, and the work is
committed (4372b2a). The next iteration should verify the commit is
present and output `<promise>COMPLETE</promise>`.

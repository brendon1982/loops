# Progress

## Iteration summary

Board-tools foundation from GOAL.md is complete and fully verified.
All test suites pass: `python run_tests.py` (tests, feeder, tools,
ralphman, js) — PASS — plus `ralph2.tests.test_engine` and
`ralph2.tests.test_sinks` run directly.

### Done

1. **`tools/board_support.py` (new)** — defensive store helper:
   - `DEFAULT_BOARD_PATH` = `ralphman/data/board.db` (relative to workspace).
   - `resolve_board_path(board_path, workspace)` — None/blank -> default
     under workspace; relative joined onto workspace; absolute as-is.
   - `get_board_store(board_path, workspace)` — imports
     `ralphman.board.BoardStore` defensively; returns a constructed store
     on success, or an `"error: ..."` string on ImportError or any
     construction failure.
   - Tests: `tools/test_board_support.py` (8 tests) — real path returns a
     working store (creates/reads a card), bogus path and simulated
     ImportError return error strings.

2. **`tools/registry.py`** —
   - Module docstring documents the three registration points (TOOLS
     list, `execute_tool()` dispatch, `tool_metadata()` labelling) and
     the board path plumbing.
   - `execute_tool()` gained `board_path: str | None = None`; a
     `_BOARD_TOOLS` branch resolves the path and returns a "not
     implemented yet" outcome (branches for real tools come later).
     Existing four-tool dispatch is untouched.
   - `tool_metadata()` gained an optional `board_path` kwarg and
     `_BOARD_TOOLS` labelling (`board_read abc123`, `board_list wip`).
   - `_BOARD_TOOLS` / `_BOARD_CARD_TOOLS` name sets defined.

3. **`tools/intent.py`** —
   - New `board_intent(name, arguments)`: per-card tools
     (read/update/delete/move/history/tag/link/comment/watch) ->
     `board:<card_id>` (or `board:unknown`); listing tools ->
     `board:list:<filter>` with precedence search > query > tag >
     column, else `board:list:all`.
   - `intent_signature()` routes any `board_*` name to it;
     `operation_key()` uses the signature for board tools.
   - Tests: `BoardIntentTests` in `tools/test_intent.py` (11 new tests).

4. **Settings/engine plumbing** —
   - `ralph2/settings.py`: `board_path: str | None = None` field added.
   - `ralph2/engine.py`: `_execute_calls` passes
     `board_path=state.settings.board_path` to `execute_tool()`.
   - `ralphman/scheduler_service.py::_build_loop_settings` passes
     `board_path=paths.BOARD_DB_FILE`.
   - `TestBoardPathPlumbing` in `ralph2/tests/test_engine.py` spies on
     `ralph2.engine.execute_tool` (the name bound in the engine module,
     not `tools.registry`) and asserts the configured value arrives;
     also asserts the default is None.

5. **`tools/test_tools.py`** — registry tests: `board_path` kwarg
   accepted without changing existing dispatch; board-tool dispatch
   resolves default and explicit paths; board metadata labels.

### Fixes made this iteration (verification blockers)

- **`ralph2/sinks.py` import broken by the migrations package refactor
  (commit e5b5261)**: it did `from ralphman import board_migrations`,
  but `board_migrations` now lives in the `ralphman.migrations` package.
  Fixed to `from ralphman.migrations import board_migrations` with the
  same bare-import fallback pattern `ralphman/board.py` uses. This was
  pre-existing (broke `ralph2.tests.test_engine` at import) and is
  required for the engine plumbing to be verifiable.
- **`TestBoardPathPlumbing` spy patched the wrong module**: the engine
  does `from tools.registry import execute_tool`, so patching
  `tools.registry.execute_tool` had no effect. The test now patches
  `ralph2.engine.execute_tool`.
- **`ralphman/tests/test_settings.py::ChannelParityTest`**: added
  `board_path` to `EXEMPT` (engine-internal knob set by the scheduler
  from `ralphman/paths.py`, not a user-facing settings channel).

### Test status (actually run)

- `python run_tests.py` — all suites PASS (tests, feeder, tools,
  ralphman, js; 329 ralphman tests, 11/11 js files).
- `python -m unittest ralph2.tests.test_engine` — OK (14, includes
  `TestBoardPathPlumbing`).
- `python -m unittest ralph2.tests.test_sinks` — OK (7).
- `python -m unittest tools.test_board_support` — OK (8).
- `python -m unittest tools.test_intent` — OK (31).
- `python -m unittest tools.test_tools` — OK (46).

## Commit

Committed as `0a1d00b` ("Board tools foundation: path resolution,
registry wiring, intent signatures") after the full suite passed.

## Definition of done — status

- `execute_tool()` accepts `board_path`; existing dispatch unchanged;
  engine passes the configured value. ✔ (tested)
- `tools/board_support.py` returns a working store for a real path and
  an error string for a bogus one. ✔ (tested)
- `tools/intent.py` produces `board:<card_id>` / `board:list:<filter>`
  signatures. ✔ (tested)
- All existing tests pass plus new tests for the additions. ✔

## Next step

The goal is fully achieved and verified. The next iteration should
confirm the workspace is clean (`git status`) and, if a new goal has
been placed in GOAL.md, begin it; otherwise no further work is needed
for this goal.
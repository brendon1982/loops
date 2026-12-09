# Progress — Goal 03: move the v2 loop under ralphman as ralphman/loop

## Done this iteration

- **Moved the package** with `git mv ralph2 ralphman/loop` (history
  preserved; `ralph2/` no longer exists at the workspace root).
- **Rewrote package internals**: `ralphman/loop/__init__.py` docstring
  now describes it as the v2 loop, a loop-concerns-only package under
  RalphMan; all `ralph2.` docstring references in `api.py`, `context.py`,
  `engine.py`, `progress_notes.py`, `progress_store.py`, `settings.py`,
  `sinks.py` updated. `TRUNCATION_MARKER` and the `[ralph2]` warning
  prefixes changed to neutral text (`[truncated by the loop]`,
  `[ralphman.loop]`) — no test asserted the old strings.
- **Rewired consumers**:
  - `ralphman/scheduler_service.py`: `ralphman.loop.{settings,engine,
    progress_store,sinks}` (absolute imports, matching existing style).
  - `ralphman/log_exporter.py`: `ralphman.loop.settings`.
  - `ralphman/board.py`: already imported `shared.prompts.DEFAULT_PROMPT`;
    only a docstring mention was updated.
  - `tools/verify_log_exporter.py`: `ralphman.loop.{engine,sinks,settings}`.
  - Docstring/comment mentions updated in `ralphman/{board_api,scheduler,
    settings,migrations/board_migrations}.py`, `ralphman/tests/*`,
    `tools/{core,edit_file,run_command,write_file,progress_update,
    loop_registry,loop_registry_v2}.py`, `shared/*` (docstrings + the
    AST neutrality test's forbidden-root tuple), `README.md`,
    `ralphman/README.md`, `run_tests.py` suite description.
- **Tests stay inside the moved package** at `ralphman/loop/tests/`;
  their sys.path hacks now point three levels up (workspace root).
  `run_tests.py` needed no structural change: the `ralphman` suite
  discovers `ralphman/tests/` only, and the loop suite is run separately
  (see next step).
- No `__main__`/CLI entry existed in `ralph2`, so none was added.

## Verification run

- `python run_tests.py --python-only`: all suites PASS (tests, feeder,
  tools, ralphman — 419 tests).
- `python -m unittest discover -s ralphman/loop/tests -t .`: 51 tests OK.
- `python tools/verify_log_exporter.py`: OK.
- `grep -rn "ralph2" --include=*.py .` (excluding goals/, investigations/
  historical docs): clean. Remaining mentions are only in GOAL.md,
  goals/, investigations/ (historical docs), and runtime data logs.
- `ralph/` and `tools/` registries untouched (tools changes are
  docstring-only); `shared/` changes are docstring-only plus the AST
  test tuple.

## This iteration (follow-up)

- **Fixed the standalone-execution issue**: `ralphman/loop/tests/
  test_engine.py` now imports fakes absolutely
  (`from ralphman.loop.tests.fakes import ...`) instead of via a
  relative import, matching the other three loop test modules. It now
  runs fine both directly (`python ralphman/loop/tests/test_engine.py`,
  25 tests OK) and under discovery (51 tests OK).
- **Wired the loop tests into `run_tests.py`** as a new `loop` suite
  (`unittest discover -s ralphman/loop/tests -t .` from the repo root);
  updated the module docstring's suite table accordingly.
- **Re-verified everything**:
  - `python run_tests.py --python-only`: all five suites PASS
    (tests, feeder, tools, ralphman, loop).
  - `python tools/verify_log_exporter.py`: OK.
  - `grep -rn "ralph2" --include=*.py .` (excluding `__pycache__`):
    clean.
  - `git diff --cached -M --name-status` shows the moved files as
    renames (R082–R100), so history is preserved.

## Current state

All acceptance criteria are met. The full move is staged
(`git add -A` was run in the previous working phase); the working tree
is otherwise clean apart from this PROGRESS.md update.

## Final step (this iteration)

- Re-verified everything before committing:
  - `python run_tests.py --python-only`: all five suites PASS
    (tests, feeder, tools, ralphman, loop).
  - `python tools/verify_log_exporter.py`: OK.
  - `ralph2/` no longer exists; `git diff --cached -M` shows renames
    (R082–R100), history preserved.
  - `grep -rn "ralph2" --include=*.py .` (excluding `__pycache__`):
    clean.
- Committed as `53f718c` "Goal 03: move the v2 loop under ralphman as
  ralphman/loop" (51 files changed).

Goal complete.

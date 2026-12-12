# Progress

## Goal: split ralphman/agent/runner.py before the progress-phase change

Status: DONE (uncommitted, ready for final commit).

### What was done

- Created `ralphman/agent/steps.py` (192 lines) mirroring the loop
  package's `engine.py` / `steps.py` separation. It holds:
  - `_chat_accepts_tool_specs` (chat-client capability probe)
  - `_run_iteration` (per-iteration step loop)
  - `_execute_calls` (assistant-turn tool-call executor)
  - `_AgentState` is imported under `TYPE_CHECKING` only (avoids the
    circular import, since `runner` re-exports from `steps`).
- `ralphman/agent/runner.py` shrank from 485 to 317 lines. It keeps
  `run_agent`, `_AgentState`, `AgentResult`, `_build_system_prompt`,
  `_make_default_chat`, `_stopped`, and the STATUS_* constants.
- Re-exported `_run_iteration`, `_execute_calls`,
  `_chat_accepts_tool_specs` from `runner.py` (with `# noqa: F401`) so
  existing imports keep working — no API changes.
- Removed the now-unused `json`, `normalize_tool_calls`, and
  `accumulate` imports from `runner.py`.

### Verification

- `python run_tests.py` (full suite): PASS — 156 python modules,
  1991 tests, 0 failures; JS 19 files, 0 failed. Test count unchanged.
- `python -c "import ralphman.agent.runner"` confirms the re-exports
  resolve to `ralphman.agent.steps`.
- `dup_lint.py` parse_errors=1 is pre-existing (intentional broken
  fixture `tests/fixtures/code_tools/broken.py`), unrelated.
- Both files well under the 500-line limit.

### Next iteration

- Commit everything with a concise message, then output COMPLETE.

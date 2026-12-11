# Goal 23: Fix the agent runner's shell resolution — DONE

## Changes

- `ralphman/agent/runner.py::run_agent`: added
  `shell, shell_kind, shell_label = resolve_shell(shell, shell_kind, shell_label)`
  before building `_AgentState`, so the resolved triple (host shell
  detection when the coordinator passes nothing) flows into
  `iteration_start`, the system prompt, and `execute_tool`.
- `ralphman/agent/tests/test_runner.py`: new regression test
  `test_missing_shell_args_resolve_to_host_shell` — runs `run_agent`
  with no shell arguments and a `run_command` tool call; asserts
  `iteration_start` payload has a non-null shell label, the system
  prompt has no `Shell: None`, the tool result carries exit code 0,
  and no error events.

## Verification

- `python -m unittest ralphman.agent.tests.test_runner -v` — 17 tests OK.
- `python run_tests.py` — 11/11 test files passed.

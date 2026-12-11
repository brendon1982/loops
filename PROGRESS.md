# Progress

## Goal 63: Flow token usage into loop and agent model_message events — DONE

- `ralphman/loop/engine.py`: `model_message` emit now includes
  `"usage": message.get("usage")` (None when the response omits it).
- `ralphman/agent/runner.py`: same change in `_run_iteration`.
- Tests added:
  - `ralphman/loop/tests/test_engine.py::TestUsageInModelMessage` —
    usage carried when present; `usage: None` key present when absent,
    other payload keys unchanged.
  - `ralphman/agent/tests/test_runner.py::TestUsageInModelMessage` —
    same two cases for the agent runner.
- FakeChat returns bare dicts; `.get("usage")` keeps them working.
- Verified: `python run_tests.py` → 15/15 files, RESULT: PASS.
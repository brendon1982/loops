# Progress

## Iteration 2 (implementation — goal complete)

### Changes made

**`ralphman/loop/engine.py`**
- Replaced `_default_chat(messages, settings)` with a factory
  `_make_default_chat(settings)` that closes over settings and returns a
  `default_chat(messages)` callable (one-arg contract).
- `run_loop` now assigns `chat = _make_default_chat(settings)` when no
  chat is injected.
- The `run_loop` docstring already described the one-arg contract
  ("a callable taking the message list") — now accurate.

**`ralphman/agent/runner.py`**
- Replaced `_default_chat(messages, settings, model=None, tool_specs=None)`
  with a factory `_make_default_chat(settings, model=None, tool_specs=None)`
  closing over settings/model/tool specs, returning `default_chat(messages)`.
- Moved the `chat is None` assignment after the registry/state setup so the
  factory can bind `state.tool_specs` (the run's registry specs).
- The `_chat_accepts_tool_specs` adaptation at the call site is unchanged
  (harmless for one-arg fakes; the factory's signature has no `tool_specs`
  param so fakes and the default both get `chat(messages)`).
- The `run_agent` docstring already described the one-arg contract.

**Regression tests added**
- `ralphman/loop/tests/test_engine.py::TestDefaultChat`: runs `run_loop`
  with no injected `chat`, monkeypatches `ralphman.loop.api.chat`, asserts
  the loop completes (tool call then promise), two model calls with message
  lists only, no error events.
- `ralphman/agent/tests/test_runner.py::TestDefaultChat`: equivalent for
  `run_agent` with no injected `chat`, monkeypatching `shared.api_client.chat`.

### Verification
- Both new regression tests pass.
- Full suite: `python run_tests.py` → 11/11 test files passed, 0 failures.

### Acceptance criteria
- [x] `run_loop` default chat path no longer raises TypeError (test).
- [x] Contract consistent: docstrings, defaults, call sites, fakes all use
      `chat(messages)`.
- [x] Agent runner default path fixed and verified by test.
- [x] Full test suite passes.
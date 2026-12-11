# Progress

## Goal 46: Capture `usage` in the shared API client — COMPLETE

### Changes

1. **`shared/api_client.py::chat`** — the returned message is now a copy
   of `choices[0].message` with a `usage` key attached: the raw
   `response["usage"]` dict when the endpoint provides it, `None` when it
   omits it. Request payload, retry behaviour, and model resolution are
   untouched; the module still imports nothing from `ralph/`, `ralphman/`,
   or `tools/` (the AST neutrality test still passes).

2. **Backward compatibility** — all three engines read only
   `content`/`tool_calls` from the message dict, so the extra `usage`
   key is invisible to them; fake `chat_fn`s returning bare message dicts
   (no `usage`) keep working unchanged. Verified by running the loop
   engine tests (60), agent runner tests (23), and the full suite.

3. **Tests**
   - `shared/tests/test_api_client.py`:
     - `test_usage_captured_when_response_includes_it` — raw usage dict
       attached verbatim, message fields untouched;
     - `test_usage_absent_yields_none_and_message_unchanged` —
       `usage is None`, content/tool_calls preserved;
     - updated `test_tools_sent_verbatim_and_message_returned` to expect
       the `usage: None` key.
   - `ralphman/loop/tests/test_api.py`: updated the binding test to
     expect `{"content": "ok", "usage": None}`.

### Verification

- `python -m unittest shared.tests.test_api_client` — 22 tests OK.
- `python -m unittest discover -s ralphman/loop/tests -t .` — 60 OK.
- `python -m unittest discover -s ralphman/agent/tests -t .` — 23 OK.
- `python run_tests.py` — 12/12 test files passed.

Persisting usage (goal 47) and emitting usage events (goal 48) are
deliberately not wired here.
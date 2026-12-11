# Progress

## Goal 67: Carry usage through the log exporter into .ralph exports — DONE

- `ralphman/log_exporter.py` `_to_event`: `model_message` payloads now
  export `usage` on the `assistant` event via `payload.get("usage")`,
  matching `ralph/iteration.py`'s native shape (key always present,
  `None` when absent).
- `ralphman/tests/test_log_exporter.py`: added
  - `test_assistant_event_carries_usage_from_payload`
  - `test_missing_or_null_usage_exports_as_none`
  - `test_other_event_kinds_do_not_gain_usage`
  - extended `test_assistant_event_matches_ralph_shape` to include usage
    in the payload and the expected assistant dict.
- Verified: `python -m unittest ralphman.tests.test_log_exporter` (18
  tests OK) and full `python run_tests.py` → RESULT: PASS (66 python
  modules, 1431 tests, 0 failures; js: PASS).
# Progress

## Goal 66: Record token usage in the old ralph loop's JSONL logs — DONE

- `ralph/iteration.py`: the `assistant` event written after each model call
  now includes `"usage": message.get("usage")` (always present; `None` when
  the endpoint provides no usage). No other event shapes changed; the JSONL
  change is additive-only.
- `tests/test_usage_logging.py`: new tests patching `ralph.chat`:
  - fake chat returning usage → the `assistant` JSONL line carries it;
  - fake chat returning no usage → the line has `usage: None` and the rest
    of the event shape is unchanged.
- Verified: `python -m unittest tests.test_usage_logging` (2 passed) and the
  full suite `python run_tests.py` (66 passed, 15/15 files, RESULT: PASS).

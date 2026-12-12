# Progress — Goal 84 (chat classifier: log failures instead of printing to stderr)

## Done

- `ralphman/chat_classifier.py`: converted all three `print(..., file=sys.stderr)`
  sites to module-logger records (goal 77 discipline; control flow unchanged):
  1. Empty title from the model → `logger.warning("chat classifier %s: model
     returned an empty title", chat_id)`.
  2. Classification exception → `logger.error("chat classifier %s failed",
     chat_id, exc_info=True)` (full traceback now reaches the log).
  3. Could not release claim → `logger.debug("chat classifier %s: could not
     release claim", chat_id, exc_info=True)`.
- Removed the now-unused `import sys` (verified: only a `sys.path` comment
  remained, no live `sys.` usage). Updated module/function docstrings that
  mentioned stderr.
- Tests: added `ralphman/tests/test_chat_classifier_logging.py` with three
  handler-capture tests (goal 77 pattern):
  - failing `chat_fn` → one ERROR record with chat id + traceback, returns False;
  - empty-title reply → one WARNING record, returns False;
  - failing claim release → one DEBUG record with exc_info.
  The tests live in a new module because `test_chat_classifier.py` would
  otherwise exceed the 500-line guardrail (no tests deleted or weakened;
  the original file is untouched at 468 lines).

## Verification

- `python -m unittest ralphman.tests.test_chat_classifier_logging
  ralphman.tests.test_chat_classifier` → 15 tests OK.
- Full suite (`python run_tests.py`) → VERDICT: PASS, 1914 tests, 0 failures.
- No `print(..., file=sys.stderr)` remains in `chat_classifier.py`.

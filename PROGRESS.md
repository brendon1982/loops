# Progress

## Goal
Drop the summary echo from the compact tool's result (`tools/compact.py`).

## Status: COMPLETE

- `tools/compact.py`: success return is now
  `compacted N tool result(s) (~X characters saved)` — the
  `summary: {summary}` line is removed; error paths untouched.
- `tools/test_compact.py`: expectations updated — happy-path and
  dispatch tests assert the count + "saved" note and assert the
  summary text is NOT echoed.
- `ralphman/tests/test_chat_engine_compaction.py`: renamed
  `test_compact_tool_records_compaction_and_echoes_summary` to
  `..._without_echoing_summary`; assertions require the count and
  "saved" note and assert the summary text is absent (stored result
  and next turn's API view). File trimmed to 499 lines (removed a
  duplicated assertion and condensed comments) so the 500-line
  guardrail passes.

## Verification
- `python -m unittest tools.test_compact ralphman.tests.test_chat_engine_compaction`: 35 tests OK.
- `python -m unittest tests.test_file_size_guardrail`: OK.
- `python run_tests.py`: VERDICT PASS — 141 modules, 1865 tests, 0 failures; js 18 files, 0 failed.

Committed with message "Drop summary echo from compact tool result".
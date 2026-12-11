# Progress

## Goal C1: Rework `compact` to all-or-nothing — DONE

- `tools/compact.py`: removed `tool_call_ids`; only parameter is
  `summary` (required, capped at `MAX_SUMMARY_CHARS`). New description
  per the goal. Validation: summary present/within cap; the
  "nothing compactable" check lives in the engine callable (raises
  `ValueError`, surfaced as an `error:` result). Confirmation reports
  the count of stripped results from the recorded compaction.
- `ralphman/chat_engine.py::_make_compact_fn`: now `compact(summary)`.
  Collects all eligible ids (every stored tool message outside the most
  recent group; groups = maximal runs sharing one tool_call_id), skips
  already-compacted ids, refuses with `ValueError` when nothing is
  compactable, records via `record_compaction`, keeps the
  `stripped_chars` estimate. Also updated `COMPACT_TOOL_NOTE` wording
  (no more "tool_call_ids" mention).
- `tools/core.py`: dispatch branch unchanged in shape (still
  `compact(chat_id, compact_fn, arguments)`); metadata label simplified
  to `"compact"` (no ids); docstring updated.
- Tests: `tools/test_compact.py` rewritten (happy path with all
  eligible ids, nothing-compactable error, cap, missing summary, spec
  has no `tool_call_ids`, repeated-id group, already-compacted skip,
  dispatch + registry isolation). `ralphman/tests/test_chat_engine.py`:
  compact-call fixtures now pass only `summary`; the unknown-ids test
  replaced with a nothing-compactable refusal test.
- Verified: `python run_tests.py` → RESULT: PASS (js: PASS). One
  flaky `test_coordinator` failure on the first run; passes on rerun.
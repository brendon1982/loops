# Progress

## Goal: Enforce the file-size guardrail with a test — COMPLETE

- Added `tests/test_file_size_guardrail.py`:
  - Walks all Python files in the repo (excluding `__pycache__`, `.venv`,
    `node_modules`, vendored dirs) and fails if any file exceeds 500 lines
    unless it is in the allowlist. Failure message names the file, its line
    count, and points at AGENTS.md.
  - `ALLOWLIST` contains the 20 currently-oversized files (generated via
    `find . -name "*.py" ... | xargs wc -l`, filtered > 500 lines), with a
    comment that entries must be removed as split goals land and new
    entries are not allowed.
  - Extra test `test_allowlist_contains_no_stale_entries` ensures the
    allowlist only shrinks (entries must still exist and still be oversized).
- Verified: new test passes; a temporary 501-line dummy file made it fail
  (then deleted); full suite passes (89 modules / 1556 tests, JS 18 files,
  0 failures).
- Updated `AGENTS.md` "File size limit" section with a bullet noting the
  limit is enforced by `tests/test_file_size_guardrail.py` and the
  allowlist only shrinks.

# Progress

## Goal 42: `search_file` intent signature — COMPLETE

- `tools/intent.py`:
  - Added `search_file` branch to `intent_signature()` producing
    `search:<path>:<pattern>` (path omitted -> workspace-wide marker `*`;
    pattern verbatim).
  - `operation_key()` now routes `search_file` through `intent_signature`
    (no hash).
  - Module docstring updated.
- `tools/test_intent.py`:
  - New signature tests: exact format, same pattern/path collapse,
    different pattern/path distinct, workspace-wide marker.
  - `operation_key("search_file", ...)` equals the intent signature.
  - New `SearchFileLadderTests`: via `shared.duplicates.evaluate_call`,
    a repeated identical `search_file` call runs -> warns (2nd) -> blocks
    (3rd); different patterns never share a key.
- Verified: `python -m unittest tools.test_intent` (53 tests OK),
  `shared.tests.test_shared_helpers` + `tools.test_search_file` (28 OK).
- No changes to `core.py`, `chat_registry.py`, or prompts (Goal 41 scope).
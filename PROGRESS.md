# Progress — Goal 55: Per-language query sets for `code_find_node`

## Done

- **`tools/code/ts_queries.py`**: refactored `QUERIES` from a flat
  `{kind: query}` dict to a nested `{kind: {extension: query}}` dict
  with `.py` and `.js` entries per kind. Removed the interim
  `queries_for(spec)` / `JS_QUERIES` helpers; added
  `query_for(kind, extension)` returning `None` when unsupported.
  JS S-expressions verified against tree-sitter-javascript 0.25.0 by
  parsing `queries_sample.js` (bodies are `statement_block`; class
  heritage is `class_heritage` with a direct `identifier` child — no
  separate `extends_clause` node in this grammar version).
- **`tools/code_find_node.py`**: `_search_file` now looks up the query
  by `(kind, spec.extension)` and returns `([], False)` (silent skip,
  not counted as a syntax-error skip) when the kind has no query for
  that extension.
- **Tests** (`tests/test_code_tools_js.py`): added
  - `test_find_node_long_function_finds_py_and_js` (62-line JS
    function matches, 9-line decoy doesn't, Python still matches),
  - `test_find_node_todo_comment_finds_py_and_js` (`//` and `#`
    TODO/FIXME both found),
  - `test_find_node_kind_without_query_for_extension_is_skipped`
    (`query_for` returns None for unknown extension/kind; tool never
    errors on unsupported extensions).
- Full suite: **195 tests, all pass** (`python -m unittest discover -s tests`).
- All files under the 500-line limit; no allowlist entries added.

## Notes

- The "Skipped 1 file(s) with syntax errors" note in fixture-dir
  searches is expected: `broken.py` is an intentional broken fixture.
- Model-facing API unchanged: same tool name, kind names, parameters.

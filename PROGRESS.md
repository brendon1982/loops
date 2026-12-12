# Progress — Goal 54: JavaScript support in code tools

## Status: COMPLETE (all goal items done, full suite green)

## Done this iteration

1. **Fixed `_node_types_for` alias bug** in `tools/code_edit_node.py`:
   the "first non-method label wins" loop now skips both `"class"` and
   `"method"` labels, so the `function` alias maps to
   `function_declaration` for JS (verified by probe:
   `_node_types_for(js_spec)["function"] == ("function_declaration", False)`).
2. **Verified handle resolution** on `sample.js`: `function helper`,
   `method SchedulerService::run`, `class SchedulerService` all resolve
   via `code_edit_node._resolve`.
3. **Wrote `tests/test_code_tools_js.py`** (18 tests, all passing):
   - registry: `language_for_path("foo.js")` returns the JS spec;
     `.js` in `LANGUAGES`.
   - `code_outline` exact entries on `sample.js`.
   - `code_symbol_at`: method chain, standalone function, module-level.
   - `code_find_def` in a `.js` file; `helper` matches both `.py` and
     `.js` across the fixtures dir.
   - `code_find_node` (`class_inheriting`, `bare_except`) iterates both
     `queries_sample.js` and `queries_sample.py`.
   - `code_edit_node`: replace function/method/class in JS, unresolved
     handle lists JS handles, non-ASCII round-trip.
   - `code_wrap_node` gate: decorator transform works on a JS method;
     `try_except` on JS reaches the language-agnostic one-line guard
     (JS braces put the body on the signature line) and never hits the
     Python-only `ast.parse` gate; dry-run leaves the file untouched.
4. **Full test suite**: `python -m unittest discover -s tests` —
   192 tests, OK.
5. Verified `tree-sitter-javascript==0.25.0` in `requirements.txt` and
   imports cleanly; no file exceeds 500 lines.

## Notes for future goals

- `code_wrap_node`'s `try_except` transform is Python-shaped (emits
  `try:`/`except` keywords); goal 56 covers JS prompts/behavior.
- `iter_definitions` lives in `tools/code/defs.py`.

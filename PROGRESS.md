# Goal 59 — Language plugin protocol: COMPLETE

## What was done

1. **Created `tools/code/languages/` package**:
   - `base.py` — `LanguagePlugin` protocol class (plain class, not ABC;
     unimplemented methods raise clear `NotImplementedError`s).
   - `python.py` — `PythonPlugin` with all Python knowledge: extension,
     package, definition_types, kind_labels, `queries()` (the `.py`
     entries), `wrap_try_except` (moved from `code_wrap_node._wrap_try_except`),
     `supports_decorator() -> True`, `wrap_decorator` (moved from
     `_wrap_decorator`), `validate_transform` (tree-sitter + `ast.parse`).
     Exports `PLUGIN = PythonPlugin()`.
   - `javascript.py` — `JavaScriptPlugin` with all JS knowledge:
     `wrap_try_except` (moved from `_wrap_try_except_js`),
     `supports_decorator() -> False`, `wrap_decorator` raises a clear
     error, `validate_transform` (tree-sitter parse errors only).
     Exports `PLUGIN = JavaScriptPlugin()`.
   - `__init__.py` — explicit registry `PLUGINS` keyed by extension,
     plus `plugin_for_path`, `plugin_for_extension`,
     `supported_extensions`.

2. **`ts_languages.py` is now a thin compatibility layer**:
   `LanguageSpec` is a type alias for `LanguagePlugin`; `LANGUAGES`
   is the plugin registry; `language_for_path` / `spec_for_path` /
   `supported_extensions_text` delegate to the registry;
   `UnsupportedLanguageError` unchanged.

3. **`ts_queries.py` is now a thin compatibility layer**: `QUERIES`
   is built by collecting `plugin.queries()` from all plugins;
   `KINDS`, `TODO_MARKERS`, `query_for`, `valid_kinds_text` unchanged.

4. **Circular-import fix**: plugins import `parse_errors` /
   `parse_source` lazily inside `validate_transform` (ts_adapter →
   ts_languages → languages package would otherwise be circular).

5. **Tests**: added `tests/test_code_tools_languages.py` (22 tests)
   covering registration, lookup, queries parity with `QUERIES`,
   transform parity with `_wrap_try_except` / `_wrap_try_except_js` /
   `_wrap_decorator`, validation parity, and compatibility-layer
   behavior.

## Verification

- `python -m unittest tests.test_code_tools_languages` — 22 tests OK.
- Full suite (`python run_tests.py`): VERDICT PASS — 136 modules,
  1764 tests, 0 failures; js 18 files, 0 failed.
- All new files well under the 500-line limit; no allowlist changes.

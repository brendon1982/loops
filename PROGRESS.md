# Progress — Goal 60: Refactor tools to consume language plugins directly

## Status: COMPLETE

All work from GOAL.md is done and verified.

## What was done (this iteration finished the remaining items)

- Fixed the `tools/code_outline.py` docstring ("currently `.py` only"
  -> "the registered languages").
- Rewrote `tests/test_code_tools_languages.py`: dropped imports of the
  removed names (`LANGUAGES`, `LanguageSpec`, `QUERIES`,
  `_wrap_decorator`, `_wrap_try_except`, `_wrap_try_except_js`); now
  tests the plugin registry directly, the plugin transforms' output,
  and the thin re-export layer (`ts_languages` / `ts_queries`).
- `tests/test_code_tools_foundation.py` and `tests/test_code_tools_js.py`:
  switched `LANGUAGES` imports to `PLUGINS` from `tools.code.languages`.
- Added `tests/test_code_tools_plugins_e2e.py` (GOAL.md §10):
  - `code_outline` end-to-end on `.js` (and `.py`) fixtures.
  - `code_wrap_node` plugin dispatch: Python gets `try/except(Exception)`,
    JS gets `try/catch(e)`; decorator capability dispatch by plugin.
  - `code_find_node` queries come from `plugin.queries()` (py + js
    matches for `todo_comment` and `bare_except`).
- `tools/code/ts_adapter.py`: docstring references to `LanguageSpec`
  updated to `LanguagePlugin` (verified `_language_for_spec` /
  `_parser_for_path` work unchanged with plugins).
- `tools/code/defs.py`: verified unchanged (language-agnostic).

## Verification

- `python run_tests.py`: VERDICT PASS — python 137 modules, 1775
  tests, 0 failures; js 18 files, 0 failed.
- No file exceeds 500 lines (largest touched: code_find_node.py at 354).
- No lingering references to removed names in tools/ or tests/ (only
  historical docstring mentions in `tools/code/languages/*.py` and the
  unrelated `ds.LANGUAGES` in `tests/test_dup_lint.py`).

# Progress — Goal 11: Language plugin metadata

## Status: COMPLETE

## Done
- Added `name` attribute to `LanguagePlugin` protocol (`tools/code/languages/base.py`),
  documented in the module docstring's Attributes section.
- Set `self.name` in each plugin's `__init__`: Python → "Python",
  JavaScript → "JavaScript", Go → "Go".
- Added `supported_languages_text()` to `tools/code/languages/__init__.py`
  (dedup-preserving-order join of `plugin.name` over `PLUGINS.values()`),
  exported in `__all__`.
- Added `WorkspaceLanguageRegistry.supported_languages_text()` in
  `tools/code/languages/workspace.py` (ordering follows `supported_extensions()`,
  i.e. sorted extensions).
- Added `except_clause_description()` to the protocol and implemented in all
  three plugins, consistent with each plugin's `default_except_clause()` and
  `empty_except_clause_message()` wording. Documented in the base docstring's
  Methods section.
- New test file `tests/test_code_tools_plugin_metadata.py` (13 tests): names,
  `supported_languages_text()` (global + workspace subsets), and
  `except_clause_description()` content/default consistency.

## Verification
- `python run_tests.py`: PASS (166 modules, 2077 tests, 0 failures).
- `python -c "from tools.code.languages import supported_languages_text; print(supported_languages_text())"`
  prints `Python, JavaScript, Go`.

## Notes
- One mid-iteration mistake: an edit to `__init__.py` accidentally replaced
  `supported_extensions()` instead of adding after it; caught by the import
  check and restored.
- Workspace `supported_languages_text()` returns names in sorted-extension
  order (e.g. "Go, JavaScript, Python") — matches the documented "same
  ordering as supported_extensions()" contract.

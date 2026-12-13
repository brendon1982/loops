# Progress

## Done

- Added `tools/code/descriptions.py`: pure-data description fragments
  composed from the `PLUGINS` registry (`supported_languages_text`,
  `try_except_idiom_text`, `except_clause_text`, `decorator_support_text`).
- Rewrote the six code tool descriptions:
  - `code_outline`: dynamic language list, capability framing, no
    cross-tool references.
  - `code_symbol_at`: verified language-neutral (no "Python"), unchanged.
  - `code_find_def`: dynamic language list; docstring updated to
    "source files (the registered languages)".
  - `code_find_node`: dynamic language list + "Kinds not supported by a
    file's language are silently skipped"; docstring updated.
  - `code_edit_node`: verified language-neutral, unchanged.
  - `code_wrap_node`: fully dynamic — idioms from `try_except_label()`,
    per-language `except_clause` sentences from
    `except_clause_description()`, decorator support from
    `supports_decorator()`. Also made the `except_clause` parameter
    description language-neutral.
- Added `tests/test_code_tools_descriptions.py` (11 tests): every
  registered language appears in the relevant descriptions, no
  language-restrictive "Python files" phrasing, wrap_node mentions all
  three idioms, symbol_at/edit_node descriptions contain no "Python".
- Fixed an accidental import drop in `code_find_node.py`
  (`qualified_name`) caught by the suite.

## Verification

- `python run_tests.py`: PASS (167 modules, 2088 tests, 0 failures).
- Printed all six TOOL_SPEC descriptions; they read well and list
  Python, JavaScript, Go dynamically.
- No description references other tools by name.

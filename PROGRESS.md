# Progress: Goal 56 — JavaScript support for code_wrap_node

## Completed (final iteration)

- **Fixed the JS try/catch splice bug** in `tools/code_wrap_node.py`
  `_wrap_try_except_js`:
  - Splice now starts at the first statement's start (after the `{` on
    the signature line), so the signature line stays intact in the prefix.
  - Replaced region ends at the last statement's end (plus its newline);
    the block's closing `}` is left in the suffix and reproduced as the
    catch block's `}`.
  - Indentation: `try {` sits one level in from the block's own
    indentation (the closing `}`'s column), body one more level in.
  - Verified: wrapping `unprotected` and `Service::handle` in
    `wrap_sample.js` produces valid `try { ... } catch (e) { ... }` with
    no Tree-sitter errors.
- **Added JS transform tests** (`WrapNodeJsTransformTests` in
  `tests/test_code_tools_js.py`) using `wrap_sample.js`:
  - `test_js_try_except_default` — `try { ... } catch (e) { throw e; }`.
  - `test_js_try_except_custom_clause` — `except_clause="Error"` →
    `catch (Error)`.
  - `test_js_method_try_except` — wraps `Service::handle`.
  - `test_js_decorator_rejected` — clear error, file untouched.
  - All assert the transformed source parses cleanly (no Tree-sitter errors).
- **Updated prompt files** (`shared/prompts.py` and
  `ralphman/settings/defaults.py`, kept in sync):
  - "list the functions/classes in a Python or JavaScript file".
  - Tree-sitter guidance now says the code tools support Python and
    JavaScript; fallback wording changed to "other file types".
- `settings.json` untouched, per the goal's note.

## Verification

- `python -m unittest tests.test_code_tools_wrap_node tests.test_code_tools_js`
  → 41 tests OK (Python wrap tests unchanged and passing).
- Full suite: `python -m unittest discover -s tests` → **199 tests OK**.
- File sizes: `tools/code_wrap_node.py` 498 lines (< 500 limit); no
  allowlist entries added.

## Status

Goal fully achieved and verified. Ready to commit.
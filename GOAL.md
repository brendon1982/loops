# Goal 60: Refactor tools to consume language plugins directly

Goal 59 extracted the `LanguagePlugin` protocol and moved language
knowledge into plugin modules, with `ts_languages.py` and
`ts_queries.py` kept as thin compatibility layers. This goal refactors
the six code tools to consume plugins directly, removing the
compatibility layers and the hardcoded `spec.extension == ".js"`
checks.

## What to do

### 1. Update `tools/code/ts_languages.py`

Remove the compatibility layer. Replace it with re-exports from the
plugin registry:

```python
from tools.code.languages import (
    PLUGINS,
    plugin_for_path,
    plugin_for_extension,
    supported_extensions,
)
from tools.code.languages.base import LanguagePlugin

# Keep UnsupportedLanguageError for backward compat
class UnsupportedLanguageError(Exception):
    ...

def language_for_path(path) -> LanguagePlugin:
    """Return the plugin for a file path. Raises if unregistered."""
    plugin = plugin_for_path(path)
    if plugin is None:
        raise UnsupportedLanguageError(...)
    return plugin

def spec_for_path(path):
    """Return the plugin for a file path, or None."""
    return plugin_for_path(path)

def supported_extensions_text() -> str:
    return ", ".join(sorted(supported_extensions()))
```

The `LanguageSpec` dataclass is removed — `LanguagePlugin` replaces
it. All tools that import `LanguageSpec` must be updated to import
`LanguagePlugin` instead.

### 2. Update `tools/code/ts_queries.py`

Remove the compatibility layer. Replace with:

```python
from tools.code.languages import PLUGINS

KINDS = ("long_function", "bare_except", "class_inheriting", "todo_comment")
TODO_MARKERS = ("TODO", "FIXME")

def query_for(kind: str, extension: str):
    """Return the query string for (kind, extension), or None."""
    plugin = PLUGINS.get(extension)
    if plugin is None:
        return None
    return plugin.queries().get(kind)

def valid_kinds_text() -> str:
    return ", ".join(KINDS)
```

The `QUERIES` dict is removed — queries live in the plugins now.

### 3. Update `tools/code_wrap_node.py`

This is the biggest change. Remove all `spec.extension == ".js"`
checks and the separate `_wrap_try_except_js` / `_wrap_decorator`
functions. Replace with plugin method calls:

- Instead of `if spec.extension == ".js": new_source = _wrap_try_except_js(...)`
  → `new_source = plugin.wrap_try_except(source, node, param)`
- Instead of `if spec.extension == ".js": return error("decorators not supported")`
  → `if not plugin.supports_decorator(): return error(...)`
- Instead of `if target.suffix.lower() == ".py": ast.parse(...)`
  → `errors = plugin.validate_transform(new_source)`

The tool gets the plugin from `language_for_path(target)` (which now
returns a `LanguagePlugin`). Remove the `_wrap_try_except`,
`_wrap_try_except_js`, and `_wrap_decorator` private functions —
their logic now lives in the plugins.

### 4. Update `tools/code_find_node.py`

- Replace `query_for(kind, spec.extension)` with
  `plugin.queries().get(kind)` (or keep `query_for` if the
  compatibility function is still useful — your call).
- The `_iter_source_files` function should use
  `supported_extensions()` from the plugin registry instead of
  `LANGUAGES.keys()`.
- Remove any direct imports of `LANGUAGES` — use the plugin registry.

### 5. Update `tools/code_find_def.py`

- Same pattern as find_node: use `supported_extensions()` from the
  plugin registry instead of `LANGUAGES.keys()`.
- Remove any direct imports of `LANGUAGES`.

### 6. Update `tools/code_outline.py` and `tools/code_symbol_at.py`

- These already use `spec.definition_types` and `spec.kind_labels`
  which are now plugin attributes. The attribute names are the same,
  so minimal changes needed — just update imports from `LanguageSpec`
  to `LanguagePlugin` if they import it directly.
- Update docstrings that say "currently `.py` only" to say
  "Python and JavaScript" (or better: "the registered languages").

### 7. Update `tools/code_edit_node.py`

- Same pattern: update imports, remove any `LanguageSpec` references.
- The `_node_types_for(spec)` function should work with
  `LanguagePlugin` since it reads `spec.definition_types` and
  `spec.kind_labels` which are now plugin attributes.

### 8. Update `tools/code/defs.py`

- This module has shared helpers (`definition_name`, `qualified_name`,
  `iter_definitions`) that take `definition_types` as a parameter.
  These are language-agnostic and should work unchanged. Verify.

### 9. Update `tools/code/ts_adapter.py`

- The adapter's `_language_for_spec(spec)` function imports the
  language package by `spec.package`. Since `LanguagePlugin` has the
  same `package` attribute, this should work unchanged. Verify.
- The `_parser_for_path(path)` function calls `language_for_path(path)`
  which now returns a `LanguagePlugin`. Verify the adapter still works.

### 10. Tests

- All existing tests must pass unchanged (this is a refactor).
- Add a test that verifies the tools work end-to-end with plugins
  (e.g. `code_outline` on a `.js` file returns the expected entries).
- Add a test that verifies `code_wrap_node` dispatches to the correct
  plugin method (Python gets `try/except`, JS gets `try/catch`).
- Add a test that verifies `code_find_node` gets queries from plugins.

## Constraints

- This is a pure refactor: no behavior changes. All existing tests
  must pass unchanged.
- The model-facing API does not change (same tool names, same
  parameters, same output formats).
- Do not add entries to the file-size allowlist.
- No new Python file may exceed 500 lines (AGENTS.md).
- Run the full test suite before completing.
- Commit only when the goal is fully achieved and verified.
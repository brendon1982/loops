# Goal 59: Language plugin protocol — extract the base interface

The code tools currently hardcode language-specific knowledge in
three places: `tools/code/ts_languages.py` (registry + definition
types), `tools/code/ts_queries.py` (per-language S-expression
queries), and `tools/code_wrap_node.py` (per-language transform
logic with `spec.extension == ".js"` checks). This goal extracts a
`LanguagePlugin` protocol that all language knowledge hangs off,
without changing any behavior.

## What to do

### 1. Create `tools/code/languages/` package

Create the package directory with:

- `tools/code/languages/__init__.py` — the plugin registry (see step 4)
- `tools/code/languages/base.py` — the `LanguagePlugin` protocol/ABC

### 2. Define the `LanguagePlugin` protocol in `base.py`

```python
class LanguagePlugin:
    """Everything the code tools need to know about one language."""

    extension: str              # ".py", ".js", etc.
    package: str                # "tree_sitter_python", etc.
    language_fn: str            # "language"
    definition_types: tuple     # node types that count as definitions
    kind_labels: tuple          # (node_type, friendly_label) pairs

    def queries(self) -> dict:
        """Return {kind: s_expression} for the curated query kinds.
        
        Kinds with no entry for this language are omitted (the caller
        skips the file silently for that kind).
        """
        ...

    def wrap_try_except(self, source: bytes, node, param: str) -> bytes:
        """Wrap a function body in the language's error-handling idiom.
        
        For Python: try/except. For JS: try/catch. For languages
        without try/catch (e.g. Rust): raise NotImplementedError with
        a clear message.
        """
        ...

    def supports_decorator(self) -> bool:
        """Whether this language has decorators/attributes."""
        ...

    def wrap_decorator(self, source: bytes, node, decorator: str) -> bytes:
        """Add a decorator/attribute above the definition.
        
        Only called when supports_decorator() returns True.
        """
        ...

    def validate_transform(self, source: bytes) -> list[tuple[int, str]]:
        """Post-transform validation. Returns list of (line, message).
        
        For Python: also run ast.parse (catches indentation errors
        Tree-sitter misses). For JS: Tree-sitter parse errors only.
        For other languages: Tree-sitter parse errors only.
        """
        ...
```

Use a plain class (not ABC) so plugins are simple data + methods.
The protocol is documented but not enforced at runtime — a plugin
that doesn't implement a method gets a clear error when the tool
calls it.

### 3. Create `tools/code/languages/python.py`

Move ALL Python-specific knowledge into this plugin:

- `extension = ".py"`
- `package = "tree_sitter_python"`
- `language_fn = "language"`
- `definition_types` — the current tuple from `ts_languages.py`
- `kind_labels` — the current tuple from `ts_languages.py`
- `queries()` — the `.py` entries from `ts_queries.py`'s `QUERIES` dict
- `wrap_try_except()` — move the logic from `code_wrap_node.py`'s
  `_wrap_try_except` function (the Python branch)
- `supports_decorator()` → `True`
- `wrap_decorator()` — move the logic from `code_wrap_node.py`'s
  `_wrap_decorator` function
- `validate_transform()` — the `ast.parse` validation currently gated
  on `.py` in `code_wrap_node.py`

Export a module-level `PLUGIN = PythonPlugin()` instance.

### 4. Create `tools/code/languages/javascript.py`

Move ALL JavaScript-specific knowledge into this plugin:

- `extension = ".js"`
- `package = "tree_sitter_javascript"`
- `language_fn = "language"`
- `definition_types` — the current tuple from `ts_languages.py`
- `kind_labels` — the current tuple from `ts_languages.py`
- `queries()` — the `.js` entries from `ts_queries.py`'s `QUERIES` dict
- `wrap_try_except()` — move the logic from `code_wrap_node.py`'s
  `_wrap_try_except_js` function
- `supports_decorator()` → `False`
- `wrap_decorator()` — not needed (supports_decorator is False), but
  implement it to raise a clear error if called
- `validate_transform()` — Tree-sitter parse errors only (no stdlib
  AST validation for JS)

Export a module-level `PLUGIN = JavaScriptPlugin()` instance.

### 5. Create the registry in `__init__.py`

```python
from tools.code.languages.base import LanguagePlugin
from tools.code.languages.python import PLUGIN as PYTHON
from tools.code.languages.javascript import PLUGIN as JAVASCRIPT

PLUGINS: dict[str, LanguagePlugin] = {
    p.extension: p for p in (PYTHON, JAVASCRIPT)
}

def plugin_for_path(path) -> LanguagePlugin | None:
    """Return the plugin for a file path, or None if unregistered."""
    ...

def plugin_for_extension(ext: str) -> LanguagePlugin | None:
    """Return the plugin for a file extension, or None."""
    ...

def supported_extensions() -> list[str]:
    """Return sorted list of registered extensions."""
    ...
```

Use an explicit list (not auto-discovery) — it's more predictable
for a loop-built codebase and avoids import-time side effects.

### 6. Update `ts_languages.py` to delegate to the plugin registry

Keep `ts_languages.py` as a **thin compatibility layer** that
delegates to the plugin registry. This avoids breaking all the
existing imports in one giant goal:

- `LanguageSpec` becomes a type alias or wrapper around `LanguagePlugin`
- `LANGUAGES` dict is built from `PLUGINS`
- `language_for_path()` delegates to `plugin_for_path()`
- `spec_for_path()` delegates to `plugin_for_path()`
- `supported_extensions_text()` delegates to `supported_extensions()`
- `UnsupportedLanguageError` stays as-is

This means existing tool code (`code_outline.py`, `code_find_def.py`,
etc.) continues to work without changes in this goal. The tools will
be updated to consume plugins directly in goal 60.

### 7. Update `ts_queries.py` to delegate to plugins

Keep `ts_queries.py` as a thin compatibility layer:

- `KINDS` stays as-is (the canonical kind names)
- `QUERIES` is built by collecting `plugin.queries()` from all plugins
- `query_for(kind, extension)` delegates to the plugin's `queries()`
- `valid_kinds_text()` stays as-is
- `TODO_MARKERS` stays as-is (it's language-agnostic)

### 8. Tests

- Test that `PythonPlugin` and `JavaScriptPlugin` are registered.
- Test that `plugin_for_path("foo.py")` returns the Python plugin.
- Test that `plugin_for_path("foo.js")` returns the JS plugin.
- Test that `plugin_for_path("foo.rs")` returns None.
- Test that `plugin.queries()` returns the correct queries for each
  language (compare against the current `QUERIES` dict).
- Test that `plugin.wrap_try_except` produces the same output as the
  current `_wrap_try_except` / `_wrap_try_except_js` functions.
- Test that `plugin.validate_transform` produces the same results as
  the current validation logic.
- Test that the compatibility layer (`ts_languages.py`, `ts_queries.py`)
  produces the same results as before (all existing tests pass).

## Constraints

- This is a pure refactor: no behavior changes. All existing tests
  must pass unchanged.
- The compatibility layer (`ts_languages.py`, `ts_queries.py`) must
  keep working so existing tool code doesn't break.
- Do not add entries to the file-size allowlist.
- No new Python file may exceed 500 lines (AGENTS.md).
- Run the full test suite before completing.
- Commit only when the goal is fully achieved and verified.
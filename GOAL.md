# Goal 11 — Language plugin metadata: `name` and description helpers

## Problem

The Tree-sitter code tools (`tools/code_*.py`) hardcode "Python" in their
tool descriptions even though the plugin registry (`tools/code/languages/`)
supports Python, JavaScript, and Go. Later goals will inject the supported
language list into the tool descriptions dynamically, but the plugins
currently lack the metadata needed to do that:

1. **No `name` attribute.** `LanguagePlugin` has `extension`, `package`,
   `language_fn`, `definition_types`, `kind_labels` — but no human-readable
   language name. There is no way to render "Python, JavaScript, Go" from
   the registry.
2. **No per-language prose for `except_clause`.** `code_wrap_node`'s
   description must explain that `except_clause` means different things per
   language (Python: exception type; JS: catch parameter name; Go: recovered
   value name). The plugins return default *values* and error messages but
   no human-readable description of what the parameter means.

## What to do

### 1. Add a `name` attribute to `LanguagePlugin`

In `tools/code/languages/base.py`, add a `name: str` class attribute to the
`LanguagePlugin` protocol (document it in the module docstring's Attributes
section, same style as `extension`/`package`).

Set it in each plugin's `__init__`:
- `tools/code/languages/python.py` → `self.name = "Python"`
- `tools/code/languages/javascript.py` → `self.name = "JavaScript"`
- `tools/code/languages/go.py` → `self.name = "Go"`

### 2. Add `supported_languages_text()` helpers

In `tools/code/languages/__init__.py`, add a module-level function:

```python
def supported_languages_text() -> str:
    """Return the comma-joined display names of all registered languages.

    Example: "Python, JavaScript, Go" (order follows the PLUGINS dict
    insertion order, which is the explicit list in this module).
    """
```

It should iterate `PLUGINS.values()`, collect `plugin.name`, deduplicate
while preserving order, and join with `", "`.

Also add a method on `WorkspaceLanguageRegistry` in
`tools/code/languages/workspace.py`:

```python
def supported_languages_text(self) -> str:
    """Return the comma-joined display names for this workspace's
    registered extensions (same ordering as supported_extensions())."""
```

This mirrors the existing `supported_extensions_text()` pattern.

### 3. Add `except_clause_description()` to the plugin protocol

In `tools/code/languages/base.py`, add a method to `LanguagePlugin`:

```python
def except_clause_description(self) -> str:
    """Return one sentence describing what 'except_clause' means for
    this language, for use in tool descriptions.

    Python: "an exception type, e.g. 'ValueError' (default 'Exception')"
    JavaScript: "the catch parameter name, e.g. 'e' (default 'e')"
    Go: "the recovered value's name, e.g. 'r' (default 'r')"
    """
```

Implement it in each plugin with a concise, accurate sentence. Check the
existing `default_except_clause()` and `empty_except_clause_message()`
implementations in each plugin for the exact default values and wording
conventions, and keep the new method consistent with them.

Document the new method in the module docstring's Methods section.

### 4. Tests

Add tests (in the existing code-tools test files or a new
`tests/test_code_tools_plugin_metadata.py`):

- Each plugin's `name` is the expected string.
- `supported_languages_text()` returns "Python, JavaScript, Go" (or the
  actual order from PLUGINS).
- `WorkspaceLanguageRegistry.supported_languages_text()` returns the right
  subset when the workspace restricts extensions.
- Each plugin's `except_clause_description()` is a non-empty string
  mentioning the language's idiom.

## Constraints

- Pure addition: no existing behavior changes. All existing tests must
  pass unchanged.
- Follow AGENTS.md: no goal/file numbers in comments, no new file over
  500 lines, run the full test suite before completing.
- Do NOT modify any tool descriptions yet — that is a later goal. This
  goal only adds the metadata the later goal will consume.

## Verification

- `python run_tests.py` (full suite) passes.
- `python -c "from tools.code.languages import supported_languages_text; print(supported_languages_text())"`
  prints the three language names.
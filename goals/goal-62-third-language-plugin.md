# Goal 62: Add a third language plugin (proof of pluggability)

With the plugin architecture in place (goals 59–61), this goal adds
a third language to prove the architecture works and to validate the
plugin interface. The choice of language is up to you, but the
candidates are:

- **TypeScript** (`.ts`) — natural extension of JS support, shares
  many concepts
- **Rust** (`.rs`) — very different syntax, good stress test
- **Go** (`.go`) — simple grammar, different paradigm
- **HTML** (`.html`) — markup language, tests non-code structures

Pick ONE language and implement it as a plugin. The goal is to prove
the architecture, not to cover every language.

## What to do

### 1. Choose and research the language

- Find the Tree-sitter grammar package (e.g. `tree-sitter-typescript`,
  `tree-sitter-rust`, `tree-sitter-go`, `tree-sitter-html`).
- Check it's available on PyPI and compatible with the pinned
  `tree-sitter==0.27.0`.
- Parse sample code to discover the node types for definitions,
  functions, classes, comments, error handling, and inheritance.

### 2. Add the package to requirements

Add the language package to `requirements.txt` with a pinned version.

### 3. Create the plugin module

Create `tools/code/languages/<language>.py` implementing the
`LanguagePlugin` protocol:

- `extension`, `package`, `language_fn`
- `definition_types` — the node types that count as definitions
- `kind_labels` — friendly labels for outline/symbol_at output
- `queries()` — S-expression queries for all 4 curated kinds
  (or as many as the language supports — e.g. HTML has no functions,
  so `long_function` and `class_inheriting` would be omitted)
- `wrap_try_except()` — the language's error-handling idiom, or
  raise `NotImplementedError` with a clear message if the language
  has no try/catch equivalent
- `supports_decorator()` — whether the language has decorators/attributes
- `wrap_decorator()` — if supported, the transform logic
- `validate_transform()` — post-transform validation

### 4. Register the plugin

Add the plugin to the registry in `tools/code/languages/__init__.py`:

```python
from tools.code.languages.<language> import PLUGIN as <LANGUAGE>

PLUGINS: dict[str, LanguagePlugin] = {
    p.extension: p for p in (PYTHON, JAVASCRIPT, <LANGUAGE>)
}
```

### 5. Add fixture files

Create `tests/fixtures/code_tools/sample.<ext>` with a structure
that exercises the plugin:

- At least one class/struct/type definition
- At least one function/method
- At least one comment with TODO/FIXME
- At least one inheritance/extends relationship (if applicable)
- At least one error-handling construct (if applicable)
- Non-ASCII content (to test encoding handling)

### 6. Add tests

- Test that the plugin is registered and `plugin_for_path` returns it.
- Test that `code_outline` works on the fixture file.
- Test that `code_symbol_at` works on the fixture file.
- Test that `code_find_def` finds symbols in the fixture file.
- Test that `code_find_node` works with the fixture file (for each
  supported query kind).
- Test that `code_edit_node` can resolve a handle in the fixture file.
- Test that `code_wrap_node` works (or returns a clear error if the
  language doesn't support the transform).
- Test that workspace-wide searches include the new language.

### 7. Update prompt guidance

Update `shared/prompts.py` and `ralphman/settings/defaults.py` to
mention the new language in the code tools guidance. Keep the two
prompts in sync.

**Note**: Do NOT modify `settings.json` — only update the code
defaults. The user can update their settings through the UI.

## Constraints

- This goal depends on goals 59, 60, and 61 being complete.
- The plugin must implement the full `LanguagePlugin` protocol. If
  the language doesn't support a feature (e.g. no decorators), the
  plugin should return clear errors, not crash.
- Do not add entries to the file-size allowlist.
- No new Python file may exceed 500 lines (AGENTS.md).
- Run the full test suite before completing.
- Commit only when the goal is fully achieved and verified.
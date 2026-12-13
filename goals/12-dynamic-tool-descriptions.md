# Goal 12 — Dynamic tool descriptions from the language registry

## Problem

The Tree-sitter code tools hardcode "Python" in their descriptions even
though the plugin registry supports Python, JavaScript, and Go. Goal 11
added the metadata needed to fix this (`LanguagePlugin.name`,
`supported_languages_text()`, `except_clause_description()`). This goal
consumes that metadata to make the tool descriptions language-accurate.

## What to do

### 1. Rewrite the six code tool descriptions

Each description must:
- List the supported languages dynamically (from the registry), not
  hardcoded "Python".
- Describe what the tool is good at (capability framing).
- NOT reference other tools by name (no "prefer over search_file", no
  "use instead of read_file" — those are registry-dependent and may not
  exist in a given registry). Describing the tool's own behavior is fine
  ("returns a compact structural map", "validated by parsing; a broken
  file is never written").

The descriptions are built at import time from `PLUGINS` (the explicit
registry list in `tools/code/languages/__init__.py`). This is acceptable:
the description text is fixed at process start; workspace-level language
restrictions are handled by runtime error messages, not descriptions.

#### `code_outline` (tools/code_outline.py)

Current: "Return a compact structural map of a Python file: ..."

New framing: "Return a compact structural map of a source file
(Python, JavaScript, or Go — languages are auto-detected from the
extension): every class, function, and method with its qualified name,
kind, and 1-based inclusive line range, one definition per line (e.g.
'class SchedulerService (8-17)'). Files with syntax errors return a
partial outline plus a warning."

Use `supported_languages_text()` to inject the language list so it stays
in sync with the registry.

#### `code_symbol_at` (tools/code_symbol_at.py)

Current: "...Language is auto-detected from the extension." (already
language-neutral, but the module docstring says "currently Python,
JavaScript, and Go"). Keep the description mostly as-is but ensure it
does not say "Python" anywhere. The description is already good; just
verify and adjust if needed.

#### `code_find_def` (tools/code_find_def.py)

Current: "Find where a symbol is defined: search Python files for ..."

New framing: "Find where a symbol is defined: search source files
(Python, JavaScript, Go) for classes, functions, and methods whose name
matches exactly (no fuzzy or substring matching). Returns one line per
match: 'qualified_name  path:start-end' (1-based inclusive lines),
sorted by path then line. Optionally restrict the search to one file or
directory via 'path'; omit it to search the whole workspace."

Inject the language list from the registry.

#### `code_find_node` (tools/code_find_node.py)

Current: "Search Python files for code by shape (structural search) ..."

New framing: "Search source files (Python, JavaScript, Go) for code by
shape (structural search) using curated queries. Kinds: 'long_function'
(...), 'bare_except' (...), 'class_inheriting' (...), 'todo_comment'
(...). Returns one line per match: 'kind qualified_name path:start-end
detail', sorted by path then line. Optionally restrict the search to one
file or directory via 'path'; omit it to search the whole workspace."

Note: the curated kinds are language-aware per plugin (the queries dict
omits kinds a language doesn't support). The description should mention
this: "Kinds not supported by a file's language are silently skipped."

Inject the language list from the registry.

#### `code_edit_node` (tools/code_edit_node.py)

Current description is already language-neutral. Verify it does not say
"Python" anywhere. If it does, fix it. The description is about the
handle-based edit mechanism, not language-specific.

#### `code_wrap_node` (tools/code_wrap_node.py)

Current: "...'try_except' (wrap the body in try/except for Python or
try/catch for JavaScript; optional 'except_clause', default 'Exception'
for Python or 'e' for JavaScript, handler body is 'raise' for Python or
'throw e;' for JavaScript) or 'decorator' (Python-only; ...)"

This is the most language-specific description. Rewrite it to compose
from the plugins:

- For `try_except`: mention that the idiom depends on the file's language
  (try/except, try/catch, defer/recover). Use each plugin's
  `try_except_label()` to build the list dynamically.
- For `except_clause`: compose one clause per language from
  `except_clause_description()` (added in Goal 11).
- For `decorator`: state which languages support it (from
  `supports_decorator()`), dynamically.

Example framing:
"Apply a structural transform to a function or method identified by its
handle, not by exact text matching. 'qualified_name' is the '::'-joined
chain, e.g. 'SchedulerService::run'. 'transform' is 'try_except' (wrap
the body in the language's error-handling idiom: try/except for Python,
try/catch for JavaScript, defer/recover for Go) or 'decorator' (add a
decorator line above the definition; supported for Python only). The
'except_clause' parameter: an exception type for Python (default
'Exception'), the catch parameter name for JavaScript (default 'e'), or
the recovered value's name for Go (default 'r'). The handler body is
the language's re-raise idiom. The result is validated by parsing; a
broken file is never written. Set 'dry_run' to preview without writing."

Build this dynamically from the plugins where practical. If full dynamic
composition makes the description unreadable, a hybrid approach is fine:
dynamic language list + static prose for the rest, as long as no
language is hardcoded incorrectly.

### 2. Update module docstrings

The module docstrings in `code_find_def.py` and `code_find_node.py` say
"Searches the workspace's Python files" — update to reflect multi-language
support.

### 3. Tests

- Update any tests that assert on description text (search for
  "Python" in test assertions about descriptions).
- Add a test that each code tool's description does NOT contain the
  hardcoded word "Python" in a language-restrictive way (i.e., the
  description mentions all registered languages, not just Python).
- Add a test that `code_wrap_node`'s description mentions all three
  language idioms.

## Constraints

- The descriptions are built at import time. Do not add runtime
  dependencies that could fail at import (the PLUGINS registry is a
  plain dict, no I/O).
- Do NOT change any tool behavior — only description text and docstrings.
- Follow AGENTS.md: no goal/file numbers in comments, full test suite
  before completing.
- Keep descriptions concise. The model reads them on every call; bloat
  costs context.

## Verification

- `python run_tests.py` (full suite) passes.
- Grep the six tool files for hardcoded "Python" in description strings
  (excluding docstrings that legitimately discuss Python-specific
  behavior like `ast.parse` validation).
- Print each TOOL_SPEC description and verify it reads well.
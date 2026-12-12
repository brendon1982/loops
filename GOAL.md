# Goal: Code-tools foundation — Tree-sitter dependency, parser cache, language registry

Build the shared foundation that all `code_*` Tree-sitter tools will sit
on. This goal adds new modules only; it changes no existing behavior.

## Context

The project is introducing Tree-sitter-based code tools (`code_outline`,
`code_find_def`, `code_find_node`, `code_symbol_at`, `code_edit_node`,
`code_wrap_node`). This goal builds the foundation
they share. Later goals build each tool on top of it.

Target environment: Python 3.15 on Windows. The project is currently
dependency-free; Tree-sitter will be its first runtime dependency.

## Steps

1. Add the dependency declaration:
   - Create `requirements.txt` at the repo root pinning exact versions:
     - `tree-sitter==0.27.0`
     - `tree-sitter-python==0.25.0`
   - Install into system Python: `pip install -r requirements.txt`.
     Verify both import cleanly
     (`python -c "import tree_sitter, tree_sitter_python"`). If the
     install fails, write the blocker to PROGRESS.md and output
     `<promise>BLOCKED</promise>`.
   - Update `README.md` with a short "Dependencies" section noting
     that `pip install -r requirements.txt` must be run before first
     use, and listing what the dependencies are for.
   - Add a dependency check to the launch scripts (`ralph.cmd` and
     `ralph.sh`): before launching Python, verify that `tree_sitter`
     can be imported. If not, print a helpful message (e.g. "Tree-sitter
     is required. Run: pip install -r requirements.txt") and exit with
     a non-zero code. Keep the check minimal — one line in each script,
     not a full dependency manager.

2. Create a `tools/code/` package with these modules (each under 500
   lines):
   - `tools/code/__init__.py` — re-exports the public API.
   - `tools/code/ts_adapter.py` — the ONLY module that imports
     `tree_sitter` directly. Thin wrapper exposing:
     - `parse_file(path) -> Tree` (reads bytes as UTF-8, parses)
     - `parse_source(source: bytes, language) -> Tree`
     - `query_nodes(tree, query_string) -> list of matches`
       (uses `QueryCursor`; note: in tree-sitter 0.27 `Query` has no
       `.matches()`/`.exec()` — go through `QueryCursor(q).matches(node)`)
     - `node_text(node) -> str`, `node_range(node) -> (start_line,
       end_line)` (1-based, inclusive), `node_kind(node) -> str`
   - `tools/code/ts_cache.py` — parser/tree cache keyed by path.
     Invalidate when the file's mtime or size changes. Provide
     `get_tree(path)` and `invalidate(path)`.
   - `tools/code/ts_languages.py` — language registry mapping file
     extensions to (language package, definition-node-type list).
     v1 covers `.py` only; structure it so adding `.js`, `.html`,
     `.css` later is a one-line dict entry. Include a
     `language_for_path(path)` helper that raises a clear error for
     unsupported extensions.

3. Define the node handle scheme (document it in the package
   docstring): a handle is `(path, node_type, qualified_name)` where
   qualified_name is the `::`-joined chain of enclosing definition
   names, e.g. `SchedulerService::run`. Provide
   `resolve_handle(path, node_type, qualified_name) -> Node` in
   `ts_adapter.py` (or a small `ts_handles.py` if cleaner). Rules:
   - Resolve against a freshly-read file at call time; never cache
     ranges across calls.
   - If the handle does not resolve, raise/return an error that lists
     the handles that DO exist in the file (so the caller can
     self-correct).
   - If two nodes share a handle (duplicate names in one scope),
     reject with an explicit ambiguity error. Never guess.

4. Error-tolerance requirement: if a parsed tree contains ERROR nodes,
   expose a helper `parse_errors(tree) -> list of (line, message)` so
   tools can report "this file has syntax errors near line N" instead
   of returning results from a broken parse.

5. Write tests (`tests/test_code_tools_foundation.py`):
   - Commit fixture files under `tests/fixtures/code_tools/`:
     - `sample.py` — a small file with a class (two methods, one
       private), a standalone function, a decorator, and a non-ASCII
       string literal.
     - `broken.py` — a file with a deliberate syntax error.
   - Tests: parse works; cache invalidates on write; language
     registry resolves `.py` and rejects unknown extensions; handle
     resolution works for the fixture; duplicate handle is rejected;
     broken file reports parse errors with line numbers; non-ASCII
     content round-trips correctly (byte offsets vs. characters).

6. Run the narrowest tests first, then the full suite
   (`run_tests.py`). All must pass.

7. Update `PROGRESS.md`, commit with a concise message, and output
   `<promise>COMPLETE</promise>`.

## Constraints

- Additive only: do not modify any existing tool, registry entry, or
  shared utility. All existing tests must pass unchanged.
- Do not add entries to the file-size allowlist in
  `tests/test_file_size_guardrail.py`. Every new file must be under
  500 lines.
- All `tree_sitter` imports must live in `ts_adapter.py` only.
- All file I/O in the new modules uses explicit UTF-8.
- Tree-sitter is a hard requirement: if it cannot be imported, the
  foundation fails loudly with a clear message (do not degrade
  silently).
- Python on Windows only for this goal.
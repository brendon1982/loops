# Progress

## Goal: Code-tools foundation — COMPLETE

Built the shared foundation for the `code_*` Tree-sitter tools. Additive
only; no existing behavior changed.

### What was done

1. **Dependency declaration**
   - `requirements.txt` pins `tree-sitter==0.27.0` and
     `tree-sitter-python==0.25.0`; both installed and import cleanly on
     Python 3.15 / Windows.
   - `README.md` gained a "Dependencies" section.
   - `ralph.cmd` and `ralph.sh` each got a one-line import check that
     prints "Tree-sitter is required. Run: pip install -r requirements.txt"
     and exits non-zero when the import fails.

2. **`tools/code/` package** (all files well under 500 lines)
   - `__init__.py` — re-exports the public API; docstring documents the
     node handle scheme.
   - `ts_adapter.py` — the ONLY module importing `tree_sitter` (fails
     loudly with a clear message if missing). Exposes `parse_file`,
     `parse_source`, `query_nodes` (via `QueryCursor(q).matches(node)`,
     since 0.27 `Query` has no `.matches()`/`.exec()`), `node_text`,
     `node_range` (1-based inclusive), `node_kind`, `parse_errors`,
     `resolve_handle`, and `HandleResolutionError`.
   - `ts_cache.py` — `get_tree(path)` / `invalidate(path)`; cache keyed
     by path, invalidated on mtime or size change.
   - `ts_languages.py` — extension registry (`LANGUAGES` dict; adding
     `.js`/`.html`/`.css` is a one-line entry) with
     `language_for_path()` raising `UnsupportedLanguageError` for
     unknown extensions.

3. **Node handle scheme** — `(path, node_type, qualified_name)` with
   `::`-joined enclosing definition names (e.g. `SchedulerService::run`).
   `resolve_handle` reads the file fresh at call time (never caches
   ranges), lists existing handles on failure, and rejects ambiguous
   duplicate handles explicitly.

4. **Error tolerance** — `parse_errors(tree)` returns
   `[(line, message), ...]` for ERROR/MISSING nodes.

5. **Tests** — `tests/test_code_tools_foundation.py` (16 tests) with
   fixtures `tests/fixtures/code_tools/sample.py` and `broken.py`.
   Covers parsing, queries, cache invalidation on write, registry
   resolution/rejection, handle resolution + ambiguity + freshness,
   parse-error line numbers, and non-ASCII round-tripping (byte offsets
   vs. characters).

### Verification

- `python -m unittest tests.test_code_tools_foundation` — 16/16 OK.
- `python run_tests.py` — VERDICT: PASS (125 modules, 1572 tests,
  0 failures; JS 18/18 files).
- File-size guardrail passes; no allowlist entries added.

### Notes for future iterations

- Windows `write_text` translates `\n` to `\r\n`; tests account for
  this (tree-sitter sees raw file bytes).
- tree-sitter 0.27 API notes: `Node.text` is bytes; `QueryCursor(q).matches(root)`
  returns `[(match_index, {capture_name: [Node, ...]})]`; ERROR nodes
  carry `start_point` for line reporting.

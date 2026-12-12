# Progress: goal 37 — `code_find_node` tool

## Status: COMPLETE

Built the `code_find_node` tool on the code-tools foundation. Additive
only; no existing tool, registry, or shared utility was modified.

### What was added

- `tools/code/ts_queries.py` (54 lines) — the curated Tree-sitter
  queries keyed by kind (`long_function`, `bare_except`,
  `class_inheriting`, `todo_comment`). No raw query passthrough.
- `tools/code_find_node.py` (322 lines) — `TOOL_NAME`, `TOOL_SPEC`,
  and `code_find_node(kind, workspace, path=None, min_lines=None,
  base=None, max_results=None, default_max_results=20)`.
  - `long_function`: body length >= `min_lines` (default 50), detail
    is the line count.
  - `bare_except`: except clauses with no exception type and/or
    pass-only bodies, detail is the source line.
  - `class_inheriting`: classes whose base list contains `base`
    (required for this kind), detail is the matched base.
  - `todo_comment`: `# TODO` / `# FIXME` comments, detail is the text.
  - Output: `kind qualified_name path:start-end  detail`, sorted by
    path then line, capped at `codeFindNodeMaxResults` (default 20)
    with a truncation marker reporting the true total.
  - Actionable errors for unknown kind, missing `base`, and no
    matches (exact wording per the goal).
- `tests/fixtures/code_tools/queries_sample.py` — fixture with a
  61-line function, a 10-line decoy, bare and typed excepts, classes
  inheriting from named bases, and TODO/FIXME comments.
- `tests/test_code_tools_find_node.py` (16 tests) — each kind finds
  the right nodes and misses decoys; `min_lines` filtering; cap and
  truncation; error wording; path handling.
- `investigations/code-tools-demo-find-node.md` — demo output of each
  kind against the real repo.

### Verification

- `python -m unittest tests.test_code_tools_find_node` — 16/16 OK.
- `python run_tests.py --python-only` — 1633 tests, 0 failures.
- Performance: whole-workspace search ~0.75s warm (cold ~1-2s
  including parsing), under the 2s budget.
- All new files under 500 lines; no allowlist entries added.
- Tool is NOT registered in any registry (per goal step 5).

### Notes from earlier iterations

- tree-sitter 0.27: `QueryCursor(q).matches(node)` via the adapter's
  `query_nodes`; captures dict keys have no `@` prefix.
- Python class base lists are the `superclasses` field (not
  `arguments`); the query uses `superclasses: (argument_list ...)`.
- Tests in this repo are unittest-based (no pytest installed).

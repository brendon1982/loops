# Goal: `code_find_node` tool — structural search by curated queries

Build the `code_find_node` tool on top of the code-tools foundation
(goal 33). This goal adds new modules only; it changes no existing
behavior.

## What the tool does

`code_find_node(kind, ...)` searches Python files for code *by shape,
not by text*, using a small set of hand-written curated queries. This
unlocks tasks that text search cannot do: "find all bare excepts",
"find all functions longer than N lines", "find all classes inheriting
from X".

## Design requirements (optimized for a small model)

- NO raw S-expression query passthrough in v1. The model picks from a
  fixed set of named query kinds. Each kind is a hand-written
  Tree-sitter query stored in the tool module.
- Parameters:
  - `kind` (string, required): one of the curated kinds below.
  - `path` (string, optional): restrict to one file or directory;
    default is the whole workspace.
  - `min_lines` (integer, optional): for kinds where it applies
    (long-function), filter by minimum body length.
- Curated query kinds for v1 (exactly these; the tool must reject
  unknown kinds with a list of valid ones):
  - `long_function` — functions whose body spans at least `min_lines`
    lines (default 50).
  - `bare_except` — `except` clauses with no exception type
    (`except:`) and/or bodies that are only `pass`.
  - `class_inheriting` — classes whose base list contains a given
    name (parameter `base`, string, required for this kind).
  - `todo_comment` — `# TODO` / `# FIXME` comments (these are
    comment nodes, not structural, but they fit the "find by shape"
    framing and are cheap).
- Output format: one line per match:
  `kind qualified_name path:start-end` plus a short detail (e.g. for
  `long_function`: the line count; for `bare_except`: the line).
  Cap at `codeFindNodeMaxResults` (goal 42, default 20) matches with
  a truncation marker reporting the true total.
- Error behavior (every error message must include an actionable next
  step):
  - Unknown kind: "Unknown kind 'X'. Valid kinds: long_function,
    bare_except, class_inheriting, todo_comment."
  - `class_inheriting` without `base`: "kind 'class_inheriting'
    requires the 'base' parameter (the class name to search for)."
  - No matches: "No matches for kind 'X'. Try a different kind or
    widen the path."
- Performance budget: whole-workspace search under 2 seconds.

## Steps

1. Create `tools/code_find_node.py` exporting `TOOL_NAME`, `TOOL_SPEC`,
   and the implementation. Keep under 500 lines; store the curated
   queries in a separate `tools/code/ts_queries.py` module if the
   queries make the file long.
2. Implement each curated query as a Tree-sitter S-expression query
   run through the foundation adapter's `query_nodes`. Remember: in
   tree-sitter 0.27, use `QueryCursor(q).matches(node)`.
3. Write tests (`tests/test_code_tools_find_node.py`) with new
   fixtures under `tests/fixtures/code_tools/`:
   - `queries_sample.py` — contains: a 60-line function, a 10-line
     function, a bare `except:`, an `except ValueError:`, a class
     inheriting from a named base, a `# TODO` comment.
   - Assert each kind finds exactly the right nodes and misses the
     decoys.
   - Assert `min_lines` filtering works for `long_function`.
   - Assert unknown-kind and missing-`base` errors are actionable.
4. Run the narrowest tests first, then the full suite
   (`run_tests.py`). All must pass.
5. Do NOT register the tool in any registry yet.
6. Write a short demo: run each kind against the real repo (e.g.
   `long_function` with min_lines=50, `todo_comment` across the
   workspace) and save output to
   `investigations/code-tools-demo-find-node.md`.
7. Update `PROGRESS.md`, commit, and output
   `<promise>COMPLETE</promise>`.

## Constraints

- Additive only: do not modify any existing tool, registry entry, or
  shared utility. All existing tests must pass unchanged.
- Do not add entries to the file-size allowlist. Every new file under
  500 lines.
- Do not import `tree_sitter` directly; use the foundation's adapter.
- No raw query passthrough — curated kinds only.
- Python only for this goal.
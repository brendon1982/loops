# Progress — Goal 64: Consolidate code-tools name resolution into tools/code/defs.py

## Iteration 1 — COMPLETE (all work done, ready to commit)

### What was done

1. **Verified the copies are identical.** Diffed `_definition_name` /
   `_qualified_name` (and `_receiver_type`) across `ts_adapter.py`,
   `code_outline.py`, and `code_symbol_at.py` against `defs.py`'s
   public `definition_name` / `qualified_name` / `receiver_type`.
   Bodies match modulo the leading underscore and docstring wording;
   no behavior differences.

2. **Updated the three consumers:**
   - `tools/code/ts_adapter.py`: deleted `_definition_name`,
     `_receiver_type`, `_qualified_name`. `_all_handles` and
     `resolve_handle` now import `definition_name` / `qualified_name`
     from `tools.code.defs` **inside the function bodies** to break the
     import cycle (`defs.py` imports `node_text` from `ts_adapter` at
     module load). `_iter_definitions` kept locally (it differs from
     `defs.iter_definitions`: no decorated-definition unwrapping —
     preserved as-is since it's not one of the flagged duplicates).
   - `tools/code_outline.py`: deleted the three private helpers, added
     `from tools.code.defs import definition_name, qualified_name`,
     updated call sites in `_collect_entries`, removed the now-unused
     `node_text` import.
   - `tools/code_symbol_at.py`: same treatment; call sites in
     `code_symbol_at()` updated, unused `node_text` import removed.
   - No tests or other code referenced the underscore names, so no
     aliases were needed.

3. **Verified:**
   - `python -m unittest discover -s tests -p "test_code_tools_*.py"`:
     244 tests, OK.
   - `python run_tests.py --python-only`: PASS — 139 modules, 1825
     tests, 0 failures.
   - `python dup_lint.py`: the four-member duplicate groups for
     `definition_name` / `qualified_name` are gone. The only remaining
     findings.jsonl match is test function *names* containing
     "qualified_name" in `test_code_tools_find_def.py` (unrelated).

### Current state

- All changes are in the working tree, uncommitted:
  `tools/code/ts_adapter.py`, `tools/code_outline.py`,
  `tools/code_symbol_at.py` (plus pre-existing GOAL.md/PROGRESS.md and
  a deleted `goals/goal-64-*.md` file that was already staged for
  deletion in the working tree).
- Goal is fully achieved and verified.

### Final iteration

- Re-verified: code-tools tests (244, OK), full suite (1825 tests,
  PASS), dup_lint (no definition_name/qualified_name duplicate groups).
- Committed as `4f0e85b` "Consolidate code-tools name resolution into
  tools/code/defs.py". Goal complete.

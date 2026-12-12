# Goal 64: Consolidate code-tools name resolution into tools/code/defs.py

`dup_lint.py` flagged `_definition_name()` and `_qualified_name()` as
byte-identical across four files:

- `tools/code/defs.py` (`definition_name`, `qualified_name`)
- `tools/code/ts_adapter.py` (`_definition_name`, `_qualified_name`)
- `tools/code_outline.py` (`_definition_name`, `_qualified_name`)
- `tools/code_symbol_at.py` (`_definition_name`, `_qualified_name`)

`defs.py` is the natural shared home (it already exports the public
`definition_name` / `qualified_name`). The other three carry private
copies that were never migrated. This goal makes them all consume
`defs.py`.

## Budget

Maximum 10 iterations, 50 steps per iteration. The change is small and
mechanical; do not spend iterations on anything beyond the steps below.

## What to do

### 1. Verify the copies are truly identical

Diff the four pairs. They should match modulo the leading underscore
and docstring wording. If any pair differs in behavior, stop and report
instead of merging — a behavior difference means the copies diverged
for a reason.

### 2. Update the three consumers

In `ts_adapter.py`, `code_outline.py`, and `code_symbol_at.py`:

- Delete the local `_definition_name` / `_qualified_name` definitions.
- Import from `tools.code.defs` instead. Prefer importing the public
  names (`definition_name`, `qualified_name`) and updating call sites;
  if a module's tests or other code reference the underscore names,
  keep thin aliases (`_definition_name = definition_name`) rather than
  changing call sites broadly.
- Watch for import cycles: `ts_adapter.py` is imported by `defs.py`
  (for `node_text`). If importing `defs` from `ts_adapter` creates a
  cycle, move `node_text` (or the name-resolution helpers) to break
  it — the smallest move that keeps every existing import path working.

### 3. Verify

- Run the code-tools tests first (narrowest): the `tests/test_code_tools_*`
  modules and `tools/test_tools.py`.
- Run the full Python suite: `python run_tests.py --python-only`.
- Run `python dup_lint.py` and confirm the four-member groups for
  `qualified_name` / `definition_name` are gone.

## Constraints

- Pure refactor: no behavior changes, no API changes. Every existing
  import path (`from tools.code_outline import ...` etc.) must keep
  working.
- Test count unchanged; all tests must pass.
- Do not touch `tools/code/defs.py`'s public signatures.

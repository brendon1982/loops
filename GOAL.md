# Goal: Register the `code_*` tools and update prompt guidance

Register all six Tree-sitter code tools in the agent's tool
registries and update the prompt files with tool-selection guidance.
This goal modifies existing wiring (registries, prompt) — that is its
explicit purpose — but must not change the behavior of any existing
tool.

## Prerequisites

All of goals 33-39 and 42 must be complete: the foundation, all six
tools (`code_outline`, `code_symbol_at`, `code_find_def`,
`code_find_node`, `code_edit_node`, `code_wrap_node`), and the
settings wiring exist, are tested, and pass the full suite.
Verify this first: run the full test suite and confirm the
`tests/test_code_tools_*.py` files all exist and pass. If any are
missing or failing, write the blocker to PROGRESS.md and output
`<promise>BLOCKED</promise>`.

## What to do

### 1. Register the tools

- Add the six `TOOL_SPEC` imports to `tools/core/registry_names.py`
  and include them in the appropriate spec list(s). Follow the
  existing pattern exactly (see how `SEARCH_FILE_SPEC` is wired).
- Wire dispatch in `tools/core/dispatch.py` following the existing
  pattern for core tools.
- Decide and document which registries get the new tools: the loop
  registries (`tools/loop_registry.py`, `tools/loop_registry_v2.py`)
  are the primary consumers — the agent building code needs them.
  Check `tests/test_tools_registries.py` and `tests/test_duplicate_tools.py`
  for constraints on registry contents and follow them.
- If `tools/intent.py` has intent signatures that must stay in sync
  with registry names (per the `registry_names.py` docstring), update
  them.

### 2. Update prompt guidance

Update the prompt file(s) that describe the agent's tools (check
`PROMPT.md` and any registry-level prompt text) to add a short
tool-selection section. Requirements for the guidance text:

- Concrete triggers, concrete tool names — a small model must not have
  to guess. Example style:
  "To understand a file's structure (what functions/classes it
  contains), use `code_outline` instead of reading the whole file.
  To find where a symbol is defined, use `code_find_def`. To find
  code by shape (long functions, bare excepts), use `code_find_node`.
  To edit a function or class, prefer `code_edit_node` over
  `edit_file` — it addresses the whole definition, not exact text.
  `search_file` and `read_file` remain the fallback for non-Python
  files and plain text search."
- State the hierarchy explicitly where it matters: e.g. for editing
  Python definitions, the order is `code_outline` (locate) →
  `code_edit_node` (edit) → `code_symbol_at` (verify context).
- Keep it short — a paragraph or a compact list, not an essay. The
  prompt is read every turn.

### 3. Tests

- Update/extend `tests/test_tools_registries.py` and
  `tests/test_duplicate_tools.py` as needed so the new tools are
  covered by the existing registry invariants.
- Add a dispatch smoke test: each of the six tools is callable
  through the dispatch layer and returns a well-formed result for a
  trivial input (use the committed fixtures under
  `tests/fixtures/code_tools/`).
- Run the full suite (`run_tests.py`). All must pass.

### 4. Demo and finish

- Write `investigations/code-tools-demo-registration.md`: list the
  registered tools, which registries they appear in, and paste the
  final prompt-guidance text.
- Update `PROGRESS.md`, commit, and output
  `<promise>COMPLETE</promise>`.

## Constraints

- This goal MAY modify `tools/core/registry_names.py`,
  `tools/core/dispatch.py`, registry modules, `tools/intent.py`, and
  prompt files — that is the point. It must NOT change the behavior
  of any existing tool or any existing tool's spec.
- Do not add entries to the file-size allowlist. Every new file under
  500 lines.
- All existing tests must pass; registry invariant tests must be
  extended, not weakened.
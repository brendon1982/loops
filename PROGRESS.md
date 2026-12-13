# Progress

## Iteration 2 — v1 island guard fixed, full suite green, goal complete

### Done this iteration

- **v1 island guard failure fixed.** The lazy `tools` import inside
  `ralph/context.py` was caught by `tests/test_v1_island.py` (the AST
  scan sees lazy imports too). Restructured:
  - `ralph/iteration.py` (already grandfathered for `tools` imports)
    now owns `tool_precedence_nudge()`: reads tool names from
    `loop_registry.TOOLS` at runtime, generates via `tools.nudge`,
    lazy-imports `tools.nudge`/`tools.code.descriptions` with a
    try/except so a broken registry yields no nudge.
  - `ralph/context.py::build_system_prompt` gained a `nudge: str = ""`
    parameter and appends it after the base prompt; no `tools` import
    remains in context.py.
  - `ralph/main.py` passes `nudge=tool_precedence_nudge()` at the call
    site; `ralph/__init__.py` re-exports `tool_precedence_nudge`.
  - `tests/test_v1_context_nudge.py` updated to pass `nudge=v1_nudge()`.

### Verification (all passed)

- `python run_tests.py`: **PASS** — 171 modules, 2113 tests, 0
  failures; js 19 files, 0 failed.
- v2 loop prompt: contains the full precedence block.
- Review + consolidation agent prompts: read-only variant (no
  code_edit_node/code_wrap_node/write_file/edit_file mentioned).
- Chat prompt: contains the block (appended after the compact note).
- v1 prompt: contains the block after the base prompt.

### Prior iterations (summary)

- `tools/nudge.py`: `tool_precedence_nudge(tool_names,
  languages_text="")` — pure generator, no registry imports; three
  sections, omission of empty sections, empty string when nothing
  matches.
- Wired into all four assembly points: v1 loop, v2 loop, agent runner
  (`registry` param), chat (`tool_names` param, appended after
  `COMPACT_TOOL_NOTE`).
- Tests: `tests/test_nudge.py`, `tests/test_v1_context_nudge.py`,
  `ralphman/loop/tests/test_context_nudge.py`,
  `ralphman/agent/tests/test_runner_nudge.py`,
  `ralphman/tests/test_chat_engine_nudge.py`.

### Key facts

- Tool names are pre-rename (`code_find_def`, `code_find_node`), read
  from specs at runtime.
- `supported_languages_text()` lives in `tools/code/descriptions.py`.
- Registry specs: `spec["function"]["name"]`.
- `ralph/` island guard: only grandfathered files may import `tools`;
  the AST scan catches lazy imports, so registry-reading code must
  live in a grandfathered file (`iteration.py`).
# Progress

## Goal: Surface code-tools settings through the settings system

### Iteration 2 — implementation done, full suite not yet run

All eight code-tools settings are wired through the three channels plus
the UI. Changes made this iteration (all uncommitted):

1. `ralphman/settings/defaults.py` — added the 8 camelCase keys with a
   "Code tools" comment block (codeToolsEnabled=True,
   codeToolsMaxFileSize=1_000_000, codeOutlineMaxEntries=50,
   codeFindDefMaxResults=20, codeFindDefMaxBytes=102_400,
   codeFindNodeMaxResults=20, codeToolsDryRunDefault=False,
   codeEditNodeMaxReplacements=50).
2. `ralphman/loop/settings.py` — added the 8 snake_case fields to the
   `Settings` dataclass with doc comments.
3. `ralph/cli.py` — added 8 kebab-case flags + `RALPH_*` env vars.
   Bool flags use a new `_parse_bool` type (true/false/1/0/yes/no/on/off)
   so `build_ralph_args` can round-trip "true"/"false"; added the 6 range
   checks (maxFileSize>=1, outlineMaxEntries>=1, findDefMaxResults>=1,
   findDefMaxBytes>=500, findNodeMaxResults>=1, editNodeMaxReplacements>=1).
4. `ralphman/settings/validation.py` — added the 6 int keys to
   `_INT_FIELDS`, bool checks for the 2 bool keys, and the 6 range checks.
5. `ralphman/settings/args.py` — `build_ralph_args` now emits the 8 new
   flags (bools as "true"/"false").
6. Mappers: `ralphman/scheduler_service/loop_runner.py` and
   `ralphman/coordinator/defaults.py` `_build_loop_settings` map the 8
   keys onto `Settings`.
7. Dispatch guard: `tools/core/code_dispatch.py::_code_dispatch` gained a
   `code_tools_enabled: bool = True` kwarg — when false, any `code_*`
   call returns a clear "disabled" ToolOutcome. `tools/core/dispatch.py`
   forwards the kwarg.
8. Wiring: `ralphman/loop/steps.py` and `ralphman/agent/runner.py`
   execute_tool calls now pass the code_* settings from `Settings`.
   v1 standalone path: `ralph/main.py` forwards the 8 args to
   `run_iteration` (and records them in config.json); `ralph/iteration.py`
   gained 8 optional kwargs mapped into `tool_kwargs` (None = unchanged).
9. UI: "Code tools" section added to
   `ralphman/static/partials/view-settings.html` (between "Search" and
   "Command tool execution"); `ralphman/static/js/settings.js` updated
   (el map, MODIFIED_FIELD_SPECS, render, collect, validate).
10. Tests updated: `test_settings_parity.py` EXPECTED map (+8 entries),
    `test_settings_args.py` exact-flag-list test + new
    `test_code_tools_settings_flow_through`, `settings.test.js`
    (SETTINGS fixture, el map, SECTION_HEADINGS 9->10, fieldIds 26->34).
11. New test file `ralphman/tests/test_code_tools_settings.py`
    (defaults/types, dataclass fields, validation ranges, CLI flag/env
    parsing, out-of-range rejection). NOT yet run.

### Verified so far

- `python -m unittest ralphman.tests.test_settings_parity
  ralphman.tests.test_settings_args ralphman.tests.test_settings_defaults
  ralphman.tests.test_settings_validation` — 63 tests OK.
- `python -m unittest tests.test_main` — 7 tests OK.
- `node ralphman/tests/run-all.js` — 18/18 JS test files passed.

### Iteration 3 — complete

- `python -m unittest ralphman.tests.test_code_tools_settings` — 10
  tests OK (defaults/types, dataclass fields, validation ranges, CLI
  flag/env parsing, out-of-range rejection).
- Full suite `python run_tests.py` — VERDICT: PASS. Python: 133
  modules, 1703 tests, 0 failures. JS: 18/18 test files passed.
- Committed all changes.

Goal complete.

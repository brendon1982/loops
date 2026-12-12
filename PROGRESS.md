# Progress: Register code_* tools and update prompt guidance

## COMPLETE — goal 43 finished

### Final state
- **Dispatch**: `tools/core/dispatch.py` (455 lines) delegates the six
  `code_*` branches to `tools/core/code_dispatch.py` (202 lines).
  Stray comment inside the `_code_dispatch(...)` call removed; module
  compiles; `tests.test_code_tools_dispatch` (18 tests) passes.
- **Registry tests extended (not weakened)**:
  - `tools/test_tools_registries.py::test_loop_registry_exposes_core_tools`
    now expects core + the six code tools.
  - `ralphman/loop/tests/test_api.py` test renamed to
    `test_v2_tool_list_is_core_plus_code_plus_progress_update`; expected
    sorted list extended with the six code tools.
- **Full suite**: `python run_tests.py` -> VERDICT: PASS
  (python: 132 modules, 1692 tests, 0 failures; js: 18 files, 0 failed).
- **Demo doc**: `investigations/code-tools-demo-registration.md` written
  (registered tools, registries, dispatch design, intent-fallback and
  settings decisions, final prompt-guidance text).

### Summary of the whole goal
- Six `TOOL_SPEC`s imported into `tools/core/registry_names.py`
  (`CODE_TOOL_SPECS`, `CODE_TOOLS`), re-exported from `tools/core/__init__.py`.
- Loop registries: v1 = core + code (11 tools); v2 = core + code +
  progress_update (12 tools); chat/review registries unchanged.
- Dispatch: six branches via `code_dispatch.py`; settings kwargs default
  to None -> tool-module default constants substituted.
- Prompts: `shared/prompts.py` DEFAULT_PROMPT ("twelve tools") and
  `ralphman/settings/defaults.py` loopPrompt ("eleven tools") list the
  six code tools + tool-selection guidance paragraph. LEGACY_LOOP_PROMPT
  and ralph/prompts.py untouched.
- Tests: `tests/test_code_tools_dispatch.py` (18 tests) covers registry
  membership, dispatch smoke against fixtures, None-default forwarding,
  settings overrides, and default-constant guards.
- No existing tool behavior or spec changed; no file-size allowlist
  entries added.
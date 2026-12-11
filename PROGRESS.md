# Progress

## Goal 41: Register `search_file` in both tool registries — DONE (verified)

### What this iteration accomplished

1. **`tools/core.py`** — all three registration points applied:
   - Imported `TOOL_SPEC`/`search_file` from `tools/search_file.py` and
     appended `SEARCH_FILE_SPEC` to `CORE_TOOL_SPECS` (now 5 core tools;
     both loop and chat registries build from it).
   - Added a `search_file` dispatch branch in `make_execute_tool()`
     (mirrors `read_file`: forwards `pattern`, `path`, `context_lines`,
     `max_matches`, `regex`, `workspace`; returns `ToolOutcome` with
     `command=f"search_file {pattern}"` and metadata naming tool/pattern/path).
   - Added a `search_file` labelling branch in `make_tool_metadata()`
     (label like `search_file needle in tools`).
2. **Prompts updated** to mention `search_file` plus the nudge ("Prefer
   `search_file` over grep/sed chains for locating code; after 3 searches
   for the same concept, read the region directly with `read_file`"):
   - `ralph/prompts.py` `DEFAULT_PROMPT` (four → five tools).
   - `shared/prompts.py` `DEFAULT_PROMPT` (five → six tools, includes
     `progress_update`).
   - `ralphman/settings.py` default `loopPrompt` (four → five tools).
     `LEGACY_LOOP_PROMPT` deliberately left untouched (verbatim-old
     detection depends on it).
   - `ralphman/chat_engine.py` `CHAT_SYSTEM_PROMPT` now mentions
     searching files for patterns.
3. **Tests updated/added**:
   - `tools/test_tools.py`: registry name lists updated (chat, loop,
     review registries now include `search_file`); added
     `test_dispatch_search_file` smoke test and metadata labelling
     assertions.
   - `ralphman/loop/tests/test_api.py`: v2 registry list now includes
     `search_file`.
   - `ralphman/tests/test_chat_engine.py`: tool count 28 → 29.
   - `tools/intent.py` / `tools/test_intent.py` NOT touched (Goal 42).

### Verification run

- `python -m unittest tools.test_tools tools.test_search_file` — 73 tests OK.
- Full Python suite via `python run_tests.py --python-only`: all modules
  PASS except `ralphman/tests/test_coordinator`, which failed only in the
  parallel run; re-run standalone (`python -m unittest
  ralphman.tests.test_coordinator`) and via `python run_tests.py
  ralphman/tests/test_coordinator` both PASS (30 tests OK) — flaky under
  parallel load, not caused by this change.

### Current state

Goal 41 acceptance criteria are met: both registries list and route
`search_file`, spec/dispatch/metadata tests pass, and the loop and chat
system prompts mention it. Changes are uncommitted.

### Final step (this iteration)

Re-verified tests (`tools.test_tools`, `tools.test_search_file`: 73 OK;
`ralphman.loop.tests.test_api`, `ralphman.tests.test_chat_engine`: 33 OK)
and committed as `948dff0` "Goal 41: register search_file in both tool
registries and update prompts". Untracked future-goal files were left
out of the commit. Goal complete.
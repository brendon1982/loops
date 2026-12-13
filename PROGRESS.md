# Progress

## Iteration 2 (2026-12-13)

### Accomplished
All removals from Goal 17 are done and verified:

1. **`tools/nudge.py`** — added the "Read whole regions, not fragments"
   line to the file-tools section (rendered only when `read_file` is
   present). `tests/test_nudge.py` (15 tests) passes untouched.
2. **`shared/prompts.py::DEFAULT_PROMPT`** — removed both hardcoded
   paragraphs ("Prefer `read_file`..." and "The code tools support...").
   Tool list ("twelve tools") and work-loop/rules sections kept.
3. **`ralphman/settings/defaults.py`** — removed the entire
   `REVIEW_TOOL_GUIDANCE` constant and its two `+ REVIEW_TOOL_GUIDANCE`
   appends in the default `reviewPipeline` steps; removed the three
   guidance paragraphs from the `chatSystemPrompt` default (role text +
   chat_rename sentence kept) and both paragraphs from the `loopPrompt`
   default.
4. **`ralphman/data/settings.json`** (live override layer, gitignored) —
   rewrote both `reviewPipeline` step prompts to role text only,
   `chatSystemPrompt` to role text + chat_rename sentence, and cut both
   paragraphs from `loopPrompt`. Verified clean by marker grep.
5. **Tests updated (assertions, not deletions):**
   - `ralphman/tests/test_settings_defaults.py`: replaced the two
     guidance-carrying tests with `test_chat_system_prompt_default_carries_no_hardcoded_tool_guidance`
     and `test_review_pipeline_defaults_carry_role_text_only`; added
     `test_no_prompt_source_carries_the_old_tool_guidance` which checks
     DEFAULTS (chatSystemPrompt, loopPrompt, review steps) AND the live
     `settings.json` against five old-guidance markers.
   - `ralphman/tests/test_chat_engine_system.py`: replaced
     `test_default_system_prompt_carries_tree_sitter_tool_guidance` with
     `test_default_system_prompt_carries_no_hardcoded_tool_guidance`;
     extended `test_default_system_prompt_names_no_specific_tools` to
     assert no file/code tool names appear in the default prompt.
   - Nudge generator tests untouched and passing.
6. **Verification (all run):**
   - `python run_tests.py`: VERDICT PASS — 172 modules, 2123 tests,
     0 failures; js 19 files, 0 failed.
   - v2 loop prompt built via `ralphman.loop.context.build_system_prompt`:
     contains "Tool precedence", does NOT contain either old paragraph,
     contains the whole-region line.
   - Review agent prompt built via `ralphman.agent.runner._build_system_prompt`
     with the review registry: read-only variant present;
     `code_edit_node`/`code_wrap_node`/`write_file`/`edit_file` not
     mentioned anywhere.
   - Chat assembly point (`build_chat_messages`): role text intact,
     nudge appended, old paragraphs gone.
   - Grep: no remaining copies of the old paragraphs in defaults.py,
     settings.json, or shared/prompts.py. (`ralph/prompts.py` is the
     frozen v1 copy and `ralphman/settings/stale_prompts.py` holds
     verbatim stale replacement targets — both intentionally untouched.)

### Current state
- Workspace has uncommitted changes: `tools/nudge.py`,
  `shared/prompts.py`, `ralphman/settings/defaults.py`,
  `ralphman/tests/test_settings_defaults.py`,
  `ralphman/tests/test_chat_engine_system.py`, `PROGRESS.md`
  (`ralphman/data/settings.json` is gitignored).
- Full suite passes; all goal verification checks pass.

### Next step
- Done. Committed as c50616c "Remove hardcoded tool-guidance
  paragraphs; nudge is the single source" after re-running the full
  suite (VERDICT PASS: 172 modules, 2123 tests, 0 failures; js 19
  files, 0 failed). Goal 17 complete.
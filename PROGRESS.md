# Progress

## Goal 12: Wire prompt-file injection into v2 loop and chat — COMPLETE

### Done this iteration

1. **Chat guidance tests** — new `ChatEngineGuidanceSectionTest` in
   `ralphman/tests/test_chat_engine_system.py` (6 tests):
   - section present when `promptFiles` names an existing file in the
     turn workspace (hint + `### AGENTS.md` + content),
   - absent when `promptFiles` is empty,
   - absent when the listed file does not exist,
   - ordering: guidance comes after `COMPACT_TOOL_NOTE`,
   - custom `chatSystemPrompt` still gets the section,
   - files re-read every turn (edit between turns shows up next turn).

### Verified

- `ralphman.tests.test_chat_engine_system` (12 tests) OK
- Full loop + chat suites: `ralphman.loop.tests.test_engine`,
  `test_context`, `test_chat_engine_system/builder/turn/tools/
  compaction/duplicates`, `test_chat_classifier`, `test_chat_resume`
  (122 tests) OK
- `node ralphman/tests/settings.test.js` (67 tests) OK

### Summary of the whole goal (prior iterations)

- Loop: `build_guidance_section()` + `build_system_prompt()` kwargs in
  `ralphman/loop/context.py`; `ralphman/loop/engine.py` threads
  `prompt_files` / `prompt_file_limit` / `project_guidance_hint` from
  settings. Section inserted after base instructions, before
  `# Run context`; omitted when empty.
- Chat: `build_guidance_section()` in `ralphman/chat_engine/context.py`;
  `build_chat_messages()` gained a `workspace` kwarg; section appended
  after `COMPACT_TOOL_NOTE` (survives custom `chatSystemPrompt`),
  re-read every turn; `turn.py` passes `workspace` at both call sites.
- Settings UI: fields already in place from goal 11
  (`view-settings.html` + `settings.js` + `settings.test.js`).
- Loop context tests: `ralphman/loop/tests/test_context.py` (7 tests).

Goal 12 is fully achieved and verified.
# Progress

## Iteration (goal 13B — verify nudge is live at every assembly point)

### Accomplished

1. **Assembly-point checks added**: new `tests/test_nudge_assembly_points.py`
   (6 tests, all passing) proves the nudge block ("Tool precedence",
   sections 1/2/3) is present in prompts built by all four assembly
   points:
   - v1 loop: `ralph/context.py::build_system_prompt` (via
     `ralph/iteration.py::tool_precedence_nudge`)
   - v2 loop: `ralphman/loop/context.py::build_system_prompt`
   - review/consolidation agent: `ralphman/agent/runner.py` via
     `run_agent` — including the read-only variant (no
     code_edit_node/code_wrap_node/write_file/edit_file mentioned) for
     the review registry, the consolidation registry, and the default
     registry
   - chat: `ralphman/chat_engine/context.py::build_chat_messages`
   Each check also verifies the registry's nudgeable tool names appear.
   Note: the nudge generator only renders tools in its description
   table (`tools/nudge.py::_CODE_TOOLS/_FILE_TOOLS/run_command`);
   non-nudgeable tools (progress_update, goal_list, chat_rename,
   compact) are intentionally absent — the test filters accordingly.

2. **Live-log inspection** (`.ralph/`, 622 runs):
   - Nudge present: yes. Runs `20261213-180815-547887` and
     `20261213-181337-619888` (the two most recent) have
     "Tool precedence" in every `iter-*.system.txt`; no earlier run
     does (nudge landed with commit 98ccf46).
   - Tool-usage trend (30 runs before vs. the 2 nudge runs after):
     - Before: 744 tool calls — run_command 563 (75.7%), file tools
       181 (24.3%), code tools 0.
     - After: 181 tool calls — run_command 97 (53.6%), file tools 84
       (46.4%), code tools 0.
     - File-tool share nearly doubled; run_command share dropped ~22
       points. Code-tool usage is still zero (evidence only, not a
       gate). Sample is tiny (2 runs / 4 iterations) — keep watching.

3. **Removal checklist documented** (for the follow-up removal goal):
   - `shared/prompts.py::DEFAULT_PROMPT` — delete the "Prefer
     `read_file`, `write_file`, and `edit_file` over shell
     equivalents..." paragraph and the "The code tools support Python,
     JavaScript, and Go files..." paragraph.
   - `ralphman/settings/defaults.py::REVIEW_TOOL_GUIDANCE` — delete the
     entire constant (all three paragraphs; it also references
     `code_edit_node`, which the review registry does not register) and
     its two usages (~lines 219, 233).
   - `ralphman/settings/defaults.py::chatSystemPrompt` default — delete
     the duplicated "Prefer the file tools..." and "The code tools
     support..." paragraphs (keep the intro sentence and the
     chat_rename sentence).
   - `ralphman/data/settings.json` — live copies: `reviewPipeline[0]`
     (architecture) and `reviewPipeline[1]` (code) `systemPrompt`
     contain all three duplicated paragraphs; `chatSystemPrompt`
     contains all three; `loopPrompt` contains the "Prefer
     `read_file`..." and Tree-sitter paragraphs (older Python-only
     wording).
   - **Gap**: the "Read whole regions, not fragments" guidance exists
     ONLY in `REVIEW_TOOL_GUIDANCE` and the `chatSystemPrompt` default
     — it is NOT in `tools/nudge.py` or `shared/prompts.py`. Before
     removing it from those constants, add it to the nudge's file-tools
     section (or the base prompt), or it will be lost.

### Verification

- `python run_tests.py`: PASS (172 modules, 2119 tests, 0 failures).
  Two flaky timing tests (`test_consumer_shutdown_dispatcher`,
  `test_board_sse`) failed once each under parallel load but pass
  in isolation and on re-run; unrelated to this change.
- `tests/test_nudge_assembly_points`: 6/6 pass; picked up by the
  runner (172 modules includes it).

### Next step

Nothing left in this goal except committing (deferred to the working
phase). The removal goal can proceed mechanically from the checklist
above — but must first relocate the "Read whole regions" guidance.

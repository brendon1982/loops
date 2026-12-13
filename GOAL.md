# Goal 13B — Verify the nudge is live at every assembly point (no removals)

## Problem

The registry-driven tool-precedence nudge (built and wired into all four
prompt assembly points by the preceding goal) is now appended to every
prompt that uses a tool registry. The hardcoded tool-guidance paragraphs
are still present alongside it — deliberate duplication, kept as a
fallback so the loop agent never works with zero tool guidance while the
nudge is being proven out.

Before the hardcoded paragraphs can be removed (a later goal), we need
evidence that the nudge actually reaches the live loop and that the
agent is responding to it.

## What to do

**This goal removes nothing.** It adds verification only:

1. **Assembly-point checks**: add tests (or a small verification script)
   confirming the nudge is present in prompts built from all four
   assembly points:
   - v1 loop: `ralph/context.py::build_system_prompt`
   - v2 loop: `ralphman/loop/context.py::build_system_prompt`
   - review/consolidation agent: `ralphman/agent/runner.py::_build_system_prompt`
   - chat: `ralphman/chat_engine/context.py::build_chat_messages`
   Including the read-only variant for the review registry (no
   code_edit_node/code_wrap_node/write_file/edit_file mentioned).

2. **Live-log inspection**: inspect recent `.ralph/` iteration logs
   (JSONL transcripts + system prompt files) to confirm:
   - The nudge block appears in the system prompt of recent loop runs.
   - Code-tool usage is trending upward (compare tool-call counts before
     and after the nudge landed). This is evidence, not a hard gate —
     report the numbers.

3. **Document the removal checklist**: write down (in this goal's
   completion notes or a comment-free doc) exactly which hardcoded
   paragraphs the removal goal must delete, so the follow-up goal is
   mechanical:
   - `shared/prompts.py::DEFAULT_PROMPT` — "Prefer the file tools over
     shell equivalents..." paragraph + code-tools paragraph.
   - `ralphman/settings/defaults.py::REVIEW_TOOL_GUIDANCE` — entire
     constant (it also references `code_edit_node`, which the review
     registry does not register).
   - `ralphman/settings/defaults.py::chatSystemPrompt` default — the
     duplicated paragraphs.
   - `ralphman/data/settings.json` — live copies of the review step
     prompts and `chatSystemPrompt`.
   - The "read whole regions, not fragments" guidance must survive
     somewhere (nudge file-tools section or base prompt).

## Constraints

- **No removals in this goal.** The duplication is intentional insurance.
- Do not weaken or delete existing tests.
- Follow AGENTS.md: no goal/file numbers in comments, full test suite
  before completing.

## Verification

- `python run_tests.py` (full suite) passes.
- The new assembly-point checks pass for all four points.
- A short report of the live-log inspection (nudge present? code-tool
  usage trend?) is included in the goal's completion notes.
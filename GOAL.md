# Goal 17 — Remove the hardcoded tool-guidance paragraphs (final cleanup)

## Problem

Tool guidance is duplicated: the registry-driven tool-precedence nudge
is appended at prompt-build time to every prompt that uses a tool
registry, AND the old hardcoded paragraphs still exist in:

- `shared/prompts.py::DEFAULT_PROMPT` — "Prefer the file tools over
  shell equivalents..." + a code-tools paragraph.
- `ralphman/settings/defaults.py::REVIEW_TOOL_GUIDANCE` — mirrors the
  chat guidance, but references `code_edit_node`, which the review
  registry does NOT register (read-only subset).
- `chatSystemPrompt` default in `ralphman/settings/defaults.py` — same
  paragraphs again, duplicated in the live `ralphman/data/settings.json`
  override layer.

The duplication was deliberate insurance while the nudge was proven out.
The verification goal confirmed the nudge is live at all four assembly
points and the loop agent is responding to it. This goal removes the
static paragraphs so the nudge becomes the single source of tool
guidance.

## Precondition (gate)

Do NOT start removals until the verification goal's evidence is in:
the nudge block appears in recent live loop iteration logs and code-tool
usage is trending upward. If the evidence is not there, fix the nudge
first — removing the fallback while the nudge is unproven leaves the
loop agent with zero tool guidance.

## What to do

- `shared/prompts.py::DEFAULT_PROMPT`: remove the "Prefer the file tools
  over shell equivalents..." paragraph and the code-tools paragraph.
  Keep the "You have N tools" list (fix the count to match the registry)
  and the work-loop/rules sections.
- `ralphman/settings/defaults.py::REVIEW_TOOL_GUIDANCE`: remove the
  entire constant — the review steps' systemPrompts keep their role text
  only; the nudge carries tool guidance. Update the two default
  `reviewPipeline` steps that append it.
- `ralphman/data/settings.json` (live override layer): update the
  `reviewPipeline` step prompts and `chatSystemPrompt` to drop the
  hardcoded tool-guidance paragraphs, keeping role text.
- `ralphman/settings/defaults.py::chatSystemPrompt` default: remove the
  tool-guidance paragraphs, keep the role text.
- Keep the "read whole regions, not fragments" guidance: move it into
  the nudge's file-tools section (one line) or keep it in the base
  prompt guidance — decide by cohesion, but it must survive somewhere.

## Tests

- Update existing tests that assert on the removed paragraphs
  (e.g. `ralphman/tests/test_settings_defaults.py` checks that review
  step prompts end with `REVIEW_TOOL_GUIDANCE`).
- Add/adjust a test asserting no prompt source still contains the old
  guidance paragraphs.
- The nudge generator's own tests must remain untouched and passing.

## Constraints

- The nudge must remain appended at every assembly point — this goal
  only removes the old hardcoded text.
- Do not weaken or delete tests to make them pass; update assertions to
  match the new prompt text.
- Follow AGENTS.md: no goal/file numbers in comments, full test suite
  before completing.

## Verification

- `python run_tests.py` (full suite) passes.
- Build a v2 loop system prompt: contains the precedence block, does
  NOT contain the old "Prefer the file tools over shell equivalents"
  paragraph.
- Build a review agent system prompt: read-only variant present, no
  code_edit_node/code_wrap_node/write_file/edit_file mentioned anywhere
  in the prompt.
- Grep for the removed paragraphs: no remaining copies in defaults or
  settings.json.
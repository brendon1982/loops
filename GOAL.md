# Goal 15 — Fix the stale board DB loop prompt

## Problem

The loop's instruction text is resolved in this order
(`ralphman/scheduler_service/loop_runner.py::resolve_loop_instructions`):

1. Board DB `loop_config` row (workspace layer) — **wins**
2. Global `loopPrompt` setting
3. `shared/prompts.py::DEFAULT_PROMPT`

The board DB row (`ralphman/data/board.db`, table `loop_config`, id=1)
currently holds a stale prompt that says "You have six tools" and never
mentions the Tree-sitter code tools. It shadows the other two layers
(which do mention them). Because the row differs from
`LEGACY_LOOP_PROMPT` (the old four-tool text), the seed logic in
`ralphman/board/cards.py::_seed_loop_config` treats it as user-owned and
never replaces it.

Goals 13A/13B add a registry-driven nudge block that is appended at prompt
build time, which mitigates this. But the base prompt text should also
be accurate: a prompt that says "You have six tools" when the model
actually receives twelve is confusing and wastes the model's trust.

## What to do

### 1. Update the board DB `loop_config` row

Update the row in `ralphman/data/board.db` to match the current
`shared/prompts.py::DEFAULT_PROMPT` (or the `loopPrompt` setting text,
whichever is the intended current default). The row should:
- List all tools the loop registry actually offers (run_command,
  read_file, write_file, edit_file, search_file, code_outline,
  code_symbol_at, code_find_def, code_find_node, code_edit_node,
  code_wrap_node, progress_update).
- Include the code-tools guidance paragraph (or a pointer to the nudge
  block that Goals 13A/13B add).
- Be consistent with `shared/prompts.py::DEFAULT_PROMPT`.

Write a small migration script or use the existing seed mechanism. The
cleanest approach: update `_seed_loop_config` so that when the current
row matches a known-stale pattern (e.g., contains "You have six tools"
or "You have five tools"), it is replaced with the current default. This
is similar to the existing `LEGACY_LOOP_PROMPT` check but for the
intermediate stale versions.

Alternative (simpler): just UPDATE the row directly in the DB as a
one-time fix, and add a test that the seed logic replaces known-stale
prompts. Choose whichever is more maintainable.

### 2. Update `LEGACY_LOOP_PROMPT` handling

The current `LEGACY_LOOP_PROMPT` in `ralphman/settings/defaults.py` is
the original four-tool prompt. The seed logic replaces the row only when
it matches this exact text. Add a second known-stale pattern (the
six-tool prompt) so the seed replaces it too. Or: change the seed logic
to replace the row whenever it does NOT contain "code_outline" (i.e.,
any prompt that predates the code tools is considered stale).

The second approach is more robust: any prompt text that doesn't mention
the code tools is stale, because the code tools are now part of every
loop registry. But be careful: a user might have intentionally written a
custom prompt without code tools. The safest heuristic: replace only
when the row matches a known-stale pattern (the six-tool text or the
five-tool text), not any arbitrary custom prompt.

### 3. Update the `loopPrompt` setting default

The `loopPrompt` default in `ralphman/settings/defaults.py` says "You
have eleven tools" (missing progress_update). Update it to match the
actual tool count and include all tools. This is the fallback when the
DB row is empty/missing.

### 4. Update `shared/prompts.py::DEFAULT_PROMPT`

Ensure DEFAULT_PROMPT lists all twelve tools accurately and the
code-tools paragraph is consistent with the nudge block from Goals 13A/13B. If
03 removes the code-tools paragraph from DEFAULT_PROMPT (letting the
nudge carry it), make sure DEFAULT_PROMPT still lists the tools in the
"You have N tools" section.

### 5. Tests

- Test that `_seed_loop_config` replaces a known-stale six-tool prompt
  with the current default.
- Test that `_seed_loop_config` does NOT replace a genuinely custom
  prompt (one that doesn't match any known-stale pattern).
- Test that `resolve_loop_instructions` returns the DB row when it's
  current (not stale).
- Update any existing tests that assert on prompt text or tool counts.

## Constraints

- Do NOT break the existing seed logic for genuinely custom prompts.
- The DB update must be safe: use the existing `_board()` context
  manager, not raw sqlite3.
- Follow AGENTS.md: no goal/file numbers in comments, full test suite
  before completing.
- This goal depends on Goals 13A/13B being done first (or at least the nudge
  generator existing), so the DEFAULT_PROMPT text is consistent.

## Verification

- `python run_tests.py` (full suite) passes.
- Query the board DB: `SELECT prompt FROM loop_config WHERE id=1` and
  verify it mentions code tools.
- Run a loop iteration and check the system prompt in `.ralph/` logs
  contains the code-tools guidance.
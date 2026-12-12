# Goal 12 — Add tool-usage guidance to the review pipeline prompts

## Problem

The review pipeline's agents run through the same loop engine as the
scheduler's goals, but their system prompts come from a different
source and carry none of the tool-usage guidance the loop prompt has.

Trace of where review pipeline prompts come from:

1. **Review steps** — `settings["reviewPipeline"]` (settings file
   `ralphman/data/settings.json`, default in
   `ralphman/settings/defaults.py` `DEFAULTS["reviewPipeline"]`).
   Each step has a `name` and a `systemPrompt`. Resolution goes
   through `ralphman.settings.validation.resolve_review_pipeline`
   (global layer only today; workspace/per-feature layers are
   documented future work). The step's `systemPrompt` is passed as
   `instructions` to the agent runner
   (`ralphman/coordinator/pipeline.py` `_run_step` -> `_invoke_agent`).
2. **Consolidation agent** — `_CONSOLIDATION_PROMPT`, a hardcoded
   constant in `ralphman/coordinator/pipeline.py` (not settings).
3. **Assembly** — the runner calls the loop engine
   (`ralphman/loop/engine.py` `run_loop`), which builds the system
   prompt via `ralphman/loop/context.py` `build_system_prompt`:
   `base = (instructions or "").strip() or DEFAULT_PROMPT`, then
   appends the guidance section (promptFiles, e.g. AGENTS.md), run
   context, goal, and progress record.

The consequence: because the review steps always supply a non-empty
`systemPrompt`, the loop's `DEFAULT_PROMPT` (which contains the full
Tree-sitter tool guidance: `code_outline`, `code_symbol_at`,
`code_find_def`, `code_find_node`, `code_edit_node`, `code_wrap_node`,
the prefer-structured-tools-over-shell rule, and the "commit to one
hypothesis per search" rule) is **never used** by review agents. The
reviewer prompts are one or two sentences with no tool guidance at
all — so reviewers fall back to grep/sed chains and fragmented reads,
the same pathology the chat prompt has (goal 11).

Note the settings file's `reviewPipeline` copies are currently
byte-identical to the `defaults.py` copies, so both layers need the
update (same duplication pattern as goal 10/11).

## Scope

1. **Update the default review step prompts** in
   `ralphman/settings/defaults.py` (`DEFAULTS["reviewPipeline"]`):
   append the tool-usage guidance to each step's `systemPrompt` —
   the same guidance text goal 11 adds to the chat prompt (prefer
   `search_file` with context lines over grep/sed chains; prefer the
   Tree-sitter tools for Python files: `code_outline` to understand
   structure, `code_find_def` to locate definitions, `code_find_node`
   for shape searches, `code_symbol_at` for line context,
   `code_edit_node` over `edit_file` for whole-definition edits;
   commit to one hypothesis per search — after 2-3 searches for the
   same concept, stop and read the likely region directly with
   `read_file`; when fragments of the same region have been read more
   than once, read the whole region in one `read_file` call instead
   of slicing). Keep each step's role-specific text (architecture vs
   code reviewer) intact; the tool guidance is appended, not
   substituted.
2. **Update the live settings file** `ralphman/data/settings.json`
   `reviewPipeline` copies to match the new defaults (they are
   currently identical copies; keep them in sync).
3. **Consider the consolidation prompt** (`_CONSOLIDATION_PROMPT` in
   `ralphman/coordinator/pipeline.py`): it runs with the same tool
   set but its job is `propose_goal` calls, not code editing. Decide
   whether it needs any tool guidance (likely minimal — it does not
   read code — but the decision should be explicit, not accidental).
4. **Single-source the review step prompts** if cheap: the
   defaults.py copies and the settings.json copies are duplicated
   text. If goal 10's consolidation pattern applies (one canonical
   constant, settings file as override), apply it here too; otherwise
   note the duplication as a known sync burden.
5. **Tests**: update/extend the settings-defaults and pipeline tests
   that assert on the review step prompts (e.g.
   `ralphman/tests/test_settings_defaults.py`,
   `ralphman/tests/coordinator_helpers.py` and the pipeline tests) so
   they assert the guidance is present in each step's prompt. The
   settings-parity test (`test_settings_parity.py` ChannelParityTest)
   must keep passing — reviewPipeline is server-side only and must
   not leak into the loop CLI settings.

## Out of scope

- Changing `resolve_review_pipeline`'s layering (workspace/per-feature
  overrides remain future work).
- Changing the loop engine's `build_system_prompt` assembly order.
- The chat prompt (goal 11) and the loop prompt (already has the
  guidance).

## Dependencies

- Goal 11 (chat prompt tool guidance) — the guidance text should be
  consistent across chat and review prompts; ideally goal 11 factors
  the guidance into a shared constant that this goal reuses.
- Goal 10 (single-source pattern) — if the consolidation lands first,
  follow the same pattern for the review step prompt duplication.
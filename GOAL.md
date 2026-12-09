# Goal A: Loop instructions from settings, flowing into the workspace DB

The loop's instructions (the system prompt) are currently hard-coded in
`ralph/prompts.py` (`DEFAULT_PROMPT`) with a file-based override
(`PROMPT.md` in the workspace, read by `build_system_prompt`). The goal
is to make the instruction text a **setting** (global layer) that flows
into the **workspace database** when the workspace/board is created, so
the loop reads its instructions from SQLite like everything else. This
is the first layer of a planned two-layer design: global settings now,
a workspace-specific settings screen (overriding the global layer) later
when workspace creation and configuration exist.

Depends on Goal 0 (`00-decouple-ralph2-from-v1.md`): the v2 loop must
already own its prompts/context modules and import nothing from `ralph/`.

## What to build

1. **Global settings channel: `loopPrompt`.**
   - Add `loopPrompt` to `DEFAULTS` in `ralphman/settings.py`, carrying
     the real instruction text (the content of today's `DEFAULT_PROMPT`,
     adapted: it must describe the v2 tool set and must not reference
     `PROGRESS.md` — progress wording is Goal C's job; for now keep the
     existing progress-file wording out and note the pending change, or
     keep it minimal and factual).
   - Add validation (non-empty string; length cap — suggest 64 KB) in
     `validate_settings`, and a textarea in the settings UI
     (`ralphman/static/partials/view-settings.html`, `settings.js`,
     `main.js`) following the existing `chatSystemPrompt` pattern.
   - Respect the parity contract: `ralphman/tests/test_settings.py`
     (`ChannelParityTest`) requires every key to have a matching channel.
     `loopPrompt` is long text — a CLI flag is impractical; either
     exempt it from the CLI channel explicitly in the parity test (with
     a comment saying why) or support `--prompt-file <path>`. Pick one
     and make the test pass.

2. **Workspace DB: instructions table.**
   - Append a new migration (version 6) to `ralphman/migrations/board_migrations.py`
     creating a `loop_config` table in `BOARD_SCHEMA` (single row,
     `id = 1`, columns at least `prompt TEXT`, `updated REAL`).
     Append-only; never edit shipped migrations.
   - Seed the row from the global `loopPrompt` setting when the board DB
     is created/migrated (the seed can happen in `BoardStore`
     construction or a small helper — the workspace DB must always have
     a prompt row once the board exists).
   - Add a step-up test in the migrations test file (migrate from v5,
     check the table and the seed behaviour).

3. **Read path into the loop.**
   - `ralphman/scheduler_service.py::_build_loop_settings` (or
     `_run_card_loop`) resolves the instruction text: **workspace DB row
     → global settings `loopPrompt` → `DEFAULT_PROMPT` fallback**. Put
     this resolution in one function so the later workspace-settings
     layer can slot in as `workspace value ?? global value ?? default`
     without touching the engine.
   - `ralph2/engine.py` gains an `instructions` parameter on `run_loop`
     (string). The v2 system-prompt builder (owned by v2 since Goal 0)
     uses it in place of reading `PROMPT.md`. When `instructions` is
     empty/None, fall back to the v2 default prompt text.
   - The `PROMPT.md` file read goes away from the v2 path (v1 keeps its
     own file-based builder — untouched).

## Acceptance criteria

- [ ] `loopPrompt` exists in `DEFAULTS`, validation, the settings JSON
      store, and the settings UI; the parity test passes (with the
      documented CLI decision).
- [ ] The board DB schema has the `loop_config` table (migration 6,
      append-only) and a seeded prompt row; step-up test passes.
- [ ] Editing `loopPrompt` in the settings UI changes the system prompt
      the next loop iteration receives (verifiable via the
      `system_prompt` event in a card's goal DB).
- [ ] The resolution order workspace DB → global settings → default is
      implemented in one place and unit-tested (including the fallbacks).
- [ ] `run_loop` accepts `instructions`; with it set, the emitted
      `system_prompt` event contains that text and no `PROMPT.md` read
      occurs on the v2 path.
- [ ] The v1 loop is untouched: no changes under `ralph/`, v1 tests pass.
- [ ] Full test suite passes.

## Additional information

- Precedent: `chatSystemPrompt` is already a global settings default
  that flows into the chat system prompt. `loopPrompt` is the same shape
  one level down.
- The unused `goal.prompt` column in each card's goal DB is deliberately
  **not** used here — per-card instruction overrides are a possible
  third layer, out of scope until actually wanted.
- The workspace-settings screen (second layer) is a later goal; this
  goal only needs to make the resolution point a single function so that
  goal is additive.
- When real workspace creation lands, "workspace DB" likely means one
  board DB per workspace root; `paths.configure()` and
  `BoardStore(board_path=...)` already parameterise that, so the schema
  work here survives the move.

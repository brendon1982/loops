# Goal: Wire prompt-file injection into v2 loop and chat

Connect the `guidance_sections()` helper (goal 11) to the two prompt
assemblers. Concatenation only — no placeholder/binding engine.

## What to build

1. **V2 loop** — `build_system_prompt()` in `ralphman/loop/context.py`:
   insert a guidance section after the base instructions and before
   `# Run context`:

   ```text
   ## Project guidance
   {projectGuidanceHint}

   ### AGENTS.md
   {file contents}
   ```

   The engine must pass the resolved `promptFiles` / `promptFileLimit` /
   `projectGuidanceHint` settings through to the builder (trace how
   `instructions` is already threaded from the scheduler and follow the
   same path). If `promptFiles` is empty or no file exists, omit the
   whole `## Project guidance` section.

2. **Chat** — `ralphman/chat_engine.py`: append the same
   `## Project guidance` section (hint + files) at the very end of the
   system prompt, after the existing `COMPACT_TOOL_NOTE` append, so it
   survives a user-configured `chatSystemPrompt`. Re-read the files
   every turn (same freshness as the compact note). Omit the section
   when empty.

3. **Settings UI** — `ralphman/static/partials/view-settings.html` and
   `ralphman/static/js/settings.js`, following the existing
   `progressPromptLimit` field pattern:
   - `promptFileLimit`: number input (min 1000).
   - `projectGuidanceHint`: text input.
   - `promptFiles`: a simple newline- or comma-separated text input is
     fine (no list widget needed).
   Add populate/collect/validation entries mirroring the existing
   fields.

4. **Tests** — extend/adjust loop context tests and chat prompt tests:
   guidance section present when files exist, absent when empty,
   ordering (after base instructions / after compact note), custom
   `chatSystemPrompt` still gets the section.

## Steps

1. Read `ralphman/loop/context.py`, `ralphman/chat_engine.py`
   (`chat_system_prompt`, `build_chat_messages`, compact-note append),
   and the settings UI files first.
2. Implement loop wiring, then chat wiring, then UI, then tests.
3. Run the loop context tests, chat tests, and settings tests; all must
   pass.
4. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- Do not touch the v1 loop (`ralph/`) — it is frozen.
- Keep new/edited files under 500 lines where practical.
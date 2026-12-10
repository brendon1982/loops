# Goal 18: Progress discipline — prompt layers and settings UI

Teach the loop to keep its progress record small in the first place:
prevention instructions in both prompt layers (the standing rules and
the end-of-iteration phase message), the `loopPrompt` default updated
across all resolution layers, and `progressPromptLimit` surfaced in
the settings UI. V2 only — v1 is frozen.

Depends on: goal 17 (the setting and the recovery marker must exist
before the prompts reference them).

## Context — the prompt/instruction layers (all must be updated)

The v2 loop's instruction text resolves through three layers
(`ralphman/scheduler_service.py::resolve_loop_instructions`):

1. **Board DB `loop_config` row** (workspace layer) — seeded at board
   creation from the global `loopPrompt` setting
   (`ralphman/board.py::_seed_loop_config`); the row wins over the
   setting once it exists.
2. **Global `loopPrompt` setting** (`ralphman/settings.py` DEFAULTS →
   settings file → settings UI).
3. **`shared/prompts.DEFAULT_PROMPT`** (engine fallback).

The end-of-iteration instruction is a **separate** message:
`shared/prompts.py::progress_message(steps)` — not part of
`DEFAULT_PROMPT`. The prevention discipline must land in both.

**No existing data concern**: the user has not used the feature yet,
so there are no customised `loop_config` rows to preserve — the seed
and default can simply be overridden. (If rows exist at implementation
time, replace only rows still holding the verbatim old default; never
touch user-customised rows.)

## Context — the existing patterns to copy

- `shared/prompts.py`: `DEFAULT_PROMPT` (standing rules) and
  `progress_message()` (end-of-iteration phase).
- `ralphman/settings.py`: `loopPrompt` DEFAULTS text; the
  `boardQueryLimit` precedent for settings-UI fields.
- `ralphman/static/partials/view-settings.html`,
  `ralphman/static/js/main.js`, `ralphman/static/js/settings.js`:
  the settings-screen pattern (element registry, load/save mapping,
  client-side validation).
- `ralphman/tests/settings.test.js` and the Python settings tests.

## What to build

1. **`DEFAULT_PROMPT` (and the `loopPrompt` DEFAULTS text)**: add a
   standing rule along the lines of — keep the progress record under
   the prompt limit; condense older sections rather than appending
   indefinitely; when the truncation marker appears in the record, run
   the recovery procedure (read the full record via `progress_update`
   mode `read`, assess, replace with a condensed version) before
   continuing work. Keep the wording consistent with goal 17's marker.

2. **`progress_message()`**: add the same discipline to the
   end-of-iteration phase — if the record is long, condense earlier
   sections in this phase instead of only appending; the record must
   stay under the limit.

3. **`loop_config` seed**: update the seeded default so fresh boards
   get the new prompt. Per the no-existing-data decision, simply
   override; if any row holds the verbatim old default at
   implementation time, replace it (do not preserve it); never touch
   rows that differ from the old default.

4. **Settings UI**: expose `progressPromptLimit` (number input,
   client-side validation mirroring the Python rule: integer >= 1000)
   in the settings view, following the `boardQueryLimit` pattern
   (view-settings.html, main.js registry, settings.js load/save).

5. **Tests**:
   - Python: `DEFAULT_PROMPT` and the `loopPrompt` default contain the
     new discipline text; `progress_message()` contains the condense
     instruction; the seed writes the new default (and replaces a
     verbatim-old-default row if one exists).
   - JS: extend `ralphman/tests/settings.test.js` for the new field.

## Acceptance criteria

- [ ] Both prompt layers carry the keep-the-record-small discipline,
      consistent with goal 17's recovery marker.
- [ ] Fresh boards seed the new prompt; the global `loopPrompt`
      default is updated.
- [ ] `progressPromptLimit` is editable in the settings UI with
      validation.
- [ ] Python and JS tests pass; the full test suite passes.

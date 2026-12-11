# Goal 48 progress

Status: complete and committed (bc7a76f "Goal 48: contextWindow setting +
context_usage event on the chat bus"). No further work needed; the next
iteration should only verify (run `python run_tests.py`) or move on to the
next goal.

## Done

1. **`contextWindow` setting** (default 128000), following the `maxTokens`
   pattern in every channel:
   - `ralphman/loop/settings.py`: `context_window: int = 128000` field.
   - `ralphman/settings.py`: `DEFAULTS["contextWindow"]`, added to
     `_INT_FIELDS`, range check (`>= 1`), and `build_ralph_args` emits
     `--context-window`.
   - `ralph/cli.py`: `--context-window` flag with `RALPH_CONTEXT_WINDOW`
     env var and `>= 1` validation.
   - UI: `setting-context-window` input in
     `ralphman/static/partials/view-settings.html`; element map, field
     list, populate, save payload, and client-side validation in
     `ralphman/static/js/settings.js`.

2. **`context_usage` event** in `ralphman/chat_engine.py`:
   - New `_emit_context_usage(emit, chat_id, usage, settings)` helper;
     called right after every model call in `run_chat_turn`'s loop.
   - Payload: `{"chatId", "promptTokens", "completionTokens",
     "contextWindow", "percent"}` with `percent = round(promptTokens *
     100 / contextWindow)`.
   - Skips entirely when usage is missing/None or has no usable
     `prompt_tokens`, or when `contextWindow` is not a positive int.
   - Turn lifecycle events untouched; the event rides the same `emit`
     path (per-chat bus channel) as `message` / `turn_completed`.

3. **Tests:**
   - `ralphman/tests/test_settings.py`: default value, range check,
     store round-trip, `build_ralph_args` (defaults + custom), and
     `ChannelParityTest.EXPECTED` entry for `context_window`.
   - `ralphman/tests/test_chat_engine.py`: usage-carrying fake publishes
     one `context_usage` per model call with the exact payload (percent
     33 for 42133/128000); window taken from settings; fake without
     usage publishes nothing.
   - `ralphman/tests/settings.test.js`: populate, save payload, and
     reject-below-1 cases for `contextWindow`.

## Verification

- `python -m unittest ralphman.tests.test_chat_engine ralphman.tests.test_settings` — OK.
- `python run_tests.py` — 12/12 test files passed (JS suite 61/61).
  (One transient `test_coordinator` failure on the first full run did
  not reproduce; the module passes standalone and on re-run.)
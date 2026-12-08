# Progress

## Iteration: chat system prompt setting — COMPLETE

Implemented the "chat system prompt" setting for RalphMan chat:

- **Setting** (`ralphman/settings.py`): added `chatSystemPrompt` to the
  settings defaults (the built-in prompt), with validation (must be a
  string, trimmed; empty allowed → falls back to the built-in default).
- **Flow-through** (`ralphman/chat_engine.py`): new `chat_system_prompt()`
  helper reads the setting (blank/missing → built-in default);
  `build_chat_messages()` now takes the settings dict and uses it for the
  system message, so every turn — including the first turn of a brand-new
  chat — flows the configured prompt to the model. `run_chat_turn` passes
  the settings through.
- **UI**: added a "Chat system prompt" textarea to the settings form
  (`index.html`, `main.js`, `settings.js` render/collect, CSS in
  `layout.css`).
- **Tests**:
  - Python: `test_settings.py` (defaults, validation, roundtrip) and
    `test_chat_engine.py` (configured prompt sent first, blank falls back,
    new chat uses configured prompt, helper behaviour).
  - JS: `settings.test.js` (field populated from GET, trimmed value sent
    in save payload, reset restores default).

Verification:
- `python -m unittest discover -s tests` in `ralphman/`: 103 tests OK.
- `node tests/run-all.js` in `ralphman/`: 9/9 files, all tests passed.
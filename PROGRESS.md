# Progress

## Goal 5: Inject the current chat's title and id into the chat system prompt

Status: COMPLETE (all tests pass via `run_tests.py`, 11/11 files).

### Changes

- `ralphman/chat_engine.py`
  - Added `resolve_chat_context(store, chat_id)` returning
    `Current chat: "<title>" (id: <chat_id>)`; returns "" when the
    lookup fails (chat vanished mid-turn) so the turn degrades
    gracefully.
  - `build_chat_messages` gained an optional `chat_context` parameter
    appended to the system message. The classifier calls it without the
    parameter, so its trimmed history is unaffected.
  - `run_chat_turn` resolves the context per turn (after loading
    history) and passes it to `build_chat_messages`, so renames from a
    previous turn are reflected.
  - `CHAT_SYSTEM_PROMPT` extended with the rename sentence: "The
    current chat's title is provided in the system context; use the
    chat_rename tool to rename it when the user asks."
- `ralphman/settings.py`
  - Default `chatSystemPrompt` kept in sync with the fallback.
- `ralphman/tests/test_chat_engine.py`
  - New tests: system message contains title + id; rename from a
    previous turn reflected; vanished chat omits the line without
    crashing; rename sentence present in the default prompt.
  - `test_default_system_prompt_names_no_specific_tools` scoped to
    exclude `chat_rename` (the one name the prompt must point at).
  - Two existing exact-equality prompt tests updated to
    startswith + context-line assertion.

### Acceptance criteria

- [x] Every chat agent sees its chat's title and id in the system
      context without any tool call, from any working directory.
- [x] The prompt points the agent at `chat_rename` for renaming.
- [x] The classifier is unaffected (no chat_context passed; suite green).
- [x] All existing tests pass (`run_tests.py`: 11/11 files).
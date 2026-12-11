# Goal 48: `contextWindow` setting + `context_usage` event

Depends on goals 46 and 47 (usage captured and persisted on assistant
messages).

The chat needs to know two things to show context pressure: how many
tokens the last call used (goals 46/47) and the size of the model's
context window. There is no standard API field for the window size
(`/models` returns ids, not context lengths), so it becomes a user
setting. This goal adds the setting and publishes the usage over the
chat's SSE bus.

## What to build

1. **`contextWindow` setting.** Follow the exact pattern of
   `maxTokens`:
   - default in `ralphman/loop/settings.py` (suggest 128000),
   - a field in the settings UI (`ralphman/static/js/settings.js` and
     its partial markup),
   - validation in the settings save path (positive integer),
   - the corresponding CLI flag/env var in `ralph/cli.py` if that is
     the established pattern for settings.

2. **`context_usage` event.** In `ralphman/chat_engine.py::
   run_chat_turn`, after each model call whose response carried usage,
   publish on the chat's bus channel:

   ```json
   {"chatId": "...", "promptTokens": 42133, "completionTokens": 512,
    "contextWindow": 128000, "percent": 33}
   ```

   - `percent` is `promptTokens / contextWindow`, rounded, computed
     server-side so the UI stays dumb.
   - When usage is unknown (fake clients, endpoints that omit it),
     skip the event entirely — never emit zeros or garbage.
   - Emit after every model call within a turn (the series is the
     point), not just at turn end.

3. **Tests:**
   - setting default, validation, and round-trip through the settings
     store;
   - `run_chat_turn` with a fake `chat_fn` returning usage publishes
     `context_usage` with the right payload (including percent) after
     each model call;
   - a fake without usage publishes nothing.

## Constraints

- Do not change turn lifecycle events or their payloads.
- The event goes on the existing per-chat bus channel
  (`events.bus.publish(chat_id, ...)`), same as `message` /
  `turn_completed`.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- `contextWindow` is configurable and validated like `maxTokens`.
- Every model call with known usage publishes a correct
  `context_usage` event; unknown usage publishes nothing.
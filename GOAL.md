# Goal F4: Context-pressure nudge — trigger compaction before the wall

Final goal of the compaction series (F1–F4). Depends on F2 (the
`compact` tool) and F3 (stripping works).

Goals 48/49 already publish `context_usage` (prompt tokens vs the
`contextWindow` setting) and render the meter. This goal closes the
loop: when context pressure crosses a threshold, the engine nudges
the model to compact *before* the conversation hits the wall — and
the user can trigger it by asking.

## What to build

1. **Threshold nudge** (`ralphman/chat_engine.py::run_chat_turn`):
   before each model call, if the last known usage percent is at or
   above a threshold (new setting `compactAtPercent`, default ~80,
   following the `contextWindow`/`maxTokens` settings pattern), inject
   a user-style message into the API list (and the transcript, so the
   user sees why): something like "Context is at 82% of the window.
   Call the compact tool to summarize and drop old tool results before
   continuing." Injected at most once per turn (a flag), and skipped
   entirely when there is nothing compactable (no tool results older
   than the keep-recent guard).

2. **System-prompt line:** append to the chat system prompt (via
   `chat_system_prompt` or the chat-context line) a short note that a
   `compact` tool exists for managing context, so the model knows to
   reach for it when the user asks ("compact this conversation") or
   when nudged.

3. **User-initiated path:** no new server route. The user asks the
   model ("please compact the conversation") and the system-prompt
   note plus the tool make that work. Document this in the goal's
   completion comment; a dedicated UI button is explicitly out of
   scope.

4. **Meter feedback:** after a compaction the next `context_usage`
   event shows the dropped percent — verify the meter visibly recovers
   (no code change expected; if the percent is computed from stale
   usage, fix the computation to use the post-compaction call's
   usage).

5. **Tests:**
   - nudge injected when percent >= threshold, not below it;
   - nudge injected at most once per turn;
   - nudge skipped when nothing is compactable;
   - setting default/validation for `compactAtPercent`;
   - the system prompt mentions the compact tool.

## Constraints

- The nudge is advisory: the model decides whether to compact. Never
  force-compact server-side in this goal.
- Do not change the `context_usage` event contract.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- A chat approaching its context window gets at most one nudge per
  turn telling the model to compact, the model knows the tool exists,
  and after compaction the meter shows the recovered headroom.
# Goal 63: Flow token usage into loop and agent model_message events

Depends on goal 46 (already done: `shared/api_client.py::chat` attaches
`message["usage"]`, or None when the response omits it).

The chat persists and publishes usage (goals 47–49), but the other two
model-call paths in RalphMan drop it: the loop engine and the agent
runner both call `chat()` and emit a `model_message` event carrying
only `{content, tool_calls}`. The usage is right there on the returned
message and is discarded.

Design decision (settled): usage goes **inside the `model_message`
payload**, not as a sibling field on the event row. Every sink stores
event payloads as JSON (board.db `events.payload`, pipeline events,
SSE replays, log exports), so an additive payload key travels
everywhere for free with no schema changes.

## What to build

1. **Loop engine** (`ralphman/loop/engine.py`, the `model_message`
   emit around line 461): include `"usage": message.get("usage")` in
   the payload. When usage is absent the key is present with value
   None (matching the api_client contract) — readers treat None as
   "unknown".

2. **Agent runner** (`ralphman/agent/runner.py`, the `model_message`
   emit in `_run_iteration`): same change.

3. **Tests:**
   - loop engine with a fake chat returning usage: the `model_message`
     event payload carries it;
   - loop engine with a fake chat returning no usage: payload carries
     `usage: None` and nothing else changes;
   - same two cases for the agent runner.

## Constraints

- No schema changes anywhere; payload-only.
- Do not change the event kinds, ordering, or any other payload key.
- Fake test chat clients return bare dicts — the `.get("usage")` path
  must keep them working unchanged.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- Both engines' `model_message` events carry `usage` (dict or None)
  through to their sinks (goal DB events, pipeline events) and SSE
  replays.
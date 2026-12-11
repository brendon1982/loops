# Goal 46: Capture `usage` in the shared API client

The chat stops working when it hits the model's context window, with
no visibility into how much context is being used. The first step of
surfacing context usage is getting the numbers at all: OpenAI-
compatible `/chat/completions` responses include a `usage` object
(`prompt_tokens`, `completion_tokens`, `total_tokens`), and
`shared/api_client.py::chat` currently discards it — it returns only
`choices[0].message`.

## What to build

1. **Surface usage from `chat()`.** Change `shared/api_client.py::chat`
   so callers can see the response's `usage` object alongside the
   assistant message. Preferred shape: return the message dict with a
   `usage` key attached (e.g. `{"content": ..., "tool_calls": ...,
   "usage": {...}}`), or a small result wrapper — pick whichever keeps
   the existing call sites simplest. The `usage` value must be the raw
   dict from the response (or None when the response omits it).

2. **Backward compatibility is the hard constraint.** `chat()` is
   called by three engines:
   - `ralphman/chat_engine.py::run_chat_turn` (the chat),
   - `ralphman/loop/engine.py` (the Ralph loop),
   - `ralphman/agent/runner.py` (the bounded agent runner, via
     `_make_default_chat`).
   Tests across all three inject fake `chat_fn`s that return bare
   message dicts with no `usage` key. Every consumer must treat a
   missing `usage` as "unknown" and never crash. This goal only
   *captures* usage — persisting it (goal 47) and emitting events
   (goal 48) are separate goals; do not wire those here.

3. **Tests** (extend the existing api_client tests):
   - usage is captured and returned when the response includes it;
   - a response without `usage` yields no usage (None / absent key),
     and the message itself is unchanged;
   - the loop engine and agent runner still work unchanged with fake
     chat clients that return bare message dicts (no usage).

## Constraints

- `shared/api_client.py` is registry-neutral and must not import
  `ralphman/` or `tools/`.
- Do not change the request payload, retry behaviour, or model
  resolution.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- `chat()` returns usage when the endpoint provides it; all three
  engines and their tests are unaffected when it doesn't.
- New tests cover both the present and absent cases.
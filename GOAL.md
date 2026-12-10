# Goal 22: Model fallback in the shared API client

When no model is configured (`settings["model"]` is empty), the loop
engine sends `model: ""` to `/v1/chat/completions` and the request
fails with `model_not_found`. The chat engine works around this with a
bespoke fallback (`_resolve_default_model` in `ralphman/chat_engine.py`);
the loop engine has no fallback at all. The fallback belongs in the
shared code path so every caller gets it.

## Context — the current state

- `shared/api_client.py` is the canonical OpenAI-compatible client:
  `api_request()`, `resolve_model()`, and `chat()`. It is
  registry-neutral (imports nothing from `ralph/` or `ralphman/`).
- `resolve_model(base_url, api_key, requested)` already implements
  "use `requested` if non-empty, else query `/v1/models` and take the
  first model" — but it raises `SystemExit` when no models are
  returned.
- `chat()` takes `model` as a required parameter and never validates
  it; an empty model goes straight into the request payload.
- Call sites today:
  - `ralphman/chat_engine.py` (~line 159): reads `settings["model"]`,
    and when empty calls `_resolve_default_model()` (a thin wrapper
    around `shared.api_client.resolve_model`). Works.
  - `ralphman/scheduler_service.py::_build_loop_settings`: passes
    `data["model"]` (empty) straight into `Settings`; the loop's
    `_make_default_chat` factory then calls `chat()` with `model=""`.
    Fails with `model_not_found`.
  - `ralphman/agent/runner.py`: its own default chat factory — check
    whether it has the same gap and align it.

Observed on 2026-12-10: the "Hello world file feature" goals failed
with `RuntimeError: ... HTTP 404 ... The model '' does not exist`
while the chat engine worked against the same endpoint.

## What to build

1. **Fallback inside `shared.api_client.chat()`**: when `model` is
   falsy, resolve it via `resolve_model(base_url, api_key, "")`
   before making the request. One place, every caller benefits.

2. **Cache the resolved model per `base_url`** in the module (a simple
   dict). The loop calls `chat()` once per iteration; without a cache
   every call pays an extra `/models` round-trip. Settings changes are
   rare and a server restart clears the cache. (If a settings-change
   invalidation hook is trivial to add, add it; otherwise document
   that a restart is required.)

3. **Replace `SystemExit` with a proper exception.** `resolve_model`
   currently raises `SystemExit("no models returned by /v1/models;
   pass --model")` when the endpoint returns no models. `SystemExit`
   inside a library called from the scheduler's worker thread kills
   the thread silently — the goal would hang in `wip` until crash
   recovery. Define a dedicated exception (e.g. `ModelResolutionError`,
   subclassing `RuntimeError`) and raise it instead. Update any caller
   that catches `SystemExit` (check `ralph/main.py` and the CLI paths —
   they may want to keep the friendly CLI message by catching the new
   exception and printing it).

4. **The error must flow through to the goal record.** The failure
   path is: `chat()` raises → the loop engine's iteration fails →
   `run_loop` returns `LoopResult("failed", error=...)` → the
   scheduler's `_apply_result` moves the card to `failed` with the
   error string. Verify end-to-end that a model-resolution failure
   produces a readable error on the goal card (e.g. "no models
   available at <base_url>; configure a model in settings") and does
   NOT kill the scheduler thread or leave the card stuck in `wip`.
   If the loop engine currently lets exceptions escape `run_loop`
   instead of converting them to a failed `LoopResult`, fix that too —
   the scheduler must always get a result object.

5. **Delete the chat engine's bespoke fallback**: remove
   `_resolve_default_model` from `ralphman/chat_engine.py` and let
   `chat()` handle the empty model. Keep the chat engine's behaviour
   identical (it should resolve the same way, just via the shared
   path).

6. **Check the agent runner** (`ralphman/agent/runner.py`): its
   default chat factory should get the fallback for free once `chat()`
   resolves; verify and align if needed.

## Constraints

- `shared/api_client.py` stays registry-neutral: no imports from
  `ralph/` or `ralphman/`.
- No behaviour change when a model IS configured: the request payload
  is identical.
- Stdlib only; no new dependencies.
- The cache must be thread-safe (the scheduler worker thread and the
  chat thread can resolve concurrently) — a lock around the dict or
  `threading.Lock`-guarded access is fine.

## Tests

- Unit: `chat()` with `model=""` and a stubbed `api_request` returns
  models → the request payload carries the first model id.
- Unit: `chat()` with `model=""` and no models returned → raises
  `ModelResolutionError` (not `SystemExit`), with a readable message.
- Unit: the cache — two `chat()` calls with `model=""` hit `/models`
  only once (stub and count).
- Unit: `chat()` with a model configured → no `/models` call, payload
  unchanged.
- Integration-style: a loop run (default chat path) against a stubbed
  API that returns no models → `run_loop` returns a failed
  `LoopResult` with the resolution error in `error`; the scheduler
  would move the card to `failed` (assert the result object, not the
  thread behaviour).
- The chat engine's existing tests must still pass with the bespoke
  fallback removed.
- The full test suite must pass (`run_tests.py`).

## Acceptance criteria

- [ ] `shared.api_client.chat()` resolves an empty model via
      `/v1/models` (cached per base_url, thread-safe).
- [ ] No `SystemExit` from library code; a dedicated exception with a
      readable message is raised instead.
- [ ] A model-resolution failure flows through `run_loop` →
      `LoopResult("failed", error=...)` → the goal card's `error`
      field; the scheduler thread survives.
- [ ] The chat engine's `_resolve_default_model` wrapper is removed;
      its behaviour is unchanged.
- [ ] The agent runner's default path is verified.
- [ ] Full test suite passes.
# Progress

## Goal 22: Model fallback in the shared API client — COMPLETE

### Changes

- `shared/api_client.py`
  - Added `ModelResolutionError(RuntimeError)`; `resolve_model` raises it
    (readable message: "no models available at <base_url>; configure a
    model in settings or pass --model") instead of `SystemExit`.
  - `chat()` resolves a falsy `model` via `_resolve_cached_model()`
    before the request: per-`base_url` cache (`_model_cache` dict)
    guarded by a `threading.Lock` held across the `/models` round-trip
    (concurrent callers share one request). `clear_model_cache()` added
    as the settings-change invalidation hook (documented: restart also
    clears it).
  - No behaviour change when a model is configured (payload identical).
- `ralphman/chat_engine.py`: removed `_resolve_default_model`; the
  engine now passes the (possibly empty) model straight to
  `shared.api_client.chat`, which resolves it. Behaviour unchanged.
- `ralphman/loop/api.py`: re-exports `ModelResolutionError` and
  `clear_model_cache`.
- `ralph/main.py`: wraps the `resolve_model` call in
  `try/except SystemExit -> SystemExit(str(exc))` to keep the friendly
  CLI message. (v1 `ralph/api.py` still raises `SystemExit` — the v1
  island must stay self-contained and cannot import `shared/`; the
  except clause covers it.)
- `ralphman/loop/engine.py` / `ralphman/agent/runner.py`: verified —
  both already convert exceptions to failed `LoopResult`s, and both
  default chat factories go through `shared.api_client.chat`, so the
  fallback and the proper exception apply for free. The scheduler's
  `_apply_result` moves the card to `failed` with `result.error`.

### Tests

- `shared/tests/test_api_client.py`: `SystemExit` test replaced with
  `ModelResolutionError` assertions; new tests for empty-model
  resolution, no-models error, cache (one `/models` hit for two
  `chat()` calls), and configured-model (no `/models` call, payload
  unchanged).
- `ralphman/loop/tests/test_model_fallback.py` (new): integration-style
  — default chat path with `model=""` resolves via `/v1/models` and
  completes; no models → failed `LoopResult` with a readable
  `ModelResolutionError` message; exception is not `SystemExit`.
- Full suite: `python run_tests.py` → 11/11 test files passed.

### Notes

- `ralph/` (v1) is a frozen island: `tests/test_v1_island.py` forbids
  `ralph/` importing `shared/`, so v1 keeps its own `SystemExit`
  raising `resolve_model`; only the shared client got the new
  exception.

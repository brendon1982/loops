# Goal 00: Create the shared layer from ralph2's vendored copies

The project has three consumers of the inference API and the loop helper
modules: the v1 loop (`ralph/`), the v2 loop (`ralph2/`), and the RalphMan
chat (`ralphman/chat_engine.py`). Today the chat reaches into the v1
package for the API client and helpers, while v2 carries vendored copies
of the same modules (commit `6c08ea0`). This goal creates a neutral
shared layer, seeded from the ralph2 vendored copies, that every
consumer except frozen v1 can use.

This is the foundation goal: goals 01 and 02 depend on it. It changes no
behaviour anywhere — it only adds new modules and tests.

## What to build

1. **New package `shared/`** at the workspace root (sibling of `tools/`),
   with an `__init__.py` whose docstring states the dependency rule:
   `shared/` imports nothing from `ralph/`, `ralph2/`, `ralphman/`, or
   `tools/` registries; it is the neutral layer.

2. **`shared/api_client.py`** — seeded from `ralph2/api.py`:
   - `api_request(base_url, path, api_key, payload=None, timeout=600)`
     with the same retry/backoff behaviour (4 attempts, retry on
     429/500/502/503/504 and network errors).
   - `resolve_model(base_url, api_key, requested)` — ported from
     `ralph/api.py` (the v2 copy lacks it; the chat needs it).
   - `chat(base_url, api_key, model, messages, tools, max_tokens=...,
     temperature=0, tool_choice="auto")` — **registry-neutral**: the
     caller passes the tool list as a required `tools` parameter. There
     must be NO registry import inside this module.
   - The `DEFAULT_MAX_TOKENS` / `DEFAULT_TEMPERATURE` /
     `DEFAULT_TOOL_CHOICE` constants with their existing explanatory
     comments.

3. **`shared/duplicates.py`, `shared/normalization.py`,
   `shared/prompts.py`, `shared/constants.py`** — copies of the
   corresponding `ralph2/` modules, with the docstrings updated to say
   they are the shared canonical versions (no longer "vendored for v2").
   Content is otherwise identical.

4. **Tests**: `shared/tests/` (or `tests/test_shared_*.py`, matching the
   existing test layout) covering:
   - `api_request` retry/backoff against a fake transport (success,
     retryable HTTP codes, non-retryable codes, network errors,
     exhaustion).
   - `resolve_model` (requested model wins; first model from /models;
     error when none).
   - `chat()` sends the caller's tool list verbatim in the payload and
     returns the message dict.
   - The ported helper modules behave identically to their ralph2
     counterparts (spot-check the public functions).

## Acceptance criteria

- [ ] `shared/` exists with `api_client.py`, `duplicates.py`,
      `normalization.py`, `prompts.py`, `constants.py`, and tests.
- [ ] `shared/api_client.py` contains no import of any registry or of
      `ralph/`, `ralph2/`, `ralphman/`.
- [ ] `chat()` requires the `tools` argument; a test asserts the tool
      list appears verbatim in the request payload.
- [ ] All new tests pass; the full existing test suite still passes
      (nothing else changed).
- [ ] `ralph/` and `ralph2/` are untouched: `git status` shows no
      changes under those directories except the new `shared/` tree.

## Additional information

- The ralph2 vendored copies stay in place during this goal; goal 02
  removes them once the loop is rewired. Do not delete anything yet.
- `resolve_model` raises `SystemExit` in v1 when no models are returned;
  keep that behaviour in the shared copy (the chat already wraps it).
- The feeder runs goals in filename order; this goal must leave every
  suite green so the next goal can start from a clean state.

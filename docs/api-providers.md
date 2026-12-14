# API providers

How the system talks to a chat model, and how the provider is selected.

Every surface that needs a model — the chat engine, the v2 loop,
pipeline agents, and the chat classifier — goes through one resolver,
`shared/api_router.py`. The resolver picks between two clients that
implement the same contract, so call sites never learn which API
dialect answered.

## The pieces

```
                 provider setting ("openai-compatible" | "anthropic")
                              |
                              v
   call sites  -------->  shared/api_router.py  (the resolver)
   (chat turn,               |            |
    v2 loop,                 |            |
    agent run,               v            v
    classifier)     shared/api_client.py   shared/anthropic_client.py
                    (OpenAI-compatible)    (Anthropic Messages API)
                    POST /chat/completions POST /v1/messages
```

- **`shared/api_client.py`** — the OpenAI-compatible client. Posts to
  `{baseUrl}/chat/completions` with a `Bearer` key. This is the
  historical path; it is the fallback for any unknown or missing
  provider value.
- **`shared/anthropic_client.py`** — the Anthropic Messages API
  client. Posts to `{baseUrl}/v1/messages` with `x-api-key` and an
  `anthropic-version` header. It is self-contained (its own retry
  loop, its own model cache) but deliberately mirrors the OpenAI
  client's posture: same retryable codes (429/5xx), same backoff,
  same default token cap.
- **`shared/api_router.py`** — the resolver. Deliberately thin: no
  HTTP, no translation, no retry logic of its own. It only picks the
  client and fills in the API key for the anthropic path.

## The shared contract

Both clients accept OpenAI-shaped input and return the same
normalised dict, so call sites are protocol-blind:

```
chat(base_url, api_key, model, messages, tools,
     max_tokens=16384, temperature=0, tool_choice="auto")
  -> {"content": str, "tool_calls": [...] or None, "usage": {...}}
```

The anthropic client translates in both directions:

- **In** (OpenAI shape -> Messages API): `system` messages are
  extracted into the top-level `system` field; assistant
  `tool_calls` become `tool_use` blocks; `tool`-role messages become
  `user` turns with `tool_result` blocks; `image_url` data-URL parts
  become base64 `image` blocks; OpenAI function tool specs become
  flat `{name, description, input_schema}` tool defs.
- **Out** (Messages API response -> OpenAI shape): `text` blocks
  concatenate into `content`; `tool_use` blocks become OpenAI-shaped
  `tool_calls` entries (arguments as a JSON string, matching what the
  engines' `normalize_tool_calls` consumes); `usage` is mapped to the
  OpenAI token-count keys (`prompt_tokens` / `completion_tokens` /
  `total_tokens`).

## The setting

`provider` is a global setting (`ralphman/settings/defaults.py`,
default `"openai-compatible"`), validated against
`PROVIDER_CHOICES = ("openai-compatible", "anthropic")` in
`ralphman/settings/validation.py`, and exposed as a dropdown in the
settings UI (`ralphman/static/partials/view-settings.html`). It flows
to every surface:

- chat engine turn (`ralphman/chat_engine/turn.py`) reads
  `settings.get("provider")` and binds it into the default `chat_fn`;
- v2 loop (`ralphman/loop/api.py` + `loop/engine.py`) — the loop
  `Settings` dataclass carries `provider`, built by
  `coordinator/defaults.py` and `scheduler_service/loop_runner.py`;
- pipeline agents (`ralphman/agent/runner.py`) pass
  `provider=settings.provider`;
- chat classifier (`ralphman/chat_classifier.py`) binds
  `provider=settings.get("provider")` into its default `chat_fn`.

Every surface keeps its injected-fake seam (`chat_fn=`, `chat=`,
`_test_chat_fn`): an injected fake always wins over the resolver.

## API key resolution

- **OpenAI-compatible path**: the caller's key, unchanged. Callers
  typically resolve it from `RALPH_API_KEY` then `OPENAI_API_KEY`.
- **Anthropic path**: when the caller's key is empty, the resolver
  fills it via `anthropic_client.api_key_from_env()`, which prefers
  `ANTHROPIC_API_KEY`, then falls back to `RALPH_API_KEY`, then
  `OPENAI_API_KEY` — so a single configured key keeps working across
  providers.

## Model resolution

Both clients resolve an empty configured model the same way: query
the endpoint's models list and take the first model id.

- OpenAI-compatible: `GET {baseUrl}/models`.
- Anthropic: `GET {baseUrl}/v1/models` (flat `data` list of model
  objects).

The resolved default is cached per `base_url` (thread-safe, one
round-trip per endpoint); `clear_model_cache()` drops the cache after
a settings change. An endpoint with no models raises
`ModelResolutionError`.

## Adding a future provider

1. Add a client module next to the two existing ones, implementing
   the shared `chat` contract above (OpenAI-shaped in, normalised
   dict out). Keep it self-contained; mirror the retry posture.
2. Add the provider value to `PROVIDER_CHOICES` in
   `ralphman/settings/validation.py` and to the settings UI dropdown.
3. Extend `shared/api_router.py` with a branch for the new value.
   Keep the resolver thin — no HTTP or translation there.
4. No call-site changes are needed: they already pass the provider
   value through.

The v1 CLI (`ralph/api.py`) is frozen and intentionally not
provider-aware; it always uses the OpenAI-compatible client.
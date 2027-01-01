# API providers

How the system talks to a chat model, and how the provider is selected.

Every surface that needs a model — the chat engine, the v2 loop,
and the chat classifier — goes through one resolver,
`src/ralphman/shared/api_router.py`. The resolver picks between three clients that
implement the same contract, so call sites never learn which API
dialect answered.

## The pieces

```
        provider setting ("openai-compatible" | "anthropic" | "openai-responses")
                              |
                              v
   call sites  -------->  src/ralphman/shared/api_router.py  (the resolver)
   (chat turn,               |            |            |
    v2 loop,                 |            |            |
    agent run,               v            v            v
    classifier)     src/ralphman/shared/api_client.py  src/ralphman/shared/anthropic_client.py  src/ralphman/shared/responses_client.py
                    (OpenAI-compatible)   (Anthropic Messages API)   (OpenAI Responses API)
                    POST /chat/completions POST /v1/messages         POST /v1/responses
```

- **`src/ralphman/shared/api_client.py`** — the OpenAI-compatible client. Posts to
  `{baseUrl}/chat/completions` with a `Bearer` key. This is the
  historical path; it is the fallback for any unknown or missing
  provider value.
- **`src/ralphman/shared/anthropic_client.py`** — the Anthropic Messages API
  client. Posts to `{baseUrl}/v1/messages` with `x-api-key` and an
  `anthropic-version` header. It is self-contained (its own retry
  loop, its own model cache) but deliberately mirrors the OpenAI
  client's posture: same retryable codes (429/5xx), same backoff,
  same default token cap.
- **`src/ralphman/shared/responses_client.py`** — the OpenAI Responses API
  client. Posts to `{baseUrl}/v1/responses` with a `Bearer` key. It
  is self-contained on the HTTP side (own retry loop, own model
  cache) and mirrors the OpenAI client's posture: same retryable
  codes (429/5xx), same backoff. Its pure request-side translation
  lives in `src/ralphman/shared/responses_translation.py`.
- **`src/ralphman/shared/api_router.py`** — the resolver. Deliberately thin: no
  HTTP, no translation, no retry logic of its own. It only picks the
  client and (when the caller's key is empty) fills in the API key
  from `RALPH_API_KEY` for the anthropic path.

## The shared contract

All three clients accept OpenAI-shaped input and return the same
normalised dict, so call sites are protocol-blind:

```
chat(base_url, api_key, model, messages, tools,
     max_tokens=16384, temperature=None, tool_choice="auto")
  -> {"content": str, "tool_calls": [...] or None, "usage": {...}}
```

Temperature is omitted from the wire payload when unset (the model's
own default sampling applies); no client hardcodes a zero.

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

`provider` is a global setting (`src/ralphman/settings/defaults.py`,
default `"openai-compatible"`), validated against
`PROVIDER_CHOICES = ("openai-compatible", "anthropic",
"openai-responses")` in `src/ralphman/settings/validation.py` (the first
value stays the fallback), and exposed as a dropdown in the settings
UI (`src/ralphman/static/partials/view-settings.html`). It flows to every
surface:

- chat engine turn (`src/ralphman/chat_engine/turn.py`) reads
  `settings.get("provider")` and binds it into the default `chat_fn`;
- v2 loop (`src/ralphman/loop/api.py` + `loop/engine.py`) — the loop
  `Settings` dataclass carries `provider`, built by
  `coordinator/defaults.py` and `scheduler_service/loop_runner.py`;
- chat classifier (`src/ralphman/chat_support/chat_classifier.py`) binds
  `provider=settings.get("provider")` into its default `chat_fn`.

Every surface keeps its injected-fake seam (`chat_fn=`, `chat=`,
`_test_chat_fn`): an injected fake always wins over the resolver.

## API key resolution

`RALPH_API_KEY` is the standardized key environment variable on
every provider: callers resolve the key as
`os.environ.get("RALPH_API_KEY", "")` — empty when unset — and no
provider-specific key variable is read.

- **OpenAI-compatible path**: the caller's key, unchanged.
- **OpenAI Responses path**: the caller's key, unchanged. Responses
  engines in the wild may or may not need a key; whatever Bearer the
  caller configured is sent as-is.
- **Anthropic path**: when the caller's key is empty, the resolver
  fills it via `anthropic_client.api_key_from_env()`, which reads the
  same `RALPH_API_KEY` — the fill resolves identically to the
  callers' lookup, kept only for the resolver's uniform dispatch.

## Model resolution

All three clients resolve an empty configured model the same way:
query the endpoint's models list and take the first model id.

- OpenAI-compatible: `GET {baseUrl}/models`.
- Anthropic: `GET {baseUrl}/v1/models` (flat `data` list of model
  objects).
- OpenAI Responses: `GET {baseUrl}/v1/models` (OpenAI-shaped `data`
  list).

Each client caches its resolved default per `base_url` (thread-safe,
one round-trip per endpoint); each module's `clear_model_cache()`
drops its own cache after a settings change. The cached-resolve /
clear semantics live in one shared wrapper
(`src/ralphman/shared/model_cache.py`), but each client owns its OWN cache dict and
lock and passes its own `resolve_model` in — one client's
clear never affects another's. An endpoint with no models raises
`ModelResolutionError`.

## Provider capabilities

Not every dialect accepts every feature. `src/ralphman/shared/provider_capabilities.py`
is a hard-coded, network-free table that maps the ``provider`` setting to
a frozen :class:`ProviderCapabilities`; call sites ask "does this
provider support X?" before offering a feature. There is deliberately
no runtime probing — the table is the single source of truth. The one
capability so far is ``tool_result_images`` (whether the provider
accepts images in tool-result content), which gates the ``read_image`
tool. It is on for ``anthropic`` and ``openai-responses``, and off
for ``openai-compatible`` (and every unknown provider).

Unknown, empty, or missing providers get ``CONSERVATIVE_CAPABILITIES``
(every capability off): a dialect the table has never characterized is
never offered a feature it might reject. Withholding a feature a
provider supports is preferred over offering one it would reject.

### How the registries gate tools

`tools/chat_support/chat_registry.py` and `tools/feature_board/loop_registry_v2.py` each expose:

- ``tools_for(capabilities)`` — the tool list for a provider's
  capabilities. The ``read_image`` spec is appended only when
  ``capabilities.tool_result_images`` is true; everything else is
  capability-independent.
- ``TOOLS`` — the conservative list (capability-gated tools excluded),
  kept as a module-level default so existing imports keep working.
- ``execute_tool`` / ``tool_metadata`` — built on the full superset
  (conservative list plus every gated spec). A spec that was never
  offered is already reported as unknown by the dispatch factories, so
  routing through the superset cannot leak a gated tool into a
  capability-gated session's visible list.

The v2 loop computes its tool list **per turn** via
``tools_for(capabilities_for(settings.provider))`` (``src/ralphman/loop/
engine.py``), so a settings change takes effect immediately. The chat
engine's gate is split in two: it always offers the conservative
``TOOLS`` list (the chat path historically passed a static list, and a
gated spec the model does not call is inert), while
``capabilities_for(...).tool_result_images`` decides whether any image
payload a tool produced reaches the API view — on a non-image provider
the payload is dropped from both the API view and the persisted message
(with a debug log), so a stale stored image can never be replayed to a
capability-less dialect.

### The ``read_image`` transport path per provider

``read_image`` (``tools/core.py``) returns a :class:`ToolOutcome` whose
``images`` channel carries ``{"name", "mime", "data"}`` dicts with
base64 ``data``, capped by the ``readImageMaxSizeMB`` setting (an
oversize file is rejected with an error result, never attached). The
engines attach the images to the ``tool``-role message under the
``attachments`` key when — and only when — the provider's
``tool_result_images`` capability is on.

- **Anthropic** (``src/ralphman/shared/anthropic_client.py``): images are supported,
  and the client translates them onto the wire. A ``tool``-role
  message becomes a ``tool_result`` block whose content is the
  block-array form the Messages API supports: a ``text`` block for the
  result text (omitted when empty) plus one base64 ``image`` block per
  image. Images arrive in two shapes and both are translated: the
  ``attachments`` list (the in-turn tool message) and an OpenAI-style
  content array with ``image_url`` parts (the chat resume view
  rebuilds messages from their stored form). Text-only results stay
  plain strings; unsupported entries (missing data or mime) are
  skipped.
- **OpenAI-compatible** (``src/ralphman/shared/api_client.py``): the tool-result
  shape has no image channel. ``read_image`` is absent from the tool
  list entirely (the registry's conservative list is all this path
  ever offers), and the engine-level gate means no image is ever
  attached to a tool message. As a last-resort guarantee, the client
  defensively strips images from ``tool``-role messages before sending:
  the ``attachments`` key is dropped and any ``image_url`` parts in an
  array-form content are flattened to their text parts, logged at
  debug (reaching the strip means an upstream gate was bypassed). The
  strip never touches inline user-message images — the attachment
  feature's user images ride the normal ``image_url`` user-content
  path and are unaffected.
- **OpenAI Responses** (``src/ralphman/shared/responses_client.py``): images are
  supported, and the client translates them onto the wire. A
  ``function_call_output`` item whose result carries images uses the
  content-array output form: a ``text`` part plus ``input_image``
  parts (a plain string containing a data URL is NOT parsed as an
  image by the wire). Images arrive in the same two shapes as the
  anthropic path and both are translated: the ``attachments`` list
  (the in-turn tool message) and an OpenAI-style content array with
  ``image_url`` parts (the chat resume view rebuilds messages from
  their stored form). Text-only results stay plain strings.

## Adding a future provider

1. Add a client module alongside the existing ones, implementing
   the shared `chat` contract above (OpenAI-shaped in, normalised
   dict out). Keep it self-contained; mirror the retry posture.
   Decide what the dialect supports in tool-result content and record
   it in `src/ralphman/shared/provider_capabilities.py` (a provider absent from
   the table conservatively gets no capability-gated tools).
2. Add the provider value to `PROVIDER_CHOICES` in
   `src/ralphman/settings/validation.py` and to the settings UI dropdown.
3. Extend `src/ralphman/shared/api_router.py` with a branch for the new value.
   Keep the resolver thin — no HTTP or translation there.
4. No call-site changes are needed: they already pass the provider
   value through.

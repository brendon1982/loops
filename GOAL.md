# Consolidate the chat system prompt default to a single source

The chat system prompt default text is duplicated in two places:

- `ralphman/settings/defaults.py` — `DEFAULTS["chatSystemPrompt"]`
- `ralphman/chat_engine/context.py` — the `CHAT_SYSTEM_PROMPT` constant

The two copies are byte-identical today, and the resolution chain is:
settings file (`chatSystemPrompt`) -> `DEFAULTS` (via `validate_settings`,
which starts from `default_settings()` and only overrides keys the file
provides) -> `CHAT_SYSTEM_PROMPT` (the `or` fallback in
`chat_system_prompt()`, which fires only when the resolved setting is
empty/whitespace).

The `context.py` constant exists as a safety net for hand-built settings
dicts that skip `validate_settings` (tests, the classifier's
trimmed-history path). The duplication means any prompt change must be
made in two places and kept in sync.

## 1. One canonical copy

Make one module the single source of the default text and have the other
import it. Preferred direction: `defaults.py` owns the text (it is where
every other default lives and where `validate_settings` guarantees it
for file-backed settings); `context.py` imports it:

```python
from ralphman.settings.defaults import DEFAULTS  # or the plain import
CHAT_SYSTEM_PROMPT = DEFAULTS["chatSystemPrompt"]
```

Respect the dual-import pattern the codebase already uses for
`events_log` / `chat_classifier` (try the package-qualified import, fall
back to the plain one) so both import styles keep working. If the import
direction causes a cycle, reverse it (context owns the text, defaults
imports) — but document the chosen direction in both modules.

## 2. Keep the empty-string safety net

`chat_system_prompt()` must keep its `or CHAT_SYSTEM_PROMPT` fallback:
a settings file with `chatSystemPrompt: ""` (or whitespace) still gets
the default text rather than an empty system message. The constant is
now an alias of the canonical copy, so the behavior is unchanged.

## 3. No behavior change

This is a pure refactor: the resolved prompt for every existing
configuration (file-backed, missing key, empty string, hand-built dict)
must be byte-identical before and after. Test count unchanged; all
existing tests pass.

## Tests

- A test asserting `CHAT_SYSTEM_PROMPT is DEFAULTS["chatSystemPrompt"]`
  (or equal, if the import makes them distinct objects) — the
  single-source guarantee.
- The existing empty-string fallback test (if none exists, add one:
  `chat_system_prompt({"chatSystemPrompt": ""})` returns the default
  text).
- The existing `test_settings_defaults.py` assertion on
  `chatSystemPrompt` keeps passing.

## Dependencies

None. This is a prerequisite for the prompt-rewording goal (the reword
should edit one place, not two).
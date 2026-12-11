# Progress — Goal 55: Per-message token usage display

## Status: COMPLETE

## What was done

- **`ralphman/static/js/chat.js`**:
  - Added `buildRoleLine(message, label)`: a flex row (`.chat-message-role-line`)
    holding the existing `.chat-message-role` label plus an optional
    right-aligned usage readout.
  - Added `buildUsageReadout(usage)`: renders `5.8k in / 67 out` via the
    existing `formatTokens` helper, with a `· 4.1k cached` suffix when
    `usage.prompt_tokens_details.cached_tokens > 0`, and a `title`
    attribute with the exact raw numbers. Returns `null` for absent or
    malformed usage (non-numeric counts) — never zeros, never garbage.
  - Wired the role line into all three role-label branches of
    `appendMessage`: plain messages (else branch), the assistant-with-
    tool-calls wrapper (insertBefore first child), and
    `buildCollapsibleBubble` (tool-result label; no-op in practice since
    tool messages carry no usage).
- **`ralphman/static/css/chat.css`**: added `.chat-message-role-line`
  (flex, space-between, baseline, nowrap readout) and `.chat-message-usage`
  (muted, nowrap, tabular-nums). Existing `.chat-message-role` styling
  untouched.
- **`ralphman/tests/chat.test.js`**: four new tests — usage present
  (formatted counts + cached suffix + tooltip + role-line placement +
  user message has none), usage absent/malformed (no readout, no "in /"
  text), `cached_tokens: 0` (no cached suffix), and live `message` event
  rendering identically. Updated the "labels an assistant message with
  multiple tool calls only once" test to use `findAll` since the role
  label now lives inside the role-line wrapper.

## Verification

- `node ralphman/tests/run-all.js`: 12/12 files, PASS.
- `python run_tests.py`: PASS (65 python modules, 1417 tests, 0 failures;
  js: PASS).

## Notes

- No backend changes; data path (goal 47 storage, goal 48/49 meter) was
  already complete as described in GOAL.md.
- Context meter (goal 49) and `context_usage` handling untouched.
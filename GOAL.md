# Goal 55: Per-message token usage display in the chat UI

Depends on nothing. Frontend-only change (`ralphman/static/js/chat.js`
+ `ralphman/static/css/chat.css` + JS tests). No backend work: the
data already flows end-to-end (goal 47 storage, goal 48/49 meter).

## What already exists (verified — do not rebuild any of this)

- **Storage**: every per-chat message DB has a `usage` TEXT column on
  `messages` (`ralphman/migrations/chat_migrations.py`, migration 2).
  It holds the raw OpenAI-style usage dict as JSON:
  `prompt_tokens`, `completion_tokens`, `total_tokens`, and
  `prompt_tokens_details.cached_tokens`.
- **Population**: `chat_engine.run_chat_turn` captures
  `message.get("usage")` from every model call and stores it on each
  assistant message (both the tool-call branch and the final reply).
  A turn makes N model calls (one per tool-call round), each stored as
  its own assistant message with its own usage — **granularity is
  per message, deliberately** (the user wants to debug individual tool
  calls that blow out the context window).
- **API**: `chats.list_messages` parses the column back into a `usage`
  key on each message dict; `chat_api.get_chat` returns those messages
  verbatim. The history endpoint already ships per-message usage.
- **Live stream**: the `message` event wraps the stored message
  (including `usage`), so live messages carry it too.

## What to build

1. **Rendering** in `appendMessage` (`static/js/chat.js`): on the same
   line as the role label — role label left, token readout **right
   aligned** on that same line. This applies to every branch that
   renders a role label:
   - plain assistant/user messages (the `else` branch, where the role
     div is a standalone block element),
   - the assistant-with-tool-calls wrapper (role label is inserted as
     the first child of the wrapper div),
   - tool-result bubbles (`buildCollapsibleBubble` with the
     "tool result" label) — tool messages never carry usage, so this
     branch is a no-op in practice; keep it consistent anyway.
   Implementation hint: make the role line a flex row
   (`display: flex; justify-content: space-between`) or float/absolute
   the readout right; keep the existing `.chat-message-role` styling
   for the label itself.

2. **Readout content** (per message, from `message.usage`):
   - prompt tokens and completion tokens, e.g. `5.8k in / 67 out` —
     reuse the existing `formatTokens` helper (used by the context
     meter) for the human-readable counts.
   - **cached tokens** surfaced as well, e.g. a `· 5.8k cached` suffix
     (or similar) when `usage.prompt_tokens_details.cached_tokens` is
     present and > 0. Decide the exact placement among the counts
     (suggested: after the prompt count, since it is a subset of it)
     and keep it compact — the whole readout should fit on one line
     without wrapping in a narrow chat pane.
   - A `title` attribute with the exact raw numbers is a nice touch
     for debugging (hover shows precise counts).

3. **Degradation rules** (the "never zeros" discipline from goals
   48/49):
   - `message.usage` absent/NULL (user messages, tool messages,
     assistant messages from chats predating the migration, fake
     clients, endpoints that omit usage): render **nothing** — no
     badge, no zeros, no placeholder.
   - Malformed usage (non-numeric counts): render nothing, never
     garbage.

## Tests

- `ralphman/tests/chat.test.js`: render a message with usage and
  assert the readout text (formatted counts + cached suffix); render
  a message without usage and assert no readout node/text; render a
  message with `cached_tokens: 0` and assert no cached suffix.
- Note: goal 62/63 (browser-faithful `children` harness) may be in
  flight — if `children.find` sites are touched, follow that goal's
  conventions (`Array.from` in tests, no array methods on
  `children` in app code).

## Constraints

- No backend changes: no new API fields, no engine changes, no
  migrations. If something in the data path turns out to be missing,
  stop and report rather than expanding scope.
- Do not disturb the existing context meter (goal 49) or the
  `context_usage` event handling.
- Keep the existing comment/style discipline in chat.js and chat.css.

## Definition of done

- Assistant messages with usage show a right-aligned token readout on
  the role-label line: prompt in / completion out, plus a cached-tokens
  indicator when present.
- Messages without usage (or with malformed usage) show nothing.
- Full re-render (open chat, reconnect refetch) and live `message`
  events both render the readout identically.
- New tests in `chat.test.js` cover: usage present, usage absent,
  cached tokens present, cached tokens zero.
- `node ralphman/tests/run-all.js` green (modulo goal 62/63's
  expected-red state if in flight); `python run_tests.py` green.
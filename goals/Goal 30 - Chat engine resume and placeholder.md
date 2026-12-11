# Goal 30: Chat engine — resume entry point and placeholder injection

Two pieces in `ralphman/chat_engine.py` / `ralphman/chat_api.py` that
make late-arriving tool results deliverable and keep hydrated history
well-formed.

## Context: the API constraint

OpenAI-compatible chat endpoints require every `tool_calls` entry in
history to have a matching `tool`-role result immediately after the
assistant message carrying the call. The chat `messages` schema
(`ralphman/migrations/chat_migrations.py`) already stores `role`,
`content`, `tool_calls`, and `tool_call_id`, and
`build_chat_messages` passes them through — so the notification path
(dangling call persisted -> event fires later -> result appended ->
continuation turn) is representable today with no migration. The
gaps are the turn lifecycle and the user path.

## Scope

1. **Resume-with-pending-tool-call entry point**: a turn entry point
   that starts from persisted history ending in a dispatcher-appended
   tool pair (assistant message with the copied watch call + its
   tool result), with no new user text. It runs the model and
   completes normally. This is the "pipe the tool call into the
   agent" path the dispatcher (Goal 29) invokes.
2. **Placeholder injection on the user path**: when a turn starts and
   the *last* assistant message has a dangling tool call (no matching
   result yet), insert a synthetic `tool` result for it **immediately
   after that assistant message, before appending the user message**.
   Ordering is strict: the tool result must directly follow its call;
   appending it after the user message would produce
   `[assistant(tool_calls), user, tool]` and strict servers reject it.
3. **The placeholder message content** (settled wording):

   > `watch pending: subscription #<N> (<goal|feature> "<title>",
   > waiting for <condition>) has not been satisfied yet — there is
   > no result. The user's message below is unrelated to this watch;
   > respond to it normally. The watch result will arrive later as a
   > tool result for a new call. Do not register this watch again.`

   The final sentence matters: without it the model may helpfully
   re-register the same watch during the user turn, creating a
   duplicate subscription for one intent.
4. The placeholder is a hydration-time artifact only: it is not
   persisted as a permanent message that would confuse later
   hydration (decide: persist it as a real `tool` message — simplest
   and keeps history honest — or inject transiently at build time;
   recommendation: persist, since the real result arrives against a
   *different* call_id and the pair stays well-formed).

## Explicitly out of scope

- How the real result gets there (Goal 29 owns dispatch and the
  message pair).
- Subscription state (Goal 28).

## Tests

- Resume test: history ending in a tool pair runs a turn with no user
  text; the model sees the tool result; the turn completes.
- Placeholder test: a user message sent while a watch is pending
  produces history `[assistant(tool_calls A), tool(A placeholder),
  user, ...]` — strict ordering preserved.
- Placeholder wording test: the injected result contains the
  subscription id, target, condition, and the do-not-re-register
  instruction.
- No-dangling test: after a user turn with a pending watch, the
  hydrated history passed to the model has no unmatched `tool_calls`
  entry.
- Run the full suite (`python run_tests.py`) — all suites must pass.

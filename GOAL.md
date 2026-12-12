# Goal 18 — Watch parking: defer the tool result until the subscription fires

## Problem

`goal_watch` / `feature_watch` follow a register-and-return contract:
the tool writes a `watch_subscriptions` row and immediately returns
`"subscription #N created; you will be notified..."`. The chat engine
treats that string as a normal tool result and keeps the inference loop
running, so the agent wakes up immediately on its own registration and
keeps going — an endless loop of "I registered a watch, now what?".

The real result only arrives later, when the goal completes: the
dispatcher appends a **synthetic message pair** (an assistant message
carrying a copy of the watch call with a fresh `watch_<uuid>` call_id,
plus the tool result) and starts a resume turn
(`ralphman/watch_dispatcher/delivery.py` `_append_notification`).

The fix is to **park** the turn instead: when a watch tool is called,
persist the assistant message with the call but no result, end the turn,
and send nothing to the API until the real result lands. The history is
only ever sent when it is well-formed — no placeholder, no synthetic
assistant copy, no stripping.

## Design decisions (settled — do not relitigate)

- **User messages are blocked while a watch is pending.** The chat has a
  dangling watch call (last assistant message carries a `tool_calls`
  entry with no matching result) → `send_chat_message` rejects with a
  clear error. This is what makes parking safe: no user message can ever
  wedge between a call and its result.
- **The escape hatch is cancel-watch** (Goal 19). Blocking the user is
  only acceptable because the user can cancel the watch and unblock the
  chat. Goal 19 ships before or together with this goal's user-facing
  parts; the engine/dispatcher work here can land independently.
- **Multiple watch calls in one assistant message**: park until *all*
  dangling watch calls have results. Resume only when none remain.
- **The placeholder machinery is deleted**, not kept: with user
  messages blocked there is no path that needs it.

## Scope

1. **Engine — park the turn** (`ralphman/chat_engine/turn.py`):
   when a tool call's name is a watch tool (`goal_watch`,
   `feature_watch`), execute it (register the subscription), persist the
   assistant message with the call, append **no** tool result, and end
   the turn without another model call. The turn completes normally
   (`state = "completed"`); the waiting state is detectable from the
   history shape (dangling watch call). Decide in iteration 1 whether a
   distinct turn state (e.g. `parked`) is worth adding for the UI, or
   whether the history-shape check suffices; record the decision in
   `PROGRESS.md`.
2. **Dispatcher — deliver against the original call_id**
   (`ralphman/watch_dispatcher/delivery.py`): on fire, find the chat's
   dangling watch call (the original `call_id`), append the real tool
   result against that `call_id`, then start the resume turn. Delete the
   synthetic assistant copy path (`_append_notification`'s fresh
   `watch_<uuid>` call_id) entirely.
3. **User path — block while waiting** (`ralphman/chat_api.py`):
   `send_chat_message` checks for a dangling watch call in the chat's
   history and rejects with an error naming the pending watch. The
   check is a small helper (the dangling-call detection already exists
   as `_dangling_watch_call` in `ralphman/chat_engine/context.py` —
   reuse or move it, do not duplicate).
4. **Delete the placeholder machinery** (`ralphman/chat_engine/context.py`
   and its callers): `inject_watch_placeholder`, `watch_placeholder_text`,
   `_watch_subscription_for_chat`, and the user-path call site in
   `turn.py`. Keep `_dangling_watch_call` if goal 3 reuses it.
5. **Replay marker** (`delivery.py` `_delivered`): currently checks
   "last two messages are a synthetic watch pair". Update to the new
   shape: the chat's last message is a tool result whose `tool_call_id`
   matches a watch call in the preceding assistant message.
6. **UI** (`ralphman/static/js/`): show a waiting indicator when the
   chat has a dangling watch call (server-provided flag on the chat
   payload is preferable to client-side history parsing — decide in
   iteration 1), and disable/replace the composer accordingly. The
   cancel-watch button itself is Goal 19's scope; this goal only needs
   the waiting state to be visible.

## Compatibility contract

- Restart durability is unchanged: the subscription row is durable in
  `watch_subscriptions`; the resume turn runs from persisted history;
  the dangling call is in the persisted history.
- The `watch_subscriptions` table schema is untouched.
- `feature_watch` gets the same treatment as `goal_watch` (both go
  through the shared contract in `tools/watch_support.py`).
- Tests that assert the old register-and-return shape
  (`ralphman/tests/test_watch_dispatcher.py`,
  `ralphman/tests/test_chat_resume.py`, placeholder tests in the
  chat-engine tests) must be **updated to the new contract, not
  deleted** — per AGENTS.md, a test may only be removed when its
  scenario and every assertion are covered by a named surviving test.

## Tests

- Engine: a watch tool call parks the turn — assistant message with the
  call is persisted, no tool result, no second model call, turn
  completes.
- Dispatcher: fire appends the real result against the original
  call_id and resumes; no synthetic assistant copy exists.
- User path: `send_chat_message` while a watch is pending is rejected;
  after the watch fires (or is cancelled) it succeeds.
- Replay: `_delivered` recognises the new pair shape; a lost delivery
  is replayed exactly once.
- Update the existing watch/resume/placeholder tests to the new
  contract. Run the full suite before completing.

## Out of scope

- The cancel-watch endpoint and button (Goal 19).
- The chat-level stop flag for resume turns (Goal 19).
- Cancelling subscriptions when a chat is deleted (Goal 19, scope
  item 4 — the eager cancel in `delete_chat` plus the sweep's lazy
  backstop for orphans).
- Changes to the subscription evaluation logic
  (`ralphman/watch_dispatcher/evaluation.py`) — firing semantics are
  unchanged.

## Dependencies

- Goal 19 (cancel-watch) must land before or together with the
  user-facing parts (scope items 3 and 6). Items 1, 2, 4, 5 can land
  independently.

## Loop budget

Target: ~10 iterations / ~50 steps. Suggested split: iteration 1 —
read the four files above end to end and record the turn-state and
UI-flag decisions in `PROGRESS.md`; iterations 2-4 — engine parking +
dispatcher delivery; iterations 5-6 — user-path block + placeholder
deletion; iterations 7-8 — test updates; iterations 9-10 — full suite
and commit. Do not start scope item 6 (UI) until the server-side
contract is stable.
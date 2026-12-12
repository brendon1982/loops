# Goal 19 — Cancel-watch escape hatch + chat-level stop for resume turns

## Problem

Two related gaps leave the user unable to halt a watch-driven chat:

1. **No escape hatch while waiting.** With Goal 18's parking design the
   user is blocked while a watch is pending. If the watched goal never
   reaches its condition (sits in `wip` forever, wrong condition), the
   chat is locked with no way out. The user needs an explicit
   cancel-watch action.
2. **Deleted chats leave orphaned subscriptions.** `delete_chat`
   (`ralphman/chat_api.py` → `ralphman/chats/store.py`) deletes the chat
   row and its message DB but knows nothing about
   `watch_subscriptions`. The orphaned rows stay `pending` forever;
   the dispatcher's sweep re-evaluates them on every housekeeping pass,
   and when the watched target eventually transitions the subscription
   fires and the delivery is dropped with a "chat deleted before
   delivery" log line — repeatedly, for every orphan whose target
   moves. A subscription whose target never transitions sits `pending`
   in the DB indefinitely.
3. **Stop cannot halt the resume cycle.** `TurnManager.stop_turn`
   (`ralphman/turns.py`) sets `turn.cancel` on the *current* turn
   object only. The watch dispatcher's `_start_delivery`
   (`ralphman/watch_dispatcher/delivery.py`) creates a brand-new turn
   for every fired subscription, so cancelling one does nothing to the
   next. The UI's Stop button is also inert between turns
   (`ralphman/static/js/chat.js`: `if (!state.selected ||
   !state.turnRunning) return;`) and `stop_chat_turn` returns 409 when
   no turn is running. The only ways to stop a runaway chat today are
   deleting the chat, deleting/expiring the watched goal, or shutting
   down the server.

## Design decisions (settled — do not relitigate)

- **Cancel-watch is the escape hatch for a pending watch.** It marks
  the pending subscription(s) cancelled, appends a tool result against
  the dangling watch call so the history stays well-formed, and unblocks
  the chat. The result text says the watch was cancelled by the user —
  this is the one place a synthetic tool result is legitimate (the call
  exists, the condition will never be evaluated, the history must close).
- **Chat deletion cancels the chat's subscriptions eagerly.**
  `delete_chat` marks all `pending` subscriptions for the chat
  `cancelled` *before* deleting the chat row. The chat catalogue and
  the board DB are separate databases, so the cancel cannot be in one
  transaction with the chat delete; the order (cancel first, delete
  second) means a crash in between leaves subscriptions pointing at a
  live chat (harmless — they fire normally) rather than a deleted chat
  with live subscriptions (the current leak).
- **The sweep is the lazy backstop for orphaned subscriptions.** A
  pending subscription whose chat no longer exists is cancelled at
  sweep time, matching the repo's existing lazy-expiry philosophy for
  deleted goals. This catches orphans created by paths that bypass
  `delete_chat` (direct DB writes, a crash between the two stores).
- **Stop is chat-level, not turn-level.** A persistent per-chat stop
  flag suppresses future resume turns; it is not just a cancel on the
  current turn object.
- **The stop flag is cleared by an explicit user action** (sending a
  message or cancelling the watch), never automatically — an
  automatic clear would resurrect the loop the user just stopped.

## Scope

1. **Cancel-watch endpoint** (`ralphman/chat_api.py`):
   `POST /chats/<id>/cancel-watch` — for the chat's pending watch
   subscription(s): mark them `cancelled` (new status value; the
   `watch_subscriptions` CHECK constraint in
   `ralphman/migrations/board_schema_migrations.py` migration 13 must
   be extended — add a migration, do not edit migration 13 in place),
   append a tool result against the dangling watch call_id saying the
   watch was cancelled, and clear the chat's stop flag. 404 for an
   unknown chat, 409 when no watch is pending.
2. **Chat-level stop flag** (`ralphman/turns.py` +
   `ralphman/watch_dispatcher/delivery.py`): a per-chat stop flag the
   dispatcher checks before starting any resume turn (`_start_delivery`
   and the drain paths). When set, fired subscriptions are not
   delivered — decide in iteration 1 whether they are marked
   `cancelled` or left `pending` (left pending is simpler and lets a
   later user action resume delivery; record the decision).
   `stop_chat_turn` sets both the current turn's cancel flag *and* the
   chat-level flag; it returns True whenever the chat is in a
   stoppable state (turn running, queued notification, or pending
   watch), not only when a turn is running.
3. **Clearing the flag**: `send_chat_message` and cancel-watch clear
   the chat-level stop flag. A user message arriving while the flag is
   set is accepted (the user has spoken; the loop is theirs to restart).
4. **Chat deletion cancels subscriptions** (`ralphman/chat_api.py`
   `delete_chat` + `ralphman/chats/store.py`): before deleting the chat
   row, mark all `pending` subscriptions for the chat `cancelled` (the
   board store needs a `cancel_pending_for_chat(chat_id)` method — the
   chat store cannot reach into the board DB, so the orchestration
   lives in `chat_api.delete_chat`). The dispatcher's sweep
   (`ralphman/watch_dispatcher/evaluation.py`) also cancels pending
   subscriptions whose chat no longer exists (lazy backstop; the chat
   existence check is a `chat_store.get_chat` call, best-effort — a
   broken read must not cancel a live subscription).
5. **UI** (`ralphman/static/js/chat.js`, `chat-stream.js`):
   - Show the Stop button whenever the chat is in a stoppable state
     (turn running, or server-reported pending watch / queued
     notification), not only while `state.turnRunning`.
   - Show a "Cancel watch" button while a watch is pending (pairs with
     Goal 18's waiting indicator).
   - The server should expose the stoppable/waiting state on the chat
     payload or via an event — decide in iteration 1 whether that is a
     field on the chat record or a dedicated endpoint; record it.
6. **Tests**: cancel-watch (marks cancelled, appends the result,
   unblocks, 404/409 cases); chat-level stop (a fired subscription is
   not delivered while the flag is set; a user message clears it;
   `stop_chat_turn` returns True in the gap between resume turns);
   chat deletion cancels the chat's pending subscriptions (eager path)
   and the sweep cancels an orphaned pending subscription whose chat is
   gone (lazy backstop) without touching subscriptions of live chats;
   migration adds the `cancelled` status without breaking existing
   rows. Update existing watch tests whose contract changes — per
   AGENTS.md, never delete a test without a named surviving test
   covering its scenario and assertions.

## Compatibility contract

- The `watch_subscriptions` table gains a `cancelled` status via a new
  migration; existing rows are untouched. Orphaned rows left by the
  current leak are cleaned up by the sweep's lazy backstop on the first
  housekeeping pass after the upgrade — no manual migration of existing
  orphans is needed.
- The dispatcher's evaluation logic is unchanged — a `cancelled`
  subscription is simply never fired (the evaluator's pending-status
  filter already excludes it).
- Restart durability: the stop flag and cancelled subscriptions are
  durable (the flag lives in the chat record or a small table — decide
  in iteration 1 and record it; a durable flag is required, an
  in-memory one is lost on restart and re-opens the loop).

## Out of scope

- Goal 18's engine parking and dispatcher delivery changes (separate
  goal; this goal's dispatcher check is the only overlap and must be
  written against the post-Goal-18 delivery shape).
- A per-goal or per-feature stop policy.
- Timeout/expiry policies for pending watches (the wait is unbounded
  by design).

## Dependencies

- Goal 18 (watch parking). This goal's cancel-watch appends a result
  against the dangling call, which only exists in the parked design.
  If Goal 18 has not landed, the cancel endpoint can still ship but
  the history-closing result has nothing to close — coordinate the
  landing order.
- The chat-deletion subscription cancel (scope item 4) is independent
  of Goal 18 and can land first — it is pure cleanup of an existing
  leak.

## Loop budget

Target: ~10 iterations / ~50 steps. Suggested split: iteration 1 —
read `turns.py`, `delivery.py`, `chat_api.py`, migration 13, and
`chat.js`; record the stop-flag storage, cancelled-vs-pending, and
UI-state decisions in `PROGRESS.md`; iterations 2-4 — migration +
cancel-watch endpoint + chat-level stop flag; iterations 5-6 —
dispatcher check + flag clearing; iterations 7-8 — UI; iterations 9-10
— full suite and commit. The migration and the endpoint are the
highest-risk pieces; do them first.
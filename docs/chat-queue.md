# The Queued-Chat-Messages Lifecycle

How a message sent while a chat is busy is stored, held, and eventually
delivered — based on `src/ralphman/chats/queued.py`,
`src/ralphman/chat_api/` (package: `__init__.py`, `routes.py`),
`src/ralphman/chat_api/turns.py`, `src/ralphman/queue_dispatch.py`,
`src/ralphman/chat_engine/turn.py`, and
`src/ralphman/static/js/chat-queue.js`.

A queued message has ONE lifecycle with two delivery paths. **Mid-turn
injection** is the primary: a running turn picks the whole queue up at
its injection boundaries (see below). The **end-of-turn batch drain**
described in this doc is the FALLBACK for whatever injection could not
take — enqueued during the final model call (no later boundary exists),
enqueued after the last boundary, or deferred while the turn parks on a
watch call.

```
 user sends while busy
        │
        ▼
 ┌──────────────┐    ┌───────────────────────────────┐
 │ send path    │───►│ store.enqueue(chat_id, text)  │   queued_messages table
 │ (POST /msg)  │    │ + arm_queue_dispatch(chat_id)  │   (per-chat DB, NOT messages)
 └──────────────┘    └───────────────┬───────────────┘
                                     │ arming: one-shot manager hook
                                     │ registered per chat, deduped
                                     │
                                     │  ... a running turn may instead
                                     │  INJECT the queue mid-turn at an
                                     │  injection boundary (loop top,
                                     │  after each complete tool batch;
                                     │  skipped while watch-parked).
                                     │  Injection and the end-of-turn
                                     │  drain pop through the SAME
                                     │  atomic store helper — a row
                                     │  leaves the queue exactly once.
                                     ▼
                      turn ends (completed / cancelled / error)
                      (end-of-turn drain = the FALLBACK for rows
                       injection could not take)
                                     │
                                     ▼
                      _on_complete (dying worker thread)
                        1. discard _armed, then re-arm BEFORE dispatch
                           (queue non-empty → hook stays registered;
                            queue empty → chain stops, no re-arm)
                        2. hand off to _wait_and_dispatch thread
                                     │
                                     ▼
                      dispatch thread: wait (bounded, clock seam)
                      for the dying worker to exit
                                     │
                                     ▼
                      dispatch_queued(store, chat_id, _spawn_queued)
                        (all under _dispatch_lock)
                        • turn running?      → leave queue, return
                        • watch pending?     → park queue, return
                        • drain the WHOLE queue in insertion order
                          (the shared store helper drain_queued),
                          clear_stop ONCE, spawn one turn carrying
                          the batch
                            – TurnBusyError / spawn failure
                              → requeue ALL rows in original order
                                (_requeue_many, never dropped)
                                     │
                                     ▼
                      the batch turn ends → fires the re-armed
                      hook → the (normally empty) queue is
                      considered; chain stops on an empty queue
```

## Storage: a separate table on purpose

Queued items live in the chat's `queued_messages` table
(`src/ralphman/chats/queued.py`, created by chat-migration 6): three columns
— `id`, `text`, `created` — in the per-chat database, so the queue is
chat-scoped implicitly and dies with the chat. The separation from the
`messages` table is the whole point: queued items are *intent*, not
transcript. They must never leak into history, context windowing, or
event replay. Nothing reads `queued_messages` except the queue
operations themselves.

Three operations back the whole feature:

- `enqueue(chat_id, text, attachments=None)` — appends a row (text plus
  the item's attachments, stored as nullable JSON in the same format as
  `messages.attachments`), returns the stored record (each record carries
  `id`, `text`, `created`, and `attachments` — `None` when the item has
  none).
- `list_queued(chat_id)` — the queue in insertion order (oldest first);
  the queue's order is row id, and nothing outside the queue references
  a row id.
- `delete_queued(chat_id, message_id)` — idempotent delete; a stale id
  returns `False` rather than raising.
- `drain_queued(chat_id)` — the shared delivery helper: pops the WHOLE
  queue in insertion order under the store's per-chat lock. Both
  delivery paths call it — the engine's injection boundaries (through
  the injected `drain_queued` seam) and the end-of-turn dispatcher —
  which is why a row can never be delivered twice: the pop is atomic
  and the row is gone the moment either path takes it.

Rows survive server restarts naturally (they are plain SQLite rows),
but startup deliberately does **not** auto-dispatch them: after a
restart the user sees the queue in the strip and the next completed
turn of the chat drains it in order.

**Depth cap.** Each chat's queue is limited to `QUEUE_DEPTH_CAP` rows
(20, defined in `src/ralphman/chats/queued.py` — the one place the number
lives). `enqueue` raises `QueueFullError` when the cap would be
exceeded, and the busy-send path in `POST /api/chats/<id>/messages`
maps that to a 429 with the server's message, which the UI surfaces on
the error line — clients do not duplicate the cap locally. Because the
queue never auto-drains after a restart, a chat with pending messages
is also visible at a glance: the chat list payload carries a
`queuedCount` per chat (a cheap `COUNT(*)`), rendered as a small badge
on the chat row in the side list.

## API surface

- **Enqueue-on-busy** (`src/ralphman/chat_api/turns.py`):
  `send_chat_message` checks the turn manager; if a turn is running it
  calls `store.enqueue` and `queue_dispatch.arm_queue_dispatch`, then
  returns the chat record — attachments included: a busy send with
  attachments enqueues like a plain busy send, and the queued item
  carries the attachment metadata through to the dispatched turn.
  The chat-level stop flag is deliberately **not** cleared on this path.
- **GET `/api/chats/<id>/queued`** (`src/ralphman/chat_api/routes.py`) —
  the strip's refresh endpoint: `{"queued": [...]}`.
- **DELETE `/api/chats/<id>/queued/<message_id>`** — per-row delete;
  404 for an unknown id or chat, 400 for a non-integer id.
- **429 on the busy-send path** — when the queue is at the depth cap,
  `POST /api/chats/<id>/messages` returns 429 with a clear message
  instead of enqueueing.
- **`queuedCount` in the list payload** — each record in
  `GET /api/chats` carries `queuedCount` (the per-chat queue length),
  which the side list renders as a badge on the chat row.
- **`queued` in the getChat payload** (`src/ralphman/chat_api/`):
  `get_chat_full` attaches `chat["queued"] = store.list_queued(chat_id)`
  so the UI strip renders on chat open without a second fetch.

## Mid-turn injection: the primary delivery path

`src/ralphman/chat_engine/turn.py` receives two injected seams from the
`_run_engine_turn` wiring: `drain_queued` (the store's shared
`drain_queued` helper, bound to the chat) and `clear_stop_flag` (the
manager's clear). At every **injection boundary** the engine pops the
whole queue and delivers it mid-turn:

- **Where:** exactly two points — the loop top (next to the cancel
  check, before the model call) and after each COMPLETE tool batch
  (all results persisted — the only well-formed moment after an
  assistant message carrying tool calls). No other point touches the
  queue: nothing is injected mid-batch between a call and its result.
- **How:** each record is persisted as its own user message through the
  engine's normal `_add` path (bus event + transcript), in insertion
  order. The model's next call sees them as ordinary user messages.
- **Stop flag:** an injected batch clears the chat-level stop flag
  exactly ONCE for the whole batch — the same "the user has spoken"
  rule the dispatch-time clear follows, never once per message.
- **Watch parking:** both injection boundaries are skipped while the
  history carries a dangling watch call (`_dangling_watch_calls`). The
  queue stays intact for the resume turn, deferring exactly like the
  end-of-turn dispatch does (see below). A message that arrives while
  the chat is parked waits until the watch result lands and a turn
  runs again — then whichever path fires first delivers it, once.

## The end-of-turn drain: the fallback

With injection live, the dispatch described below is the FALLBACK. A
message enqueued during the final model call of a turn (a tool-less
reply has no later boundary), after the last boundary, or while the
watch guard defers both paths is picked up when the turn completes —
the queue is normally empty at that point, and the chain stops on an
empty queue.

`src/ralphman/queue_dispatch.py` is the lifecycle half. Five fixed design
decisions shape it:

**Dispatch after every terminal state.** The completion hook fires for
`completed`, `cancelled` (user pressed Stop), and `error` alike. After
a stop-cancelled turn the queue still dispatches — the user explicitly
queued the message and the strip gives delete as the escape hatch. After
a failure it also dispatches: the queue is user intent regardless of
why the previous turn broke.

**Dispatch is a batch drain: one turn for the whole queue.** When a
dispatch fires, the ENTIRE queue is taken in insertion order and
delivered as ONE engine turn — N queued messages cost one turn, not N.
The engine's `user_messages` seam (`run_chat_turn`) persists each item
as its own user message, in order, before the model loop; the texts are
never string-joined into a single prompt. A message enqueued after the
drain started stays queued for the next turn — correct, not a lost
message. After a successful batch drain the queue is normally empty, so
the chain-stop path (empty queue → no re-arm) applies naturally.

**The stop flag is cleared at dispatch time, not enqueue time** — and
exactly ONCE per batch: the drain counts as "the user has spoken" once
for the whole batch (`manager.clear_stop` in `dispatch_queued`, the same
path `send_chat_message` uses), not once per message. Clearing it at
enqueue would let a stopped chat resume on its own.

**Watch parking blocks dispatch.** While the chat's history carries a
dangling watch call (`_watch_pending`), the queue waits — dispatching a
message between a watch call and its result would break the history's
well-formedness, the same reason `send_chat_message` rejects sends while
a watch is pending. The parked queue drains when the watch fires or is
cancelled and the resulting turn completes.

**Arming is one-shot and deduplicated.** The turn manager's completion
hooks are one-shot, and the queue is not observable at turn-start time,
so the dispatcher arms itself from inside its own hook. An in-memory
set (`_armed`) guarded by `_armed_lock` guarantees exactly one hook per
chat: repeated enqueues during a busy turn arm once, and at the turn's
end `_on_complete` **re-registers before dispatching** (when the queue
is non-empty) — so a deferred dispatch (busy / watch-parked) is still
covered by the next turn end, and a dispatched turn's end re-enters the
cycle. An empty queue discards the arming: the chain stops cleanly. The
lock is also held across the re-arm so an enqueue racing on another
thread can neither register a duplicate hook nor be missed.

**The dispatch does not run on the dying worker's thread.** The
completion hook fires on the chat's worker thread before it exits;
starting a turn from that thread would race the worker's completion
handling (and on some platforms join it). Instead the hook hands the
dispatch to a short-lived daemon thread that waits — through the clock
seam, bounded at 5 seconds — for the worker to exit, then dispatches.
The bound only prevents an infinite park if the worker wedges; a missed
dispatch is covered by the already-armed hook on a later turn end.

## Races: drain-then-requeue under `_dispatch_lock`

The drain and the turn start are not atomic: another start could slip in
between. The safety net is that dispatch goes through the manager's own
busy check — `dispatch_queued` first checks `manager.is_running` (a turn
slipped in → leave the queue intact) and then `start_turn` itself raises
`TurnBusyError`. On a busy or broken spawn EVERY popped row goes back at
the front of the queue with `_requeue_many`, in its original order (the
reassigned row ids are harmless because queue order is insertion order
and nothing references the old id — the UI refetches the list). A failed
re-insert is logged at warning with the row id so a loss is at least
diagnosable. No race path drops a message.

Atomicity of the drain window: the busy / watch guards, the drain,
the spawn, and the requeue-on-failure all run under a module-level
`_dispatch_lock`, which the busy-send path in `send_chat_message` also
holds around its `store.enqueue` — so a concurrent enqueue can never
interleave between the drain and the requeue and reorder the batch. It
lands either before the drain (part of the batch) or after it (queued
for the next turn). Lock ordering is flat: `_dispatch_lock` and
`_armed_lock` are never held simultaneously by one thread, so the two
cannot deadlock.

## The UI strip

`src/ralphman/static/js/chat-queue.js` renders the queue between the
transcript and the attachment tray:

- **Render source:** the chat record's `queued` list on open
  (`setQueued(chat.queued)` in `chat.js`) — the only fetch that
  paints the strip. Rows are keyed by message id; the strip is hidden
  when the queue is empty. A row whose item
  carries attachments shows a small attachment chip (📎 + count), the
  same signal the transcript renders for attached messages.
- **Push-driven maintenance:** after the initial render, the strip is
  maintained by queue events on the chat's own SSE channel —
  `queued` appends one row in place, `queue_removed` removes one row,
  `queue_drained` (published when the dispatcher drains the batch)
  clears the strip. No event re-fetches the server; the in-place row
  operations live in `chat-queue.js` (`appendRow` / `removeRow` /
  `clear`).
- **Refresh points:** `refresh()` (a full re-fetch of
  `GET /api/chats/<id>/queued`) remains only on the recovery paths —
  SSE reconnect and the missed-terminal reconciliation pass, where
  events may have been missed while the connection was down — and on
  the delete-per-row button path. Refreshes are best-effort: a
  transient failure is logged and the next event retries; a chat
  switch while a request is in flight drops the stale result.
- **Delete-per-row:** each row's button carries its message id in the
  dataset (one delegated listener survives keyed re-renders) and calls
  `DELETE .../queued/<message_id>`, then refreshes the strip. Failures
  surface on the chat module's error line.
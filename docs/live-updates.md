# Live Updates: Multi-Stream SSE Architecture

How the client stays current without refresh buttons, based on
`ralphman/static/js/events.js`, `ralphman/static/js/board.js`,
`ralphman/static/js/chat.js`, `ralphman/sse.py`, `ralphman/events.py`,
and `ralphman/board_api/`.

This doc is the pattern to follow when migrating a "refresh button"
screen to live updates.

## The two-tier event model

```
 TIER 1 — cheap push-on-mutate (always live)
 ───────────────────────────────────────────
   mutation happens ──► durable events_log row committed
                      ──► bus.publish(...) fan-out
   channels:
     board   card/feature lifecycle, card_event, scheduler_status,
             chat_reordered, chat_updated
     chats   chat_reordered, chat_updated
     events  queue_event, dead_letter_event — NOTIFY signals only
             (which durable-queue list changed + the seq), never the
             row payload; the Events screen refetches the named list
     runs    runs_updated — NOTIFY signal (a flush appended run
             events); the Logs screen refetches /api/runs
     chat:<id>   per-chat message/turn events

 TIER 2 — expensive per-goal-DB stream (lazy, dialog-scoped)
 ────────────────────────────────────────────────────────────
   card-<id>  a 0.5s poll daemon per subscribed card exists only while
              a client subscribes; the daemon reads the goal's event rows
              and publishes them to card-<id>. Subscribing spins it up;
              unsubscribing (all queues gone) tears it down.
   feature-<id>  overlay rides the feature bus, with the board bus as
              base, same lazy dialog-scoped idea.
```

**Why the split:** Tier 1 events cost one dict write to the in-process
bus at mutation time — fine to fan out to everyone. Goal-DB events
have no mutation hook, so pushing them would require polling the DB;
polling every goal's DB forever would burn CPU. The decision: poll
only for entities someone is *watching*, which in practice means a goal
dialog is open. The client decides scope by attaching/detaching
`card-<id>` per dialog (see below).

Publish order matters (`board_api/_common.py`): the durable
`events_log` row is committed to `board.db` **before** the bus
fan-out, so the event is never lost even if a client refetches
instantly.

## The multi-stream client registry (events.js)

The old client had one global `EventSource`. The registry holds one
per key:

```
 keys: "chat:<id>"     → GET /api/events?chatId=<id>
       "channel:<name>" → GET /api/events?channel=<name>
                             (board | chats | card-<id> | feature-<id>)

 events.js registry
   ┌────────────────────────────────────────────────┐
   │ "channel:board"  ──► EventSource (permanent)   │
   │ "chat:<id>"      ──► EventSource (per selected) │
   │ "channel:card-x" ──► EventSource (per dialog)   │
   └────────────────────────────────────────────────┘
   attach(key) / attachChannel(name): no-op if key already live;
   NEVER closes other streams.
   closeKey(key): drops exactly one stream.
   close(): drops everything — wired to pagehide.
```

Key semantics:

- **Attach is additive and idempotent.** Attaching stream B never
  touches stream A. Switching views, opening dialogs, or selecting a
  different chat only adds/removes its own key.
- **Subscriptions survive view switches.** The board channel is
  attached when the board wires up and is never dropped — it stays
  live while you sit in the chat view. The chat stream is attached
  when a chat is selected and stays live while you sit on the board.
  There is no detach/reattach cycle, hence **no race window** where an
  event lands between detach and reattach and is silently missed.
- **Reconnect = refetch.** On the `open` event a chat stream refetches
  the chat (3 retries, 1s apart) and dispatches a `reconnect` event
  with `{chatId, messages, turnRunning, contextUsage, watchPending,
  stopFlagged}`. Channel streams treat reconnect as a no-op because
  their handlers refetch anyway (see below). There is no
  `Last-Event-ID` resumption — a refetched full state is the source of
  truth, which makes dropped events harmless.
- **One flat dispatch table.** Handlers register by event *type*
  (`subscribe(type, fn)`), across all streams. Each handler runs in
  its own try/catch; a throwing handler is logged and cannot break
  other handlers or the stream.

## Server side (sse.py)

- `/api/events` takes `chatId` XOR `channel` (else 400).
- `chatId` → a single subscription on the chat's own channel; no
  board bleed.
- `board` / `chats` → plain single-channel streams with raw event
  names.
- `card-<id>` → overlay queue (card poller) **plus** the board bus as
  a base; base events arrive wrapped as `{"channel":"board", ...}`
  under the event name `board`, so one connection carries both tiers.
  `feature-<id>` behaves the same with the feature bus as base.
- Channel names are validated: `board`/`chats`/`runs` always valid;
  `card-<id>`/`feature-<id>` require the entity to exist (else 404).
- A 15s heartbeat (`: ping` comment) keeps intermediaries from
  reaping idle connections. Client disconnects (broken pipe/reset)
  unsubscribe cleanly in the `finally` block.
- The bus itself (`events.py`) is in-process with a **256-event queue
  per subscriber**; on overflow the *subscriber is dropped* (a too
  slow or dead client never blocks publishers). The client's reconnect
  refetch heals the resulting gap.

## The reconciliation template

**Event → refetch; the server is authoritative. No incremental
patching.**

Handlers never try to apply an event payload to the DOM in place. On
any relevant event they re-run the fetch-and-render pass
(`refresh()` on the board, `getChat()` on reconnect). Events are
*invalidation signals*, not data. This is what makes dropped
connections, reordered events, and multi-tab races all safe with
zero coordination logic. (Incremental patching is a possible future
optimization, not the current design.)

## Who attaches what

```
 chat view:   chat:<id> attached (selected chat)
              or channel:chats attached (no chat selected —
              list-level events reach every tab)
 board view:  channel:board — permanent, attached at wire-up,
              survives switching to chat view
 goal dialog: channel:card-<id> / channel:feature-<id> attached on
              open; the previous overlay key is dropped per-key via
              closeKey (state.overlayChannel tracking)
 health view:  channel:health attached on show (onShow) and closed
              per-key on view leave (onLeave) — subscribe-when-screen-
              open, unlike the board's permanent attach. Server side
              ralphman/health/bridge.py observes the health aggregator
              and publishes a lightweight health_updated signal on the
              SSE bus; the client refetches /api/health on receipt.
 events view:  channel:events attached on show (onShow) and closed
              per-key on view leave (onLeave) — same subscribe-when-
              screen-open model. Server side ralphman/events_log/store.py
              publishes queue_event / dead_letter_event notifies on the
              durable write; each notify refetches ONLY the list it
              names from /api/events/queue or /api/events/dead-letter.
              The queue can hold a lot of data, so the frames carry
              the notify signal, never the row payload.
 logs view:   channel:runs attached on show (onShow) and closed
              per-key on view leave (onLeave) — same subscribe-when-
              screen-open model, and the view replaced its old 10s
              poll with this stream. Server side
              ralphman/log_exporter.py publishes runs_updated once
              per flush that actually appended rows to the .ralph
              tree (the files this view reads); the client refetches
              /api/runs on receipt.
```

board.js reacts to events: any board event → `refresh()`;
`feature_deleted`/`card_deleted` closes a matching open dialog;
`scheduler_status` re-renders the system line; `card_event` feeds the
goal dialog (append event, running/terminal state transitions,
iteration-rail reload).

## Recipe: migrate a screen's refresh button to live updates

1. **Name the event and pick its tier.**
   - If your mutation goes through a board/chat API that already
     publishes (`_publish_board`, chat bus publish): reuse the
     existing event (`card_updated`, `chat_updated`, ...). Nothing
     server-side to do.
   - If it's a new mutation: add a publish at the mutation site.
     Durable row first (if it belongs in `board.db`'s
     `events_log`), then bus fan-out. Add the event name to the
     client's event set for its channel in `events.js`
     (`BOARD_EVENTS`, `CHAT_CHANNEL_EVENTS`, `KNOWN_EVENTS`) or the
     dispatch is silently filtered.
   - If the mutation has no hook (background writer to a raw
     store): only that case needs a poller — and it should be
     dialog/watch-scoped like the card poller, not global.
2. **Decide the channel.** Board-level mutation → `board` channel.
   Cross-chat list change → `chats`. Per-chat change → the chat's
   own channel (client is subscribed iff the chat is selected).
3. **Client handler = refetch.** `subscribe("your_event", ...)` where
   the handler re-runs the screen's fetch-and-render function. Do not
   patch the DOM from the payload. If the event can delete the
   entity the screen shows, close/redirect like `card_deleted` does.
4. **Check attach lifetime.** Permanent for the screen (board
   pattern) or scoped to a selection/dialog (overlay pattern)?
   Attach where the feature wires up; drop per-key only if scoped.
5. **Test it.**
   - Unit: dispatch the event name through the events registry with a
     fake EventSource; assert the refetch handler fired (see
     `tests/events.test.js`).
   - Server: assert the mutation publishes the event
     (bus `subscriber_count`/captured publish, per the board_api test
     pattern — remember the per-module event-log default binding
     rule).
   - E2E (for user-visible flows): open the page against an isolated
     `--data-dir` server, mutate via API, assert the DOM changed
     without a reload.

## Known boundaries

- **Multi-tab works by construction.** Every tab holds its own
  EventSource set; there is no leader election or coordination. N tabs
  = N refetches per event — acceptable at single-user scale.
- **HTTP/1.1 caps ~6 connections per origin.** Each stream is one
  held-open request. The current steady state is 2–3 (board channel,
  selected chat, +1 per open overlay). This is the scaling horizon:
  if streams ever outnumber the cap, other page requests start
  queueing. HTTP/2 multiplexing or fewer channels would be the fix.
- **Overflow drops the subscriber, not the event queue.** A client
  that can't drain 256 events is disconnected by design; its reconnect
  refetch is the recovery. Expect a visible re-fetch after long
  browser-tab throttling, not stale UI.
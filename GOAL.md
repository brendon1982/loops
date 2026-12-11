# Goal 28: Watch subscriptions table and register-and-return watch contract

Watches must survive restarts and must not hold resources. Today
`goal_watch` (`tools/goal_watch.py`) blocks a chat worker thread for up
to 30 minutes polling the goal's column every ~2s, and during that
time `TurnBusyError` locks the chat — the user cannot even send a
message. The replacement contract: watch tools **register and return
immediately**; the result arrives later as an injected tool result
(Goal 29 dispatches, Goal 30 delivers).

## Scope

1. New migration in `ralphman/migrations/board_migrations.py`:
   `watch_subscriptions` table in board.db:
   - `id` (autoincrement PK)
   - `chat_id` (TEXT NOT NULL) — the chat to notify
   - `target_kind` (TEXT: `goal` | `feature`)
   - `target_id` (TEXT NOT NULL)
   - `condition` (TEXT NOT NULL) — for goals: `done` / `failed` /
     `any` (leaves `wip`); for features: `complete` / `attention` /
     `left_running` (any terminal-ish move)
   - `status` (TEXT: `pending` / `fired` / `expired`, CHECK
     constrained)
   - `created` (REAL NOT NULL), `fired_at` (REAL nullable)
2. Rewrite `goal_watch` to the register-and-return contract: it
   writes a subscription row and returns immediately ("subscription
   #N created; you will be notified when the condition is met"). No
   polling loop, no blocking, no timeout parameter (the wait is now
   unbounded by design — durability replaces it).
3. Define the shared contract both `goal_watch` and `feature_watch`
   use (registration helper, result formatting, expiry rules) so
   Goal 31's `feature_watch` is a thin tool on top.
4. Expiry rules: when the watched goal or feature is deleted, its
   pending subscriptions expire (status `expired`) — they never fire.
   Hook the deletion paths (`goal_delete`, `feature_delete` cascade)
   or evaluate expiry lazily at fire time (decide; lazy evaluation is
   simpler and needs no hooks).
5. Dedup: allow multiple subscriptions per chat+target+condition at
   registration time, but coalesce at fire time (Goal 29) so one
   transition produces one notification per subscription, not a
   storm.

## Key decisions to settle in this goal

- Whether `goal_watch` keeps any synchronous mode at all.
  Recommendation: drop it — the blocking mode is exactly the
  resource-holding problem this goal removes, and its 30-minute cap
  was arbitrary.
- Condition vocabulary: keep it small and explicit; document each
  condition's exact predicate against the DB state.

## Explicitly out of scope

- The dispatcher and firing logic (Goal 29).
- The `feature_watch` tool itself (Goal 31) — this goal defines the
  contract it builds on.
- Chat-engine delivery mechanics (Goal 30).

## Tests

- Migration test: fresh and existing board.db migrate cleanly.
- `goal_watch` registration test: returns immediately with the
  subscription id; a `pending` row exists with the right chat/target/
  condition; the tool performs no polling (assert no sleep/wait).
- Expiry test: deleting the watched goal expires its pending
  subscriptions (or lazy evaluation marks them expired at fire time).
- Contract test: the shared registration helper is reusable by a
  second tool (feature kind) without changes.
- Rewrite the existing `tools/test_goal_watch.py` suite for the new
  contract (the old blocking tests are replaced, not extended).
- Run the full suite (`python run_tests.py`) — all suites must pass.

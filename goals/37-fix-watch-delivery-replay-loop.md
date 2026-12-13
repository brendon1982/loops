# Goal 37 — Fix the watch delivery replay loop (record delivery, scan by call_id)

## Objective

Stop the watch dispatcher's delivery replay from re-delivering a fired
subscription forever. Replace the chat-tail heuristic with a recorded
delivery marker (`delivered_at`) plus a full-array call_id scan as the
fallback for rows where the marker is not yet set.

## Background (the bug)

A `feature_watch`/`goal_watch` subscription fires correctly (row marked
`fired` in `board.db`), and the first delivery appends the "Watch
fired" tool result against the parked call's original call_id. But the
replay path (`ralphman/watch_dispatcher/delivery.py::_deliver_fired`,
run on every sweep) decides "already delivered?" with `_delivered()`:
it checks whether the chat's **last message** is a tool result whose
`tool_call_id` matches a watch call in the preceding assistant message.

Two compounding failures:

1. The tail check is a snapshot, not a record: any later message (a
   tool result, a user message) flips the verdict back to "not
   delivered", so the next sweep re-delivers.
2. Re-deliveries can never satisfy the check: on replay there is no
   dangling watch call left to attach to, so the result is appended as
   a standalone tool message with `tool_call_id = None`, which can
   never match. The subscription looks undelivered forever — an
   infinite delivery loop fed by its own deliveries.

## Requirements

### Schema: two new columns on `watch_subscriptions`

- `call_id` — the id of the watch tool call that created the
  subscription. Captured at registration time.
- `delivered_at` — timestamp set when the notification result has been
  appended to the chat. NULL until delivered.

Migration: `ALTER TABLE ... ADD COLUMN` (both nullable). Existing rows
keep NULL in both columns; the fallback path below handles them.

### Capturing `call_id` — no tool signature change

The model's tool call id is already available at dispatch time:
`ralphman/chat_engine/turn.py` iterates `tool_calls` and has each
`call.get("id")` in hand (it is the same id used for watch parking).
Plumb it through the existing dispatch seam — `execute_tool` already
receives per-call context kwargs such as `chat_id` (see
`tools/core/dispatch.py`, the `goal_watch`/`feature_watch` branch) —
down to `register_subscription` in `tools/watch_support.py`, which
stores it on the subscription row. The public tool signatures
(`goal_watch(store, goal_id, until, chat_id)`,
`feature_watch(store, feature_id, until, chat_id)`) and their JSON
tool specs must NOT change: the call_id is dispatch context, not a
model-supplied argument.

### Delivery recording

When a notification result is appended (`_append_notification` /
`_start_delivery`), set `delivered_at` on the subscription in the same
transaction (or immediately after, atomically enough that a crash
between the two is covered by the fallback scan below).

### Fallback scan — only when `delivered_at` IS NULL

Replace the tail heuristic in `_delivered()` with:

1. If `delivered_at` is set → delivered. The scan is never consulted.
2. If `call_id` is set → scan the **whole** chat message array for a
   `tool`-role message whose `tool_call_id` equals it. Found →
   delivered.
3. If `call_id` is NULL (legacy rows) → infer: find watch tool calls
   in the chat's assistant messages whose arguments reference this
   subscription's `target_id`, then check whether a tool result with
   that call_id exists anywhere in the array. Found → delivered.

The scan is position-independent: later messages in the chat must not
change the verdict.

## Explicitly not acceptable

- Keeping the chat-tail heuristic as the primary check.
- Re-delivering a subscription whose `delivered_at` is set, regardless
  of what the chat tail looks like.
- Changing the watch tools' public signatures or JSON specs.

## Tests

- **Regression (the loop scenario):** a fired subscription is delivered
  exactly once across repeated sweeps — run `sweep()` (or the replay
  path) multiple times after one delivery and assert only one "Watch
  fired" result is appended and only one resume turn is requested.
  Extend `ralphman/tests/test_watch_dispatcher.py` and
  `test_watch_dispatcher_stop.py`.
- **Migration/legacy path:** a `fired` row with NULL `call_id` and NULL
  `delivered_at` whose result is already in the chat (found via the
  target_id inference) is not re-delivered.
- **Crash window:** result appended but `delivered_at` not yet set →
  the next sweep recognizes delivery via the call_id scan and does not
  re-deliver.
- Existing watch tests must keep passing; never weaken, skip, or delete
  an assertion.

## Verification

- Full suite via `python run_tests.py` must pass before completing.
  No live end-to-end check required.

## Constraints

- Follow AGENTS.md: no goal/file numbers in code comments, test
  discipline, commit hygiene.
- `ralphman/watch_dispatcher/delivery.py` is near the 500-line limit —
  if the change pushes it over, split mechanically per AGENTS.md.

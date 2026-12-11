# Goal 31: feature_watch tool

The feature-level watch tool, built on the shared register-and-return
contract (Goal 28). An agent (or a chat user via the agent) can ask
"tell me when this feature is done" and get a notification later —
without blocking a turn, without holding a thread, and surviving
restarts.

## Dependency

Requires Goal 28 (subscriptions table + shared contract) and works
with Goals 29/30 for delivery. The condition semantics depend on
Goal 24: a failed pipeline lands the feature in `attention`, so
watching for `attention` is how a chat learns its feature's review
failed.

## Scope

1. New tool `feature_watch` in `tools/feature_tools.py` (or a sibling
   module), following the Goal 28 contract:
   - `feature_watch(feature_id, until=None)` registers a subscription
     and returns immediately ("subscription #N created; you will be
     notified when the feature reaches <condition>").
   - Conditions:
     - `complete` — the feature status is `complete`
     - `attention` — the feature status is `attention` (includes
       failed pipelines per Goal 24)
     - `left_running` (default) — the feature leaves `running` or
       `reviewing` for any terminal-ish status (`complete`,
       `attention`); catches both success and failure in one watch
   - `until` accepts `complete`, `attention`, or `any` (alias for
     `left_running`); invalid values return an `error: ...` string.
2. Registration in `tools/core.py`: add to `FEATURE_TOOLS`, the
   chat-only routing sets, dispatch and labelling in
   `make_execute_tool` / `make_tool_metadata`, and the intent
   signature (`feature:<feature_id>`) where the other feature tools
   are handled. Chat-only, like the other feature tools — never
   registered for the loops.
3. Expiry: deleting the watched feature expires its pending
   subscriptions (per the Goal 28 expiry rule).
4. Result formatting on fire (consumed by Goal 29): the feature
   record (status, needs_attention, description) plus recent feature
   history rows and its pipeline-run summary — bounded, mirroring the
   goal_watch output shape.

## Explicitly out of scope

- The dispatcher and delivery (Goals 29/30).
- The subscriptions table (Goal 28).
- Any change to `goal_watch` beyond what Goal 28 already did.

## Tests

- Registration test: returns immediately with the subscription id; a
  `pending` row exists with target_kind `feature` and the right
  condition; no polling occurs.
- Condition tests: each condition's predicate matches the documented
  DB state (complete / attention / left_running).
- Expiry test: deleting the watched feature expires pending
  subscriptions.
- Routing test: the tool is chat-only (registered in the chat
  registry, unknown to the loop registries), with the correct intent
  signature.
- Error tests: unknown feature id, invalid `until` value.
- Run the full suite (`python run_tests.py`) — all suites must pass.

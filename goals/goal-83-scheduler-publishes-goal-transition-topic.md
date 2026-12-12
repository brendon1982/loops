# Goal 83 — Scheduler lifecycle moves publish the goal.transition topic

## Context

The watch dispatcher's fast hook path is the durable topic events
(`goal.transition`, `feature.transition`, `pipeline.finished`): the
dispatcher matches them by channel name and evaluates immediately.

User-driven moves get this treatment — `ralphman/board_api/cards.py`
publishes the board-channel event **and** `_publish_goal_transition`
publishes `goal.transition` alongside it.

Scheduler-driven moves do not. `ralphman/scheduler.py`
`publish_card_moved` (used by every lifecycle move: wip, done,
stopped/failed, loop-failed, recovery) publishes only the board-channel
`card_moved` event. Combined with goal 82's payload-shape bug, that
event is ignored by the dispatcher — so a scheduler-driven goal
completion (the normal case) never reaches the watch hook path at all.
The only remaining trigger is the coordinator's periodic housekeeping
sweep, which fires late and makes watch notifications (and everything
downstream: feature review, the pipeline, the one-shot agent runs)
appear broken.

## What to do

### 1. Publish the transition topic from the scheduler

- In `ralphman/scheduler.py`, extend `publish_card_moved` (or add a
  sibling helper called from the same lifecycle sites) to also publish
  `events_log.publish_transition(events_log.GOAL_TRANSITION_TOPIC,
  {"cardId": card_id})` after the board-channel publish.
- Keep the same best-effort discipline as the existing publish: a
  transition-publish failure must never kill the scheduler loop, and
  per goal 77 it must be logged (debug is fine — the sweep backstop
  covers a lost publish).
- One publish per lifecycle move; do not double-publish where a
  transition topic is already emitted (check the call sites:
  `_run_card`, the outer guard, recovery).

### 2. Tests

- Extend `ralphman/tests/test_scheduler.py` (the existing lifecycle /
  recovery publish assertions live there): assert that a lifecycle move
  publishes both the board-channel `card_moved` event and a
  `goal.transition` row carrying the card id.
- Add one end-to-end test in `ralphman/tests/test_watch_dispatcher.py`
  (or the scheduler test, whichever fits the existing harness): a
  scheduler-driven move to `done` fires a pending `goal`/`done`
  subscription through the hook path without waiting for the sweep.

## Constraints

- The sweep backstop stays — this goal adds the fast path, it does not
  remove the backstop.
- Do not delete or weaken existing tests.
- Keep touched files under the 500-line limit (AGENTS.md);
  `scheduler.py` is close to the limit — if the change pushes it over,
  extract the publish helpers into a cohesive module rather than
  squeezing.
- Follow the failure-logging discipline (goal 77).

## Done when

- Every scheduler lifecycle move publishes a `goal.transition` topic
  event for the card.
- A scheduler-driven completion fires a matching watch subscription
  through the hook path in tests.
- Full suite green; commit with a concise message.

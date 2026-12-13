# Goal 20: Add a first-class `goal_stop` tool

## Problem

Stopping a running goal's loop currently requires reaching past the tool
set with `curl POST /api/board/cards/<id>/stop`. The user's design
philosophy is to control everything through chat (except global
scheduler/coordinator start-stop), so there must be a first-class tool.

## What exists today

- The server endpoint `stop_board_card` lives in
  `ralphman/board_api/cards.py:256`. It:
  - validates the card exists (404 otherwise),
  - refuses unless the card is in `wip` (409 "Only wip cards can be stopped"),
  - refuses unless the scheduler is running and this card is the
    scheduler's `current_card_id` (409),
  - calls `sched.stop_current()` (sets the loop's cancel event; the
    scheduler keeps running and picks the next todo card once the loop
    observes cancellation),
  - publishes `card_stop_requested` on the board bus.
- The scheduler mechanism is `Scheduler.stop_current()` in
  `ralphman/scheduler.py:155`.
- There is NO tool wrapping this. `tools/goal_tools.py` has zero
  references to "stop".

## What to build

A new tool `goal_stop(goal_id)` that mirrors the endpoint's behavior but
is callable as a chat tool. Follow the existing goal-tool patterns in
`tools/goal_tools.py` (e.g. `goal_move`, `goal_delete`):

- Degrade errors to tool-result strings (the `_error(exc)` pattern),
  never raise.
- Return a human-readable success string.
- Reuse the existing store/scheduler access patterns the other goal
  tools use (they reach the board store via the same `paths`/store
  plumbing — check how `goal_move` gets its `store`).

### Behavior to replicate from `stop_board_card`

1. Card not found -> error string.
2. Card not in `wip` -> error string ("Only wip cards can be stopped").
3. Scheduler not running -> error string.
4. Card is not the scheduler's current card -> error string ("No loop
   is running for this card").
5. Otherwise call `sched.stop_current()` and return a success string
   ("Loop stop requested for goal ...").

### Design decision: where the stop logic lives

The endpoint logic in `board_api/cards.py` is tangled with HTTP
concerns (404/409 mapping, `_publish_board`). The tool should NOT
import from `board_api` (that's the HTTP layer). Two options:

- **Option A (preferred)**: extract the core stop logic into a shared
  helper the tool and the endpoint both call, so behavior stays in sync.
- **Option B**: reimplement the guard sequence in the tool against the
  store + scheduler directly. Simpler, but risks drift from the endpoint.

Prefer Option A if the extraction is clean; otherwise Option B with a
comment noting the endpoint parity.

## Registration

Board tools register at three points (see the docstrings in
`tools/goal_specs.py` / `tools/chat_registry.py`):
1. The spec list (`tools/goal_specs.py` or wherever goal specs live).
2. The chat registry (`tools/chat_registry.py`) — board tools are
   chat-only, NOT in the loop registry.
3. The dispatch table that maps tool names to implementations.

Add `goal_stop` to all three. It must NOT be added to the loop
registry (board tools are chat-only — see `tools/loop_registry.py`
docstring).

## Tests

Add tests in `tools/test_goal_tools.py` following the existing
`GoalMoveTests` / `GoalDeleteTests` patterns:
- Happy path: a wip card that is the scheduler's current card stops
  successfully.
- Not-wip card -> error string.
- Unknown goal -> error string.
- Scheduler not running -> error string.
- Card not current -> error string.
- The tool is dispatchable in the chat registry and NOT in the loop
  registry (mirror `test_goal_tools_not_dispatchable_in_loop_registry`).

Use fakes for the scheduler boundary (the test base must inject a fake
scheduler — do not construct the production scheduler).

## Constraints

- Pure addition; do not change existing tool behavior.
- The tool must not import from `ralphman.board_api` (HTTP layer).
- Follow AGENTS.md: no goal/file numbers in comments, file under 500
  lines, full suite must pass before completing.

## Verification

- `python -m pytest tools/test_goal_tools.py` passes.
- Full suite passes.
- Manual check: with the scheduler running a wip goal, calling
  `goal_stop` on that goal halts its loop (the card leaves wip).
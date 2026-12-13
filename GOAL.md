# Goal 22: Enforce the wip-move guard in the `goal_move` tool

## Problem

The `goal_move` tool can currently move a card that is in `wip` — i.e.
a card whose loop is actively running. This is the "messy" case: yanking
a card out from under a running loop. The HTTP API already refuses this,
but the tool bypasses the API and calls the store directly, so the
guard is not enforced.

## Root cause (confirmed in source)

- The **HTTP endpoint** enforces the guard in
  `ralphman/board_api/cards.py:233`:
  ```python
  if card["column"] == "wip":
      raise ValueError("A wip card cannot be moved manually; "
                       "only the scheduler moves cards in/out of wip.")
  ```
- The **store method** `BoardStore.move_card` in
  `ralphman/board/cards.py:222` has NO wip check — it validates the
  column and reason, then writes.
- The **tool** `goal_move` in `tools/goal_tools.py:304` calls
  `store.move_card(...)` directly, so it never hits the API guard.

Result: the guard lives only in the HTTP layer. Any caller that reaches
the store directly (like the tool) can move wip cards.

## The fix

Enforce the same guard the API uses, so the tool and the endpoint agree.
Two placement options:

- **Option A (preferred)**: push the guard down into the store
  (`BoardStore.move_card`), so every caller — tool, endpoint, scheduler —
  shares one rule. The scheduler moves cards in/out of wip through a
  different path (it sets the column directly during loop transitions),
  so verify the scheduler does NOT call `move_card` for wip transitions
  before adding the guard to the store; if it does, the guard needs a
  bypass parameter or the scheduler path needs separating.
- **Option B**: add the guard in the tool (`goal_move`) only, mirroring
  the API's check. Simpler and lower-risk, but leaves the store
  unguarded for any future direct caller.

Investigate which callers of `store.move_card` exist (grep for
`move_card(`) and choose the option that does not break the scheduler's
own wip transitions. If the scheduler uses `move_card` for wip moves,
Option A needs a bypass; otherwise Option A is cleanest.

### Behavior

When a move is attempted on a card currently in `wip`:
- Return an error string (tool path) or raise ValueError (store path),
  matching the API's message: "A wip card cannot be moved manually;
  only the scheduler moves cards in/out of wip."
- The error must be clear that the card must be stopped first (via
  `goal_stop`, Goal 20) before it can be moved.

## Tests

Add tests in `tools/test_goal_tools.py` (GoalMoveTests):
- Moving a wip card via `goal_move` returns an error string and does
  NOT change the card's column.
- Moving a non-wip card still works (existing tests must keep passing).

If Option A (store guard) is chosen, add a store-level test too, and
verify the scheduler's wip transitions still work (run the scheduler
tests).

## Constraints

- Do not break the scheduler's ability to move cards in/out of wip
  during normal loop transitions — the guard is for MANUAL moves only.
- Do not weaken existing tests.
- Follow AGENTS.md: no goal/file numbers in comments, full suite must
  pass before completing.

## Verification

- `python -m pytest tools/test_goal_tools.py` passes.
- Full suite passes (especially scheduler tests, if Option A).
- Manual check: with a wip goal, `goal_move` on it returns an error and
  the card stays in wip.
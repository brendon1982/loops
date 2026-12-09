# Goal: Scheduler — dependency gating on card links

Teach the scheduler to respect `depends_on` links when choosing the next
card. The links data model and the `board_link` tool already exist
(`card_links` table in the board catalogue database); this goal makes
the scheduler read them.

## What to build

1. **Eligibility filter** in `ralphman/scheduler.py`:
   - When scanning the `todo` column for the lowest-position card, skip
     any card that has a `depends_on` link pointing at a card that is
     not in `done`.
   - A card whose dependencies are all `done` (or that has no
     dependencies) is eligible as before.

2. **Blocked-card surfacing**:
   - When the scheduler finds todo cards but all are blocked by
     dependencies, it stays idle (no card runs) — but record why:
     append a `card_history` row is NOT appropriate (no movement
     happened); instead expose blocked state via a new store method
     `blocked_cards()` returning todo cards with their unmet
     dependencies, and include it in the scheduler status API
     (`/api/scheduler/status`) so the UI and tools can see it.

3. **Failure propagation rule**:
   - If a dependency lands in `failed`, its dependents simply stay
     blocked (no automatic movement). Document this rule in the
     scheduler module docstring.

4. **Status visibility**:
   - `board_read` output gains a `blocked_by` field for todo cards: the
     titles of unmet dependencies (empty when eligible).

## Constraints

- No changes to the links data model or the `board_link` tool.
- The scheduler's existing lifecycle (complete -> done, failed ->
  failed, stop -> failed, crash recovery) is unchanged.
- Stdlib only.

## Definition of done

- Scheduler tests (extending the existing fake-loop-engine suite)
  cover: eligible pick order with dependencies; blocked cards skipped
  in favour of lower-priority eligible ones; all-blocked idle state;
  dependency moving to done unblocks the dependent on the next poll;
  dependency failing leaves dependents blocked.
- `blocked_cards()` and the status API addition are unit-tested.
- All existing tests pass, plus the new ones.
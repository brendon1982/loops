# Goal 21: needs_attention flag must block the queue

A failed goal sets the feature's `needs_attention` flag, but the
scheduler keeps running goals anyway — including the next goal of the
same feature and goals of other features. The settled design says the
flag halts the whole queue.

## Context — the bug

Settled design (`investigations/feature-level-work-and-review-pipeline.md`,
decision 20):

> **Failure blocking**: Halt the whole queue on attention: a feature
> needing attention blocks all other features' goals (single shared
> repo/branch today — a failed goal leaves the tree in an unknown
> state).

And decision 6: a failed goal card moves to `failed`; the feature
stays in its current status (`running`) with the `needs_attention`
flag set; the flag clears automatically when no `failed` cards remain.

The implementation has a gap:

- `ralphman/coordinator.py::Coordinator.on_card_failed` sets
  `needs_attention=1` on the feature (correct).
- `ralphman/coordinator.py::Coordinator.card_eligible` (the scheduler
  eligibility hook) blocks the queue only when a feature's **status**
  is `attention` or `reviewing`. It never consults the
  `needs_attention` **flag**.
- Since a failed goal keeps the feature in `running` status (by
  design), the flag never blocks anything.

Observed on 2026-12-10: goal 1 of the "Hello world file feature"
failed; the scheduler immediately picked goal 2 of the same feature
(one second later) and ran it. The feature showed `needs_attention: 1`
the whole time.

## What to fix

1. **`Coordinator.card_eligible`**: while any feature has
   `needs_attention` set, no feature-scoped card is eligible (the
   whole queue halts — same rule as the `attention`/`reviewing`
   status block). Plain cards (no `feature_id`) keep today's
   behaviour: always eligible.

   Note the interaction with `refresh_attention`: the flag clears
   automatically once no `failed` cards remain for the feature, so
   the halt lifts itself when the user resolves the failed goal(s)
   (moves them out of `failed`). A feature in `attention` status
   keeps the flag until the user moves it back — that path is
   unchanged.

2. **Check the UI reflection** (read-only verification, no changes
   expected): the feature dialog's attention block already explains
   failed goals ("N goal(s) failed: ... Resolve the failed goal(s) to
   clear the flag"). Confirm the queue-halt is visible enough — e.g.
   the scheduler status endpoint or the feature card badge. If a
   small UI addition is warranted (e.g. a "queue halted" indicator),
   keep it minimal and note it in PROGRESS.md; otherwise leave the UI
   alone.

3. **Docstring**: update `card_eligible`'s docstring (and the
   coordinator module docstring's eligibility section) to state the
   flag-blocking rule.

## Constraints

- No behaviour changes beyond the fix: the flag-clearing rule, the
  `attention`/`reviewing` status block, FIFO ordering, and plain-card
  eligibility all stay as they are.
- The halt must lift automatically when the flag clears (no manual
  unblocking action).
- Stdlib only; no new dependencies.

## Tests

- Unit test: a feature with `needs_attention=1` and a `todo` goal —
  `card_eligible` returns False for that goal (and for goals of other
  features).
- Unit test: once the failed card is moved out of `failed` and
  `refresh_attention` clears the flag, `card_eligible` returns True
  again (the halt lifts).
- Unit test: plain cards (no `feature_id`) remain eligible while a
  feature is flagged.
- Integration-style test (scheduler with the coordinator hooks
  wired): goal 1 fails → goal 2 of the same feature does NOT start
  until the flag clears.
- The full test suite must pass (`run_tests.py`).

## Acceptance criteria

- [ ] A feature with `needs_attention` set blocks all feature-scoped
      cards from running (same feature and other features).
- [ ] The halt lifts automatically when the flag clears (no failed
      cards remain).
- [ ] Plain cards are unaffected.
- [ ] Docstrings state the rule.
- [ ] Full test suite passes.
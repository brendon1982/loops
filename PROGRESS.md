# Progress

## Goal: Scheduler — dependency gating on card links — COMPLETE

All work implemented and verified in this iteration.

### Changes

- **`ralphman/board.py`**: new store method `blocked_cards()` — returns
  todo cards with a `blocked_by` list of unmet `depends_on` dependencies
  (`{id, title}`; title `None` when the dependency card is gone, since
  link rows outlive cards). Uses a LEFT JOIN so dangling dependency
  rows still block. Helper `_card_title()`.
- **`ralphman/scheduler.py`**: `_next_todo_card()` now skips blocked
  cards (lowest-position *eligible* card wins; all-blocked → idle, no
  history written). Module docstring documents the dependency gating
  and the failure-propagation rule (failed dependency leaves dependents
  blocked; no automatic movement).
- **`ralphman/scheduler_service.py`**: `/api/scheduler/status` payload
  gains `blockedCards` (id, title, position, blockedBy), degrading to
  `[]` on store errors.
- **`tools/board_tools.py`**: `board_read` output gains a `blocked_by:`
  line — unmet dependency titles for todo cards, empty otherwise;
  deleted dependency renders `(deleted)`.

### Tests (all new ones pass; full suite green)

- `ralphman/tests/test_scheduler.py`: `DependencyGatingTest` — eligible
  pick order with dependencies; blocked card skipped for lower-priority
  eligible one; all-blocked idle state (no runner calls, no movement
  history); dependency done unblocks dependent on next poll; dependency
  failing leaves dependents blocked.
- `ralphman/tests/test_board.py`: `BlockedCardsTest` — empty board,
  eligible exclusion, unmet titles, partial unmet, non-todo columns,
  related_to/blocks exempt, position ordering.
- `ralphman/tests/test_board_api.py`: status endpoint reports
  `blockedCards` and clears when the dependency is done.
- `tools/test_board_link.py`: `BoardReadBlockedByTests` — blocked_by
  titles, empty when eligible/non-todo, `(deleted)` for gone dependency.

### Verification

- `python run_tests.py --python-only`: 392 tests, all suites PASS.
- `python run_tests.py --js-only`: 11/11 JS test files PASS.
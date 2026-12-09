# Progress

## Iteration summary (board_link goal) — COMPLETE

All work for the `board_link` goal is done and verified.

### Final fixes this iteration

1. **SQL precedence bug in `remove_link`** (`ralphman/board.py`): the
   no-target branch built `WHERE from_id = ? OR to_id = ? AND kind = ?`,
   which SQLite parses as `from_id = ? OR (to_id = ? AND kind = ?)` —
   so a kind-scoped removal deleted *all* links outgoing from the card
   regardless of kind. Fixed by parenthesizing:
   `WHERE (from_id = ? OR to_id = ?) AND kind = ?`.
2. **Test expectations corrected** to match the documented cleanup
   behaviour (`delete_card` removes link rows in both directions):
   - `ralphman/tests/test_board.py`:
     `test_remove_link_without_target_removes_all_of_kind_either_direction`
     now asserts the remaining `blocks` link (out for a, in for b) and
     that b's incoming `depends_on` from c is gone.
   - `tools/test_board_link.py`: the two "(deleted)" tests now first
     assert the post-delete state shows no links, then insert a
     dangling row via raw SQL and assert `(deleted)` resolution.

### Verification (all run this iteration)

- `python -m unittest ralphman.tests.test_board_migrations
  ralphman.tests.test_board` → 97 tests OK.
- `python -m unittest discover -s tools -p "test_*.py"` → 256 tests OK.
- `python run_tests.py` → total PASS (tests, feeder, tools, ralphman,
  js all green).

### Feature recap

- Migration 6: `card_links` table (kind CHECK, UNIQUE
  `(from_id, to_id, kind)`, no FKs); board schema at version 6.
- Store: `add_link` (self-link + cycle detection via BFS over
  `depends_on`/`blocks`), `remove_link`, `links_for_card`; `delete_card`
  cleans up link rows in both directions.
- Tool `tools/board_link.py` registered in `tools/core.py` dispatch and
  `tools/chat_registry.py` `TOOLS` (chat-only).
- `board_read` shows a `links:` section.

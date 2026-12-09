# Progress: board_search (FTS5) — COMPLETE

## Done this iteration

1. **Fixed the migration test ordering** in
   `ralphman/tests/test_board_migrations.py`: `_tables()` returns
   sorted names, so the fresh-database expectation is now
   `["card_history", "card_search", "cards"]`. All 11 migration tests
   pass.
2. **Added store index tests** to `ralphman/tests/test_board.py`
   (10 new tests): create indexes the card row, update refreshes the
   index, delete unindexes, goal rows are indexed after
   `refresh_card_search`, refresh replaces stale goal rows, refresh of
   an unknown card is a no-op, `rebuild_search_index` counts rows and
   is idempotent, bootstrap rebuilds an empty index over existing
   cards, and bootstrap does not fire on an empty board. All 48 board
   tests pass.
3. **Wrote `tools/test_board_search.py`** (22 tests, mirroring
   `test_board_query.py`): matching on card title/description/goal
   text, both-sources listing (`card+goal`), snippet context, phrase
   and prefix queries, rank ordering, column filter, empty results,
   empty query / invalid column / bad limit errors, invalid MATCH
   syntax degrading to `error: invalid search query: ...`, limit
   truncation and cap, dispatch via the chat registry, broken-store
   degradation, and non-dispatchability in the loop registry. All pass.

## Verification (all run this iteration)

- `python -m unittest ralphman.tests.test_board_migrations` — 11 OK
- `python -m unittest ralphman.tests.test_board` — 48 OK
- `python -m unittest tools.test_board_search` — 22 OK
- `python -m unittest discover -s tools -t .` — 208 OK
- `python -m unittest discover -s tests -t .` — 27 OK
- Remaining `ralphman.tests` modules (board_api, board_sse,
  migrations, chat_*, events, log_exporter, module_split, scheduler,
  server, settings, sse, turns) — 282 OK

## Definition of done — status

- Migration step-up tests pass (existing v3 database steps up; fresh
  database builds the index). ✔
- Index stays correct across create/update/delete and goal text edits
  (unit-tested). ✔
- `board_search` registered and dispatchable; tests cover matching,
  ranking, column filtering, empty results, invalid syntax. ✔
- All existing tests pass, plus the new ones. ✔

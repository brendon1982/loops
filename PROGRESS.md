# Progress — Goal 86 (Events queue read API)

## Done

- `ralphman/events_log/store.py`: added read-only helpers
  `recent_rows(limit, channel=None, after_seq=None)` (newest last,
  `type` column with `payload["type"]` fallback) and `cursors()`
  (`{consumer: last_seq}`). No publish/ack/consumer behavior changed.
- `ralphman/events_api.py` (new, ~110 lines): `handle_events_get`
  routing plus `queue_view` / `dead_letter_view`.
  - `GET /api/events/queue` — `limit` (default 500, hard cap 2000),
    `channel`, `after_seq` params; returns `{rows, cursors}`.
  - `GET /api/events/dead-letter` — returns `{rows, available}`;
    degrades to `{"rows": [], "available": false, "note": ...}` when
    the `dead_letter` table is absent (goal 85 store missing) or the
    read fails. Goal-77 logging on every swallow (debug for the
    expected absent-store case, warning for unexpected errors).
- `ralphman/server.py`: `do_GET` dispatches `/api/events/queue` and
  `/api/events/dead-letter` to `events_api.handle_events_get` (the
  existing `/api/events` SSE route is untouched).
- `ralphman/tests/test_events_api.py` (new, 11 tests): newest-last
  ordering, type fallback, limit cap keeps newest, hard cap, channel
  filter, after_seq filter, cursors included, 400 on bad params,
  dead-letter rows/limit, graceful degradation when the store is
  absent. No existing tests deleted or weakened.

## Verification

- `python -m unittest tests.test_events_api tests.test_events_log
  tests.test_server_static` (from `ralphman/`): OK.
- `tests/test_file_size_guardrail.py`: OK (all files under 500 lines).
- Full suite `python run_tests_parallel.py`: PASS — 150 modules,
  1938 tests, 0 failures. (One earlier run showed flaky failures in
  `test_board_sse` / `test_code_tools_outline`; both pass
  individually and in the final full run — timing flakiness,
  unrelated to this change.)

# Investigation: why the Python tests are slow

## Summary

The `ralphman` Python suite takes **~50 seconds** for 329 tests. The dominant
cause is a single line of boilerplate repeated in three test files:

```python
threading.Thread(target=self.server.serve_forever, daemon=True)
```

`serve_forever()` defaults to `poll_interval=0.5`. `shutdown()` blocks until the
serve loop exits, and the loop only checks its shutdown flag once per poll
interval. So **every test that spins up an HTTP server pays a flat ~0.5 s
teardown tax**, regardless of how little work the test does.

## Measurements

Baseline (Python 3.15.2, `python -m unittest discover -s tests -t tests`):

| Suite | Time | Tests |
|---|---|---|
| `ralphman` | **50.5 s** | 329 |
| root `tests/` | 0.36 s | 27 |
| `test_ralph_feeder.py` | 0.04 s | 27 |

Per-file breakdown of the `ralphman` suite:

| File | Time |
|---|---|
| `test_board_api.py` | **22.2 s** |
| `test_chat_endpoints.py` | **10.2 s** |
| `test_board_sse.py` | 3.6 s |
| `test_chat_engine.py` | 3.7 s |
| `test_board.py` | 3.6 s |
| `test_board_sse.py` / others | < 2.5 s each |

The two HTTP-server files account for **32 s of the 50 s**.

### Evidence for the 0.5 s tax

Timing individual tests in `test_board_api.py` shows a suspiciously uniform
distribution — no test is slow because of its own logic, they all cost the same:

```
0.72s test_board_history_newest_first_with_paging
0.71s test_board_snapshot_groups_and_orders_by_position
0.70s test_stop_wrong_card_is_409
0.69s test_history_rows_after_loop_outcomes
0.68s test_create_card_non_string_fields_are_400
...
```

Isolating the teardown confirms it:

```
shutdown() alone      0.459s
thread.join() alone   0.000s
```

`thread.join()` returns instantly, proving the delay is entirely inside
`shutdown()` waiting on `__is_shut_down`, which is set by the serve loop after
its next `selector.select(0.5)` timeout.

Note: `daemon_threads` / `block_on_close` do **not** help — the cost is in
`shutdown()`, not `server_close()`. Verified: setting both still measured 0.515 s.

## Secondary causes (smaller)

1. **`test_board_sse.py` (3.6 s / 9 tests)** — `board_api.CARD_POLL_INTERVAL = 0.5`
   and a hard-coded `time.sleep(0.05)` in `tearDown`. One test
   (`test_card_channel_ignores_events_written_before_subscribe`) alone costs 1.71 s.
2. **`test_chat_engine.py` (3.7 s / 20 tests)** — passes `poll_interval=0.5`
   into `run_chat_turn`; the two slowest tests cost 0.88 s and 0.72 s.
3. **`test_server.py`** — one server for the whole class (`setUpClass`), so it
   only pays the 0.5 s once. Already the right pattern.

## Fix (applied)

### 1. Pass a small `poll_interval` to `serve_forever` (the big win)

Three call sites, one-line change each:

- `tests/test_board_api.py:66`
- `tests/test_chat_endpoints.py:65`
- `tests/test_server.py:411`

```python
self.thread = threading.Thread(
    target=self.server.serve_forever,
    kwargs={"poll_interval": 0.01},
    daemon=True,
)
```

Verified in isolation: teardown drops from **0.515 s to 0.014 s** (~36x).

### 2. Secondary poll intervals

- `test_board_sse.py`: override `board_api.CARD_POLL_INTERVAL` to 0.01 in
  `setUp` (restored in `tearDown`), replace the fixed `time.sleep(0.05)` with
  a `join()` on the poller thread, and replace the hard-coded `time.sleep(1.5)`
  in `test_card_channel_ignores_events_written_before_subscribe` with a wait
  on the poller watch list plus a short settle period. 3.6 s -> 1.1 s.
- `test_chat_engine.py`: route `poll_interval` through the `_turn` helper and
  use `TEST_POLL_INTERVAL = 0.01` instead of the hard-coded 0.5.

### 3. Verified end-to-end

| | Before | After |
|---|---|---|
| `test_board_api.py` | 22.2 s | 4.9 s |
| `test_board_sse.py` | 3.6 s | 1.1 s |
| `test_chat_engine.py` | 3.7 s | 1.5 s |
| full `ralphman` suite | 50.5 s | **20.9 s** |
| tests passing | 329 | 329 (all OK) |

**50.5 s -> 20.9 s, a 59% reduction, with no change in test outcomes.**

### 4. Remaining cost in `test_chat_engine.py` — SQLite commit fsync

The suite was still ~3.5 s and *not* poll-interval bound. Profiling showed
tool execution totals 0.02 s across 35 calls and `chat_fn` is instant, so the
time was engine overhead — specifically `ChatStore.add_message`, which cost
~8-16 ms per call.

**Root cause:** every `add_message` commits two SQLite databases (the
per-chat message DB and the catalogue, via `_touch`). On this platform a
commit in the default journal mode costs ~8 ms because it fsyncs. Measured:

| journal mode / synchronous | ms per commit |
|---|---|
| `delete` / `FULL` (SQLite default) | 8.46 |
| `delete` / `NORMAL` | 5.64 |
| `wal` / `NORMAL` | **0.03** |
| `wal` / `OFF` | 0.02 |

**Fix:** set `PRAGMA journal_mode=WAL` and `PRAGMA synchronous=NORMAL` on
both the per-chat connections (`_connect_chat`) and the catalogue
connection (`_connect_catalogue`). This keeps the per-message commit (so the
durability contract — a message is visible to a new store instance as soon
as `add_message` returns — is preserved) but makes each commit ~250x cheaper.

An earlier attempt batched commits every N writes instead; that broke
`test_messages_survive_a_new_store_instance`, which encodes the durability
contract above. WAL achieves the same speedup without weakening it.

Result: `add_message` dropped from ~8-16 ms to **~0.05 ms** (~200x), and
`test_chat_engine.py` from ~3.5 s to **~1.5 s**.

**Applied to every hot SQLite path in the live code** (not just tests):

- `chats.py`: per-chat message DBs (`_connect_chat`) and the catalogue
  (`_connect_catalogue`).
- `board.py`: the board DB (`_connect_board`) — the scheduler writes on
  every card lifecycle event and the API reads on every request.
- `board_api.py`: per-goal DBs (`_connect_goal_db`) — the card poller
  reads every 0.5 s per watched card; WAL also lets readers proceed while
  a writer holds the lock.
- `ralph2/sinks.py`: `SqliteEventSink._write` — the engine emits an event
  per step, the hottest write path during a loop run. The pragmas are set
  before `BEGIN IMMEDIATE` because the safety level cannot change inside
  a transaction.

Not changed (not hot): `scheduler_service.py` (one read per card run),
`migrations/registry.py` (one-time migrations), `log_exporter.py`
(read-only, polls every 2 s).

### 5. Test runner

`run_tests.py` (with `run_tests.cmd` / `./run_tests.sh` launchers) runs all
five suites, times each, and exits non-zero on failure. Documented in the
README under "Tests".

## Notes

- `pytest` is **not installed** in this environment; all suites are
  `unittest`-based. `python -m pytest` fails with "No module named pytest".
- `python -m unittest discover -s ralphman -t .` fails with
  "Start directory is not importable" because `ralphman/` has no `__init__.py`.
  The working invocation is from inside `ralphman/`:
  `python -m unittest discover -s tests -p "test_*.py" -t tests`.
- The root `tests/` and `test_ralph_feeder.py` suites are already fast
  (0.36 s and 0.04 s) and need no attention.
# Progress — Goal 27: Durable event queue

## Status: COMPLETE

All work landed and verified; full suite green (`python run_tests.py` —
12/12 test files passed, including the new `test_events_log`).

## What was built

1. **Migration 12** (`ralphman/migrations/board_migrations.py`):
   `events_log` table (`seq` INTEGER PK AUTOINCREMENT, `channel` TEXT,
   `payload` TEXT, `created` REAL) with `idx_events_log_created`, plus
   `event_cursors` (`consumer` TEXT PK, `last_seq` INTEGER, `updated`
   REAL). `BOARD_SCHEMA.latest_version` is 12. Module docstring
   documents the design (per-consumer cursors, chat events stay
   in-memory, prune policy, topic taxonomy).
2. **New module `ralphman/events_log.py`**: `EventLog` class with
   - `publish(channel, event_type, payload)` — row insert in one
     `BEGIN IMMEDIATE` transaction, commit, then bus fan-out
     (atomicity rule: row first, then bus).
   - `publish_transition(topic, payload)` for internal topics
     (`goal.transition`, `feature.transition`, `pipeline.finished`).
   - `read_events(consumer, after_seq=None, channel, limit)` — reads
     after the consumer's stored cursor (default) or an explicit
     position; does NOT advance it (at-least-once).
   - `ack(consumer, seq)` — per-consumer high-water mark, never
     backwards (upsert via ON CONFLICT).
   - `prune()` — deletes rows older than `RETENTION_DAYS` (7) and
     beyond the newest `MAX_ROWS` (100k); lagging cursors are clamped
     forward in `read_events` (reset policy, never stuck).
   - Module-level default log + `publish`/`read_events`/`ack` helpers,
     `set_default_log()` test seam.
3. **Retrofit in `ralphman/board_api.py`**: `_publish_board` and
   `_publish_pipeline` publish via `events_log` (durable row + bus
   fan-out); `pipeline.finished` (internal topic) is emitted on
   `pipeline_run_finished`. Card poller and chat publishes stay
   in-memory (documented decision).

## Key decisions settled

- Cursor model: **per-consumer cursors** (`event_cursors` keyed by
  consumer name).
- Chat-channel events: **not durable** (UI channels stay in-memory).
- Pruning: age (7 days) + row count (100k); lagging cursor is clamped
  forward to the oldest surviving row (reset, not stuck).

## Final iteration work

1. **`test_board_migrations.py`**: every `latest_version == 11` pin
   bumped to 12; fresh-db table list extended with `event_cursors` /
   `events_log`; column checks for both tables and
   `idx_events_log_created` added; new `test_step_up_from_version_11`
   (v11 db lacks the event-queue tables; step up, verify tables,
   autoincrement seqs, and cursor upsert work; existing card data
   untouched).
2. **New `ralphman/tests/test_events_log.py`** (12 tests): migration on
   fresh + existing (v11 step-up) db; publish writes row + bus fan-out
   (bus wrapped shape `{chatId, type, payload}`); `publish_transition`
   type defaulting; read-does-not-advance-until-ack + cursor never
   backwards; independent per-consumer cursors + channel filtering;
   durability across a new `EventLog` instance on the same file;
   pruning by age with lagging-cursor reset; row-count cap pruning;
   producer retrofit through `board_api._publish_board` /
   `_publish_pipeline` (feature channel + board mirror +
   `pipeline.finished` rows, and no finished topic for non-finished
   events).
3. **`events_log.set_default_log(...)` hook** added to
   `test_board_api.py`, `test_features_api.py`, `test_pipeline_api.py`
   (`journal_mode="OFF"`), `test_board_sse.py` (WAL),
   `test_coordinator.py` (WAL, pointed at `self.board_path`), and
   `test_coordinator_api.py` (`journal_mode="OFF"`); each tearDown
   clears it. `events_log` added to `test_module_split.py` with a
   public-name check.
4. **Bug fix found by the new tests**: `read_events` ignored the
   consumer's stored cursor (it always read from the `after_seq`
   argument, default 0), so acking had no effect on subsequent reads.
   Fixed: `after_seq=None` (new default) reads from the stored cursor;
   an explicit `after_seq` still overrides (replay). Docstring and
   module usage example updated.
5. **Full suite green**: `python run_tests.py` — 12/12 test files
   passed (verified twice).

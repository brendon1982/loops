# Progress — Goal 06: Log exporter (SQLite → filesystem sync)

## Status: COMPLETE (re-verified twice; working tree restored and committed)

## Done

- **`ralphman/log_exporter.py`**: `LogExporter` daemon thread (poll
  interval, like the scheduler) plus `flush_once()` for tests/manual use.
  For each goal DB with events past its `exported` high-water mark it
  appends rows to `.ralph/<run-id>/iter-NN.jsonl` in the `ralph/` loop's
  event format (`model_message` → `assistant` with JSON-string tool-call
  arguments), writes `config.json` and `iter-NN.system.txt` side files,
  and upserts the high-water mark after each successful flush. Read-only
  on `events` rows. Run id derived from the card's `started_at` in the
  `%Y%m%d-%H%M%S-%f` format so exported runs sort like manual ones.
- **Server integration**: exporter started/stopped alongside the
  scheduler in `ralphman/server.py`.
- **`ralphman/tests/test_log_exporter.py`** (15 tests): append past the
  high-water mark, no duplication of already-exported events, events
  never written back, crash-safety (reset mark re-exports safely),
  JSONL shape compared against a real `.ralph/` run folder, lifecycle.
- **`tools/verify_log_exporter.py`**: end-to-end check.

## Verification (this iteration)

- Restored `goals/06-log-exporter.md`, which had been accidentally
  deleted in the working tree (restoration only — file content matches
  the committed version).
- `python -m unittest tests.test_log_exporter` → 15/15 OK.
- Full suite `python -m unittest discover -s tests` → **313 tests, OK**.
- `python tools/verify_log_exporter.py` → OK: a loop run through the new
  system exports 24 events to `.ralph/`; tree is browsable and
  idempotent.
- `git diff HEAD -- ralph/ ralph_feeder.py goals/` → empty: protected
  files untouched.

## Definition of done

- [x] Exporter tests pass; existing suites still pass (no regressions).
- [x] A loop run through the new system produces `.ralph/` output the
      existing Logs view can browse (verified by the tool above).
- [x] `ralph/`, `ralph_feeder.py`, and other goal files untouched.
- [x] PROGRESS.md updated.
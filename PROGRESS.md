# Goal 74: Server error-logging foundation — COMPLETE

## What was done

1. **`ralphman/paths.py`** — added `SERVER_LOG = os.path.join(DATA_DIR, "server.log")`
   next to `FEEDER_LOG`, and `configure()` now recomputes it with the
   instance suffix (`server%s.log`), like the other data-dir files.

2. **`ralphman/logging_setup.py`** (new) — `setup_logging(level=logging.INFO)`:
   - `RotatingFileHandler` (5 MB x 3 backups) writing timestamped,
     levelled, logger-named records to `paths.SERVER_LOG` (resolved at
     call time so `paths.configure()` is honoured).
   - WARNING+ mirrored to stderr via a `StreamHandler`.
   - Idempotent via a module-level `_configured` flag.
   - Nothing configured at import time; only `main()` calls it.
   - `reset_logging()` test-only seam to remove handlers / clear the flag.
   - Decision: the structured log writes to the same `data/server.log`
     file that previously held only the stdout redirect line; the
     `print()` calls were converted to logging, so there is one output
     channel (documented in the module docstring).

3. **`ralphman/server.py`** — `main()` calls `logging_setup.setup_logging()`
   right after `paths.configure()` and before any subsystem starts; the
   two `print()` calls became `log.info(...)` on the `ralphman.server`
   logger.

4. **`ralphman/tests/test_logging_setup.py`** (new) — 5 tests: record
   reaches the log file (tmp data dir via `paths.configure`), idempotent
   double-call, WARNING reaches stderr, INFO does not reach stderr (but
   does reach the file), and `SERVER_LOG` follows `configure()`.

## Verification

- `python -m unittest tests.test_logging_setup` — 5/5 OK.
- Smoke test: server started with `--data-dir <tmp>`; serving line
  landed in `<tmp>/data/server.log` as a structured record.
- Full suite `python run_tests.py` — VERDICT: PASS
  (python: 143 modules, 1878 tests, 0 failures; js: 18 files, 0 failed).

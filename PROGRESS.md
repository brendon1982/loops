# Progress

## State

Goal achieved: feeder log lag fixed via unbuffered Python; UI Clear now truncates feeder.log.

Changes this iteration:
* `ralphman/server.py`:
  * `feeder_start()` now launches the feeder with `sys.executable -u` and
    sets `PYTHONUNBUFFERED=1` in the child environment, so feeder (and, via
    inherited env, ralph.py) stdout is unbuffered and reaches feeder.log
    immediately.
  * Added `clear_log()` which truncates `feeder.log` in place.
  * Added `DELETE /api/feeder/log` endpoint that calls `clear_log()`.
* `ralphman/static/js/api.js`: added `clearFeederLog()` (DELETE /api/feeder/log).
* `ralphman/static/js/feeder.js`: `clearLog()` is now async and calls the
  server endpoint before resetting the DOM panel and offset, so the file is
  actually cleared and the next poll does not repopulate the panel.
* `ralph_feeder.py`: sets `os.environ.setdefault("PYTHONUNBUFFERED", "1")`
  at startup so the feeder is unbuffered even when launched directly
  (ralph_feeder.cmd / .sh), and the env propagates to the ralph loop child.
* `ralph.cmd` / `ralph.sh`: run `python -u ralph.py` for direct launches.

Verification (all run this iteration):
* `python -m py_compile ralphman/server.py ralph_feeder.py` - OK.
* `node --check` on feeder.js and api.js - OK.
* Live HTTP test: started `RalphManHandler` on an ephemeral port, wrote
  content to feeder.log, `GET /api/feeder/log?offset=0` returned it,
  `DELETE /api/feeder/log` truncated the file to 0 bytes, subsequent GET
  returned empty text. Passed.
* Unbuffered behavior test: spawned a script via the same Popen setup
  (`-u` + PYTHONUNBUFFERED) that prints then sleeps; 13 bytes were visible
  in the log file mid-run (before process exit). Passed.

## Next

None - goal achieved.

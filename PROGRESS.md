# Progress

## State

Goal achieved: investigations folder created with both required write-ups.

Changes this iteration:
* Created `investigations/` folder.
* `investigations/feeder-log-retrieval-and-repopulation.md`:
  * Explains the retrieval chain: server.py redirects feeder stdout/stderr to
    `ralphman/feeder.log`; `GET /api/feeder/log?offset=` does a stateless
    byte-offset tail (64 KiB window); `feeder.js` keeps `state.logOffset` and
    `main.js` polls every 2 s.
  * Explains why Clear only momentarily clears: `clearLog()` empties the DOM
    panel and resets the offset to 0, but never touches the file, so the next
    poll re-appends the file from byte 0. Happens even when the feeder is
    stopped because the file persists on disk.
  * Lists fix options (server-side truncate endpoint, offset priming to eof).
* `investigations/feeder-log-lag-during-rel-loop.md`:
  * Explains the lag: feeder stdout is a file, so Python block-buffers
    stdout; `ralph.py` prints without flush, so its output only reaches
    feeder.log when the buffer fills or the process exits.
  * Explains the loop's coarse print granularity (long blocking model calls
    via urllib with 600 s timeout produce silence between prints).
  * Explains the UI polls the file so it can only show flushed bytes.
  * Lists fixes: `python -u` / `PYTHONUNBUFFERED=1`, `flush=True`, or tailing
    the `.ralph` JSONL event files for finer liveness.

Verification:
* Both files exist and cover the two acceptance criteria; content verified
  against actual source (`server.py`, `ralph_feeder.py`, `ralph.py`,
  `static/js/feeder.js`, `static/js/main.js`).

## Next

None - goal achieved.

# How the feeder logs are retrieved, and why clearing them only momentarily works

## TL;DR

The feeder log is a **file on disk** (`ralphman/feeder.log`) that the feeder
process writes to continuously. The web UI never "owns" the log: it only
*reads* the file and appends what it reads into a DOM element. The **Clear**
button empties the DOM element, not the file, so the next poll re-appends the
file's contents and the log appears to "repopulate". This happens even when
the feeder is stopped, because the file still exists on disk.

## How the log is produced

1. `ralphman/server.py` (`feeder_start`) launches the feeder as a detached
   subprocess:

   ```python
   log_file = open(FEEDER_LOG, "a", encoding="utf-8")
   proc = subprocess.Popen(
       [sys.executable, FEEDER_SCRIPT],
       cwd=ROOT_DIR,
       stdout=log_file,
       stderr=subprocess.STDOUT,
       ...
   )
   ```

   The feeder's `stdout` **and** `stderr` are redirected into
   `ralphman/feeder.log`, opened in append mode. Everything the feeder (and
   the Ralph loop it runs, which inherits the same stdout) prints ends up in
   that file.

2. `ralph_feeder.py` simply `print(..., flush=True)`s its messages, so each
   line is written to the file as it happens.

## How the log is retrieved

The retrieval is a **byte-offset incremental tail** implemented in three
layers:

### Server side (`server.py`)

* Endpoint: `GET /api/feeder/log?offset=<n>`
* `read_log(offset)` does:
  * `os.path.getsize(FEEDER_LOG)` to learn the current file size.
  * If the requested offset is stale (larger than the file, e.g. after the
    file was truncated/replaced) it clamps to the last `LOG_TAIL_BYTES`
    (64 KiB).
  * It seeks to `max(offset, size - max_bytes)` and reads up to 64 KiB.
  * It returns `{"offset": <new offset>, "eof": <file size>, "text": <bytes decoded>}`.

So the server is stateless: the *client* is responsible for remembering how
far it has read.

### Client side (`static/js/feeder.js`)

* The module keeps `state.logOffset` (initially `0`).
* `pollLog()` calls `api.feederLog(state.logOffset)`, stores the returned
  `offset`, and appends the returned `text` to the log panel:

  ```js
  async function pollLog() {
    const data = await api.feederLog(state.logOffset);
    state.logOffset = data.offset;
    if (data.text) appendLog(data.text);
  }
  ```

* `appendLog` does `el.logOutput.textContent += text` and scrolls to the
  bottom.

### Polling loop (`static/js/main.js`)

* `setInterval(feeder.pollLog, 2000)` — every 2 seconds the browser fetches
  only the *new* bytes since the last offset and appends them.

## Why "Clear" only momentarily clears the log

The Clear button handler is:

```js
function clearLog() {
  el.logOutput.textContent = "";   // empties the DOM panel only
  state.logOffset = 0;             // resets the read cursor to byte 0
}
```

Two things happen here, and together they guarantee repopulation:

1. **The file is never touched.** There is no API endpoint to truncate or
   delete `feeder.log`; the server exposes only a *read* endpoint
   (`/api/feeder/log`). Clearing is purely a client-side cosmetic action.
2. **The offset is reset to 0.** On the next poll (within 2 seconds),
   `pollLog` asks for the log from byte 0. The server happily returns the
   first 64 KiB of the file, and `appendLog` re-appends all of it to the
   panel that was just emptied.

Net effect: the panel is blank for at most one poll interval (~2 s), then the
entire log (up to the 64 KiB tail window) reappears.

### Why it repopulates even when the feeder is stopped

Stopping the feeder (`feeder_stop`) only terminates the process; it does not
delete or truncate `feeder.log`. The file remains on disk with all its
historical content. Because Clear resets `state.logOffset` to 0, the next
poll re-reads the whole surviving file regardless of whether anything is
still being written to it. The "repopulation" is therefore not evidence that
the feeder is running — it is simply the client re-fetching a file that was
never cleared.

## How to make Clear actually clear (options)

* **Server-side truncation:** add e.g. `POST /api/feeder/log/clear` that
  truncates `feeder.log` to zero bytes (or rotates it), then have the client
  reset `state.logOffset = 0`. Note that on Windows the feeder holds the file
  open in append mode, so truncation is the safer option than deletion.
* **Client-side "hide history":** instead of resetting the offset to 0, set
  `state.logOffset = <current eof>` so subsequent polls only show *new*
  output. The old content stays in the file but is no longer re-displayed.
* **Session-scoped view:** keep the full log in memory in the client and
  clear only the current session's buffer, re-priming the offset from the
  server's `eof` value.

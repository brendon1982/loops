# Why the feeder log lags behind and only shows a rel loop run's output when it finishes

## TL;DR

The feeder log is fed by the Ralph loop's `stdout`, which is **block-buffered
when redirected to a file**, and the Ralph loop itself only prints progress
lines at coarse boundaries (start of an iteration, after each model call,
after each command). A "rel loop" run spends most of its time blocked on a
single long HTTP request to the model endpoint, during which nothing is
printed. The buffered output is only flushed when the process exits (or when
the 4–8 KiB buffer fills), so the log panel appears frozen for the whole run
and then dumps everything at once when the loop finishes.

## The chain of pipes

```
ralph.py (prints progress)
   └─ stdout inherited by:
cmd /c ralph.cmd
   └─ python ralph.py
        └─ stdout inherited from:
ralph_feeder.py  (stdout = feeder.log file handle, opened by server.py)
```

`server.py` starts the feeder with `stdout=log_file` (a real file object),
and both `ralph_feeder.py` and the `ralph.py` child it spawns via
`subprocess.call(["cmd", "/c", RALPH_CMD])` inherit that same file descriptor.
So all three processes write into `ralphman/feeder.log` through the same
inherited handle.

## Cause 1: block buffering when stdout is not a TTY

Python (and the C runtime underneath `cmd.exe`) decides buffering mode from
the *stream*, not the program:

* When stdout is an interactive console (a TTY), it is **line buffered** —
  every newline flushes immediately.
* When stdout is a **pipe or a file** (which is exactly our case: the feeder's
  stdout is `feeder.log`), it becomes **block buffered** (typically 4–8 KiB).

Consequences:

* `ralph_feeder.py` calls `print(..., flush=True)`, so *its own* lines
  ("Starting Ralph loop...", "Ralph loop finished successfully.") appear
  promptly.
* `ralph.py` uses plain `print(...)` with **no flush**. Its output sits in
  the block buffer. Nothing reaches `feeder.log` until either:
  * the buffer fills up (a few KiB of output), or
  * the process **exits**, at which point Python flushes and closes stdout.

That is precisely the observed behaviour: during a run the log shows nothing
new from the loop, and when the loop finishes the whole run's output appears
in one burst.

Note the child processes spawned by `run_command` in `ralph.py` are *not* the
problem — their output goes to a `tempfile` and is captured explicitly. The
lag is entirely about `ralph.py`'s own stdout buffering.

## Cause 2: the loop is mostly silent by design

Even with perfect flushing, the log would still look "chunky", because
`ralph.py` only prints at a few points per iteration:

* `[ralph] iteration N/M` — once per iteration.
* `[ralph]   assistant: <content>` — after a model response arrives.
* `[ralph]   step N: <command>` and the result — around each tool call.

Between those points the loop is blocked inside `api_request` →
`urllib.request.urlopen(...)` waiting for the model endpoint. A single model
call can take many seconds (the timeout is 600 s), and during that entire
window **no code runs and nothing is printed**. A long rel loop run is
therefore a sequence of long silences punctuated by short bursts of output —
the opposite of a smooth live feed.

## Cause 3: the UI polls a file, so it can only show what has been flushed

The web UI (`feeder.js` / `main.js`) polls `GET /api/feeder/log?offset=...`
every 2 seconds and appends whatever new bytes exist in `feeder.log`. The UI
adds no lag of its own — but it also cannot display anything that has not
been *written to the file*. Since the file only receives data when the
buffered stdout is flushed (Cause 1) or when a line is actually printed
(Cause 2), the UI faithfully shows a lagging picture.

## Why it looks worse for a "rel loop" run

A rel loop run is one long `ralph.py` invocation with many iterations. Its
total output often stays under the buffer size for a long stretch, so the
first flush may not happen until the process terminates. The user therefore
sees:

1. "Starting Ralph loop..." (feeder's own flushed line),
2. a long blank period while the loop runs,
3. the entire loop output dumped at once when it exits,
4. "Ralph loop finished successfully." (feeder's flushed line).

## How to fix the lag

* **Run Python unbuffered:** start the feeder with
  `python -u ralph_feeder.py` (or set `PYTHONUNBUFFERED=1` in the environment
  passed by `server.py` to `subprocess.Popen`). This makes stdout line
  buffered / unbuffered even when redirected to a file, so every `print`
  lands in `feeder.log` immediately. This is the smallest, most effective
  fix.
* **Flush explicitly in `ralph.py`:** use `print(..., flush=True)` everywhere
  (or wrap stdout with `sys.stdout.reconfigure(line_buffering=True)` at
  startup).
* **Accept the coarse granularity:** even with flushing, output only appears
  at the print points listed above; for finer-grained liveness, the UI could
  tail the per-iteration JSONL files in `.ralph/<run>/iter-NN.jsonl`, which
  `ralph.py` appends to event-by-event as the loop progresses.

# Goal: Reliable shutdown — SIGTERM handling and an atexit backstop

Make the server's clean shutdown path run no matter how the process is
stopped, so chat data and running loops are never abandoned mid-flight.

## Context — the problem

`ralphman/server.py::main` only reaches `processes.shutdown_all()` via
`KeyboardInterrupt` (Ctrl+C) or a normal exit:

```python
try:
    server.serve_forever()
except KeyboardInterrupt:
    print("RalphMan shutting down.", flush=True)
finally:
    processes.shutdown_all()
```

There is **no SIGTERM handler** and **no `atexit` backstop**. If the
server is stopped by closing the console window, `taskkill /F`, or a
plain `kill` (POSIX), the process dies hard and none of the shutdown
work runs:

- running chat turns are not cancelled and their workers die mid-turn;
- the chat store's buffered catalogue writes are never flushed;
- the log exporter never does its final flush;
- the scheduler/coordinator never cancel and join their loops, so tool
  subprocesses can be orphaned.

This is the most likely cause of recently lost chat content: a hard
kill mid-turn loses everything after the last persisted message.

Note: `ralph_feeder.py` already has the pattern to copy —
`signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))` at line ~28.

## What to build

1. **SIGTERM handler in `server.py`**: register a handler that triggers
   the same clean shutdown as Ctrl+C (stop `serve_forever`, then run
   `processes.shutdown_all()`). Keep it simple and robust; the handler
   must not raise.

2. **Idempotent `shutdown_all()`**: make `processes.shutdown_all()`
   safe to call more than once (guard with a module-level flag/lock),
   because it can now be reached from both the signal path and the
   `finally` block.

3. **`atexit` backstop**: register `processes.shutdown_all` (or a thin
   wrapper) with `atexit` so any normal interpreter exit — including
   `sys.exit()` from a signal handler — still runs the shutdown work
   exactly once.

4. **Platform note**: on Windows, console-close and `taskkill /F`
   cannot be caught by a signal handler; document in the module
   docstring that the clean path covers Ctrl+C, SIGTERM (POSIX), and
   normal exits, and that a forced kill still loses the in-flight turn
   tail (accepted limitation — the per-message commit in
   `chats.py::add_message` keeps everything already persisted).

## Constraints

- Do not change the shutdown *order* in `shutdown_all()`; only make it
  reachable more reliably and idempotent.
- Stdlib only (`signal`, `atexit`).
- Keep the existing `KeyboardInterrupt` behaviour and log line.

## Tests

- A test that calls `shutdown_all()` twice in a row is safe (no
  double-stop errors, no exceptions).
- A test that the SIGTERM handler is registered by `main` (or by a
  small extracted helper that `main` calls) — e.g. via a helper
  function that installs the handlers, unit-tested directly.
- The existing test suite must still pass (`run_tests.py`).

## Acceptance criteria

- [ ] SIGTERM (POSIX) triggers the full clean shutdown path.
- [ ] `shutdown_all()` is idempotent and safe to call from multiple
      paths.
- [ ] An `atexit` backstop guarantees the shutdown work runs on any
      normal exit.
- [ ] Tests pass; the full suite passes.
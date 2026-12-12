# Goal 75: Global thread excepthook — catch every unguarded thread crash

Python calls `threading.excepthook(args)` for **any exception that
escapes a thread's target function**. Installing one hook at startup
is the global safety net: every background thread crash in the
server — scheduler, coordinator, consumers, or anything added later —
gets recorded, even the ones nobody thought to wrap.

Today the server has no excepthook. A crash in `Scheduler._run`
(`ralphman/scheduler.py:213-221` — the thread body has no try/except
at all) kills the daemon thread silently: the process keeps living,
the scheduler is dead, and the only evidence is a card stranded in
`wip` that startup recovery later stamps "loop died with server
shutdown". This goal makes every such crash visible in the log.

Depends on goal 74 (logging foundation) — the hook logs through the
configured logger.

## What to do

### 1. Install a global excepthook at server startup

In the logging setup module from goal 74 (or a small new module),
add:

```python
def install_excepthook() -> None:
    """Log every unhandled thread exception with full traceback."""
    def _hook(args):
        logger.critical(
            "unhandled exception in thread %s",
            getattr(args.thread, "name", "?"),
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )
    threading.excepthook = _hook
```

Call it from `server.py::main()` right after `setup_logging()`.

Notes:

- Use `logger.critical` (or `error`) so it stands out in the log.
- Include the thread name — the server's threads are named
  (`ralphman-scheduler`, `ralphman-loop`, etc.), which is how you
  will tell which subsystem died.
- Do not swallow the exception in a way that changes behavior —
  the hook only logs; Python's default behavior (thread dies) is
  unchanged. (If you want the hook to also keep the process alive
  on main-thread exceptions, that is out of scope — threads only.)

### 2. Tests

Add tests (extend `test_logging_setup.py` or a new
`test_excepthook.py`):

- Start a thread whose target raises; assert the excepthook logs a
  record containing the thread name and the exception type/message
  (use `assertLogs` or capture the log file).
- Assert the hook does not re-raise (the thread still dies quietly
  from Python's perspective — the hook is a logger, not a rescue).

## Constraints

- The hook must never itself raise (wrap its body defensively if
  needed — a broken logger must not crash the process further).
- No behavior changes beyond logging.
- Run the full test suite before completing.
- Commit only when the goal is fully achieved and verified.

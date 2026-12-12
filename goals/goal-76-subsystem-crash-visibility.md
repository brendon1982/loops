# Goal 76: Crash visibility for the long-running subsystem threads

The server runs several long-lived daemon threads whose bodies have
no top-level exception handling:

- `Scheduler._run` (`ralphman/scheduler.py:213-221`) — the poll/run
  loop. An exception escaping `_run_card` kills the thread silently.
- The coordinator's housekeeping loop (`ralphman/coordinator/`).
- The pipeline consumer, chat consumer, and watch dispatcher
  (`ralphman/pipeline_consumer.py`, `ralphman/chat_consumer.py`,
  `ralphman/watch_dispatcher/`).
- The card-event poller thread (`ralphman/board_api/cards.py:76-97`).

Goal 75's excepthook catches these globally, but a bare hook record
is not enough: the operator needs to know **which subsystem died,
what it was doing, and whether the board reflects it**. This goal
wraps each thread body so crashes are logged with context and the
subsystem's state stays honest.

Depends on goals 74 and 75.

## What to do

### 1. Wrap `Scheduler._run` in a top-level guard

```python
def _run(self) -> None:
    try:
        while not self._stop_event.is_set():
            ...
    except BaseException:
        logger.critical("scheduler thread died", exc_info=True)
        raise
```

Decide and document the policy: log-and-reraise (thread dies, the
excepthook also fires) or log-and-continue (the loop survives a
single bad card). Prefer log-and-reraise for the outer guard — a
dead scheduler must be visible, and startup recovery already
handles stranded wip cards. Do NOT silently restart the loop in
this goal.

Also log context inside `_run_card`'s failure paths: which card id,
which column transition, and the exception. The existing
`_run_in_worker` already captures loop-runner exceptions into
`box["error"]` (`scheduler.py:295-309`) — make sure that error text
reaches the log, not just the card row.

### 2. Wrap the other thread bodies the same way

For the coordinator loop, pipeline consumer, chat consumer, watch
dispatcher, and card poller: add a top-level try/except that logs
`critical` with the subsystem name and `exc_info=True`, then
re-raises (or follows each module's existing survival policy —
read the surrounding code first; some consumers already swallow
per-item errors, which is fine — the guard is for the *outer* loop).

### 3. Make recovery honest

`Scheduler.recover()` (`scheduler.py:192-209`) stamps stranded wip
cards with the canned `RECOVERY_ERROR` ("loop died with server
shutdown"). When recovery moves a card, also log a warning naming
the card id and that the cause is unknown — the canned message
alone hides everything. (The real cause will now be in the log from
goals 75/76 for future crashes.)

### 4. Tests

- A scheduler whose `_run_card` raises kills the thread and logs a
  critical record with the card id (use a stub store / stub
  loop_runner).
- The recovery path logs a warning naming the recovered card.
- Each wrapped consumer: a raising body produces a log record with
  the subsystem name.

## Constraints

- No behavior changes beyond logging and the recovery warning —
  do not add auto-restart logic (out of scope; note it as future
  work if you think it belongs).
- Keep each wrapped body's existing per-item error handling intact.
- Run the full test suite before completing.
- Commit only when the goal is fully achieved and verified.

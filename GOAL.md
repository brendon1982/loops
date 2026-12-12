# Goal 78: Scheduler crash stamps the in-flight card with the real error

When the scheduler thread dies while a card is in flight, the card
is currently left stranded in `wip`. Nothing records what actually
killed the loop — the only evidence is the startup-recovery stamp
("loop died with server shutdown", `scheduler.py:79`), which fires
on the *next* server start and says nothing about the cause. This
is exactly how the 13:09 loop death went unexplained.

Goals 75/76 make the crash visible in the log. This goal makes it
visible **on the board, immediately**: the crash guard stamps the
in-flight card with the real error instead of leaving it for
recovery to guess about.

Depends on goals 75 and 76 (the logging foundation and the
`Scheduler._run` guard).

## What to do

### 1. Stamp the in-flight card in the scheduler's crash guard

In the top-level guard added by goal 76 around `Scheduler._run`
(`ralphman/scheduler.py:213-221`), when an exception escapes while
a card is in flight (`self._current_card_id` is set):

1. Read the card id under `self._lock` (the guard runs on the
   scheduler thread; the lock is held briefly elsewhere — do not
   hold it across the stamp).
2. Move the card to `failed` with `reason="scheduler"` and
   `error="<ExcType>: <message>"` — a one-line summary, NOT the
   full traceback. Example: `ValueError: connection reset by peer`.
3. Set `finished_at` and `exit_status="failed"` via the existing
   `_set_card_fields` helper.
4. Publish `card_moved` through the existing `publish_card_moved`
   helper so the board updates live (the current feature landed
   this).

### 2. Keep the stamp best-effort

The stamp itself must never raise — if the crash *was* a database
failure (corruption, locked DB, disk full), the reporting write
will fail too. Wrap the whole stamp in try/except: on failure, log
a warning ("could not stamp in-flight card <id>: <exc>") and fall
back to the log-only path. The log file is the reliable channel;
the card stamp is the convenient one. Never let the guard's own
error handling crash the process further.

### 3. Keep the log record

The guard still logs `critical` with the full traceback
(`exc_info=True`) and the card id — the card gets the one-line
summary, the log gets the detail. Optionally append a pointer to
the card error text ("see server.log") if it fits in one line.

### 4. Leave startup recovery as the backstop

`Scheduler.recover()` (`scheduler.py:192-209`) stays unchanged for
the process-level death case (segfault, OS kill, power loss) where
no in-process handler can run. Its canned message remains correct
for that case. Do not remove or weaken it.

### 5. Tests

- A scheduler whose loop runner raises while a card is in flight:
  the card lands in `failed` with `reason="scheduler"` and the
  one-line error text; a `card_moved` event is published.
- A stamp that raises (stub the store to fail): the guard logs a
  warning and does not propagate; the thread still dies.
- No card in flight when the crash happens: no stamp is attempted,
  only the log record.

## Constraints

- One-line error summary on the card; full traceback stays in the
  log. Do not put tracebacks in the card error field.
- Best-effort stamping — the guard must never raise.
- No auto-restart of the scheduler thread (out of scope, same as
  goal 76).
- Run the full test suite before completing.
- Commit only when the goal is fully achieved and verified.

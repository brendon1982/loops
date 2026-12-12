# Goal 77: Failure logging audit — replace silent swallows with logged failures

Goals 74-76 add logging and outer guards. This goal sweeps the
codebase for the *inner* silent-failure patterns and makes each one
log what it swallowed, so failures are diagnosable after the fact
instead of invisible.

Depends on goals 74-76.

## What to do

### 1. Audit the known silent-swallow sites

Search for `except BaseException: pass`, bare `except Exception:
pass`, and `except ... : return False/None` patterns that discard
the exception. Known sites (verify and extend the list):

- `ralphman/turns.py:82` — chat completion callbacks: `except
  BaseException: pass`. Log the callback failure with the chat id.
- `ralphman/turns.py:108` — turn worker: stores `str(exc)` but
  drops the traceback. Log with `exc_info=True` (keep the existing
  state/error behavior).
- `ralphman/chats/messages.py:211` — flush timer: swallow-and-retry
  is intentional, but log at debug/warning level with the error.
- `ralphman/scheduler.py:264` — eligibility hook: `except
  Exception: return False`. Log a warning naming the card — a
  broken hook silently skipping cards is exactly the kind of thing
  that looks like "the board is flaky".
- `ralphman/board_api/_common.py:99` — `_publish_goal_transition`:
  best-effort publish swallow. Log at debug level.
- `ralphman/coordinator/feature_state.py:99, 122` — `on_card_done`
  / `on_card_failed` swallow store errors. Log with the feature id.

Do not limit the search to this list — grep for the patterns and
judge each site: if the swallow hides a real failure, log it; if
it is a deliberate best-effort path, log at debug level so it is
findable but not noisy.

### 2. Add a logging discipline note

Add a short section to `AGENTS.md` (or the module docstrings where
the pattern lives) stating the convention: **never swallow an
exception without logging it** — best-effort paths log at debug,
unexpected failures log at warning/error with `exc_info=True`.

### 3. Tests

- For each converted site: a test that forces the failure and
  asserts a log record is emitted (use `assertLogs` or capture the
  log file via the goal 74 setup).
- Keep the existing behavior assertions intact — logging must not
  change control flow.

## Constraints

- No behavior changes: every converted site keeps its current
  control flow (swallow, retry, or return) — only logging is added.
- Do not convert deliberate best-effort swallows into re-raises.
- Run the full test suite before completing.
- Commit only when the goal is fully achieved and verified.

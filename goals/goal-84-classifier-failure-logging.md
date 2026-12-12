# Goal 84 — Chat classifier: log failures instead of printing to stderr

## Context

The one-shot chat-title classifier (`ralphman/chat_classifier.py`)
reports its failures with `print(..., file=sys.stderr)`. The server does
not capture stderr, so the errors vanish. `server.log` shows the
consumer's generic retry lines ("classification attempt 1/3 failed for
chat ...") with no cause — we can see *that* chat naming fails but never
*why* (model error, empty response, API failure).

This is the same class of problem goal 77 (failure-logging discipline)
was meant to eliminate. Goal 77 converted `maybe_classify_chat`'s
vanished-chat swallow but missed the three remaining print sites in
`classify_chat` and `release_claim`.

The module already has `logger = logging.getLogger("ralphman.chat-classifier")`
and the server's root logger writes to the rotating file
(`ralphman/data/server.log`, goal 74), with WARNING+ mirrored to stderr.

## What to do

Convert the three print sites in `ralphman/chat_classifier.py`; control
flow and return values stay exactly as they are (goal 77: logging never
changes control flow):

1. **Empty title from the model** (in `classify_chat`):
   `logger.warning("chat classifier %s: model returned an empty title",
   chat_id)` — the consumer retries, so this is not error-level.
2. **Classification exception** (the `except Exception` in
   `classify_chat`):
   `logger.error("chat classifier %s failed", chat_id, exc_info=True)` —
   this is the site that was hiding the real cause; the full traceback
   must reach the log.
3. **Could not release claim** (in `release_claim`):
   `logger.debug("chat classifier %s: could not release claim",
   chat_id, exc_info=True)` — deliberate best-effort fallback, debug
   level per the goal 77 discipline.

Remove the now-unused `import sys` if no other use remains (check first —
there is a `sys.path` comment but verify no live `sys.` usage).

## Tests

- Extend `ralphman/tests/test_chat_classifier.py` with handler-capture
  tests (the goal 77 pattern, e.g.
  `test_vanished_chat_logs_debug_and_returns_false`):
  - a failing `chat_fn` produces an ERROR record with the chat id and
    traceback, and `classify_chat` still returns False;
  - an empty-title reply produces a WARNING record and returns False;
  - a failing claim release produces a DEBUG record.
- No existing test may be deleted or weakened.

## Constraints

- Pure logging change: same return values, same retry behavior, same
  claim semantics.
- Do not convert any deliberate best-effort swallow into a re-raise.
- Keep the file under the 500-line limit (AGENTS.md).

## Done when

- No `print(..., file=sys.stderr)` remains in `chat_classifier.py`.
- A failed classification is diagnosable from `server.log` with the chat
  id and full traceback.
- New tests pass; full suite green; commit with a concise message.

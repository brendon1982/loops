#!/usr/bin/env python3
"""The shared durable-queue consumer loop and its ack contract (goal 85).

The three durable-queue consumers — the watch dispatcher
(:mod:`watch_dispatcher`), the chat consumer (:mod:`chat_consumer`),
and the pipeline consumer (:mod:`pipeline_consumer`) — share one
contract on top of the :mod:`events_log` queue (goal 27):

* **Outcome-based acking.** Each consumer's per-row handler returns an
  outcome: :data:`HANDLED` (the row was the consumer's work and it
  finished), :data:`IGNORED` (recognized but not applicable — e.g. a
  replay for an already-classified chat), or :data:`FAILED` (an error).
  The loop acks on ``handled`` and ``ignored``; on ``failed`` it does
  NOT ack — the row is re-read on the next pass (at-least-once covers
  the raising handler; the outcome contract covers the handler that
  returns without raising but did nothing with the row).
* **Bounded retry, then dead letter.** A row that fails
  :data:`MAX_FAILURES` times in a row is parked in the ``dead_letter``
  table (``EventLog.dead_letter``) and acked past, with a warning log
  naming consumer, seq, and channel (goal 77 discipline). The failure
  count is per ``(consumer, seq)`` and in-memory: a restart resets it,
  which only means a poison row gets its budget again — the bound
  still terminates the loop.
* **Per-pass error logging stays.** A handler that raises is logged by
  the consumer (and by :class:`threaded_service.ThreadedService`'s
  per-pass ``except``) and treated as ``failed`` — the cursor does not
  advance past it.

The loop is deliberately small: the consumers keep their own
``consume_once`` (channel filtering, return value) and call
:func:`consume_rows` with their handler.
"""

from __future__ import annotations

import logging

#: Handler outcomes (goal 85 ack contract).
HANDLED = "handled"   # the row was this consumer's work; it finished
IGNORED = "ignored"   # recognized but not applicable to this consumer
FAILED = "failed"     # an error: do not ack, retry on the next pass

#: How many times one row may fail before it is dead-lettered.
MAX_FAILURES = 5

#: Per-row failure counts, keyed ``(consumer, seq)``. Module-level so
#: the count survives across consumer passes (each pass calls
#: :func:`consume_rows` once); entries are popped on ack or dead-letter,
#: so the dict stays bounded. In-memory only: a restart resets the
#: budget, which only means a poison row gets its budget again.
_failures: dict = {}


def consume_rows(log, consumer: str, rows: list, handler) -> int:
    """Run ``handler(row)`` over ``rows`` under the goal-85 ack contract.

    ``handler(row)`` returns one of :data:`HANDLED` / :data:`IGNORED` /
    :data:`FAILED` (a raising handler counts as :data:`FAILED`). The
    cursor advances (``log.ack``) on ``handled`` and ``ignored``; a
    ``failed`` row is retried on the next pass until it has failed
    :data:`MAX_FAILURES` times in a row, at which point it is parked in
    the dead-letter store and acked past (warning logged with the
    consumer, seq, and channel).

    Returns the number of rows acked (acked past, including dead
    letters).
    """
    logger = logging.getLogger("ralphman.%s" % consumer)
    failures = _failures
    acked = 0
    for row in rows:
        seq = row.get("seq")
        try:
            outcome = handler(row)
        except Exception:
            # The per-item swallow stays (a poisoned row must not wedge
            # the consumer) but is logged with the full traceback
            # (goal 76/77 discipline); the row counts as failed.
            logger.error("%s: handler for seq %s raised", consumer, seq,
                         exc_info=True)
            outcome = FAILED
        if outcome != FAILED:
            log.ack(consumer, seq)
            failures.pop((consumer, seq), None)
            acked += 1
            continue
        count = failures.get((consumer, seq), 0) + 1
        failures[(consumer, seq)] = count
        if count >= MAX_FAILURES:
            _dead_letter(log, logger, consumer, row, count)
            log.ack(consumer, seq)
            failures.pop((consumer, seq), None)
            acked += 1
    return acked


def _dead_letter(log, logger, consumer: str, row: dict, attempts: int) -> None:
    """Park one unhandleable row in the dead-letter store (goal 85).

    The park itself is best-effort: a failure to write the dead letter
    is logged (goal 77) and re-raised so the pass fails loudly instead
    of silently dropping the row — the cursor has not advanced past it
    yet.
    """
    try:
        log.dead_letter(consumer, row, attempts,
                        "handler failed %d times" % attempts)
    except Exception:
        logger.error("%s: dead-letter write for seq %s failed",
                     consumer, row.get("seq"), exc_info=True)
        raise
    logger.warning("%s: dead-lettering seq %s on channel %s after %d "
                   "failed attempts", consumer, row.get("seq"),
                   row.get("channel"), attempts)

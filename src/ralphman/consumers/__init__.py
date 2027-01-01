#!/usr/bin/env python3
"""The shared durable-queue consumer loop and its ack contract.

The durable-queue consumers — the watch dispatcher
(:mod:`watch_dispatcher`) and the chat consumer
(:mod:`consumers.chat`) — share one contract on top of the
:mod:`events_log` queue:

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
  naming consumer, seq, and channel (logging discipline). The failure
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

#: Handler outcomes (ack contract).
HANDLED = "handled"   # the row was this consumer's work; it finished
IGNORED = "ignored"   # recognized but not applicable to this consumer
FAILED = "failed"     # an error: do not ack, retry on the next pass

#: How many times one row may fail before it is dead-lettered.
MAX_FAILURES = 5

#: Per-consumer dead-letter hooks, keyed by consumer name: a handler
#: ``(consumer, row, attempts)`` the loop calls synchronously on the
#: dead-lettering pass, before the row is parked. The shared loop has
#: no built-in hook (every consumer's contract is unchanged); the
#: subagent worker registers one so a dead-lettered job can be given
#: up explicitly (terminal ``failed`` + parent-chat delivery). The
#: hook must never raise (a raising hook is logged, the dead-letter
#: proceeds) and must never block.
_dead_letter_hooks: dict = {}

#: Per-row failure counts, keyed ``(consumer, seq)``. Module-level so
#: the count survives across consumer passes (each pass calls
#: :func:`consume_rows` once); entries are popped on ack or dead-letter,
#: so the dict stays bounded. In-memory only: a restart resets the
#: budget, which only means a poison row gets its budget again.
_failures: dict = {}


def consume_rows(log, consumer: str, rows: list, handler,
                 on_dead_letter=None) -> int:
    """Run ``handler(row)`` over ``rows`` under the ack contract.

    ``handler(row)`` returns one of :data:`HANDLED` / :data:`IGNORED` /
    :data:`FAILED` (a raising handler counts as :data:`FAILED`). The
    cursor advances (``log.ack``) on ``handled`` and ``ignored``; a
    ``failed`` row is retried on the next pass until it has failed
    :data:`MAX_FAILURES` times in a row, at which point it is parked in
    the dead-letter store and acked past (warning logged with the
    consumer, seq, and channel).

    Bookkeeping durability: a raising ``log.ack`` or ``log.dead_letter``
    (e.g. a transient ``sqlite3.OperationalError``) is a pass-level
    failure, never a thread killer — it is logged at error with the
    consumer, seq, and channel, the row counts as failed (the cursor
    has not advanced past it, so the next pass re-reads it;
    at-least-once is the documented contract and every handler is
    idempotent by design), and the remaining rows of the same pass
    still run.

    ``on_dead_letter`` (optional, a ``register_dead_letter_hook``
    member) is an ``(consumer, row, attempts)`` handler called
    synchronously on the dead-lettering pass before the row is parked
    — the consumer's chance to record the give-up while the attempt
    budget still stands. Its failure never changes the bookkeeping.

    Returns the number of rows acked (acked past, including dead
    letters).
    """
    if on_dead_letter is not None:
        register_dead_letter_hook(consumer, on_dead_letter)
    logger = logging.getLogger("ralphman.%s" % consumer)
    failures = _failures
    acked = 0
    for row in rows:
        # The row shape is the log's own (read_events returns dicts);
        # ``row.get`` cannot raise on it. The whole per-row body is
        # guarded anyway: one bad row (handler or bookkeeping) must
        # never abort the remaining rows of the same pass.
        seq = row.get("seq")
        channel = row.get("channel")
        try:
            try:
                outcome = handler(row)
            except Exception:
                # The per-item swallow stays (a poisoned row must not
                # wedge the consumer) but is logged with the full
                # traceback (logging discipline); the row counts as
                # failed.
                logger.error("%s: handler for seq %s raised", consumer, seq,
                             exc_info=True)
                outcome = FAILED
            if outcome != FAILED:
                try:
                    log.ack(consumer, seq)
                except Exception:
                    # A transient ack failure is a pass-level failure,
                    # not a thread killer: the cursor has not advanced
                    # past the row, so the next pass re-reads it and
                    # re-acks (at-least-once; handlers are idempotent).
                    logger.error("%s: ack for seq %s on channel %s failed",
                                 consumer, seq, channel, exc_info=True)
                    outcome = FAILED
                if outcome != FAILED:
                    failures.pop((consumer, seq), None)
                    acked += 1
                    continue
            count = failures.get((consumer, seq), 0) + 1
            failures[(consumer, seq)] = count
            if count >= MAX_FAILURES:
                try:
                    _dead_letter(log, logger, consumer, row, count)
                    log.ack(consumer, seq)
                except Exception:
                    # The dead-letter write (or its follow-up ack)
                    # failed: the row stays un-acked and un-parked, the
                    # failure budget stays, and the next pass retries
                    # the row — the dead letter lands when the store
                    # recovers. Nothing is lost: the cursor has not
                    # advanced past it.
                    logger.error("%s: dead-letter bookkeeping for seq %s "
                                 "on channel %s failed",
                                 consumer, seq, channel, exc_info=True)
                    continue
                failures.pop((consumer, seq), None)
                acked += 1
        except Exception:
            # Belt-and-braces: nothing in the per-row body may abort
            # the remaining rows of the same pass.
            logger.error("%s: bookkeeping for seq %s on channel %s "
                         "failed", consumer, seq, channel, exc_info=True)
    return acked


def _dead_letter(log, logger, consumer: str, row: dict, attempts: int) -> None:
    """Park one unhandleable row in the dead-letter store.

    Before parking, the handler that produced the bounded failure gets
    a synchronous ``on_dead_letter`` hook (an optional keyword; the
    shared loop serves every consumer, the subagent worker uses it to
    give the abandoned job up explicitly). The hook never changes the
    dead-letter bookkeeping: its failure is logged, not raised.

    The park itself is best-effort: a failure to write the dead letter
    is logged and re-raised so the pass fails loudly instead
    of silently dropping the row — the cursor has not advanced past it
    yet.
    """
    _fire_dead_letter_hook(consumer, row, attempts)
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


def register_dead_letter_hook(consumer: str, hook) -> None:
    """Register (or replace) the per-consumer ``on_dead_letter`` hook.

    The hook is an ``(consumer, row, attempts)`` handler the loop calls
    synchronously on the dead-lettering pass, BEFORE the row is
    parked — the consumer's chance to record the give-up while the
    attempt budget still stands (``consume_rows``' ``on_dead_letter``
    parameter is the per-call spelling of the same registration).
    Module-level registry like :data:`_failures`: in-memory, per
    consumer name, replaced on re-registration.
    """
    _dead_letter_hooks[consumer] = hook


def _fire_dead_letter_hook(consumer: str, row: dict, attempts: int) -> None:
    """Best-effort ``on_dead_letter`` notification for one consumer.

    The hook (registered per consumer on the first
    :func:`consume_rows` call that passes one) fires BEFORE the row is
    parked — the consumer sees the give-up while the attempt budget
    still stands. A raising hook is logged with the consumer, seq, and
    attempt count; the dead-letter proceeds regardless.
    """
    hook = _dead_letter_hooks.get(consumer)
    if hook is None:
        return
    try:
        hook(consumer, row, attempts)
    except Exception:
        logger = logging.getLogger("ralphman.%s" % consumer)
        logger.error("%s: on_dead_letter hook for seq %s raised",
                     consumer, row.get("seq"), exc_info=True)

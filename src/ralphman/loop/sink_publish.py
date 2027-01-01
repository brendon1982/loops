#!/usr/bin/env python3
"""Durable-publish seam for loop sinks: the iteration-finished topic.

The engine stays sink-agnostic (it only knows the ``EventSink``
protocol); the durable ``goal.iteration`` publish is composed on the
scheduler side: :class:`PublishingSink` wraps a real sink, forwards
every call unchanged, and publishes one durable row per
``iteration_finish`` (every status, including the terminal ones and
``context_exhausted``).

The payload is built through the contract's
``make_goal_iteration`` constructor (the typed-payload rule); the
publish itself is best-effort — a failure is logged at debug with the
traceback and never changes the loop's behavior (the same discipline
as ``ralphman/scheduler/publish.py``).

Durability caveat (accepted, decided): the durable board publish is
best-effort with no outbox — a crash between the goal-DB iteration
commit and this publish permanently loses the ``goal.iteration`` row.
The trade-off is deliberate: the loop's own event log (the goal DB)
records the iteration first, so the loss window only costs the board
channel's watch subscriptions, never the loop's state.
"""

from __future__ import annotations

import logging

from ralphman import events_log
from ralphman.events_log import contract

logger = logging.getLogger("ralphman.loop.sink-publish")


def make_iteration_publish_fn(card_id):
    """Build the best-effort ``goal.iteration`` publish callable.

    ``publish_fn(card_id, iteration, status, steps)`` publishes on the
    process-wide default log when one is configured. When no default
    log exists the publish is skipped with a debug record — the
    callable never creates the log (``get_default_log`` would lazily
    build one over ``paths.BOARD_DB_FILE``, i.e. write where the
    contract says skip).

    The ``events_log`` binding is resolved at module import through
    the package-qualified name (the package aliases the bare name to
    the same module object) — no per-call import hack.
    """

    def publish(card_id_arg, iteration, status, steps=None):
        try:
            if events_log.default._default_log is None:
                logger.debug(
                    "no default event log configured; skipping goal "
                    "iteration publish for card %s", card_id_arg)
                return
            events_log.publish_transition(
                events_log.GOAL_ITERATION_TOPIC,
                contract.make_goal_iteration(card_id_arg, iteration,
                                             status, steps))
        except Exception:  # noqa: BLE001 - publishing is best-effort
            logger.debug("goal iteration publish failed for card %s",
                         card_id_arg, exc_info=True)

    return publish


class PublishingSink:
    """Wrap an :class:`~ralphman.loop.sinks.EventSink` with the publish.

    Every protocol method is forwarded unchanged; ``iteration_finish``
    additionally publishes the durable ``goal.iteration`` row for the
    card the loop runs (the card id is fixed at construction; a missing
    card id is rejected at construction rather than letting every
    durable publish dead-letter silently). The
    publish happens AFTER the wrapped sink recorded the iteration, so
    a failed sink write still fails the run as before. The publish
    itself never propagates a failure: the default callable is
    best-effort by contract (logged, swallowed), and an injected
    callable's exception is caught here too — a failing publish must
    not change the loop's behavior under any wiring.
    """

    def __init__(self, inner, card_id, publish_fn=None):
        if not card_id:
            raise ValueError(
                "PublishingSink requires a non-empty card id: the "
                "durable goal.iteration publish needs it to identify "
                "the card")
        self._inner = inner
        self._card_id = card_id
        self._publish = (publish_fn if publish_fn is not None
                         else make_iteration_publish_fn(card_id))

    def emit(self, run_id, iteration, kind, step, payload, created):
        self._inner.emit(run_id, iteration, kind, step, payload, created)

    def iteration_start(self, run_id, number, created):
        self._inner.iteration_start(run_id, number, created)

    def iteration_finish(self, run_id, number, status, created,
                         steps=None, tokens=None):
        self._inner.iteration_finish(run_id, number, status, created,
                                     steps=steps, tokens=tokens)
        try:
            self._publish(self._card_id, number, status, steps)
        except Exception:  # noqa: BLE001 - publishing is best-effort
            logger.debug("goal iteration publish failed for card %s",
                         self._card_id, exc_info=True)

#!/usr/bin/env python3
"""The producer side of the subagent job queue.

Publishing a job is one durable-log write on the dedicated topic
(``events_log.SUBAGENT_JOB_TOPIC``) carrying only the run id — the
worker resolves everything else from the persisted run record. Keeping
the payload to the id is the contract's rule (the durable row must
never be the only copy of run state) and keeps the producer trivially
testable.

The worker (:mod:`ralphman.subagent.worker`) is the only consumer.
"""

from __future__ import annotations

from ralphman import events_log
from ralphman.events_log import contract


def publish_subagent_job(log, run_id: str) -> int:
    """Publish one ``subagent.job`` row; return the new seq.

    ``log`` is the durable :class:`events_log.EventLog`. The run must
    already exist in the store (the run record — status ``running`` —
    is the durable claim; the queue row is only the scheduling signal).
    """
    payload = contract.make_subagent_job(run_id)
    return log.publish(events_log.SUBAGENT_JOB_TOPIC,
                       events_log.SUBAGENT_JOB_TOPIC, payload)

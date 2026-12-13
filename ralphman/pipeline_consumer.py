#!/usr/bin/env python3
"""The pipeline consumer: runs review pipelines off the scheduler thread.

The consumer side of the handoff. When the coordinator's rollup
hook (``Coordinator.on_card_done``) finds a feature's cards all done, it
moves the feature ``running -> reviewing`` and publishes a
``feature.reviewable`` event on the durable queue — then
returns. This module's dedicated daemon thread reads that topic and
calls ``Coordinator.run_pipeline`` for the feature, so the pipeline
owns its own thread and the scheduler thread stays free.

Design (settled per the goal)
-----------------------------

* **Dedicated consumer thread** — not the watch dispatcher's consumer:
  pipelines are long-running and must never block
  notification delivery. The consumer has its own cursor
  (``pipeline-consumer``) on the durable log.
* **Ordering: queue, no coalescing.** The thread processes events
  strictly one at a time, so two ``feature.reviewable`` events for the
  same feature never produce two concurrent runs; the second event is
  picked up after the first run finishes and is a no-op unless the
  feature is ``reviewing`` again (the coordinator's
  ``_pipeline_lock`` and the ``reviewing`` status check are the
  backstops).
* **Failure semantics** — unchanged: a pipeline run that fails still
  follows the completion guard (the coordinator flags the feature
  ``attention`` with a note). A consumer crash mid-run is recoverable
  via the replay; this module only stops depending on the scheduler thread
  staying free.
* **Ack contract** — the handler returns an outcome
  (:mod:`consumer_loop`): ``handled`` / ``ignored`` advance the cursor;
  ``failed`` does not — the row is re-read on the next pass and
  dead-lettered past the retry bound. A missing ``featureId`` is
  ``ignored`` (a malformed job is never this consumer's work); a run
  that raises is ``failed`` (the loop retries it).
* **At-least-once** — the cursor advances only after the run finished
  (or was skipped), so a crash before the ack re-reads the event; a
  re-read event for a feature that is no longer ``reviewing`` is a
  harmless no-op.
"""

from __future__ import annotations

import logging
import os

try:
    from ralphman import events_log
    from ralphman.consumer_loop import FAILED, HANDLED, IGNORED, consume_rows
    from ralphman.threaded_service import ThreadedService
    from events_log.contract import ContractError, decode_feature_reviewable
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import events_log
    from consumer_loop import FAILED, HANDLED, IGNORED, consume_rows
    # Import through the SAME package name the primary path uses, so
    # the base class (and the liveness registry it feeds) is one module
    # object even when both import styles meet in one process.
    from ralphman.threaded_service import ThreadedService
    from events_log.contract import ContractError, decode_feature_reviewable

#: The durable-queue consumer name for this thread.
CONSUMER_NAME = "pipeline-consumer"

logger = logging.getLogger("ralphman.pipeline-consumer")

#: How long the consumer thread sleeps between queue polls (seconds).
POLL_INTERVAL = 0.25

#: Bounded drain grace period (seconds): the consumer thread
#: checks the stop event between events, so a well-behaved thread exits
#: within one poll interval. A thread still alive after the grace period
#: is abandoned (logged) instead of blocking shutdown forever.
STOP_GRACE_TIMEOUT = 5.0


class PipelineConsumer(ThreadedService):
    """Consumes ``feature.reviewable`` events and runs the pipelines.

    ``coordinator`` is the :class:`ralphman.coordinator.Coordinator`
    whose ``run_pipeline`` the consumer calls; ``event_log`` the
    durable :class:`events_log.EventLog` (the queue the thread reads);
    ``run_fn`` an injectable seam for tests (defaults to
    ``coordinator.run_pipeline``); ``health_bus`` the health bus the
    per-pass heartbeat publishes onto (``None`` disables publishing).
    """

    def __init__(self, coordinator, event_log=None,
                 run_fn=None, poll_interval: float = POLL_INTERVAL,
                 health_bus=None):
        super().__init__(name="ralphman-pipeline-consumer",
                         poll_interval=poll_interval,
                         abandon_log="pipeline consumer",
                         health_bus=health_bus)
        self.coordinator = coordinator
        self.event_log = event_log
        self._run_fn = run_fn
        # Health bookkeeping: the last job this consumer processed and
        # how many rows the most recent pass acked. Cheap in-memory
        # counters read by the heartbeat payload.
        self._last_feature_id: str | None = None
        self._last_processed_seq: int | None = None
        self._last_pass_acked = 0

    def _work_once(self) -> None:
        """The thread body: poll the durable queue, run."""
        self.consume_once()

    # -- the hook path: consume the durable queue ----------------------------

    def consume_once(self) -> int:
        """Read the durable queue and run every reviewable event.

        Returns the number of events acked. The cursor advances per row
        under the ack contract (:mod:`consumer_loop`): a failed
        run is retried on the next pass and dead-lettered past the
        retry bound (a re-read for a feature that is no longer
        ``reviewing`` is a harmless no-op).
        """
        log = self._log()
        rows = log.read_events(CONSUMER_NAME,
                               channel=events_log.FEATURE_REVIEWABLE_TOPIC)
        if not rows:
            return 0
        acked = consume_rows(log, CONSUMER_NAME, rows, self._handle_event)
        # Health bookkeeping: how many rows the most recent pass acked.
        self._last_pass_acked = acked
        return acked

    def _handle_event(self, row: dict) -> str:
        """Run the pipeline for one event; return the outcome.

        ``ignored``: the row violates the message contract —
        a malformed job is never this consumer's work; the rejection is
        logged with the row's ids by the decoder). ``handled``: the run
        finished (or was a no-op — the coordinator's status check).
        ``failed``: the run raised — the loop retries the row. The
        failure semantics live in the coordinator's run itself; a crash
        mid-run is the replay problem.
        """
        try:
            # Decode through the contract instead of guessing
            # at the payload shape.
            feature_id = decode_feature_reviewable(row)
        except ContractError:
            return IGNORED
        try:
            self._run_pipeline(feature_id)
        except Exception:  # noqa: BLE001 - the thread must stay alive
            # keep the per-item swallow (a poisoned event
            # must not wedge the consumer) but log with the subsystem
            # name and full traceback; the loop retries the row.
            logger.error("pipeline consumer: run for feature %s raised",
                         feature_id, exc_info=True)
            return FAILED
        # Health bookkeeping: the last job this consumer processed.
        self._last_feature_id = feature_id
        self._last_processed_seq = row.get("seq")
        return HANDLED

    def _health_data(self) -> dict:
        """The heartbeat payload: cursor position, lag, last job, run.

        Cheap reads only (the log is local SQLite); a lookup failure
        degrades to ``None`` fields rather than breaking the pass.
        ``current_feature_id`` / ``current_run_id`` surface which
        pipeline run is in flight (triage aid); the coordinator tracks
        them, and a coordinator without the tracking attributes simply
        reports ``None``.
        """
        data = {
            "last_feature_id": self._last_feature_id,
            "last_processed_seq": self._last_processed_seq,
            "jobs_acked": self._last_pass_acked,
            "current_feature_id": None,
            "current_run_id": None,
            "cursor": None,
            "latest_seq": None,
            "lag": None,
        }
        coordinator = self.coordinator
        if coordinator is not None:
            try:
                data["current_feature_id"] = getattr(
                    coordinator, "current_feature_id", None)
                data["current_run_id"] = getattr(
                    coordinator, "_current_run_id", None)
            except Exception:  # noqa: BLE001 - health data is informational
                logger.debug("pipeline consumer: in-flight run lookup "
                             "failed", exc_info=True)
        try:
            log = self._log()
            cursor = log.get_cursor(CONSUMER_NAME)
            latest = log.latest_seq()
            data["cursor"] = cursor
            data["latest_seq"] = latest
            data["lag"] = max(0, latest - cursor)
        except Exception:  # noqa: BLE001 - health data is informational
            logger.debug("pipeline consumer: health data lookup failed",
                         exc_info=True)
        return data

    def _run_pipeline(self, feature_id: str) -> None:
        """The pipeline run seam (defaults to the coordinator)."""
        if self._run_fn is not None:
            self._run_fn(feature_id)
            return
        self.coordinator.run_pipeline(feature_id)

    def _log(self):
        return self.event_log or events_log.get_default_log()
#!/usr/bin/env python3
"""The pipeline consumer: runs review pipelines off the scheduler thread.

The consumer side of the goal 32 handoff. When the coordinator's rollup
hook (``Coordinator.on_card_done``) finds a feature's cards all done, it
moves the feature ``running -> reviewing`` and publishes a
``feature.reviewable`` event on the durable queue (goal 27) — then
returns. This module's dedicated daemon thread reads that topic and
calls ``Coordinator.run_pipeline`` for the feature, so the pipeline
owns its own thread and the scheduler thread stays free.

Design (settled per the goal)
-----------------------------

* **Dedicated consumer thread** — not the watch dispatcher's consumer
  (goal 29): pipelines are long-running and must never block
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
  follows goal 24 (the coordinator flags the feature ``attention``
  with a note). A consumer crash mid-run is recoverable via goal 33's
  replay; this module only stops depending on the scheduler thread
  staying free.
* **At-least-once** — the cursor advances only after the run finished
  (or was skipped), so a crash before the ack re-reads the event; a
  re-read event for a feature that is no longer ``reviewing`` is a
  harmless no-op.
"""

from __future__ import annotations

import os
import sys
import threading

try:
    from ralphman import events_log
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import events_log

#: The durable-queue consumer name for this thread.
CONSUMER_NAME = "pipeline-consumer"

#: How long the consumer thread sleeps between queue polls (seconds).
POLL_INTERVAL = 0.25

#: Bounded drain grace period (seconds, goal 35): the consumer thread
#: checks the stop event between events, so a well-behaved thread exits
#: within one poll interval. A thread still alive after the grace period
#: is abandoned (logged) instead of blocking shutdown forever.
STOP_GRACE_TIMEOUT = 5.0


class PipelineConsumer:
    """Consumes ``feature.reviewable`` events and runs the pipelines.

    ``coordinator`` is the :class:`ralphman.coordinator.Coordinator`
    whose ``run_pipeline`` the consumer calls; ``event_log`` the
    durable :class:`events_log.EventLog` (the queue the thread reads);
    ``run_fn`` an injectable seam for tests (defaults to
    ``coordinator.run_pipeline``).
    """

    def __init__(self, coordinator, event_log=None,
                 run_fn=None, poll_interval: float = POLL_INTERVAL):
        self.coordinator = coordinator
        self.event_log = event_log
        self._run_fn = run_fn
        self._poll_interval = poll_interval
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()

    # -- lifecycle ----------------------------------------------------------

    @property
    def is_running(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    def start(self) -> None:
        """Start the consumer thread. No-op when already running."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run, name="ralphman-pipeline-consumer",
                daemon=True)
            self._thread.start()

    def stop(self, timeout: float = STOP_GRACE_TIMEOUT) -> None:
        """Stop the consumer thread. Safe to call when not running.

        The thread checks the stop event between events, so an
        in-flight pipeline run finishes before the thread exits (the
        coordinator's own ``stop()`` cancels in-flight runs through
        its cancel event). The join is bounded (goal 35): a thread
        still alive after the grace period is abandoned (logged) —
        shutdown must never block on a consumer that ignores its stop
        event.
        """
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout)
            if thread.is_alive():
                print("pipeline consumer: thread still running after the "
                      "bounded drain (%.1fs); abandoning it (daemon thread, "
                      "it exits on its own)." % (timeout,),
                      file=sys.stderr, flush=True)
        with self._lock:
            self._thread = None

    def _run(self) -> None:
        """The consumer thread body: poll the durable queue, run."""
        while not self._stop_event.is_set():
            try:
                self.consume_once()
            except Exception:  # noqa: BLE001 - the thread must stay alive
                pass
            if self._stop_event.wait(self._poll_interval):
                break

    # -- the hook path: consume the durable queue ----------------------------

    def consume_once(self) -> int:
        """Read the durable queue and run every reviewable event.

        Returns the number of events processed. The cursor advances
        only after each event's run finished (at-least-once: a crash
        mid-run re-reads the event; a re-read for a feature that is no
        longer ``reviewing`` is a harmless no-op).
        """
        log = self._log()
        rows = log.read_events(CONSUMER_NAME,
                               channel=events_log.FEATURE_REVIEWABLE_TOPIC)
        if not rows:
            return 0
        for row in rows:
            self._handle_event(row)
            log.ack(CONSUMER_NAME, row["seq"])
        return len(rows)

    def _handle_event(self, row: dict) -> None:
        """Run the pipeline for one ``feature.reviewable`` event.

        A run that raises is logged away and the event is still acked
        (the cursor must advance: a poisoned event must not wedge the
        consumer). Goal 24 failure semantics live in the coordinator's
        run itself; a crash mid-run is goal 33's replay problem.
        """
        payload = row.get("payload") or {}
        feature_id = payload.get("featureId") or payload.get("id")
        if not feature_id:
            return
        try:
            self._run_pipeline(feature_id)
        except Exception as exc:  # noqa: BLE001 - the thread must stay alive
            print("pipeline consumer: run for feature %s raised (%s)"
                  % (feature_id, exc), file=sys.stderr, flush=True)

    def _run_pipeline(self, feature_id: str) -> None:
        """The pipeline run seam (defaults to the coordinator)."""
        if self._run_fn is not None:
            self._run_fn(feature_id)
            return
        self.coordinator.run_pipeline(feature_id)

    def _log(self):
        return self.event_log or events_log.get_default_log()
#!/usr/bin/env python3
"""The :class:`Coordinator` class: the feature lifecycle brain.

The coordinator is the brain of the feature-level work — a sibling of
the goal scheduler (:mod:`ralphman.scheduler`), not a rewrite of it.
It owns:

* **Rollup detection** — when all of a feature's goal cards are
  ``done`` (and the feature is ``running``), the feature moves to
  ``reviewing`` and a ``feature.reviewable`` event is published on
  the durable queue. The hook is the scheduler's result
  application (``Scheduler.on_card_done``), so rollup is immediate —
  no polling. The pipeline run itself happens on the dedicated
  pipeline-consumer thread, never on the scheduler thread.
* **Pipeline run execution** — for the feature's round N, each
  configured review step (``reviewPipeline`` settings) runs in order
  via the bounded agent runner (:mod:`ralphman.agent.runner`), with
  runs/steps/events logged to board.db (``pipeline_runs`` /
  ``pipeline_steps`` / ``pipeline_events``). Then the consolidation
  agent runs (the review registry plus ``propose_goal``).
* **Materialization** — every ``proposed`` proposal becomes a goal
  card (``feature_id`` set, column ``todo``); the proposals are marked
  ``materialized`` with the card id. Zero proposals → the feature is
  ``complete`` (a clean round).
* **Round cap** — ``maxPipelineRounds`` exceeded with findings still
  present → the feature goes to ``attention`` and no more rounds run.
* **Goal failure handling** — a failed goal card sets the feature's
  ``needs_attention`` flag (the feature stays ``wip``/``running``);
  the flag clears automatically when no ``failed`` cards remain.
* **Feature status transitions** — ``draft → running`` (first goal
  created or the user starts it), ``running → reviewing`` (rollup),
  ``reviewing → running`` (proposals materialized) or ``reviewing →
  complete`` (clean round), ``→ attention`` (cap or failure). Every
  transition is recorded in the feature history.

The class body is composed from focused mixins (this module keeps the
constructor, the housekeeping thread lifecycle, and the small store/
settings helpers):

* :mod:`ralphman.coordinator.feature_state` — the scheduler hooks,
  attention refresh, eligibility/ordering, status transitions, crash
  recovery;
* :mod:`ralphman.coordinator.pipeline` — the pipeline run execution,
  agent invocation, materialization, goal-text builders.

Scheduler-to-coordinator handoff (settled design)
----------------------------------------------------------

The scheduler calls the coordinator's hooks (``on_card_done`` /
``on_card_failed``) inline on the scheduler thread from
``_apply_result`` — but the hooks are now cheap: ``on_card_done``
moves the feature to ``reviewing`` and publishes a
``feature.reviewable`` event on the durable queue, then returns.
The pipeline run itself is owned by the dedicated pipeline-consumer
thread (:mod:`ralphman.pipeline_consumer`), which reads the durable
queue and calls :meth:`Coordinator.run_pipeline` off the scheduler
thread. The old inline invariant ("the single-worker constraint
holds because no goal loop is in flight at that moment") is gone:
the scheduler thread never runs a pipeline.

Ordering: one pipeline run per feature at a time — the consumer
thread processes events strictly one at a time and
``_pipeline_lock`` is the backstop. Events for the same feature
while a run is in flight are queued (not coalesced): the consumer
picks them up in order after the current run finishes, and a
stale event is a no-op unless the feature is ``reviewing`` again.

The coordinator's own daemon thread does only the cheap periodic
work: the attention-flag refresh (clearing the flag when no
``failed`` cards remain) and crash recovery of stale ``reviewing``
features.

Eligibility (installed on the scheduler by the wiring layer)
------------------------------------------------------------

The coordinator installs a ``Scheduler.eligibility`` hook
(:meth:`Coordinator.card_eligible`) implementing the settled rules:

* a feature in ``attention`` or ``reviewing`` blocks the **whole
  queue** — no feature-scoped card is eligible while any feature is
  in either state (everything shares one repo/branch today);
* a feature with the ``needs_attention`` **flag** set blocks the
  whole queue the same way (a failed goal leaves the tree in an
  unknown state; the flag clears automatically once no ``failed``
  cards remain, and the halt lifts with it);
* among eligible cards, the goal whose feature has the **lowest
  position** wins (FIFO by feature position); within a feature, the
  lowest-position goal. Every card carries a ``feature_id`` (the
  store requires a feature parent), so eligibility is always
  evaluated against the card's feature.

Crash recovery
--------------

:meth:`Coordinator.recover` (server startup) marks the in-flight
pipeline runs of features left in ``reviewing`` as ``failed`` and
flags the feature ``attention`` with an explanatory note. The user
decides whether to re-run; a partial pipeline is never auto-re-run
(the round is *not* re-queued automatically — a
step that crashed the process may crash it again in a loop).

The replay capability wraps that degradation:

* every stale run's recovery also publishes a durable
  ``pipeline.interrupted`` event (feature channel + board channel),
  so the UI/agent can see what happened and a re-run is one action
  away;
* :meth:`Coordinator.recover` also runs the startup cursor hygiene
  (:meth:`events_log.EventLog.reset_lagging_cursors`), so a restart
  never strands a durable-queue consumer behind the pruned window.
"""

from __future__ import annotations

import logging
import sys
import threading

try:
    from ralphman import board as board_module
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import board as board_module

from .constants import REFRESH_INTERVAL, STOP_GRACE_TIMEOUT

logger = logging.getLogger("ralphman.coordinator")
from .defaults import _default_agent_runner, _default_settings
from .feature_state import FeatureStateMixin
from .health import (
    publish_coordinator_heartbeat,
    coordinator_health_data,
)
from .pipeline import PipelineMixin
from .publishing import publish_event_row, publish_pipeline


class Coordinator(FeatureStateMixin, PipelineMixin):
    """The feature lifecycle coordinator over a :class:`BoardStore`.

    ``agent_runner`` is a callable invoked as::

        agent_runner(goal_text, instructions, sink, settings,
                     cancel_event, *, model, max_iterations,
                     max_steps, registry, proposal_context) -> result

    where ``result`` has ``status`` (``complete`` / ``failed`` /
    ``stopped``), ``error``, ``iterations`` and ``steps`` attributes
    (the :class:`ralphman.agent.runner.AgentResult` shape). The
    default wires :func:`ralphman.agent.runner.run_agent`; tests
    inject a fake. ``settings_provider`` is a zero-argument callable
    returning the current settings dict (the ``reviewPipeline`` steps
    and ``maxPipelineRounds`` are read from it per run).
    """

    def __init__(self, store, *, agent_runner=None,
                 settings_provider=None, board_path: str = None,
                 workspace=None, refresh_interval: float = None,
                 cancel_event: threading.Event = None,
                 watch_sweep=None, health_bus=None):
        self.store = store
        # The health bus for the per-pass heartbeat (``None``
        # disables publishing); helpers live in :mod:`.health`.
        self.health_bus = health_bus
        # Housekeeping counter surfaced on the heartbeat payload.
        self._passes_completed = 0
        # The watch dispatcher's sweep: a zero-argument
        # callable the housekeeping loop calls periodically as the
        # backstop for transitions that bypassed the hooks. None keeps
        # the loop exactly as before.
        self._watch_sweep = watch_sweep
        self._agent_runner = agent_runner or _default_agent_runner
        self._settings_provider = settings_provider or _default_settings
        self._board_path = board_path
        self._workspace = workspace
        self._refresh_interval = refresh_interval or REFRESH_INTERVAL
        self._cancel_event = cancel_event or threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        # Set by ``stop()`` — while it is set, a cancelled
        # pipeline run leaves its run row ``running`` and the feature
        # untouched so startup recovery owns the outcome.
        self._shutting_down = False
        self._pipeline_lock = threading.Lock()
        self._current_feature_id: str | None = None
        self._current_run_id: int | None = None
        self._current_round: int | None = None
        # The (feature_id, run_id) binding the consolidation agent's
        # ``propose_goal`` tool resolves through.
        self._proposal_context = None

    # -- lifecycle ----------------------------------------------------------

    @property
    def is_running(self) -> bool:
        """True while the coordinator's housekeeping thread is alive."""
        thread = self._thread
        return thread is not None and thread.is_alive()

    @property
    def current_feature_id(self) -> str | None:
        """The feature whose pipeline run is in flight, if any."""
        with self._lock:
            return self._current_feature_id

    def start(self) -> None:
        """Start the housekeeping thread. No-op when already running."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            # A restart after ``stop()`` re-enables pipeline runs: the
            # shutdown guard only applies while the coordinator is
            # draining.
            self._shutting_down = False
            self._thread = threading.Thread(
                target=self._run, name="ralphman-coordinator", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = STOP_GRACE_TIMEOUT) -> None:
        """Stop the housekeeping thread; cancel any in-flight pipeline.

        Safe to call when not running. When a pipeline run is in
        flight its cancel event is set and the coordinator waits for
        the run to finish before returning, so no agent subprocess is
        orphaned. The join is bounded: a thread still alive
        after the grace period is abandoned (logged) — shutdown must
        never block on a consumer that ignores its stop event.

        The ``shutting_down`` flag is set first: a pipeline run that
        the cancel interrupts leaves its run row ``running`` and the
        feature untouched, so startup recovery owns the
        outcome instead of the shutdown path writing a ``stopped``
        result.
        """
        self._shutting_down = True
        self._stop_event.set()
        self._cancel_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout)
            if thread.is_alive():
                print("coordinator: housekeeping thread still running after "
                      "the bounded drain (%.1fs); abandoning it (daemon "
                      "thread, it exits on its own)." % (timeout,),
                      file=sys.stderr, flush=True)
        with self._lock:
            self._thread = None

    def _run(self) -> None:
        """The housekeeping thread body: attention refresh + watch sweep.

        Survival policy: unchanged — the loop survives a
        single bad pass (the per-step ``except`` below is the existing
        contract), but the swallow is no longer silent: each raising
        step is logged at error level with the subsystem name and
        traceback. A ``BaseException`` crash kills the thread after a
        critical record naming the subsystem. Every pass publishes a
        heartbeat (``healthy``, or ``degraded`` when a step raised) —
        see :mod:`.health` for the payload and settled decisions.
        """
        try:
            while not self._stop_event.is_set():
                errors = []
                try:
                    self.refresh_attention()
                except Exception as exc:
                    logger.error("coordinator: attention refresh raised",
                                 exc_info=True)
                    errors.append("%s: %s" % (type(exc).__name__, exc))
                # Backstop: re-evaluate pending watch
                # subscriptions so transitions that bypassed the hooks
                # (manual DB moves, direct store writes) still fire.
                # The sweep is a backstop, not the primary mechanism —
                # the hook path is.
                if self._watch_sweep is not None:
                    try:
                        self._watch_sweep()
                    except Exception as exc:
                        logger.error("coordinator: watch sweep raised",
                                     exc_info=True)
                        errors.append("%s: %s" % (type(exc).__name__, exc))
                self._passes_completed += 1
                publish_coordinator_heartbeat(
                    self, "degraded" if errors else "healthy",
                    error="; ".join(errors) if errors else None)
                if self._stop_event.wait(self._refresh_interval):
                    break
        except BaseException:
            logger.critical("coordinator thread died", exc_info=True)
            raise

    # -- helpers ----------------------------------------------------------------

    def _health_data(self) -> dict:
        """The heartbeat payload; delegates to :func:`.health` helpers."""
        return coordinator_health_data(self)

    def _board_db_path(self) -> str:
        if self._board_path:
            return self._board_path
        try:
            import paths
            return paths.BOARD_DB_FILE
        except Exception:  # noqa: BLE001 - fall back to the module default
            return board_module.BOARD_DB

    def _settings(self) -> dict:
        try:
            return self._settings_provider() or {}
        except Exception:  # noqa: BLE001 - defaults keep the run alive
            return {}

    def _publish_pipeline(self, event_type: str, feature_id: str,
                          payload: dict) -> None:
        """Publish one pipeline event on the feature's SSE channel.

        Thin wrapper over :func:`.publishing.publish_pipeline` kept so
        instance-level monkeypatching (tests) keeps working.
        """
        publish_pipeline(feature_id, event_type, payload)

    def _publish_event_row(self, feature_id: str, run_id: int,
                           row: dict) -> None:
        """Publish one raw ``pipeline_events`` row for live transcripts.

        Thin wrapper over :func:`.publishing.publish_event_row` kept so
        instance-level monkeypatching (tests) keeps working.
        """
        publish_event_row(feature_id, run_id, row)
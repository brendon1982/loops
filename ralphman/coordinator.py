#!/usr/bin/env python3
"""The feature coordinator: drives the feature lifecycle (goal 14).

The coordinator is the brain of the feature-level work — a sibling of
the goal scheduler (:mod:`ralphman.scheduler`), not a rewrite of it.
It owns:

* **Rollup detection** — when all of a feature's goal cards are
  ``done`` (and the feature is ``running``), the feature moves to
  ``reviewing`` and a ``feature.reviewable`` event is published on
  the durable queue (goal 27). The hook is the scheduler's result
  application (``Scheduler.on_card_done``), so rollup is immediate —
  no polling. The pipeline run itself happens on the dedicated
  pipeline-consumer thread (goal 32), never on the scheduler thread.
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

Scheduler-to-coordinator handoff (goal 32, settled design)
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
* among eligible feature-scoped cards, the goal whose feature has the
  **lowest position** wins (FIFO by feature position); within a
  feature, the lowest-position goal;
* plain cards (no ``feature_id``) are always eligible.

Crash recovery
--------------

:meth:`Coordinator.recover` (server startup) marks the in-flight
pipeline runs of features left in ``reviewing`` as ``failed`` and
flags the feature ``attention`` with an explanatory note. The user
decides whether to re-run; a partial pipeline is never auto-re-run
(goal 33, Option A: the round is *not* re-queued automatically — a
step that crashed the process may crash it again in a loop).

Goal 33 adds the replay capability around that degradation:

* every stale run's recovery also publishes a durable
  ``pipeline.interrupted`` event (feature channel + board channel),
  so the UI/agent can see what happened and a re-run is one action
  away;
* :meth:`Coordinator.recover` also runs the startup cursor hygiene
  (:meth:`events_log.EventLog.reset_lagging_cursors`), so a restart
  never strands a durable-queue consumer behind the pruned window.
"""

from __future__ import annotations

import os
import threading
import time

try:
    from ralphman import board as board_module
    from ralphman import events_log
    from ralphman.agent.runner import run_agent
    from ralphman.agent.sinks import PipelineEventSink
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import board as board_module
    import events_log
    from agent.runner import run_agent
    from agent.sinks import PipelineEventSink

try:
    from ralphman import board_api as board_api_module
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import board_api as board_api_module

#: How long the coordinator's housekeeping thread sleeps between
#: attention-flag refreshes.
REFRESH_INTERVAL = 2.0

#: Bounded drain grace period (seconds, goal 35): the housekeeping
#: thread checks the stop event between sweeps, so a well-behaved
#: thread exits within one refresh interval. A thread still alive after
#: the grace period is abandoned (logged) instead of blocking shutdown
#: forever.
STOP_GRACE_TIMEOUT = 5.0

#: Error text used by :meth:`Coordinator.recover` for stale runs.
RECOVERY_ERROR = "pipeline run died with server shutdown"

#: The durable event type published for every stale run recovered at
#: startup (goal 33, Option A): the UI/agent sees what happened and a
#: re-run is one action away. The round is never auto-re-queued.
PIPELINE_INTERRUPTED_EVENT = "pipeline.interrupted"

#: The goal text template for materialized proposals.
GOAL_TEXT_TEMPLATE = "{title}\n\n{body}\n\nRationale: {rationale}"


class Coordinator:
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
                 workspace=None, refresh_interval: float = REFRESH_INTERVAL,
                 cancel_event: threading.Event = None,
                 watch_sweep=None):
        self.store = store
        # The watch dispatcher's sweep (goal 29): a zero-argument
        # callable the housekeeping loop calls periodically as the
        # backstop for transitions that bypassed the hooks. None keeps
        # the loop exactly as before.
        self._watch_sweep = watch_sweep
        self._agent_runner = agent_runner or _default_agent_runner
        self._settings_provider = settings_provider or _default_settings
        self._board_path = board_path
        self._workspace = workspace
        self._refresh_interval = refresh_interval
        self._cancel_event = cancel_event or threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        # Goal 35: set by ``stop()`` — while it is set, a cancelled
        # pipeline run leaves its run row ``running`` and the feature
        # untouched so startup recovery (goal 33) owns the outcome.
        self._shutting_down = False
        self._pipeline_lock = threading.Lock()
        self._current_feature_id: str | None = None
        self._current_run_id: int | None = None
        self._current_round: int | None = None
        # The (feature_id, run_id) binding the consolidation agent's
        # ``propose_goal`` tool resolves through (goal 14).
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
            # draining (goal 35).
            self._shutting_down = False
            self._thread = threading.Thread(
                target=self._run, name="ralphman-coordinator", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = STOP_GRACE_TIMEOUT) -> None:
        """Stop the housekeeping thread; cancel any in-flight pipeline.

        Safe to call when not running. When a pipeline run is in
        flight its cancel event is set and the coordinator waits for
        the run to finish before returning, so no agent subprocess is
        orphaned. The join is bounded (goal 35): a thread still alive
        after the grace period is abandoned (logged) — shutdown must
        never block on a consumer that ignores its stop event.

        The ``shutting_down`` flag is set first: a pipeline run that
        the cancel interrupts leaves its run row ``running`` and the
        feature untouched, so startup recovery (goal 33) owns the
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
        """The housekeeping thread body: attention refresh + watch sweep."""
        while not self._stop_event.is_set():
            try:
                self.refresh_attention()
            except Exception:  # noqa: BLE001 - the thread must stay alive
                pass
            # Goal 29 backstop: re-evaluate pending watch subscriptions
            # so transitions that bypassed the hooks (manual DB moves,
            # direct store writes) still fire. The sweep is a backstop,
            # not the primary mechanism — the hook path is.
            if self._watch_sweep is not None:
                try:
                    self._watch_sweep()
                except Exception:  # noqa: BLE001 - the thread must stay alive
                    pass
            if self._stop_event.wait(self._refresh_interval):
                break

    # -- crash recovery -------------------------------------------------------

    def recover(self) -> list[dict]:
        """Fail stale pipeline runs of ``reviewing`` features (startup).

        A feature left in ``reviewing`` at startup means its pipeline
        run died with the previous server process. Every in-flight
        (``running``) run of such a feature is marked ``failed`` with
        the recovery outcome, and the feature is flagged
        ``attention`` with an explanatory note. The partial pipeline
        is never auto-re-run — the user decides (goal 33, Option A).

        Goal 33 additions around the existing behaviour:

        * every stale run also publishes a durable
          ``pipeline.interrupted`` event (the feature channel plus the
          board channel), so the UI/agent can see what happened and a
          re-run is one action away;
        * the startup cursor hygiene runs first
          (:meth:`events_log.EventLog.reset_lagging_cursors`): a
          consumer cursor behind the pruned window is reset per the
          documented rule, so a restart never strands a consumer.

        Returns the list of recovered feature ids.
        """
        self._reset_lagging_cursors()
        recovered = []
        for feature in self.store.features_by_status().get("reviewing", []):
            feature_id = feature["id"]
            runs = self.store.list_pipeline_runs(feature_id)
            stale = [run for run in runs if run["status"] == "running"]
            for run in stale:
                self.store.finish_pipeline_run(
                    run["id"], "failed", outcome=RECOVERY_ERROR)
                self._publish_interrupted(feature_id, run)
            self.store.update_feature(feature_id, needs_attention=1)
            self._note_attention(feature_id, RECOVERY_ERROR)
            recovered.append(feature_id)
        return recovered

    def _reset_lagging_cursors(self) -> None:
        """Startup cursor hygiene (goal 33): reset lagging cursors.

        Best-effort: a failure here must never block the rest of the
        recovery (the per-read clamp in ``read_events`` is the
        backstop anyway).
        """
        try:
            events_log.reset_lagging_cursors()
        except Exception:  # noqa: BLE001 - hygiene is best-effort
            pass

    def _publish_interrupted(self, feature_id: str, run: dict) -> None:
        """Publish the durable ``pipeline.interrupted`` event (goal 33).

        The event rides the feature's channel (the UI reconciles from
        the feature view) and the board channel (wrapped as
        ``{type, data}``, the ``scheduler_status`` convention), so the
        board view sees the interruption without a second
        subscription. Best-effort: recovery must never die because the
        publish hiccuped.
        """
        payload = {
            "type": PIPELINE_INTERRUPTED_EVENT,
            "featureId": feature_id,
            "runId": run["id"],
            "round": run.get("round"),
            "outcome": RECOVERY_ERROR,
        }
        try:
            # Publish directly on the durable log (the feature channel
            # plus the board channel, the ``{type, data}``
            # convention). Deliberately NOT via
            # ``board_api._publish_pipeline``: the board_api module may
            # be a distinct import object whose default log differs
            # from the coordinator's ``events_log`` (goal 33), and the
            # durable row is the point of the event.
            events_log.publish(
                events_log.FEATURE_CHANNEL_PREFIX + feature_id,
                PIPELINE_INTERRUPTED_EVENT, payload)
            events_log.publish(
                events_log.BOARD_CHANNEL, PIPELINE_INTERRUPTED_EVENT,
                {"type": PIPELINE_INTERRUPTED_EVENT,
                 "data": payload})
        except Exception:  # noqa: BLE001 - recovery never dies here
            pass

    # -- scheduler hooks (cheap; called inline on the scheduler thread) --------

    def _publish_reviewable(self, feature_id: str, card: dict) -> None:
        """Publish the ``feature.reviewable`` handoff event (goal 32).

        Best-effort: the durable publish is the handoff to the
        pipeline consumer; when it fails the feature stays
        ``reviewing`` and the user can re-trigger the round (the
        housekeeping sweep and crash recovery both see a stale
        ``reviewing`` feature). The hook must never raise into the
        scheduler.
        """
        try:
            events_log.publish(
                events_log.FEATURE_REVIEWABLE_TOPIC,
                events_log.FEATURE_REVIEWABLE_TOPIC,
                {"type": events_log.FEATURE_REVIEWABLE_TOPIC,
                 "featureId": feature_id,
                 "cardId": card.get("id")})
        except Exception:  # noqa: BLE001 - the hook must not raise
            pass

    def on_card_done(self, card: dict) -> None:
        """Rollup detection after a goal card reached ``done``.

        When the card's feature is ``running`` and every one of its
        cards is ``done``, the feature moves to ``reviewing`` and a
        ``feature.reviewable`` event is published on the durable queue
        (goal 32). The pipeline run itself happens on the dedicated
        pipeline-consumer thread — this hook returns immediately and
        the scheduler thread never runs a pipeline.
        """
        feature_id = card.get("feature_id")
        if not feature_id:
            return
        try:
            feature = self.store.get_feature(feature_id)
        except Exception:  # noqa: BLE001 - the feature may be gone
            return
        if feature["status"] != "running":
            return
        rollup = self.store.feature_rollup(feature_id)
        total = rollup["total"]
        if total > 0 and rollup["done"] == total:
            self.set_feature_status(feature_id, "reviewing")
            self._publish_reviewable(feature_id, card)

    def on_card_failed(self, card: dict) -> None:
        """Flag the card's feature ``attention`` after a failure.

        The feature stays in its current status (``running`` — the
        goal loop's ``wip`` column is the card's, not the feature's);
        the ``needs_attention`` flag blocks the whole queue until the
        user resolves the failed card (the flag then clears
        automatically — see :meth:`refresh_attention`).
        """
        feature_id = card.get("feature_id")
        if not feature_id:
            return
        try:
            self.store.update_feature(feature_id, needs_attention=1)
        except Exception:  # noqa: BLE001 - the feature may be gone
            return

    def refresh_attention(self) -> None:
        """Clear ``needs_attention`` when no ``failed`` cards remain.

        Settled rule: the flag clears automatically once the user has
        resolved every failed card of the feature (moved or re-run);
        no manual flag-clearing action is required. A feature whose
        status is ``attention`` keeps the flag until the user moves
        it back (the status transition is the user's decision).

        Goal 24: this path never completes a feature. A feature whose
        latest pipeline run is ``failed`` or ``stopped`` keeps its
        ``needs_attention`` flag even when no goal card is ``failed``
        (the pipeline failure is the unresolved problem), and a
        feature whose latest run is still ``running`` is left alone.
        """
        for feature in self.store.list_features():
            if not feature["needs_attention"]:
                continue
            if feature["status"] == "attention":
                continue
            run = self._latest_run(feature["id"])
            if run is not None and run["status"] in ("failed", "stopped",
                                                     "running"):
                continue
            failed = sum(
                1 for card in self.store.cards_for_feature(feature["id"])
                if card["column"] == "failed")
            if failed == 0:
                self.store.update_feature(feature["id"], needs_attention=0)

    # -- eligibility (installed on the scheduler) -----------------------------

    def card_eligible(self, card: dict) -> bool:
        """The scheduler eligibility hook (settled rules, see docstring).

        Plain cards (no ``feature_id``) are always eligible. While any
        feature is in ``attention`` or ``reviewing`` — or has the
        ``needs_attention`` flag set (a failed goal; the flag clears
        automatically once no ``failed`` cards remain, and the halt
        lifts with it) — the whole queue is blocked: no feature-scoped
        card is eligible. Otherwise a feature-scoped card is eligible
        when its feature is ``running``; the scheduler's FIFO-by-
        position pick then prefers the lowest-position feature's goals
        (feature position is the primary ordering key the wiring layer
        applies).
        """
        feature_id = card.get("feature_id")
        if not feature_id:
            return True
        for feature in self.store.list_features():
            if feature["status"] in ("attention", "reviewing"):
                return False
            if feature["needs_attention"]:
                return False
        try:
            feature = self.store.get_feature(feature_id)
        except Exception:  # noqa: BLE001 - a vanished feature blocks
            return False
        return feature["status"] == "running"

    def feature_order_key(self, card: dict):
        """The scheduler's ordering key for one eligible card.

        ``(feature_position, card_position, card_id)`` for
        feature-scoped cards — goals of older features (lower feature
        position) are worked through before newer features' goals —
        and ``(0.0, card_position, card_id)`` for plain cards, which
        keep today's behaviour (plain cards sort among themselves by
        their own position; the scheduler's default pick applies).
        """
        feature_id = card.get("feature_id")
        if not feature_id:
            return (0.0, card["position"], card["id"])
        try:
            position = self.store.get_feature(feature_id)["position"]
        except Exception:  # noqa: BLE001 - treat a vanished feature as last
            position = float("inf")
        return (position, card["position"], card["id"])

    # -- feature status transitions -------------------------------------------

    def set_feature_status(self, feature_id: str, status: str) -> dict:
        """Move a feature to ``status`` (history recorded by the store).

        Completion guard (goal 24): a feature may only move to
        ``complete`` when its latest pipeline run finished with status
        ``complete``. A latest run that is ``failed``, ``stopped`` or
        still ``running`` blocks the transition (ValueError) — a
        failed pipeline must never be papered over by a completion.
        """
        if status == "complete":
            run = self._latest_run(feature_id)
            if run is not None and run["status"] in ("failed", "stopped",
                                                     "running"):
                raise ValueError(
                    "Refusing to complete feature %s: its latest pipeline "
                    "run is %s." % (feature_id, run["status"]))
        return self.store.update_feature(feature_id, status=status)

    def _latest_run(self, feature_id: str) -> dict | None:
        """The feature's most recent pipeline run row, or None."""
        runs = self.store.list_pipeline_runs(feature_id)
        return runs[-1] if runs else None

    def start_feature(self, feature_id: str) -> dict:
        """``draft → running``: the user (or the first goal) starts it.

        A feature already ``running`` is returned unchanged; any other
        non-terminal status is left alone (the transition rules are
        the coordinator's, not a blanket setter).
        """
        feature = self.store.get_feature(feature_id)
        if feature["status"] == "draft":
            return self.set_feature_status(feature_id, "running")
        return feature

    # -- pipeline execution ----------------------------------------------------

    def run_pipeline(self, feature_id: str) -> dict | None:
        """Run the feature's review pipeline for its next round.

        Executes every configured review step in order via the agent
        runner, then the consolidation agent (review registry +
        ``propose_goal``), then materializes the proposals. Returns
        the run record (``pipeline_runs`` row) or None when the
        coordinator is not running or a run is already in flight.

        Called by the pipeline-consumer thread (goal 32) when it picks
        up a ``feature.reviewable`` event — never inline on the
        scheduler thread. ``_pipeline_lock`` keeps one run per
        feature at a time (the consumer thread's strict one-at-a-time
        processing is the primary ordering; the lock is the
        backstop).
        """
        if not self.is_running:
            return None
        if self._shutting_down:
            # Goal 35: shutdown is in progress — the run row is left
            # ``running`` for startup recovery (goal 33) instead of
            # starting a new round that shutdown would only interrupt.
            return None
        # Blocking acquire: one run per feature at a time, queued.
        # The pipeline-consumer thread (goal 32) processes events
        # strictly one at a time, so the lock is uncontended in
        # practice; a blocking acquire keeps a second event for the
        # same feature from being silently dropped when a caller
        # races the consumer (the documented ordering: queue at the
        # consumer, lock as the backstop — never drop).
        if not self._pipeline_lock.acquire(blocking=True):
            return None
        try:
            return self._run_pipeline_locked(feature_id)
        finally:
            self._pipeline_lock.release()

    def _run_pipeline_locked(self, feature_id: str) -> dict | None:
        feature = self.store.get_feature(feature_id)
        if feature["status"] != "reviewing":
            return None
        settings = self._settings()
        pipeline = _resolve_pipeline(settings, feature)
        round_number = len(self.store.list_pipeline_runs(feature_id)) + 1
        max_rounds = _max_pipeline_rounds(settings)
        run_id = self.store.create_pipeline_run(feature_id, round_number)
        with self._lock:
            self._current_feature_id = feature_id
            self._current_run_id = run_id
            self._current_round = round_number
        self._publish_pipeline("pipeline_run_started", feature_id, {
            "featureId": feature_id, "runId": run_id,
            "round": round_number, "status": "running"})
        try:
            outcome = self._execute_round(feature_id, run_id, pipeline,
                                          settings)
        finally:
            with self._lock:
                self._current_feature_id = None
                self._current_run_id = None
                self._current_round = None
            self._proposal_context = None
        if self._shutting_down:
            # Goal 35: the run was cancelled by shutdown. The run row
            # stays ``running`` and the feature keeps its status, so
            # startup recovery (goal 33) fails the stale run and
            # publishes ``pipeline.interrupted`` — the shutdown path
            # never writes a ``stopped`` outcome of its own.
            return None
        run = self.store.get_pipeline_run(run_id)
        run["outcome"] = outcome
        self._publish_pipeline("pipeline_run_finished", feature_id, {
            "featureId": feature_id, "runId": run_id,
            "round": round_number, "status": run["status"],
            "outcome": run["outcome"]})
        return run

    def _execute_round(self, feature_id: str, run_id: int,
                       pipeline: list, settings: dict) -> str:
        """One pipeline round: review steps, consolidation, materialize.

        Returns the run outcome: ``clean`` (no proposals — the feature
        completes), ``findings`` (proposals materialized — the feature
        returns to ``running``), ``cap`` (the round cap was exceeded
        with findings — the feature goes to ``attention``), ``failed``
        (a step or the consolidation errored), or ``stopped``.
        """
        feature = self.store.get_feature(feature_id)
        with self._lock:
            round_number = self._current_round
        if round_number is None:
            round_number = self.store.get_pipeline_run(run_id)["round"]
        max_rounds = _max_pipeline_rounds(settings)
        findings_present = self._has_findings(feature_id)
        if findings_present and round_number > max_rounds:
            # The cap: findings are still present and the round budget
            # is spent. No more rounds run; the feature needs attention.
            self.store.finish_pipeline_run(
                run_id, "complete", outcome="cap")
            self.store.update_feature(feature_id, status="attention",
                                      needs_attention=1)
            self._note_attention(
                feature_id,
                "Review round cap exceeded (%d rounds) with findings "
                "still present." % max_rounds)
            return "cap"

        # -- the review steps, in order ------------------------------------
        for step in pipeline:
            status = self._run_step(feature_id, run_id, step, settings)
            if self._shutting_down:
                # Goal 35: shutdown cancelled the run mid-step. Leave
                # the run row ``running`` for startup recovery (goal
                # 33) — never write a ``stopped`` outcome here.
                return "stopped"
            if status != "complete":
                # Goal 24: a failed (or user-stopped) step sends the
                # feature to ``attention`` — never to ``complete``, and
                # never left sitting in ``reviewing`` where a later
                # rollup re-evaluation could complete it.
                run_status = "stopped" if status == "stopped" else "failed"
                outcome = "step %s: %s" % (step.get("name", "?"), status)
                self.store.finish_pipeline_run(run_id, run_status,
                                               outcome=outcome)
                self._flag_failed_run(feature_id, run_status, outcome)
                return run_status

        # -- consolidation: the review registry plus propose_goal -----------
        consolidation_status = self._run_consolidation(
            feature_id, run_id, settings)
        if self._shutting_down:
            # Goal 35: shutdown cancelled the consolidation run — same
            # rule as the review steps: leave the row for recovery.
            return "stopped"
        if consolidation_status != "complete":
            run_status = ("stopped" if consolidation_status == "stopped"
                          else "failed")
            outcome = "consolidation: %s" % consolidation_status
            self.store.finish_pipeline_run(run_id, run_status, outcome=outcome)
            self._flag_failed_run(feature_id, run_status, outcome)
            return run_status

        # -- materialization --------------------------------------------------
        proposals = self.store.list_proposals(feature_id=feature_id,
                                              status="proposed")
        if not proposals:
            self.store.finish_pipeline_run(run_id, "complete",
                                           outcome="clean")
            self.set_feature_status(feature_id, "complete")
            return "clean"
        self._materialize(feature_id, proposals)
        self.store.finish_pipeline_run(run_id, "complete",
                                       outcome="findings")
        self.set_feature_status(feature_id, "running")
        return "findings"

    def _run_step(self, feature_id: str, run_id: int, step: dict,
                  settings: dict) -> str:
        """Run one review step; returns the agent result status."""
        step_id = self.store.create_pipeline_step(
            run_id, step.get("name", "review"), step.get("systemPrompt", ""))
        sink = PipelineEventSink(
            self._board_db_path(), run_id, step_id,
            on_event=lambda row: self._publish_event_row(
                feature_id, run_id, row))
        goal_text = self._review_goal_text(feature_id, run_id, step)
        result = self._invoke_agent(
            goal_text=goal_text,
            instructions=step.get("systemPrompt", ""),
            sink=sink,
            settings=settings,
            model=step.get("model") or None,
            max_iterations=step.get("maxIterations"),
            max_steps=step.get("maxSteps"),
            registry=_review_registry(),
            proposal_context=None,
        )
        # Goal 65: the step's ``tokens`` column is a token count — the
        # runner's summed usage, never its iteration count.
        self.store.finish_pipeline_step(
            run_id, step_id, result.status,
            tokens=getattr(result, "tokens", None),
            steps=getattr(result, "steps", None),
            error=result.error or None)
        self._publish_pipeline("pipeline_step_finished", feature_id, {
            "featureId": feature_id, "runId": run_id, "stepId": step_id,
            "name": step.get("name", "review"), "status": result.status,
            "error": result.error or None})
        return result.status

    def _run_consolidation(self, feature_id: str, run_id: int,
                           settings: dict) -> str:
        """Run the consolidation agent; returns the agent result status."""
        step_id = self.store.create_pipeline_step(
            run_id, "consolidation", _CONSOLIDATION_PROMPT)
        sink = PipelineEventSink(
            self._board_db_path(), run_id, step_id,
            on_event=lambda row: self._publish_event_row(
                feature_id, run_id, row))
        # Bind the propose_goal context for the duration of the run.
        self._proposal_context = (feature_id, run_id)
        try:
            result = self._invoke_agent(
                goal_text=self._consolidation_goal_text(feature_id, run_id),
                instructions=_CONSOLIDATION_PROMPT,
                sink=sink,
                settings=settings,
                model=None,
                max_iterations=None,
                max_steps=None,
                registry=_consolidation_registry(),
                proposal_context=self._proposal_context,
            )
        finally:
            self._proposal_context = None
        # Goal 65: tokens, not iterations (see ``_run_step``).
        self.store.finish_pipeline_step(
            run_id, step_id, result.status,
            tokens=getattr(result, "tokens", None),
            steps=getattr(result, "steps", None),
            error=result.error or None)
        self._publish_pipeline("pipeline_step_finished", feature_id, {
            "featureId": feature_id, "runId": run_id, "stepId": step_id,
            "name": "consolidation", "status": result.status,
            "error": result.error or None})
        return result.status

    def _invoke_agent(self, *, goal_text: str, instructions: str, sink,
                      settings: dict, model, max_iterations, max_steps,
                      registry, proposal_context):
        """One agent run through the injected runner (or the default)."""
        from ralphman.loop.settings import Settings as LoopSettings

        loop_settings = _build_loop_settings(settings)
        cancel_event = self._cancel_event
        workspace = self._workspace
        if workspace is None:
            workspace = _default_workspace()
        return self._agent_runner(
            goal_text, instructions, sink, loop_settings, cancel_event,
            model=model, max_iterations=max_iterations,
            max_steps=max_steps, registry=registry,
            proposal_context=proposal_context, workspace=workspace)

    # -- materialization -------------------------------------------------------

    def _materialize(self, feature_id: str, proposals: list) -> None:
        """Turn every ``proposed`` proposal into a ``todo`` goal card."""
        for proposal in proposals:
            goal_text = GOAL_TEXT_TEMPLATE.format(
                title=proposal["title"],
                body=proposal["body"] or proposal["title"],
                rationale=proposal["rationale"] or proposal["title"],
            )
            card = self.store.create_card(
                proposal["title"], description=goal_text, column="todo",
                feature_id=feature_id)
            self.store.mark_proposal_materialized(proposal["id"],
                                                  card["id"])
            self._publish_pipeline("proposal_materialized", feature_id, {
                "featureId": feature_id, "proposalId": proposal["id"],
                "cardId": card["id"], "title": proposal["title"]})

    # -- helpers ----------------------------------------------------------------

    def _has_findings(self, feature_id: str) -> bool:
        """True when the feature has unresolved findings (failed cards)."""
        return any(card["column"] == "failed"
                   for card in self.store.cards_for_feature(feature_id))

    def _review_goal_text(self, feature_id: str, run_id: int,
                          step: dict) -> str:
        """The goal text handed to one review step agent."""
        feature = self.store.get_feature(feature_id)
        run = self.store.get_pipeline_run(run_id)
        cards = self.store.cards_for_feature(feature_id)
        lines = [
            "Review round %d of feature \"%s\"." % (
                run["round"] if run else 0, feature["title"]),
        ]
        if feature["description"]:
            lines.append("")
            lines.append(feature["description"])
        lines.append("")
        lines.append("The feature's goal cards (all done):")
        for card in cards:
            lines.append("- %s" % card["title"])
        return "\n".join(lines)

    def _consolidation_goal_text(self, feature_id: str, run_id: int) -> str:
        """The goal text handed to the consolidation agent."""
        feature = self.store.get_feature(feature_id)
        run = self.store.get_pipeline_run(run_id)
        lines = [
            "Consolidate review round %d of feature \"%s\"." % (
                run["round"] if run else 0, feature["title"]),
            "",
            "Read the review steps' findings in the workspace and decide "
            "which concrete follow-up goals the feature needs. Call "
            "propose_goal once per follow-up goal; call it zero times "
            "when the round is clean.",
        ]
        return "\n".join(lines)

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

        Best-effort: a pipeline run must never die because the event
        bus hiccuped (the UI reconciles from the paged endpoints and
        the board refresh regardless).
        """
        try:
            board_api_module._publish_pipeline(feature_id, event_type,
                                               payload)
        except Exception:  # noqa: BLE001 - publishing is best-effort
            pass

    def _publish_event_row(self, feature_id: str, run_id: int,
                           row: dict) -> None:
        """Publish one raw ``pipeline_events`` row for live transcripts.

        The row dict comes from the sink's ``on_event`` callback; the
        payload carries the camelCase shape the board UI reads
        (``stepId``, ``seq``, ``kind``, ``payload``, ``iteration``).
        """
        self._publish_pipeline("pipeline_event", feature_id, {
            "featureId": feature_id,
            "runId": run_id,
            "stepId": row.get("step_id"),
            "seq": row.get("seq"),
            "iteration": row.get("iteration"),
            "kind": row.get("kind"),
            "step": row.get("step"),
            "payload": row.get("payload"),
            "created": row.get("created"),
        })

    def _flag_failed_run(self, feature_id: str, run_status: str,
                         note: str) -> None:
        """Send the feature to ``attention`` after a failed/stopped run.

        Goal 24: when a pipeline run fails (or the user stops it), the
        feature goes to ``attention`` with ``needs_attention=1`` and an
        explanatory note (the existing ``_note_attention`` machinery).
        The feature is never completed on this path.
        """
        self.store.update_feature(feature_id, status="attention",
                                  needs_attention=1)
        self._note_attention(
            feature_id,
            "Pipeline run %s: %s" % (run_status, note))

    def _note_attention(self, feature_id: str, note: str) -> None:
        """Append an explanatory note to the feature's description.

        The features table has no notes column; the description is the
        user-visible place for the explanatory note (the status
        transition itself is already in the feature history).
        """
        try:
            feature = self.store.get_feature(feature_id)
        except Exception:  # noqa: BLE001 - the feature may be gone
            return
        description = feature["description"] or ""
        marker = "[attention]"
        if marker in description:
            return
        note_line = "%s %s" % (marker, note)
        updated = ("%s\n\n%s" % (description, note_line)).strip()
        self.store.update_feature(feature_id, description=updated)


#: The consolidation agent's system prompt (the review registry plus
#: ``propose_goal``; the agent never sees the board).
_CONSOLIDATION_PROMPT = (
    "You are the consolidation agent for a feature review pipeline. "
    "The review steps have finished; their findings are in the "
    "workspace. Decide which concrete follow-up goals the feature "
    "needs and record each one with the propose_goal tool (title, "
    "body, rationale). Call propose_goal zero times when the round "
    "is clean. Do not restate the findings; propose goals."
)


def _default_agent_runner(goal_text, instructions, sink, settings,
                          cancel_event, *, model=None, max_iterations=None,
                          max_steps=None, registry=None,
                          proposal_context=None, workspace=None):
    """The production agent runner: :func:`ralphman.agent.runner.run_agent`."""
    return run_agent(
        goal_text, instructions, sink, settings, cancel_event,
        workspace=workspace if workspace is not None else _default_workspace(),
        model=model, max_iterations=max_iterations, max_steps=max_steps,
        registry=registry, proposal_context=proposal_context)


def _default_workspace():
    try:
        import paths
        return paths.ROOT_DIR
    except Exception:  # noqa: BLE001 - the cwd is the fallback
        return os.getcwd()


def _default_settings() -> dict:
    """The production settings provider: the server's settings store."""
    try:
        import chat_api
        return chat_api.get_settings()
    except Exception:  # noqa: BLE001 - defaults keep the run alive
        return {}


def _resolve_pipeline(settings: dict, feature) -> list:
    """Resolve the review pipeline through the settings layer."""
    try:
        from ralphman.settings import resolve_review_pipeline
        return resolve_review_pipeline(settings, feature=feature)
    except Exception:  # noqa: BLE001 - an empty pipeline is legal
        return []


def _max_pipeline_rounds(settings: dict) -> int:
    try:
        return max(1, int(settings.get("maxPipelineRounds", 5)))
    except (TypeError, ValueError):
        return 5


def _build_loop_settings(settings: dict):
    """Build a loop ``Settings`` for agent runs from the settings dict.

    Mirrors ``scheduler_service._build_loop_settings`` (the same knobs,
    the same API-key convention) so pipeline runs share the server's
    configured caps and timeouts.
    """
    from ralphman.loop.settings import Settings

    try:
        import paths
        board_path = paths.BOARD_DB_FILE
        root = paths.ROOT_DIR
    except Exception:  # noqa: BLE001 - the defaults are fine
        board_path = None
        root = None
    return Settings(
        base_url=settings.get("baseUrl", "http://localhost:8080/v1"),
        api_key=(os.environ.get("RALPH_API_KEY")
                 or os.environ.get("OPENAI_API_KEY", "")),
        model=settings.get("model", ""),
        max_iterations=int(settings.get("maxIterations", 10)),
        max_steps=int(settings.get("maxSteps", 25)),
        command_timeout=float(settings.get("commandTimeout", 120.0)),
        max_output=int(settings.get("maxOutput", 8000)),
        max_tokens=int(settings.get("maxTokens", 16384)),
        poll_interval=float(settings.get("pollInterval", 0.25)),
        kill_grace_timeout=float(settings.get("killGraceTimeout", 5.0)),
        taskkill_timeout=float(settings.get("taskkillTimeout", 10.0)),
        max_write_size=int(settings.get("maxWriteSize", 1_000_000)),
        max_edit_hunks=int(settings.get("maxEditHunks", 50)),
        search_skip_dirs=list(settings.get(
            "searchSkipDirs", [".git", "__pycache__", "node_modules", ".ralph"])),
        search_context_lines=int(settings.get("searchContextLines", 5)),
        search_max_matches=int(settings.get("searchMaxMatches", 20)),
        search_line_max_chars=int(settings.get("searchLineMaxChars", 500)),
        progress_limit=int(settings.get("progressPromptLimit", 20000)),
        interval=float(settings.get("interval", 1)),
        board_path=board_path,
    )


def _review_registry():
    from tools import review_registry
    return review_registry


def _consolidation_registry():
    from tools import consolidation_registry
    return consolidation_registry

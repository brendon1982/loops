#!/usr/bin/env python3
"""Pipeline execution mixin for the :class:`Coordinator`.

The pipeline half of the coordinator: ``run_pipeline`` (the entry
point the pipeline-consumer thread calls), the round execution
(review steps → consolidation → materialization), the agent
invocation seam, and the goal-text builders. The class-level state
(``_lock``, ``_pipeline_lock``, ``_current_*``, ``_shutting_down``,
``_cancel_event``, ``_workspace``) is owned by ``Coordinator`` in
:mod:`ralphman.coordinator.core`; this mixin only reads/writes it
through ``self``.

Design notes: one pipeline run per feature at a time —
the consumer thread processes events strictly one at a time and
``_pipeline_lock`` is the backstop. A run cancelled by shutdown
leaves its run row ``running`` for startup recovery — the
shutdown path never writes a ``stopped`` outcome of its own.
"""

from __future__ import annotations

import os

try:
    from ralphman.agent.sinks import PipelineEventSink
except ImportError:  # running with ralphman/ itself on sys.path (server)
    from agent.sinks import PipelineEventSink

from .constants import GOAL_TEXT_TEMPLATE
from .defaults import (
    _build_loop_settings,
    _consolidation_registry,
    _default_data_dir,
    _default_workspace,
    _max_pipeline_rounds,
    _resolve_pipeline,
    _review_registry,
)
from .publishing import publish_event_row, publish_pipeline

#: The condensation threshold: when the concatenated
#: progress record exceeds this many characters, the coordinator
#: condenses it before consolidation runs — the latest round survives
#: verbatim, older rounds are replaced by a short ``## History``
#: summary. Half the store's default prompt cap: a hard bound on
#: stored growth, not a tuned policy.
CONDENSE_THRESHOLD = 10000

#: The consolidation agent's system prompt (the review registry plus
#: ``propose_goal``; the agent never sees the board).
_CONSOLIDATION_PROMPT = (
    "You are the consolidation agent for a feature review pipeline. "
    "The review steps have finished; their findings are recorded in "
    "the progress record (see the ## Progress record section of your "
    "instructions — use progress_update mode 'read' to fetch the full "
    "record when it was truncated). Decide which concrete follow-up "
    "goals the feature needs and record each one with the propose_goal "
    "tool (title, body, rationale). Call propose_goal zero times when "
    "the round is clean. Do not restate the findings; propose goals."
)


class PipelineMixin:
    """Pipeline execution methods mixed into :class:`Coordinator`."""

    # -- pipeline execution ----------------------------------------------------

    def run_pipeline(self, feature_id: str) -> dict | None:
        """Run the feature's review pipeline for its next round.

        Executes every configured review step in order via the agent
        runner, then the consolidation agent (review registry +
        ``propose_goal``), then materializes the proposals. Returns
        the run record (``pipeline_runs`` row) or None when the
        coordinator is not running or a run is already in flight.

        Called by the pipeline-consumer thread when it picks
        up a ``feature.reviewable`` event — never inline on the
        scheduler thread. ``_pipeline_lock`` keeps one run per
        feature at a time (the consumer thread's strict one-at-a-time
        processing is the primary ordering; the lock is the
        backstop).
        """
        if not self.is_running:
            return None
        if self._shutting_down:
            # Shutdown is in progress — the run row is left
            # ``running`` for startup recovery instead of
            # starting a new round that shutdown would only interrupt.
            return None
        # Blocking acquire: one run per feature at a time, queued.
        # The pipeline-consumer thread processes events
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
        publish_pipeline("pipeline_run_started", feature_id, {
            "featureId": feature_id, "runId": run_id,
            "round": round_number, "status": "running"})
        # The per-feature progress record: one store per feature, one
        # ``## Round N`` section appended per round. Growth is bounded
        # by coordinator-enforced condensation: once the
        # concatenated record exceeds ``CONDENSE_THRESHOLD``, older
        # rounds are condensed to a ``## History`` summary before
        # consolidation runs; the latest round survives verbatim.
        progress_store = self._open_progress_store(feature_id)
        try:
            outcome = self._execute_round(feature_id, run_id, pipeline,
                                          settings, progress_store)
        finally:
            with self._lock:
                self._current_feature_id = None
                self._current_run_id = None
                self._current_round = None
            self._proposal_context = None
        if self._shutting_down:
            # The run was cancelled by shutdown. The run row
            # stays ``running`` and the feature keeps its status, so
            # startup recovery fails the stale run and
            # publishes ``pipeline.interrupted`` — the shutdown path
            # never writes a ``stopped`` outcome of its own.
            return None
        run = self.store.get_pipeline_run(run_id)
        run["outcome"] = outcome
        publish_pipeline("pipeline_run_finished", feature_id, {
            "featureId": feature_id, "runId": run_id,
            "round": round_number, "status": run["status"],
            "outcome": run["outcome"]})
        return run

    def _execute_round(self, feature_id: str, run_id: int,
                       pipeline: list, settings: dict,
                       progress_store=None) -> str:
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

        # -- the round header in the progress record -----------------------
        # Round-scoped: the header lands in this round's own
        # row, not the shared blob. The store's concatenated view
        # (``round=None``) strips the duplicate header, so the view
        # stays byte-identical to the pre-round-dimension blob.
        if progress_store is not None:
            progress_store.append("## Round %d" % round_number,
                                  round=round_number)

        # -- the review steps, in order ------------------------------------
        for step in pipeline:
            status = self._run_step(feature_id, run_id, step, settings,
                                    progress_store, round_number)
            if self._shutting_down:
                # Shutdown cancelled the run mid-step. Leave
                # the run row ``running`` for startup recovery (goal
                # 33) — never write a ``stopped`` outcome here.
                return "stopped"
            if status != "complete":
                # A failed (or user-stopped) step sends the
                # feature to ``attention`` — never to ``complete``, and
                # never left sitting in ``reviewing`` where a later
                # rollup re-evaluation could complete it.
                run_status = "stopped" if status == "stopped" else "failed"
                outcome = "step %s: %s" % (step.get("name", "?"), status)
                self.store.finish_pipeline_run(run_id, run_status,
                                               outcome=outcome)
                self._flag_failed_run(feature_id, run_status, outcome)
                return run_status

        # -- condensation: bound the stored record -------------------------
        # Mechanical, coordinator-enforced: when the concatenated
        # record exceeds the threshold, older rounds are replaced by a
        # short ``## History`` summary (their full text is deleted —
        # the record is a working ledger; the pipeline runs table is
        # the audit log). The latest round survives verbatim, so
        # consolidation always sees the current round in full.
        self._condense_progress(progress_store, round_number)

        # -- consolidation: the review registry plus propose_goal -----------
        # A pipeline with no review steps is a no-op: there are no
        # findings to consolidate, so the consolidation agent never
        # runs and the round completes clean without a model call.
        if pipeline:
            consolidation_status = self._run_consolidation(
                feature_id, run_id, settings, progress_store)
            if self._shutting_down:
                # Shutdown cancelled the consolidation run — same
                # rule as the review steps: leave the row for recovery.
                return "stopped"
            if consolidation_status != "complete":
                run_status = ("stopped" if consolidation_status == "stopped"
                              else "failed")
                outcome = "consolidation: %s" % consolidation_status
                self.store.finish_pipeline_run(run_id, run_status,
                                               outcome=outcome)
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
                  settings: dict, progress_store=None,
                  round_number: int = None) -> str:
        """Run one review step; returns the agent result status.

        ``round_number`` (optional) scopes the step's progress-record
        wiring to the round's row: the runner reads and
        writes only that round's text. ``None`` keeps the no-round
        (concatenated-view) behaviour.
        """
        step_id = self.store.create_pipeline_step(
            run_id, step.get("name", "review"), step.get("systemPrompt", ""))
        sink = PipelineEventSink(
            self._board_db_path(), run_id, step_id,
            on_event=lambda row: publish_event_row(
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
            progress_steps=step.get("progressSteps"),
            registry=_review_registry(),
            proposal_context=None,
            progress_store=progress_store,
            progress_round=round_number,
        )
        # The step's ``tokens`` column is a token count — the
        # runner's summed usage, never its iteration count.
        self.store.finish_pipeline_step(
            run_id, step_id, result.status,
            tokens=getattr(result, "tokens", None),
            steps=getattr(result, "steps", None),
            error=result.error or None)
        publish_pipeline("pipeline_step_finished", feature_id, {
            "featureId": feature_id, "runId": run_id, "stepId": step_id,
            "name": step.get("name", "review"), "status": result.status,
            "error": result.error or None})
        return result.status

    def _run_consolidation(self, feature_id: str, run_id: int,
                           settings: dict, progress_store=None) -> str:
        """Run the consolidation agent; returns the agent result status."""
        # Deliberate: no tool-usage guidance (goal: review pipeline
        # prompts). The consolidation agent's job is reading the
        # progress record and calling ``propose_goal`` — it never
        # edits code — so the review steps' Tree-sitter/search
        # guidance does not apply. The prompt already points at
        # ``progress_update mode 'read'`` for the truncated record.
        step_id = self.store.create_pipeline_step(
            run_id, "consolidation", _CONSOLIDATION_PROMPT)
        sink = PipelineEventSink(
            self._board_db_path(), run_id, step_id,
            on_event=lambda row: publish_event_row(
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
                progress_steps=None,
                registry=_consolidation_registry(),
                proposal_context=self._proposal_context,
                progress_store=progress_store,
            )
        finally:
            self._proposal_context = None
        # Tokens, not iterations (see ``_run_step``).
        self.store.finish_pipeline_step(
            run_id, step_id, result.status,
            tokens=getattr(result, "tokens", None),
            steps=getattr(result, "steps", None),
            error=result.error or None)
        publish_pipeline("pipeline_step_finished", feature_id, {
            "featureId": feature_id, "runId": run_id, "stepId": step_id,
            "name": "consolidation", "status": result.status,
            "error": result.error or None})
        return result.status

    def _condense_progress(self, progress_store, round_number: int) -> None:
        """Bound the stored progress record (mechanical condensation).

        When the concatenated view of the record exceeds
        :data:`CONDENSE_THRESHOLD` characters, every round older than
        ``round_number`` is replaced by a one-line ``## History``
        summary and its full row deleted; the latest round's row is
        left verbatim. A record under the threshold is untouched (the
        boundary test pins this). A store that cannot be condensed
        degrades silently — the run proceeds (same rule as
        :func:`_open_progress_store`).
        """
        if progress_store is None:
            return
        try:
            if len(progress_store.read()) <= CONDENSE_THRESHOLD:
                return
            rounds = [r for r, _length in progress_store.list_rounds()
                      if r < round_number]
            if not rounds:
                return
            summary = (
                "## History\n\n"
                "Rounds %s were condensed by the coordinator to keep "
                "the progress record bounded; their full text was "
                "deleted (the pipeline runs table is the audit log)."
                % ", ".join(str(r) for r in rounds)
            )
            progress_store.replace(summary, round=rounds[0])
            for old_round in rounds[1:]:
                progress_store.delete_round(old_round)
        except Exception:  # noqa: BLE001 - condensation must never
            # fail the pipeline: the run proceeds with the uncondensed
            # record (the store's prompt truncation still bounds what
            # the agents see).
            pass

    def _invoke_agent(self, *, goal_text: str, instructions: str, sink,
                      settings: dict, model, max_iterations, max_steps,
                      progress_steps, registry, proposal_context,
                      progress_store=None, progress_round=None):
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
            max_steps=max_steps, progress_steps=progress_steps,
            registry=registry,
            proposal_context=proposal_context, workspace=workspace,
            progress_store=progress_store, progress_round=progress_round)

    # -- progress record -------------------------------------------------------

    def _open_progress_store(self, feature_id: str):
        """Open the feature's per-feature progress record store.

        The record lives in its own database file
        (``<data_dir>/review-progress/<feature_id>.db``) — NOT
        board.db — so the registries stay board-free. Round semantics
        (decided): each round appends a ``## Round N`` section; the
        stored record is bounded by coordinator-enforced condensation
        (:func:`PipelineMixin._condense_progress`) and
        ``read_for_prompt``'s head+tail truncation (with ``## ``
        section snapping) bounds what the agents see per prompt. A
        store that cannot be opened degrades to ``None`` (the run
        proceeds without a progress record) rather than failing the
        pipeline.
        """
        try:
            from ralphman.loop.progress_store import ProgressStore
        except ImportError:  # running with ralphman/ on sys.path (server)
            from loop.progress_store import ProgressStore
        try:
            directory = os.path.join(_default_data_dir(),
                                     "review-progress")
            os.makedirs(directory, exist_ok=True)
            return ProgressStore(
                os.path.join(directory, "%s.db" % feature_id))
        except Exception:  # noqa: BLE001 - a broken record must not
            # fail the pipeline: the run proceeds without a progress
            # record (the agents simply see no progress section).
            return None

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
            publish_pipeline("proposal_materialized", feature_id, {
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
            "Read the review steps' findings from the progress record "
            "(the ## Progress record section of your instructions; use "
            "progress_update mode 'read' to fetch the full record when "
            "it was truncated) and decide which concrete follow-up "
            "goals the feature needs. Call propose_goal once per "
            "follow-up goal; call it zero times when the round is "
            "clean.",
        ]
        return "\n".join(lines)
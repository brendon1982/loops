#!/usr/bin/env python3
"""The subagent worker: runs subagent briefs off the durable queue.

The consumer side of the handoff. A producer (the ``subagent`` tool,
when the sibling goal wires it) creates the run record, publishes a
``subagent.job`` row on the dedicated topic, and returns; this module's
daemon thread reads that topic and executes the brief through
:func:`ralphman.subagent.runner.run_subagent`.

Design (settled per the goal)
-----------------------------

* **Dedicated consumer thread** — the subagent worker shares NO queue
  with the board goal loops or the chat classifier (own cursor,
  ``subagent-worker``): a long brief must never block those consumers,
  and a wedged run must never stall the chat pipeline.
* **Sequential execution within the worker.** One thread executes the
  queue one job at a time; per-chat concurrency is deliberately not
  built here (the worker holds no per-chat state, so a future
  fan-out over ``_execute_job`` needs no rework). The job's workspace
  resolution (stored scope, legacy fallback chain) lives in
  :mod:`ralphman.subagent.job_context`; the worker delegates.
* **Idempotency: the run status, not the queue.** A job whose run is
  no longer ``running`` (replayed row, or a concurrent duplicate) is
  acked ``ignored`` — the run record is the state, so replaying a
  finished job is a cheap no-op, never a second execution.
* **Restart recovery at startup.** ``_on_starting`` scans for runs
  left ``running`` (the crash signal) and resumes each from its
  transcript (:mod:`ralphman.subagent.recovery`); a vanished
  run/chat never wedges the pass.
* **Ack contract** — :mod:`ralphman.consumers`: ``handled`` /
  ``ignored`` advance the cursor; ``failed`` does not — a row that
  raises repeatedly is dead-lettered past the bound, so a failed job
  never wedges the worker. The runner itself does not raise for run
  failures (it persists a ``failed`` status), so a raising job is a
  crash-level anomaly and retry-then-dead-letter is the right shape.
* **Sustained-read-failure escalation** — consecutive failed queue
  reads (a read failing for a sustained stretch is invisible to the
  per-pass heartbeat otherwise) trip one loud escalation past
  :data:`SUSTAINED_FAILURE_PASSES`: an error-level record (count, last
  error, read-only peek of the unread job rows — "N runs never
  started") plus ``sustained_failure`` health fields; the first
  successful read resets the episode. Retry policy and ``MAX_FAILURES``
  are untouched. What the dead-letter path ADDS: the abandoned run is
  driven to terminal ``failed`` (an explicit give-up reason) and the
  delivery hook fires, so the parent chat gets an explicit failure
  result instead of waiting on a run that will never execute.
"""

from __future__ import annotations

import logging
import threading

from ralphman import events_log
from ralphman.chats import ChatNotFoundError
from ralphman.events_log.contract import ContractError, decode_subagent_job
from ralphman.consumers import FAILED, HANDLED, IGNORED, consume_rows
from ralphman.consumers.health import consumer_health_data
from ralphman.threaded_service import ThreadedService

from .cancellation import SubagentCancellation
from .job_context import JobContextResolver
from .recovery import resume_subagent_run

#: The durable-queue consumer name for this thread.
CONSUMER_NAME = "subagent-worker"

logger = logging.getLogger("ralphman.subagent-worker")

#: How long the worker thread sleeps between queue polls (seconds).
POLL_INTERVAL = 0.25

#: Sustained-read-failure escalation threshold: consecutive failed
#: passes (the queue read itself raising) that trip the loud
#: error-level escalation, the ``sustained_failure`` health flag, and
#: the pending-rows peek. A single tunable constant — the per-pass
#: heartbeat machinery carries no elapsed-time state, so the count is
#: the natural unit; one pass is one poll-interval apart.
SUSTAINED_FAILURE_PASSES = 10


class _CompositeCancelEvent(threading.Event):
    """Read-through OR of a per-run event and the shared fallback.

    ``is_set``/``isSet`` consult BOTH wrapped events (either set means
    cancelled); the inherited ``set``/``clear``/``wait`` operate on
    the internal flag the runner never touches (the runner only
    observes; the registry and the worker set the WRAPPED events).
    """

    def __init__(self, run_event: threading.Event,
                 fallback_event: threading.Event):
        super().__init__()
        self._sources = (run_event, fallback_event)

    def is_set(self) -> bool:
        return any(source.is_set() for source in self._sources)

    isSet = is_set  # the Event API's legacy alias, same semantics


class SubagentWorker(ThreadedService):
    """Consumes ``subagent.job`` events and runs the briefs sequentially.

    ``store`` is the :class:`chats.ChatStore` (run records +
    transcripts); ``event_log`` the durable :class:`events_log.EventLog`
    the thread reads; ``run_fn`` the injectable execution seam for
    tests (defaults to :mod:`ralphman.subagent.runner`).

    Cancellation is PER RUN (:mod:`ralphman.subagent.cancellation`):
    ``cancel_event_factory`` maps a run id to that run's event (the
    production registry hands out one event per run, so cancelling one
    run never ends a later queued job); ``cancel_event`` is the shared
    fallback event — the runner observes a composite of both (a read-
    through :class:`threading.Event`), so a whole-worker cancel still
    reaches every run. ``on_run_finished`` (run_id) fires after every
    job ends (terminal status OR raise), AND once more when the
    dead-lettering pass gives the job up explicitly (driving the run
    to ``failed`` first) — the parked-batch delivery hook
    (batch-scoped; :mod:`ralphman.subagent.parking`). The delivery
    check skips a still-``running`` run, so the mid-retry fires are
    cheap no-ops and the give-up fire is the one that delivers.
    """

    def __init__(self, store, event_log=None, run_fn=None,
                 settings=None, poll_interval: float = POLL_INTERVAL,
                 cancel_event: threading.Event | None = None,
                 cancel_event_factory=None, on_run_finished=None,
                 health_bus=None):
        super().__init__(name="ralphman-subagent-worker",
                         poll_interval=poll_interval,
                         abandon_log="subagent worker",
                         health_bus=health_bus)
        self.store = store
        self.event_log = event_log
        self._run_fn = run_fn
        self._settings = settings
        # The job-context family (workspace + settings resolution) lives
        # in its own module; the worker keeps delegating method names.
        self._context = JobContextResolver(store, settings=settings)
        self._cancel_event = cancel_event or threading.Event()
        self._cancel_event_factory = cancel_event_factory
        self._on_run_finished = on_run_finished
        self._last_run_id: str | None = None
        self._last_processed_seq: int | None = None
        self._last_pass_acked = 0
        # Sustained-read-failure episode state (the consumer thread is
        # the only writer; ``_health_data`` reads on the same thread):
        # consecutive failed passes, the last error detail, whether the
        # episode has escalated already, and the pending-row count
        # peeked at escalation time (the health payload reuses it, so
        # the peek happens once per episode, not per heartbeat).
        self._failed_passes = 0
        self._last_read_error: str | None = None
        self._escalated = False
        self._pending_rows_at_escalation: int | None = None

    # -- the hook path: consume the durable queue ----------------------------

    def _work_once(self) -> None:
        """The thread body: poll the durable queue, run jobs."""
        self.consume_once()

    def consume_once(self) -> int:
        """Read the durable queue and run every subagent job.

        Returns the number of rows acked. Jobs execute SEQUENTIALLY
        within the pass (the sequential-execution decision, module
        docstring); the cursor advances per row under the ack contract.
        """
        log = self._log()
        try:
            rows = log.read_events(CONSUMER_NAME,
                                   channel=events_log.SUBAGENT_JOB_TOPIC)
        except Exception as exc:
            self._note_failed_read(exc)
            raise
        self._reset_failure_episode()
        if not rows:
            self._last_pass_acked = 0
            return 0
        acked = consume_rows(log, CONSUMER_NAME, rows, self._handle_event,
                             on_dead_letter=self._on_row_dead_lettered)
        self._last_pass_acked = acked
        return acked

    def _note_failed_read(self, exc: BaseException) -> None:
        """Track a failed queue read; escalate once past the bound.

        The base loop re-raises (the pass-level swallow-and-retry and
        the degraded heartbeat are unchanged — this hook only adds the
        episode bookkeeping). Once ``SUSTAINED_FAILURE_PASSES`` failed
        passes have run in a row, ONE error-level record ties the lane
        down to the work behind it (the unread-rows peek, read-only);
        a recovering pass resets the episode so the next failure
        escalates again on its own bound.
        """
        self._failed_passes += 1
        self._last_read_error = "%s: %s" % (type(exc).__name__, exc)
        if self._failed_passes < SUSTAINED_FAILURE_PASSES or self._escalated:
            return
        self._escalated = True
        pending = self._peek_pending_jobs()
        self._pending_rows_at_escalation = pending
        logger.error(
            "subagent lane: sustained read failure — %d consecutive "
            "failed passes, last error: %s; %s unread subagent job "
            "row(s) pending on the channel (runs behind this failure "
            "never started)",
            self._failed_passes, self._last_read_error, pending)

    def _reset_failure_episode(self) -> None:
        """Clear the failure episode after a successful queue read."""
        self._failed_passes = 0
        self._last_read_error = None
        self._escalated = False
        self._pending_rows_at_escalation = None

    def _peek_pending_jobs(self) -> int | None:
        """Read-only count of unread subagent job rows (never consumed).

        The escalation's "N runs never started" tie: rows on the topic
        after the cursor. Best-effort like the rest of the health
        surface — a failed peek reports ``None`` (logged), never fails
        the pass.
        """
        try:
            log = self._log()
            cursor = log.get_cursor(CONSUMER_NAME)
            return len(log.read_events(
                CONSUMER_NAME, after_seq=cursor,
                channel=events_log.SUBAGENT_JOB_TOPIC))
        except Exception:  # noqa: BLE001 - informational peek only
            logger.debug("subagent worker: pending-job peek failed",
                         exc_info=True)
            return None

    def _handle_event(self, row: dict) -> str:
        """Run one ``subagent.job`` event; return the outcome.

        ``ignored``: the row violates the message contract (a malformed
        job is never this worker's work), or the run is no longer
        ``running`` (a replay of a finished job — the run record is the
        idempotency guard). ``handled``: the job ran (the runner
        persists every terminal outcome). ``failed``: the job raised —
        the loop retries the row, dead-lettering past the bound, so a
        failed job never wedges the worker. The dead-lettering pass
        gives the job up explicitly (:meth:`_maybe_give_up_run`), so
        the run ends terminal and the parent chat is told.
        """
        outcome = HANDLED
        try:
            run_id = decode_subagent_job(row)
        except ContractError:
            return IGNORED
        try:
            run = self.store.get_subagent_run(run_id)
        except KeyError:
            logger.debug("subagent worker: run %s no longer exists; "
                         "job acked", run_id)
            return HANDLED
        except ChatNotFoundError:
            # The chat record vanished: the transcript is unreachable,
            # terminal, nothing to retry.
            logger.debug("subagent worker: chat for run %s no longer "
                         "exists; job acked", run_id)
            return HANDLED
        if run["status"] != "running":
            logger.debug("subagent worker: run %s is %s; replay acked",
                         run_id, run["status"])
            return IGNORED
        try:
            self._execute_job(run)
        except Exception:  # noqa: BLE001 — the thread must stay alive
            logger.error("subagent worker: run %s raised", run_id,
                         exc_info=True)
            outcome = FAILED
        finally:
            self._fire_run_finished(run_id)
        self._last_run_id = run_id
        self._last_processed_seq = row.get("seq")
        return outcome

    def _on_row_dead_lettered(self, consumer: str, row: dict,
                              attempts: int) -> None:
        """The loop's dead-letter hook: give the abandoned job up.

        The consumer loop retries a raising row up to
        ``consumers.MAX_FAILURES`` and then dead-letters it; this hook
        (registered on every pass, :meth:`consume_once`) is the loop's
        notification that the bound is spent. Without it the run would
        stay ``running`` forever and the parent's parked turn would
        wait on a job that will never execute; instead the run is
        driven to terminal ``failed`` with the give-up reason and the
        delivery hook fires, so the parent chat receives an explicit
        failure result. A malformed row (contract violation) is never
        this lane's work. Best-effort: the loop swallows this hook's
        failures, but a raising hook would spam — keep it quiet.
        """
        try:
            run_id = decode_subagent_job(row)
        except ContractError:
            return  # never decoded as this lane's work
        logger.error("subagent worker: run %s (seq %s) dead-lettered "
                     "after %d failed attempts; giving the job up",
                     run_id, row.get("seq"), attempts)
        self._give_up_run(run_id, attempts)

    def _give_up_run(self, run_id: str, attempts: int) -> None:
        """Drive an abandoned run to terminal ``failed`` and deliver.

        A vanished run (a delete between attempts) is a quiet no-op —
        there is nothing to deliver to. A run the store already drove
        terminal (a partial execution that raised after persisting a
        terminal status) keeps its own status: no re-write, no second
        fire (the raising pass's own fire already covered the run —
        one fire per pass, the give-up adds none). After the
        terminal write the record is re-read and the hook fires, so
        the delivery (and the digest it renders) carries the failure
        reason rather than the pre-write row.
        """
        try:
            run = self.store.get_subagent_run(run_id)
        except (KeyError, ChatNotFoundError):
            logger.debug("subagent worker: run %s gone before give-up; "
                         "nothing to deliver", run_id)
            return
        if run.get("status") != "running":
            return  # already terminal: the raising pass's own fire
            # already covered the run; no second write, no second fire
        error = ("subagent job never completed: the worker gave up "
                 "after %d failed attempt(s)" % attempts)
        try:
            self.store.finish_subagent_run(run_id, "failed", error=error)
            run = self.store.get_subagent_run(run_id)
        except Exception:  # noqa: BLE001 — a dead-lettered row must
            # never wedge the worker: the give-up write degrades to a
            # loud log with the run id; the ack stands.
            logger.error("subagent worker: give-up write for run %s "
                         "failed", run_id, exc_info=True)
            return
        self._fire_run_finished(run_id)

    def _fire_run_finished(self, run_id: str) -> None:
        """Post-run hook: delivery callback + cancellation unregister.

        Fires after every job attempt (raising or not) and once more
        when an abandoned run is given up explicitly
        (:meth:`_give_up_run`, after its terminal ``failed`` write).
        The run id goes to ``on_run_finished`` — the callback decides whether the run's
        parked batch is settled and may deliver (batch-scoped settle
        check; :mod:`ralphman.subagent.parking`). A delivery-callback
        failure never fails the job.
        """
        if self._on_run_finished is not None:
            try:
                self._on_run_finished(run_id)
            except Exception:  # noqa: BLE001 — hook failure is not a job
                logger.error("subagent worker: on_run_finished hook "
                             "raised for run %s", run_id, exc_info=True)
        if self._cancel_event_factory is not None:
            self._cancel_event_factory.unregister(run_id)

    def _execute_job(self, run: dict) -> None:
        """Resolve the run's context and run the brief (the seam).

        Workspace resolution: the RUN's stored ``workspace`` when set —
        a stored path that no longer exists FAILS the run with a
        diagnostic (never a silent re-scope; ``_stored_workspace_or_fail``).
        Only legacy rows (no stored value) walk the chat-scope/
        ``paths.ROOT_DIR`` chain (``_resolve_workspace``). A ``None``
        workspace is NOT acceptable: the file tools do
        ``workspace / path`` and ``run_command`` spawns with
        ``cwd=str(None)``.
        """
        if self._run_fn is not None:
            self._run_fn(run)
            return
        from .runner import run_subagent

        stored = run.get("workspace")
        if stored:
            workspace = self._stored_workspace_or_fail(run, stored)
            if workspace is None:
                return
        else:
            chat = self.store.get_chat(run["chat_id"])
            workspace = self._resolve_workspace(chat)
        run_subagent(self.store, run["id"],
                     workspace=str(workspace) if workspace is not None else None,
                     settings=self._resolve_settings(),
                     cancel_event=self._run_cancel_event(run["id"]))

    # -- context resolution (the job-context family lives in job_context) -----

    def _stored_workspace_or_fail(self, run: dict, stored: str):
        """Delegates to :meth:`job_context.JobContextResolver
        .stored_workspace_or_fail` (the resolution family was extracted
        with the worker monolith; the body and contract are unchanged).
        """
        return self._context.stored_workspace_or_fail(run, stored)

    def _resolve_settings(self):
        """Delegates to :meth:`job_context.JobContextResolver
        .resolve_settings` (the extraction kept the body verbatim).
        """
        return self._context.resolve_settings()

    def _resolve_workspace(self, chat: dict):
        """Delegates to :meth:`job_context.JobContextResolver
        .resolve_workspace` (the extraction kept the body verbatim).
        """
        return self._context.resolve_workspace(chat)

    def _run_cancel_event(self, run_id: str) -> threading.Event:
        """The run's cancel event: per-run OR-ed with the shared
        fallback (a set fallback is a whole-worker cancel). The
        runner only OBSERVES the event (``cancelled()`` is
        ``is_set()``); the composite is per-run garbage once it ends.
        """
        run_event = (self._cancel_event_factory.register(run_id)
                     if self._cancel_event_factory is not None
                     else self._cancel_event)
        if run_event is self._cancel_event:
            return run_event
        return _CompositeCancelEvent(run_event, self._cancel_event)

    # -- shutdown -------------------------------------------------------------

    def _on_stopped(self) -> None:
        """Signal the shared fallback event so an in-flight run ends.

        ``stop()`` joins with a bounded drain, but the loop only checks
        the stop event BETWEEN passes — a long brief would block the
        drain. Setting the shared fallback event reaches the runner's
        composite cancel event (observed at loop and tool boundaries,
        killing in-flight ``run_command`` subprocess trees), so
        stopping the worker ends the in-flight run instead of waiting
        it out. The fallback stays set for this instance; a fresh
        worker is built per store.
        """
        self._cancel_event.set()

    # -- restart recovery ----------------------------------------------------

    def _on_starting(self) -> None:
        """Resume every run left ``running`` by a previous process.

        The transcript is the state (:mod:`ralphman.subagent.recovery`
        repairs dangling announced calls and re-runs the runner). The
        whole scan is best-effort — a recovery failure is logged and
        the worker still starts (the queue path can still run new
        jobs).
        """
        try:
            runs = self.store.list_running_subagent_runs()
        except Exception:  # noqa: BLE001 — recovery is best-effort
            logger.error("subagent worker: recovery scan failed",
                         exc_info=True)
            return
        for run in runs:
            try:
                resume_subagent_run(
                    self.store, run["id"],
                    workspace=self._recovery_workspace(run),
                    settings=self._resolve_settings(),
                    cancel_event=self._run_cancel_event(run["id"]))
            except Exception:  # noqa: BLE001 — one bad run, not the pass
                logger.error("subagent worker: recovery of run %s failed",
                             run["id"], exc_info=True)

    def _recovery_workspace(self, run: dict):
        """Delegates to :meth:`job_context.JobContextResolver
        .recovery_workspace` (the extraction kept the body verbatim).
        """
        return self._context.recovery_workspace(run)

    # -- health ---------------------------------------------------------------

    def _health_data(self) -> dict:
        """The heartbeat payload: cursor position, lag, last job, plus
        the sustained-read-failure episode state (only when a failure
        episode is in flight — a clean lane carries none of these keys,
        so the common payload is unchanged).
        """
        data = consumer_health_data(
            self, CONSUMER_NAME, "subagent worker",
            "last_run_id", "_last_run_id", "jobs_acked")
        if self._failed_passes > 0:
            data["sustained_failure"] = self._escalated
            data["consecutive_failed_passes"] = self._failed_passes
            data["last_read_error"] = self._last_read_error
            data["pending_job_rows"] = self._pending_rows_at_escalation
        return data

    def _log(self):
        return self.event_log or events_log.get_default_log()

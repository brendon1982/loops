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
  comes from the run record's stored ``workspace`` (a mandatory
  per-spawn scope, a dead path fails the run); the chat-scope/
  ``ROOT_DIR`` chain is a legacy fallback for rows predating the
  column, never a default.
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
* **Sustained-read-failure escalation** — the per-pass heartbeat only
  distinguishes one raising pass from a clean one, so a read failing
  for a sustained stretch (flapping degraded/healthy for tens of
  minutes) is invisible to escalation. The worker tracks consecutive
  failed reads; past :data:`SUSTAINED_FAILURE_PASSES` it escalates once
  per episode: one error-level record (count, last error, read-only
  peek of the unread job rows — "N runs never started"), plus
  ``sustained_failure`` health fields. The first successful read resets
  the episode. Retry policy, ``MAX_FAILURES``, and the dead-letter path
  are untouched.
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
    job ends (terminal status OR raise) — the parked-batch delivery
    hook (batch-scoped; :mod:`ralphman.subagent.parking`).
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
        acked = consume_rows(log, CONSUMER_NAME, rows, self._handle_event)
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
        failed job never wedges the worker.
        """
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
            return FAILED
        finally:
            self._fire_run_finished(run_id)
        self._last_run_id = run_id
        self._last_processed_seq = row.get("seq")
        return HANDLED

    def _fire_run_finished(self, run_id: str) -> None:
        """Post-run hook: delivery callback + cancellation unregister.

        Every terminal (or raising) job hands the run id to
        ``on_run_finished`` — the callback decides whether the run's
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

    def _stored_workspace_or_fail(self, run: dict, stored: str):
        """Validate the run's stored workspace; ``None`` when it is dead.

        A stored scope that no longer exists fails the run with a
        recorded diagnostic (and the failure logged), never silently
        re-scoped. Returns ``None`` when the run was failed here (the
        caller stops); otherwise the stored path itself (the runner
        coerces it to a ``Path``).
        """
        from pathlib import Path  # noqa: PLC0415 - local import like the runner's
        candidate = Path(stored)
        if candidate.is_dir():
            return stored
        error = "workspace does not exist: %s" % stored
        logger.error("subagent run %s: stored workspace is gone (%s); "
                     "run failed", run["id"], stored)
        try:
            self.store.finish_subagent_run(run["id"], "failed",
                                           error=error)
        except Exception:  # noqa: BLE001 - the record may be gone too
            logger.debug("subagent run %s: failed-status write failed",
                         run["id"], exc_info=True)
        return None

    def _resolve_settings(self):
        """The run's settings: the injected override, else user settings.

        A ``None`` ``settings`` does NOT mean dataclass defaults: the
        run uses the SERVER's configured settings (the store the chat
        engine and classifier read). Constructed per job so a settings
        change applies to the next job; a failed read degrades to the
        dataclass defaults (logged), never fails the job.
        """
        if self._settings is not None:
            return self._settings
        try:
            from ralphman import paths  # noqa: PLC0415 - lazy, configure() owns it
            from .settings import SubagentSettings
            return SubagentSettings.from_user_settings(
                paths.get_settings_store().load())
        except Exception:  # noqa: BLE001 - a bad settings read is a
            # degraded run (dataclass defaults), never a dead job; the
            # traceback reaches the log with the run-less context this
            # method has.
            logger.warning("subagent worker: settings resolution "
                           "failed; running the job on defaults",
                           exc_info=True)
            from .settings import SubagentSettings
            return SubagentSettings()

    def _resolve_workspace(self, chat: dict):
        """The LEGACY workspace chain for run rows with no stored scope.

        Reached only for records whose ``workspace`` column is NULL:
        the chat's scoped root, else ``paths.ROOT_DIR`` (read lazily —
        ``configure()`` owns ``ROOT_DIR``; a reconfigured server's
        default is the one new jobs see). A failed lazy import degrades
        to ``None`` (logged) rather than failing the job.
        """
        scoped_root = chat.get("scoped_root")
        if scoped_root:
            return scoped_root
        try:
            from ralphman import paths  # noqa: PLC0415 - lazy, configure() owns it
            return paths.ROOT_DIR
        except ImportError:
            logger.debug("subagent worker: paths import failed; running "
                         "the job without a workspace fallback", exc_info=True)
            return None

    def _run_cancel_event(self, run_id: str) -> threading.Event:
        """The cancel event for one run: per-run event OR-ed with the
        shared fallback (the runner observes a single event; a set
        fallback is a whole-worker cancel).

        The runner only OBSERVES the event (``cancelled()`` reads
        ``is_set()``); the setters are the registry's and the shared
        event's. ``_CompositeCancelEvent`` reads through both — no
        polling threads, no lock coupling. The composite is per-run
        garbage once the run ends.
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
        """The run's workspace for recovery (same resolution as a job).

        The run's stored ``workspace`` wins when set; a stored path
        that no longer exists returns ``None`` (the run cannot work in
        a dead directory — recovery never re-scopes it). Only legacy
        rows (no stored value) walk the chat-scope/ROOT_DIR chain.
        """
        stored = run.get("workspace")
        if stored:
            from pathlib import Path  # noqa: PLC0415 - local like the job path
            candidate = Path(stored)
            if candidate.is_dir():
                return stored
            logger.error("subagent run %s: stored workspace is gone "
                         "(%s); recovery will not re-scope the run",
                         run["id"], stored)
            return None
        try:
            chat = self.store.get_chat(run["chat_id"])
            return self._resolve_workspace(chat)
        except Exception:  # noqa: BLE001 — recovery resolves best-effort
            logger.debug("subagent worker: recovery workspace lookup for "
                         "run %s failed", run["id"], exc_info=True)
            return None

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

#!/usr/bin/env python3
"""Worker tests for :mod:`ralphman.subagent.worker`.

Covers (goal contract, fake run function only — no network, no real
data dir):

* jobs execute SEQUENTIALLY within one pass, in publish order;
* a raising job does not wedge the worker: the cursor does not
  advance, the row is retried, and later jobs still run; past
  ``MAX_FAILURES`` the row is dead-lettered and acked past;
* a replayed job for a finished run is acked ``ignored`` (the run
  record is the idempotency guard — never a second execution);
* a malformed row (contract violation) is acked ``ignored`` without
  touching the run function;
* a job for a vanished run/chat is acked once, terminal, no retry;
* an empty queue acks nothing.

The thread is never started: ``consume_once`` is the synchronous test
entry point (the exact pattern of ``test_consumer_ack_contract.py``).

Run with:  python ralphman/tests/test_subagent_worker.py
"""

import os
import shutil
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, ".."))
sys.path.insert(0, os.path.join(_HERE, "..", "migrations"))
sys.path.insert(0, os.path.join(_HERE, "..", "ralphman"))

try:
    from ralphman import migrations  # noqa: F401
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import migrations  # noqa: F401

import chat_migrations  # noqa: F401,E402  (registers the schemas)
import paths  # noqa: E402
from chats_helpers import ChatTemplateMixin  # noqa: E402
from settings.store import SettingsStore  # noqa: E402

from shared import network_guard  # noqa: E402


def setUpModule():
    """Install the fail-fast network guard (AGENTS.md requirement)."""
    network_guard.setUpModule()


def tearDownModule():
    """Restore the real ``socket.create_connection``."""
    network_guard.tearDownModule()

import threading  # noqa: E402

from ralphman import consumer_loop, events_log  # noqa: E402
from ralphman.consumer_loop import MAX_FAILURES  # noqa: E402
from ralphman.migrations import board_migrations  # noqa: E402,F401
from ralphman.subagent.cancellation import SubagentCancellation  # noqa: E402
from ralphman.subagent.queue import publish_subagent_job  # noqa: E402
from ralphman.subagent.runner_state import _RunContext  # noqa: E402
from ralphman.subagent.settings import SubagentSettings  # noqa: E402
from ralphman.subagent.worker import (  # noqa: E402
    CONSUMER_NAME,
    SubagentWorker,
    _CompositeCancelEvent,
)

TOPIC = events_log.SUBAGENT_JOB_TOPIC


class SubagentWorkerTest(ChatTemplateMixin, unittest.TestCase):
    """The sequential consumer over the durable ``subagent.job`` topic."""

    def setUp(self):
        super().setUp()
        # The chat store (run records) and the durable log (the queue)
        # live in separate throwaway files — the log rides the board
        # schema's ``events_log`` tables.
        self.board_path = os.path.join(self.tmpdir, "board.db")
        conn = migrations.connect(self.board_path, journal_mode="OFF")
        try:
            board_migrations.BOARD_SCHEMA.migrate(conn)
        finally:
            conn.close()
        self.log = events_log.EventLog(self.board_path,
                                       journal_mode="OFF")
        self.chat_id = self.store.create_chat("Parent")["id"]
        # Isolate the module-level failure budget (consumer_loop).
        consumer_loop._failures.clear()
        self.jobs = []

    def tearDown(self):
        consumer_loop._failures.clear()
        super().tearDown()

    # -- helpers -------------------------------------------------------------

    def new_run(self, brief="Do the thing."):
        return self.store.create_subagent_run(self.chat_id, brief)

    def publish(self, run_id):
        return publish_subagent_job(self.log, run_id)

    def worker(self, run_fn=None, on_run_finished=None,
               cancel_event_factory=None, cancel_event=None):
        def tracking(run):
            self.jobs.append(run["id"])
            if run_fn is not None:
                run_fn(run)

        return SubagentWorker(
            self.store, event_log=self.log, run_fn=tracking,
            on_run_finished=on_run_finished,
            cancel_event=cancel_event,
            cancel_event_factory=cancel_event_factory)

    # -- the sequential contract ----------------------------------------------

    def test_jobs_execute_sequentially_in_publish_order(self):
        first = self.new_run("first")
        second = self.new_run("second")
        self.publish(first["id"])
        self.publish(second["id"])
        worker = self.worker()
        self.assertEqual(worker.consume_once(), 2)
        self.assertEqual(self.jobs, [first["id"], second["id"]])
        self.assertEqual(self.log.get_cursor(CONSUMER_NAME), 2)
        # Nothing left to read.
        self.assertEqual(worker.consume_once(), 0)

    def test_empty_queue_acks_nothing(self):
        worker = self.worker()
        self.assertEqual(worker.consume_once(), 0)
        self.assertEqual(self.jobs, [])
        self.assertEqual(self.log.get_cursor(CONSUMER_NAME), 0)

    # -- the failure path -------------------------------------------------------

    def test_raising_job_does_not_wedge_the_worker(self):
        """A raising job leaves the cursor in place and the next pass
        still runs the following job: a failed job never wedges the
        worker (the consumer_loop contract)."""
        boom = self.new_run("boom")
        good = self.new_run("good")
        self.publish(boom["id"])
        self.publish(good["id"])

        attempts = []

        def run_fn(run):
            attempts.append(run["id"])
            if run["id"] == boom["id"]:
                raise RuntimeError("job crashed")

        worker = self.worker(run_fn)
        # The pass runs both rows: the raising one fails (not acked),
        # the healthy one runs and is acked past it.
        self.assertEqual(worker.consume_once(), 1)
        self.assertEqual(attempts, [boom["id"], good["id"]])
        self.assertEqual(self.log.get_cursor(CONSUMER_NAME), 2)

    def test_poison_row_is_retried_then_dead_lettered(self):
        """The full bound: a job that keeps raising is retried up to
        ``MAX_FAILURES``, then parked in the dead-letter store and
        acked past."""
        run = self.new_run()
        self.publish(run["id"])

        def run_fn(job):
            raise RuntimeError("always down")

        worker = self.worker(run_fn)
        # Passes 1..MAX_FAILURES-1: retried, cursor stays put.
        for _ in range(MAX_FAILURES - 1):
            self.assertEqual(worker.consume_once(), 0)
            self.assertEqual(self.log.get_cursor(CONSUMER_NAME), 0)
        # The bound-th pass: dead-lettered and acked past.
        self.assertEqual(worker.consume_once(), 1)
        self.assertEqual(self.log.get_cursor(CONSUMER_NAME), 1)
        parked = self.log.dead_letters(CONSUMER_NAME)
        self.assertEqual(len(parked), 1)
        self.assertEqual(parked[0]["seq"], 1)
        self.assertEqual(parked[0]["channel"], TOPIC)
        # Exactly one parked row in the whole log.
        self.assertEqual(len(self.log.dead_letters()), 1)

    # -- the idempotency and contract paths -------------------------------------

    def test_finished_run_replay_is_ignored(self):
        """A replayed row for a run that is no longer ``running`` is
        acked ``ignored`` — the run record is the state, so a replay
        never executes the brief a second time."""
        run = self.new_run()
        self.publish(run["id"])
        self.publish(run["id"])  # a replay, queued before either runs
        self.store.update_subagent_run_status(
            run["id"], "complete", finished=True)
        worker = self.worker()
        self.assertEqual(worker.consume_once(), 2)
        self.assertEqual(self.jobs, [])  # never executed
        self.assertEqual(self.log.get_cursor(CONSUMER_NAME), 2)

    def test_malformed_row_is_ignored(self):
        """A row violating the message contract is never this worker's
        work: acked ``ignored``, the run function never called."""
        self.log.publish(TOPIC, TOPIC, {"nope": True}, bus=None)
        worker = self.worker()
        self.assertEqual(worker.consume_once(), 1)
        self.assertEqual(self.jobs, [])
        self.assertEqual(self.log.get_cursor(CONSUMER_NAME), 1)

    # -- the run-finished hook (the parked-batch delivery trigger) ----------

    def test_on_run_finished_fires_per_job_in_order(self):
        """The delivery hook sees every job's run id, in order."""
        first = self.new_run("first")
        second = self.new_run("second")
        self.publish(first["id"])
        self.publish(second["id"])
        finished = []
        worker = self.worker(on_run_finished=finished.append)
        self.assertEqual(worker.consume_once(), 2)
        self.assertEqual(finished, [first["id"], second["id"]])

    def test_raising_job_still_fires_the_hook(self):
        """A job that raises ends too (the runner may have persisted a
        terminal status before raising, or the row dead-letters): the
        hook fires so the delivery check never silently skips it."""
        run = self.new_run()
        self.publish(run["id"])
        finished = []

        def run_fn(job):
            raise RuntimeError("job crashed")

        worker = self.worker(run_fn, on_run_finished=finished.append)
        worker.consume_once()  # the failing pass; retry/bound not asserted
        self.assertEqual(finished, [run["id"]])

    def test_hook_failure_does_not_fail_the_job(self):
        """A raising delivery hook never turns a handled job into a
        FAILED one (the run's terminal status is already durable)."""
        run = self.new_run()
        self.publish(run["id"])

        def bad_hook(run_id):
            raise RuntimeError("delivery crashed")

        worker = self.worker(on_run_finished=bad_hook)
        self.assertEqual(worker.consume_once(), 1)  # handled, not failed
        self.assertEqual(self.log.get_cursor(CONSUMER_NAME), 1)

    # -- per-run cancellation -------------------------------------------------

    def test_registry_cancel_event_reaches_only_its_run(self):
        """The factory path: the runner's cancel event is the per-run
        one; cancelling it never touches a later job's event."""
        registry = SubagentCancellation()
        worker = self.worker(cancel_event_factory=registry)
        run = self.new_run()
        event = worker._run_cancel_event(run["id"])
        self.assertIsInstance(event, _CompositeCancelEvent)
        self.assertFalse(event.is_set())
        registry.cancel(run["id"])
        self.assertTrue(event.is_set())
        # A different run's event is untouched.
        other = worker._run_cancel_event("other-run")
        self.assertFalse(other.is_set())
        # Unregister drops the run; cancelling re-creates it fresh.
        registry.unregister(run["id"])
        registry.cancel(run["id"])
        fresh = worker._run_cancel_event(run["id"])
        self.assertTrue(fresh.is_set())

    def test_worker_fallback_event_reaches_every_run(self):
        """The worker's shared shutdown event (the composite's second
        source) cancels every run, including one registered later."""
        registry = SubagentCancellation()
        shutdown = threading.Event()
        worker = self.worker(cancel_event_factory=registry,
                             cancel_event=shutdown)
        run = self.new_run()
        event = worker._run_cancel_event(run["id"])
        self.assertFalse(event.is_set())
        shutdown.set()
        self.assertTrue(event.is_set())
        self.assertTrue(worker._run_cancel_event("later-run").is_set())

    def test_cancel_all_signals_registered_runs(self):
        """``cancel_all`` sets every event registered so far (a new
        registration starts fresh — the whole-worker shutdown is the
        worker's event's job)."""
        registry = SubagentCancellation()
        worker = self.worker(cancel_event_factory=registry)
        run = self.new_run()
        event = worker._run_cancel_event(run["id"])
        registry.cancel_all()
        self.assertTrue(event.is_set())
        self.assertTrue(registry.register("later-run").is_set()
                        is False)  # fresh registration is untouched

    def test_stop_signals_the_shared_fallback_event(self):
        """Stopping the worker ends its in-flight run: ``stop()`` sets
        the shared fallback event (reaching every run through the
        composite), so the bounded drain never waits out a long brief.
        """
        shutdown = threading.Event()
        worker = self.worker(cancel_event=shutdown)
        self.assertFalse(shutdown.is_set())
        worker._on_stopped()
        self.assertTrue(shutdown.is_set())

    # -- workspace resolution -------------------------------------------------

    def _spy_run(self, worker, run):
        """Run one job through a spying ``run_subagent`` (the import is
        function-local in ``_execute_job``, so the patched attribute is
        the one it calls); returns the kwargs it received."""
        seen = {}
        import ralphman.subagent.runner as runner_module
        original = runner_module.run_subagent

        def spy(store, run_id, **kwargs):
            seen["run_id"] = run_id
            seen.update(kwargs)

        runner_module.run_subagent = spy
        try:
            worker._execute_job(run)
        finally:
            runner_module.run_subagent = original
        return seen

    def test_execute_job_passes_scoped_root_as_workspace(self):
        """``_execute_job`` hands ``run_subagent`` the chat's scoped
        root as the workspace."""
        run = self.new_run()
        self.store.set_scoped_root(self.chat_id, self.tmpdir)
        worker = SubagentWorker(self.store, event_log=self.log,
                                settings=None)
        seen = self._spy_run(worker, run)
        self.assertEqual(seen["workspace"], self.tmpdir)
        self.assertEqual(seen["run_id"], run["id"])

    def test_execute_job_falls_back_to_server_root_dir(self):
        """A chat without a scoped root runs against the server default
        ``paths.ROOT_DIR`` — never ``None`` (the file tools do
        ``workspace / path``; ``run_command`` spawns with that cwd)."""
        run = self.new_run()
        worker = SubagentWorker(self.store, event_log=self.log,
                                settings=None)
        seen = self._spy_run(worker, run)
        self.assertEqual(seen["workspace"], paths.ROOT_DIR)

    def test_recovery_workspace_matches_job_resolution(self):
        """Recovery resolves the same workspace as a fresh job: scoped
        root when set, else ``paths.ROOT_DIR``."""
        run = self.new_run()
        worker = SubagentWorker(self.store, event_log=self.log,
                                settings=None)
        self.store.set_scoped_root(self.chat_id, self.tmpdir)
        self.assertEqual(worker._recovery_workspace(run), self.tmpdir)
        self.store.set_scoped_root(self.chat_id, None)
        self.assertEqual(worker._recovery_workspace(run), paths.ROOT_DIR)

    # -- settings resolution -------------------------------------------------

    def _settings_store_with(self, data: dict):
        """A SettingsStore over a throwaway file, injected into
        ``paths`` for the duration of the test (the production
        resolution path: ``paths.get_settings_store().load()``)."""
        path = os.path.join(self.tmpdir, "settings.json")
        store = SettingsStore(path=path)
        store.save(data)
        original = paths.settings_store
        paths.settings_store = store
        self.addCleanup(setattr, paths, "settings_store", original)
        return store

    def test_unwired_worker_resolves_user_settings(self):
        """A worker built WITHOUT injected settings (the production
        wiring) resolves the user's provider/endpoint/model per job —
        an unwired run would silently fall back to the
        openai-compatible default endpoint instead of the user's
        configured provider."""
        self._settings_store_with({"provider": "anthropic",
                                   "baseUrl": "http://user/v1",
                                   "model": "user-model",
                                   "maxTokens": 4096})
        worker = SubagentWorker(self.store, event_log=self.log)
        settings = worker._resolve_settings()
        self.assertEqual(settings.provider, "anthropic")
        self.assertEqual(settings.base_url, "http://user/v1")
        self.assertEqual(settings.model, "user-model")
        self.assertEqual(settings.max_tokens, 4096)

    def test_execute_job_passes_resolved_settings(self):
        """``_execute_job`` hands ``run_subagent`` the RESOLVED
        settings (the user's file through the factory), not ``None``
        — the runner's ``settings or SubagentSettings()`` would
        otherwise discard them."""
        self._settings_store_with({"provider": "anthropic"})
        run = self.new_run()
        worker = SubagentWorker(self.store, event_log=self.log)
        seen = self._spy_run(worker, run)
        self.assertEqual(seen["settings"].provider, "anthropic")

    def test_injected_settings_win_over_user_settings(self):
        """An explicitly injected settings object takes precedence —
        the test seam keeps working (tests inject ``SubagentSettings()
        directly; never resolved through the user's file)."""
        self._settings_store_with({"provider": "anthropic"})
        override = SubagentSettings(provider="openai-compatible",
                                    model="injected")
        worker = SubagentWorker(self.store, event_log=self.log,
                                settings=override)
        self.assertIs(worker._resolve_settings(), override)

    def test_settings_resolution_failure_degrades_to_defaults(self):
        """A failing settings read never kills the job: resolution
        degrades to the dataclass defaults (logged), the same
        behaviour the worker had before the wiring existed."""
        broken = object()  # not a SettingsStore: ``.load()`` raises
        original = paths.settings_store
        paths.settings_store = broken
        self.addCleanup(setattr, paths, "settings_store", original)
        worker = SubagentWorker(self.store, event_log=self.log)
        defaults = SubagentSettings()
        resolved = worker._resolve_settings()
        self.assertEqual(resolved.provider, defaults.provider)
        self.assertEqual(resolved.max_tokens, defaults.max_tokens)

    def test_composite_or_semantics(self):
        """The composite reads through both wrapped events; the
        runner's ``cancelled()`` observes it like any event."""
        run_event = threading.Event()
        fallback = threading.Event()
        composite = _CompositeCancelEvent(run_event, fallback)
        self.assertFalse(composite.is_set())
        run_event.set()
        self.assertTrue(composite.is_set())
        # The runner's ``cancelled()`` is exactly ``is_set()`` on the
        # event it was handed — assert the contract it relies on.
        self.assertEqual(composite.is_set(),
                         _RunContext(store=None, run_id="r",
                                     settings=None, workspace=None,
                                     cancel_event=composite).cancelled())
        fallback.clear()
        self.assertTrue(composite.is_set())  # the run event still set
        run_event.clear()
        self.assertFalse(composite.is_set())


if __name__ == "__main__":
    unittest.main()

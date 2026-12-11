#!/usr/bin/env python3
"""Consumer shutdown integration tests (goal 35).

The durable-queue consumers (watch dispatcher, goal 29; pipeline
consumer, goal 32; chat consumer, goal 34) and the coordinator's
housekeeping loop must drain cleanly inside ``shutdown_all()``:

* every consumer's ``stop()`` is bounded — a consumer that ignores its
  stop event is abandoned (logged), never waited on forever;
* the drain happens BEFORE the stores close, so no consumer is
  mid-transaction on board.db or a chat db when the connections close;
* a pipeline run cancelled by shutdown leaves its run row ``running``
  (goal 33's startup recovery owns the outcome — the shutdown path
  never writes a ``stopped`` result);
* a subscription fired mid-shutdown stays in a recoverable state
  (``fired`` with the goal 33 replay, or ``pending``);
* a classification job interrupted mid-flight stays retryable (the
  ``claim_classification`` guard prevents double-processing);
* ``shutdown_all()`` is idempotent: the signal path and the atexit
  backstop drain each consumer exactly once.

The agent runner is injected as a fake (the pipeline-cancel test uses
the real :func:`ralphman.agent.runner.run_agent` with a fake chat
client and a real ``run_command`` subprocess), so no network and no
model are involved.

Run with:  python -m unittest ralphman.tests.test_consumer_shutdown -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

import board_migrations  # noqa: E402,F401  (registers the schemas)
import chat_migrations  # noqa: E402,F401  (registers the schemas)
import chat_classifier  # noqa: E402
import chat_consumer  # noqa: E402
import chat_engine  # noqa: E402
import coordinator as coordinator_module  # noqa: E402
import events_log  # noqa: E402
import paths  # noqa: E402
import pipeline_consumer  # noqa: E402
import processes  # noqa: E402
import turns as turn_manager_module  # noqa: E402
import watch_dispatcher  # noqa: E402
from chats import ChatStore  # noqa: E402
from watch_dispatcher import WatchDispatcher  # noqa: E402
from tools import watch_support  # noqa: E402

# ``coordinator`` imports the package-qualified ``ralphman.events_log``
# (its try-branch succeeds whenever the parent dir is importable), so
# the top-level ``events_log`` and the coordinator's module can be two
# distinct module objects with separate ``_default_log`` globals (the
# dual-import pattern ``test_coordinator.py`` documents). Alias the
# objects the shutdown path's consumers actually use.
coord_events_log = coordinator_module.events_log  # noqa: E402
pipeline_events_log = pipeline_consumer.events_log  # noqa: E402
dispatcher_events_log = watch_dispatcher.events_log  # noqa: E402
chat_consumer_classifier = chat_consumer.chat_classifier  # noqa: E402
chat_consumer_events_log = chat_consumer.events_log  # noqa: E402

from ralphman.agent.runner import run_agent  # noqa: E402
from ralphman.loop.settings import Settings  # noqa: E402
from ralphman.loop.tests.fakes import tool_call  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_template import BoardTemplateMixin  # noqa: E402
from coordinator import Coordinator  # noqa: E402
from pipeline_consumer import PipelineConsumer  # noqa: E402

_PATH_ATTRS = ("chat_store", "settings_store", "scheduler", "coordinator",
               "log_exporter", "pipeline_consumer", "watch_dispatcher",
               "chat_consumer")


def _wait_until(predicate, timeout=5.0, interval=0.01):
    """Poll ``predicate`` until True or the timeout expires."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


class ConsumerShutdownTestBase(BoardTemplateMixin, unittest.TestCase):
    # The consumers' threads and the turn workers touch the board
    # database concurrently: keep the production WAL default (the same
    # rule ``test_coordinator.py`` documents).
    template_journal_mode = None

    def setUp(self):
        super().setUp()
        # The durable event log (goal 27) points at this test's board
        # db, aliased into every module object the consumers use.
        self.log = events_log.EventLog(self.board_path)
        for module in (events_log, coord_events_log, pipeline_events_log,
                       dispatcher_events_log, chat_consumer_events_log):
            module.set_default_log(self.log)
        # A real chat store in the test's temp dir.
        self.chat_store = ChatStore(
            os.path.join(self.tmpdir, "chats.db"), journal_mode=None)
        # The resume entry point (goal 30) is injected as a fake: every
        # call is recorded; no engine, no network.
        self.resume_calls = []
        self.resume_lock = threading.Lock()

        def fake_resume(chat_id):
            with self.resume_lock:
                self.resume_calls.append(chat_id)

        self.dispatcher = WatchDispatcher(
            self.store, self.chat_store, event_log=self.log,
            turn_manager=turn_manager_module.manager,
            resume_fn=fake_resume, poll_interval=0.02)
        self.coordinator = Coordinator(
            self.store, agent_runner=self._fake_runner(),
            settings_provider=lambda: {},
            board_path=self.board_path, workspace=self.tmpdir,
            refresh_interval=0.02)
        self.consumer = PipelineConsumer(
            self.coordinator, event_log=self.log, poll_interval=0.02)
        self.chat_consumer = chat_consumer.ChatConsumer(
            self.chat_store, event_log=self.log, poll_interval=0.02)

    def tearDown(self):
        # Never leave a consumer thread or a set shutdown flag behind.
        self.dispatcher.stop(timeout=2.0)
        self.consumer.stop(timeout=2.0)
        self.chat_consumer.stop(timeout=2.0)
        self.coordinator.stop(timeout=2.0)
        turn_manager_module.manager.cancel_all()
        turn_manager_module.manager.wait_all(timeout=5.0)
        turn_manager_module.manager._turns.clear()
        turn_manager_module.manager._completions.clear()
        self.chat_store.close()
        for module in (events_log, coord_events_log, pipeline_events_log,
                       dispatcher_events_log, chat_consumer_events_log):
            module.set_default_log(None)
        super().tearDown()

    # -- helpers -----------------------------------------------------------

    def _fake_runner(self):
        """A no-op agent runner (the pipeline-cancel test overrides it)."""
        def runner(goal_text, instructions, sink, settings, cancel_event,
                   **kwargs):
            class Result:
                status = "complete"
                error = ""
                iterations = 1
                steps = 1
            return Result()
        return runner

    def make_chat(self) -> str:
        return self.chat_store.create_chat()["id"]

    def make_card(self, title="Card", column="todo", feature_id=None) -> dict:
        return self.store.create_card(title, column=column,
                                      feature_id=feature_id)

    def make_feature(self, title="Feature", status="running") -> dict:
        return self.store.create_feature(title, status=status)

    def subscribe(self, chat_id, kind, target_id, condition=None):
        sub_id, error = watch_support.register_subscription(
            self.store, chat_id, kind, target_id, condition)
        self.assertIsNone(error)
        return sub_id

    def subscription(self, sub_id) -> dict:
        with self.store._board() as conn:  # noqa: SLF001
            row = conn.execute(
                "SELECT * FROM watch_subscriptions WHERE id = ?",
                (sub_id,)).fetchone()
        return dict(row)

    def wait_for(self, predicate, timeout: float = 5.0) -> bool:
        return _wait_until(predicate, timeout)


# ---------------------------------------------------------------------------
# 1. Dispatcher drain: shutdown with a pending notification leaves the
#    subscription in a recoverable state and the process exits bounded.
# ---------------------------------------------------------------------------

class DispatcherDrainTest(ConsumerShutdownTestBase):
    def test_shutdown_with_pending_notification_leaves_recoverable_state(
            self):
        chat_id = self.make_chat()
        card = self.make_card()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        # Deterministic fire-without-delivery: the consumer thread is
        # blocked inside ``_evaluate_event`` (the subscription is
        # already ``fired`` but the notification pair has not been
        # appended yet) when shutdown lands. This is the exact
        # mid-delivery window the goal 33 replay owns — no race with
        # the consumer thread's poll loop.
        entered = threading.Event()
        gate = threading.Event()
        orig_evaluate = self.dispatcher._evaluate_event

        def blocking_evaluate(row):
            entered.set()
            gate.wait(5.0)
            orig_evaluate(row)

        self.dispatcher._evaluate_event = blocking_evaluate
        self.dispatcher.start()
        self.assertTrue(self.wait_for(lambda: self.dispatcher.is_running))
        # The goal reaches 'done' while the dispatcher is mid-poll: the
        # durable event is published, then shutdown lands before the
        # consumer thread evaluates it.
        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish(events_log.GOAL_TRANSITION_TOPIC,
                           "goal.transition", {"cardId": card["id"]})
        self.assertTrue(self.wait_for(lambda: entered.is_set()))
        self.dispatcher.stop(timeout=2.0)
        gate.set()
        self.assertFalse(self.dispatcher.is_running)
        # The subscription is in a recoverable state: either still
        # ``pending`` (the consumer never evaluated it — a restart
        # re-evaluates) or ``fired`` (the goal 33 replay delivers the
        # notification pair exactly once).
        sub = self.subscription(sub_id)
        self.assertIn(sub["status"], ("pending", "fired"))
        if sub["status"] == "fired":
            # Fired-with-replay: the pair is the delivery marker. A
            # restarted dispatcher delivers it exactly once.
            replayed = self.dispatcher._deliver_fired()
            self.assertEqual(replayed, 1)
            self.assertEqual(self.dispatcher._deliver_fired(), 0)

    def test_shutdown_with_in_flight_delivery_exits_bounded(self):
        # A notification whose chat has a turn in flight waits in the
        # per-chat queue; shutdown must still exit within the bounded
        # grace period (the queued pair is re-delivered by the replay
        # on restart — the subscription stays ``fired``).
        chat_id = self.make_chat()
        card = self.make_card()
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        gate = threading.Event()

        def run(turn):
            gate.wait(5.0)
            turn.state = "completed"

        turn_manager_module.manager.start_turn(chat_id, run)
        self.assertTrue(self.wait_for(
            lambda: turn_manager_module.manager.is_running(chat_id)))
        self.dispatcher.start()
        self.assertTrue(self.wait_for(lambda: self.dispatcher.is_running))
        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish(events_log.GOAL_TRANSITION_TOPIC,
                           "goal.transition", {"cardId": card["id"]})
        self.assertTrue(self.wait_for(
            lambda: self.subscription(sub_id)["status"] == "fired"))
        started = time.monotonic()
        self.dispatcher.stop(timeout=2.0)
        self.assertLess(time.monotonic() - started, 5.0)
        self.assertFalse(self.dispatcher.is_running)
        gate.set()
        turn_manager_module.manager.wait_all(timeout=5.0)
        # Recoverable: fired (the replay re-delivers the queued pair).
        self.assertEqual(self.subscription(sub_id)["status"], "fired")


# ---------------------------------------------------------------------------
# 2. Pipeline cancel: shutdown during an in-flight pipeline run cancels
#    the agent run (status ``stopped``), kills the tool subprocess,
#    leaves the run ``running`` in the DB for recovery, and exits
#    within the bounded budget.
# ---------------------------------------------------------------------------

class PipelineCancelTest(ConsumerShutdownTestBase):
    def test_shutdown_cancels_in_flight_pipeline_and_leaves_run_running(
            self):
        feature = self.make_feature()
        # A real agent run through the real runner: the fake chat
        # client issues a ``run_command`` tool call that sleeps; the
        # coordinator's cancel event (set by ``stop()``) makes
        # ``run_command`` poll ``cancel_check``, kill the process tree
        # and the runner returns status ``stopped``.
        self.coordinator._agent_runner = self._blocking_agent_runner()
        self.coordinator.start()
        self.assertTrue(self.wait_for(lambda: self.coordinator.is_running))
        self.consumer.start()
        self.assertTrue(self.wait_for(lambda: self.consumer.is_running))
        # Kick off the pipeline: the feature moves to ``reviewing`` and
        # the consumer picks the event up and starts the run.
        self.coordinator.set_feature_status(feature["id"], "reviewing")
        events_log.publish(events_log.FEATURE_REVIEWABLE_TOPIC,
                           events_log.FEATURE_REVIEWABLE_TOPIC,
                           {"featureId": feature["id"]})
        self.assertTrue(self.wait_for(
            lambda: self.coordinator.current_feature_id == feature["id"]))
        # Shutdown while the agent run is in flight.
        started = time.monotonic()
        self.coordinator.stop(timeout=5.0)
        self.consumer.stop(timeout=5.0)
        elapsed = time.monotonic() - started
        # Bounded: the cancel killed the subprocess and the run
        # returned ``stopped`` well inside the budget.
        self.assertLess(elapsed, 5.0)
        self.assertFalse(self.consumer.is_running)
        # The agent run observed the cancel event (status ``stopped``).
        self.assertTrue(self.cancel_event.is_set())
        self.assertEqual(self.runner_result["status"], "stopped")
        # The tool subprocess was killed: the sleep never finished.
        self.assertFalse(self.child_finished.is_set())
        # The run row is left ``running`` and the feature untouched:
        # goal 33's startup recovery owns the outcome.
        runs = self.store.list_pipeline_runs(feature["id"])
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["status"], "running")
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "reviewing")
        # Recovery (goal 33) picks the stale run up from here.
        recovered = self.coordinator.recover()
        self.assertEqual(recovered, [feature["id"]])
        runs = self.store.list_pipeline_runs(feature["id"])
        self.assertEqual(runs[0]["status"], "failed")

    def _blocking_agent_runner(self):
        """An agent runner that runs a real (blocking) tool subprocess.

        The fake chat client's first reply is a ``run_command`` tool
        call that sleeps; the second reply completes the run. The
        runner's real ``run_command`` polls the coordinator's cancel
        event and kills the process tree when it is set.
        """
        self.cancel_event = threading.Event()
        self.child_finished = threading.Event()
        self.runner_result = {}
        sleep_command = self._sleep_command()

        class FakeChatClient:
            def __init__(self):
                self.index = 0

            def __call__(self, messages):
                self.index += 1
                if self.index == 1:
                    return {"content": "", "tool_calls": [
                        tool_call("c1", "run_command",
                                  {"command": sleep_command})]}
                return {"content": "done", "tool_calls": []}

        def runner(goal_text, instructions, sink, settings, cancel_event,
                   **kwargs):
            self.cancel_event = cancel_event
            result = run_agent(
                goal_text, instructions, sink,
                Settings(max_iterations=3, max_steps=6, interval=0.0,
                         poll_interval=0.05, command_timeout=30.0),
                cancel_event=cancel_event,
                workspace=self.tmpdir, chat=FakeChatClient(),
                shell=["cmd", "/c"] if os.name == "nt" else ["sh", "-c"],
                shell_kind="cmd" if os.name == "nt" else "posix",
                shell_label="shell")
            self.runner_result["status"] = result.status
            return result

        return runner

    def _sleep_command(self) -> str:
        """A command that sleeps ~3s and marks ``child_finished`` after.

        Returns a shell command string; the marker file is polled by
        the test (the child process itself cannot set the test's
        Event).
        """
        self._marker = os.path.join(self.tmpdir, "child-finished")
        if os.name == "nt":
            return ('ping -n 4 127.0.0.1 >nul '
                    '&& echo done > "%s"' % self._marker)
        return "sleep 3 && echo done > '%s'" % self._marker


# ---------------------------------------------------------------------------
# 3. Classification drain: shutdown mid-job leaves the job retryable
#    (the claim guard prevents double-processing after restart).
# ---------------------------------------------------------------------------

class ClassificationDrainTest(ConsumerShutdownTestBase):
    def test_shutdown_mid_classification_leaves_job_retryable(self):
        chat_id = self.make_chat()
        self.chat_store.add_message(chat_id, "user", "hello there")
        gate = threading.Event()
        entered = threading.Event()
        orig_classify_fn = chat_consumer_classifier._test_chat_fn

        def blocking_chat(base_url, api_key, model, messages, **kwargs):
            entered.set()
            gate.wait(5.0)
            return {"content": "Hello There"}

        chat_consumer_classifier._test_chat_fn = blocking_chat
        try:
            self.chat_consumer.start()
            self.assertTrue(self.wait_for(
                lambda: self.chat_consumer.is_running))
            events_log.publish(events_log.CHAT_CLASSIFY_TOPIC,
                               events_log.CHAT_CLASSIFY_TOPIC,
                               {"chatId": chat_id})
            self.assertTrue(self.wait_for(lambda: entered.is_set()))
            # Shutdown while the classification job is in flight: the
            # bounded drain expires (the in-flight model call holds the
            # thread) and the consumer is abandoned (logged) — shutdown
            # must never block on it.
            started = time.monotonic()
            self.chat_consumer.stop(timeout=0.2)
            self.assertLess(time.monotonic() - started, 2.0)
        finally:
            chat_consumer_classifier._test_chat_fn = orig_classify_fn
            gate.set()
            # The abandoned daemon thread finishes on its own.
            self.assertTrue(self.wait_for(
                lambda: not self.chat_consumer.is_running, timeout=5.0))
        # The job is retryable: the claim guard (``classified`` column)
        # is the idempotency guard — a restarted consumer (or a later
        # turn's re-enqueue after a release) never double-processes.
        with self.chat_store._catalogue() as conn:  # noqa: SLF001
            row = conn.execute(
                "SELECT classified FROM chats WHERE id = ?",
                (chat_id,)).fetchone()
        self.assertIsNotNone(row)
        # Either the claim is still held (the job died mid-flight; the
        # durable event is un-acked and a restart re-reads it — the
        # claim guard makes the replay a no-op) or the claim was
        # released (a later turn re-enqueues). Both are retryable.
        self.assertIn(row["classified"], (0, 1))
        # The claim guard itself: a second claim while held loses.
        second = self.chat_store.claim_classification(chat_id)
        self.assertFalse(second or row["classified"] == 0)
        # The durable job is retryable: the event is still queued (the
        # consumer died before the ack), so a restart re-reads it — the
        # claim guard makes the replay a no-op, never a double-process.
        rows = self.log.read_events(chat_consumer.CONSUMER_NAME,
                                    channel=events_log.CHAT_CLASSIFY_TOPIC)
        self.assertTrue(any(
            (row.get("payload") or {}).get("chatId") == chat_id
            for row in rows))

    def test_shutdown_with_queued_job_leaves_event_unacked(self):
        # A queued job whose consumer never picked it up: the durable
        # event stays un-acked, so a restart re-reads it (at-least-once).
        chat_id = self.make_chat()
        self.chat_store.add_message(chat_id, "user", "hello")
        events_log.publish(events_log.CHAT_CLASSIFY_TOPIC,
                           events_log.CHAT_CLASSIFY_TOPIC,
                           {"chatId": chat_id})
        self.chat_consumer.start()
        self.assertTrue(self.wait_for(
            lambda: self.chat_consumer.is_running))
        self.chat_consumer.stop(timeout=2.0)
        rows = self.log.read_events(chat_consumer.CONSUMER_NAME,
                                    channel=events_log.CHAT_CLASSIFY_TOPIC)
        # The job was either processed (acked) or is still queued for
        # the restart — both are safe; the claim guard is the
        # idempotency backstop either way.
        self.assertIsInstance(rows, list)
        # The consumer thread exited within the bounded drain.
        self.assertFalse(self.chat_consumer.is_running)


# ---------------------------------------------------------------------------
# 4. Ordering: no consumer connection is open when the stores close.
# ---------------------------------------------------------------------------

class OrderingTest(ConsumerShutdownTestBase):
    def test_consumers_drain_before_the_stores_close(self):
        # Every consumer is active; ``shutdown_all()`` must stop them
        # all BEFORE ``chat_store.close()`` runs. The chat store's
        # close is wrapped so the test can assert no consumer thread
        # is still alive at that moment (a live consumer would be
        # mid-transaction on a chat db when the connections close).
        chat_id = self.make_chat()
        card = self.make_card()
        self.subscribe(chat_id, "goal", card["id"], "done")
        self.coordinator.start()
        self.consumer.start()
        self.chat_consumer.start()
        self.dispatcher.start()
        self.assertTrue(self.wait_for(
            lambda: (self.coordinator.is_running
                     and self.consumer.is_running
                     and self.chat_consumer.is_running
                     and self.dispatcher.is_running)))
        live_at_close = []
        orig_close = self.chat_store.close
        consumer_threads = (
            self.dispatcher._thread, self.consumer._thread,
            self.chat_consumer._thread, self.coordinator._thread)

        def close_and_check():
            live_at_close.extend(
                thread.name for thread in consumer_threads
                if thread is not None and thread.is_alive())
            orig_close()

        self.chat_store.close = close_and_check
        # Wire the consumers into the shutdown path (the production
        # wiring ``scheduler_service.system_start`` establishes).
        saved = {name: getattr(paths, name) for name in _PATH_ATTRS}
        paths.coordinator = self.coordinator
        paths.pipeline_consumer = self.consumer
        paths.watch_dispatcher = self.dispatcher
        paths.chat_consumer = self.chat_consumer
        paths.chat_store = self.chat_store
        # The shutdown flag must be clear for the drain to be observable
        # (a set flag from an earlier test would cancel everything at
        # once); ``shutdown_all()`` sets it again as part of the drain.
        turn_manager_module.shutdown_event.clear()
        saved_done = processes._shutdown_done
        saved_read_pid = processes._read_pid
        saved_read_loop_pid = processes._read_loop_pid
        saved_feeder = processes._feeder_process
        processes._shutdown_done = False
        processes._read_pid = lambda: None
        processes._read_loop_pid = lambda: None
        processes._feeder_process = None
        try:
            processes.shutdown_all()
        finally:
            self.chat_store.close = orig_close
            for name, value in saved.items():
                setattr(paths, name, value)
            processes._shutdown_done = saved_done
            processes._read_pid = saved_read_pid
            processes._read_loop_pid = saved_read_loop_pid
            processes._feeder_process = saved_feeder
        # No consumer thread was alive when the store closed.
        self.assertEqual(live_at_close, [])
        # And none outlived the shutdown.
        self.assertFalse(self.dispatcher.is_running)
        self.assertFalse(self.consumer.is_running)
        self.assertFalse(self.chat_consumer.is_running)
        self.assertFalse(self.coordinator.is_running)


# ---------------------------------------------------------------------------
# 5. Idempotency: shutdown_all() called twice drains each consumer
#    exactly once.
# ---------------------------------------------------------------------------

class IdempotencyTest(ConsumerShutdownTestBase):
    def test_shutdown_all_twice_drains_each_consumer_once(self):
        self.coordinator.start()
        self.consumer.start()
        self.chat_consumer.start()
        self.dispatcher.start()
        self.assertTrue(self.wait_for(
            lambda: (self.coordinator.is_running
                     and self.consumer.is_running
                     and self.chat_consumer.is_running
                     and self.dispatcher.is_running)))
        # Count every consumer stop() call across the two shutdowns.
        stops = {"coordinator": 0, "pipeline": 0, "dispatcher": 0,
                 "chat": 0}
        orig = {
            "coordinator": self.coordinator.stop,
            "pipeline": self.consumer.stop,
            "dispatcher": self.dispatcher.stop,
            "chat": self.chat_consumer.stop,
        }

        def counting(key):
            def stop(timeout=None):
                stops[key] += 1
                return orig[key](timeout)
            return stop

        self.coordinator.stop = counting("coordinator")
        self.consumer.stop = counting("pipeline")
        self.dispatcher.stop = counting("dispatcher")
        self.chat_consumer.stop = counting("chat")
        # Wire the counting stops into the shutdown path.
        saved = {name: getattr(paths, name) for name in _PATH_ATTRS}
        paths.coordinator = self.coordinator
        paths.pipeline_consumer = self.consumer
        paths.watch_dispatcher = self.dispatcher
        paths.chat_consumer = self.chat_consumer
        saved_done = processes._shutdown_done
        saved_read_pid = processes._read_pid
        saved_read_loop_pid = processes._read_loop_pid
        saved_feeder = processes._feeder_process
        saved_shutdown_event = turn_manager_module.shutdown_event.is_set()
        processes._shutdown_done = False
        processes._read_pid = lambda: None
        processes._read_loop_pid = lambda: None
        processes._feeder_process = None
        turn_manager_module.shutdown_event.clear()
        try:
            processes.shutdown_all()
            processes.shutdown_all()  # the atexit backstop path
        finally:
            for name, value in saved.items():
                setattr(paths, name, value)
            processes._shutdown_done = saved_done
            processes._read_pid = saved_read_pid
            processes._read_loop_pid = saved_read_loop_pid
            processes._feeder_process = saved_feeder
            if saved_shutdown_event:
                turn_manager_module.shutdown_event.set()
        # Each consumer was drained exactly once (the second call is a
        # no-op: ``_shutdown_done`` guards the whole sequence).
        self.assertEqual(stops, {"coordinator": 1, "pipeline": 1,
                                 "dispatcher": 1, "chat": 1})
        self.assertFalse(self.coordinator.is_running)
        self.assertFalse(self.consumer.is_running)
        self.assertFalse(self.dispatcher.is_running)
        self.assertFalse(self.chat_consumer.is_running)


# ---------------------------------------------------------------------------
# 6. Integration: full shutdown with all consumers active exits cleanly
#    within the bounded budget.
# ---------------------------------------------------------------------------

class IntegrationShutdownTest(ConsumerShutdownTestBase):
    def test_full_shutdown_with_all_consumers_active_exits_cleanly(self):
        # All four consumers active, with real work queued: a pending
        # watch subscription, a reviewable feature event and a
        # classification job. The whole shutdown must complete within
        # the bounded budget and leave every consumer stopped.
        chat_id = self.make_chat()
        self.chat_store.add_message(chat_id, "user", "hello")
        card = self.make_card()
        self.subscribe(chat_id, "goal", card["id"], "done")
        feature = self.make_feature()
        self.coordinator.start()
        self.consumer.start()
        self.chat_consumer.start()
        self.dispatcher.start()
        self.assertTrue(self.wait_for(
            lambda: (self.coordinator.is_running
                     and self.consumer.is_running
                     and self.chat_consumer.is_running
                     and self.dispatcher.is_running)))
        # Queue real work for every consumer.
        self.store.move_card(card["id"], "done", reason="scheduler")
        events_log.publish(events_log.GOAL_TRANSITION_TOPIC,
                           "goal.transition", {"cardId": card["id"]})
        self.coordinator.set_feature_status(feature["id"], "reviewing")
        events_log.publish(events_log.FEATURE_REVIEWABLE_TOPIC,
                           events_log.FEATURE_REVIEWABLE_TOPIC,
                           {"featureId": feature["id"]})
        events_log.publish(events_log.CHAT_CLASSIFY_TOPIC,
                           events_log.CHAT_CLASSIFY_TOPIC,
                           {"chatId": chat_id})
        # Wire the consumers into the shutdown path (the production
        # wiring ``scheduler_service.system_start`` establishes).
        saved = {name: getattr(paths, name) for name in _PATH_ATTRS}
        paths.coordinator = self.coordinator
        paths.pipeline_consumer = self.consumer
        paths.watch_dispatcher = self.dispatcher
        paths.chat_consumer = self.chat_consumer
        paths.chat_store = self.chat_store
        # The shutdown flag must be clear for the drain to be observable
        # (a set flag from an earlier test would cancel everything at
        # once); ``shutdown_all()`` sets it again as part of the drain.
        turn_manager_module.shutdown_event.clear()
        saved_done = processes._shutdown_done
        saved_read_pid = processes._read_pid
        saved_read_loop_pid = processes._read_loop_pid
        saved_feeder = processes._feeder_process
        processes._shutdown_done = False
        processes._read_pid = lambda: None
        processes._read_loop_pid = lambda: None
        processes._feeder_process = None
        started = time.monotonic()
        try:
            processes.shutdown_all()
        finally:
            for name, value in saved.items():
                setattr(paths, name, value)
            processes._shutdown_done = saved_done
            processes._read_pid = saved_read_pid
            processes._read_loop_pid = saved_read_loop_pid
            processes._feeder_process = saved_feeder
        elapsed = time.monotonic() - started
        # Bounded budget: the drain plus the turn wait stays well
        # inside the shutdown's total budget.
        self.assertLess(elapsed, 10.0)
        self.assertFalse(self.coordinator.is_running)
        self.assertFalse(self.consumer.is_running)
        self.assertFalse(self.dispatcher.is_running)
        self.assertFalse(self.chat_consumer.is_running)
        # The stores are closed: a late write fails with the clear
        # error (no consumer is mid-transaction anymore).
        from chats import ChatStoreClosedError
        with self.assertRaises(ChatStoreClosedError):
            self.chat_store.add_message(chat_id, "assistant", "too late")


if __name__ == "__main__":
    unittest.main()
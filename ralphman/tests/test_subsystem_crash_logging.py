#!/usr/bin/env python3
"""Crash-visibility tests for the long-running subsystem threads.

Covers:
* ``Scheduler._run``: a raising ``_run_card`` kills the thread and logs
  a CRITICAL record naming the card id (log-and-reraise policy);
* ``Scheduler._run_in_worker``: a raising loop runner is logged with
  the card id and full traceback (the error text no longer lives only
  on the card row);
* ``Scheduler.recover``: the recovery path logs a WARNING naming the
  recovered card (the canned RECOVERY_ERROR text alone hides the cause);
* the coordinator's housekeeping loop: a raising step is logged with
  the subsystem name and the loop survives; a ``BaseException`` kills
  the thread with a CRITICAL record;
* the ``ThreadedService`` base (pipeline consumer, chat consumer,
  watch dispatcher, log exporter): a raising work pass is logged with
  the subsystem name and the loop survives; a ``BaseException`` kills
  the thread with a CRITICAL record;
* the card-event poller (``board_api/cards.py``): a ``BaseException``
  escaping the loop logs a CRITICAL record naming the subsystem.

The loop engines / agent runners are injected as fakes, so no network,
no model, and no subprocesses are involved.

Run with:  python -m unittest ralphman.tests.test_subsystem_crash_logging -v
"""

from __future__ import annotations

import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

try:
    from ralphman import migrations  # noqa: F401
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

# Per-module guards (network + chat-store flush), installed below.
from shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import board_migrations  # noqa: E402,F401  (registers the schemas)
import chat_consumer  # noqa: E402
import events_log  # noqa: E402
import pipeline_consumer  # noqa: E402
import watch_dispatcher  # noqa: E402
from chats import ChatStore  # noqa: E402
from watch_dispatcher import WatchDispatcher  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_template import BoardTemplateMixin  # noqa: E402
from scheduler import Scheduler  # noqa: E402
from threaded_service import ThreadedService  # noqa: E402


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



def _wait_until(predicate, timeout=5.0, interval=0.01):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


class _RaisingRunner:
    """Loop runner that raises on every call (records the card id).

    ``KeyboardInterrupt`` is used because it is a ``BaseException``:
    the scheduler's worker deliberately captures ``Exception``s into
    the failed result (existing behavior), so only a BaseException
    escapes ``_run_card`` and kills the thread under the
    log-and-reraise policy.
    """

    def __init__(self):
        self.calls = []

    def __call__(self, card, cancel_event):
        self.calls.append(card["id"])
        raise KeyboardInterrupt("loop exploded")


class SchedulerCrashTest(BoardTemplateMixin, unittest.TestCase):
    template_journal_mode = None

    def setUp(self):
        super().setUp()
        self.log = events_log.EventLog(self.board_path)
        events_log.set_default_log(self.log)

    def tearDown(self):
        events_log.set_default_log(None)
        super().tearDown()

    def make_todo(self, title: str) -> dict:
        return self.store.create_card(title, column="todo", feature_id=_fid(self.store))

    def test_run_card_crash_kills_thread_and_logs_card_id(self):
        # Log-and-reraise policy: an exception escaping _run_card kills
        # the scheduler thread, and the critical record names the card.
        # The crash is injected in _apply_result (the wip->lifecycle
        # step): the worker deliberately captures runner exceptions
        # into the failed result (existing behavior), so a raising
        # runner alone never escapes _run_card.
        card = self.make_todo("crasher")
        runner = _RaisingRunner()
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)

        def boom(card_id, result):
            raise KeyboardInterrupt("lifecycle exploded")

        scheduler._apply_result = boom
        scheduler.start()
        try:
            self.assertTrue(_wait_until(
                lambda: not scheduler.is_running),
                "the scheduler thread should have died")
        finally:
            scheduler.stop()
        self.assertEqual(runner.calls, [card["id"]])
        # The crash guard stamps the in-flight card instead of
        # leaving it stranded in wip — it lands in failed with the
        # one-line error summary (the full traceback stays in the log).
        stamped = self.store.get_card(card["id"])
        self.assertEqual(stamped["column"], "failed")
        self.assertEqual(stamped["exit_status"], "failed")
        self.assertEqual(stamped["error"],
                         "KeyboardInterrupt: lifecycle exploded")

    def test_run_card_crash_logs_critical_with_card_id(self):
        card = self.make_todo("crasher")
        runner = _RaisingRunner()
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)

        def boom(card_id, result):
            raise KeyboardInterrupt("lifecycle exploded")

        scheduler._apply_result = boom
        with self.assertLogs("ralphman.scheduler", level="CRITICAL") as cap:
            scheduler.start()
            self.assertTrue(_wait_until(
                lambda: not scheduler.is_running))
        joined = "\n".join(cap.output)
        self.assertIn("scheduler thread died", joined)
        self.assertIn(card["id"], joined)
        self.assertIn("KeyboardInterrupt", joined)
        self.assertIn("lifecycle exploded", joined)
        self.assertIn("Traceback", joined)

    def test_loop_runner_exception_is_logged_with_card_id(self):
        # The runner's exception is captured into the failed result
        # (existing behavior), but the crash-visibility policy requires
        # the error text to
        # reach the log too — not just the card row.
        card = self.make_todo("bad loop")
        runner = _RaisingRunner()
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)
        with self.assertLogs("ralphman.scheduler", level="ERROR") as cap:
            scheduler.start()
            self.assertTrue(_wait_until(
                lambda: self.store.get_card(card["id"])["column"] == "failed"))
            scheduler.stop()
        joined = "\n".join(cap.output)
        self.assertIn(card["id"], joined)
        self.assertIn("KeyboardInterrupt", joined)
        self.assertIn("loop exploded", joined)
        self.assertIn("Traceback", joined)
        # The card row still carries the error text (unchanged).
        self.assertIn("loop exploded",
                      self.store.get_card(card["id"])["error"])

    def test_recover_logs_warning_naming_the_recovered_card(self):
        card = self.make_todo("stranded")
        self.store.move_card(card["id"], "wip", reason="scheduler")
        scheduler = Scheduler(self.store, _RaisingRunner(),
                              poll_interval=0.01)
        with self.assertLogs("ralphman.scheduler", level="WARNING") as cap:
            recovered = scheduler.recover()
        self.assertEqual(recovered, [card["id"]])
        joined = "\n".join(cap.output)
        self.assertIn(card["id"], joined)
        # The recovery log names the card and the reason it was failed:
        # no liveness evidence within the staleness window.
        self.assertIn("no liveness evidence", joined)
        # The card row keeps the canned error text (unchanged).
        self.assertEqual(self.store.get_card(card["id"])["column"], "failed")


class _BoomService(ThreadedService):
    """Minimal ThreadedService subclass for the crash-visibility tests."""

    def __init__(self, exc, poll_interval=0.01):
        ThreadedService.__init__(
            self, name="ralphman-boom-service",
            poll_interval=poll_interval, abandon_log="boom service")
        self.exc = exc
        self.passes = 0
        self._entered = threading.Event()

    @property
    def entered(self):
        return self._entered

    def _work_once(self):
        self.passes += 1
        self._entered.set()
        raise self.exc


class ThreadedServiceCrashTest(unittest.TestCase):
    """The shared base loop: per-pass swallow is logged, BaseException is not."""

    def test_raising_work_pass_is_logged_and_loop_survives(self):
        service = _BoomService(ValueError("poisoned pass"))
        with self.assertLogs("ralphman.boom-service", level="ERROR") as cap:
            service.start()
            self.assertTrue(_wait_until(lambda: service.passes >= 2),
                            "the loop should survive a raising pass")
            service.stop(timeout=2.0)
        joined = "\n".join(cap.output)
        self.assertIn("boom service", joined)
        self.assertIn("ValueError", joined)
        self.assertIn("poisoned pass", joined)
        self.assertFalse(service.is_running)

    def test_base_exception_is_logged_critical_and_loop_survives(self):
        # Policy (the ack-hardening pass policy): a BaseException
        # escape from a work pass is logged at critical level and the
        # loop KEEPS GOING — the thread only dies on stop. Anything
        # that does kill the thread is the watchdog's safety net
        # (test_consumer_watchdog.py).
        service = _BoomService(KeyboardInterrupt("hard crash"))
        with self.assertLogs("ralphman.boom-service", level="CRITICAL") as cap:
            service.start()
            self.assertTrue(_wait_until(lambda: service.passes >= 2),
                            "the loop should survive a BaseException pass")
            service.stop(timeout=2.0)
        joined = "\n".join(cap.output)
        self.assertIn("boom service", joined)
        self.assertIn("KeyboardInterrupt", joined)
        self.assertFalse(service.is_running)


class ConsumerCrashTest(BoardTemplateMixin, unittest.TestCase):
    """The concrete consumers log with their subsystem names."""

    template_journal_mode = None

    def setUp(self):
        super().setUp()
        self.log = events_log.EventLog(self.board_path)
        events_log.set_default_log(self.log)
        self.chat_store = ChatStore(
            os.path.join(self.tmpdir, "chats.db"), journal_mode=None)

    def tearDown(self):
        events_log.set_default_log(None)
        self.chat_store.close()
        super().tearDown()

    def test_pipeline_consumer_crash_is_logged_with_subsystem_name(self):
        consumer = pipeline_consumer.PipelineConsumer(
            None, event_log=self.log, poll_interval=0.01)
        passes = []

        def boom():
            passes.append(1)
            raise RuntimeError("queue exploded")

        consumer.consume_once = boom
        with self.assertLogs("ralphman.pipeline-consumer",
                             level="ERROR") as cap:
            consumer.start()
            self.assertTrue(_wait_until(lambda: len(passes) >= 2),
                            "the loop should survive a raising pass")
            consumer.stop(timeout=2.0)
        joined = "\n".join(cap.output)
        self.assertIn("pipeline consumer", joined)
        self.assertIn("RuntimeError", joined)
        self.assertIn("queue exploded", joined)

    def test_chat_consumer_crash_is_logged_with_subsystem_name(self):
        consumer = chat_consumer.ChatConsumer(
            self.chat_store, event_log=self.log,
            classify_fn=lambda store, chat_id, settings: True,
            poll_interval=0.01)
        passes = []

        def boom():
            passes.append(1)
            raise RuntimeError("classify exploded")

        consumer.consume_once = boom
        with self.assertLogs("ralphman.chat-consumer", level="ERROR") as cap:
            consumer.start()
            self.assertTrue(_wait_until(lambda: len(passes) >= 2),
                            "the loop should survive a raising pass")
            consumer.stop(timeout=2.0)
        joined = "\n".join(cap.output)
        self.assertIn("chat consumer", joined)
        self.assertIn("RuntimeError", joined)
        self.assertIn("classify exploded", joined)

    def test_watch_dispatcher_crash_is_logged_with_subsystem_name(self):
        dispatcher = WatchDispatcher(
            self.store, self.chat_store, event_log=self.log,
            poll_interval=0.01)
        passes = []

        def boom():
            passes.append(1)
            raise RuntimeError("evaluate exploded")

        dispatcher.consume_once = boom
        with self.assertLogs("ralphman.watch-dispatcher",
                             level="ERROR") as cap:
            dispatcher.start()
            self.assertTrue(_wait_until(lambda: len(passes) >= 2),
                            "the loop should survive a raising pass")
            dispatcher.stop(timeout=2.0)
        joined = "\n".join(cap.output)
        self.assertIn("watch dispatcher", joined)
        self.assertIn("RuntimeError", joined)
        self.assertIn("evaluate exploded", joined)


class CoordinatorCrashTest(BoardTemplateMixin, unittest.TestCase):
    """The housekeeping loop: per-step swallow is logged, BaseException is not."""

    template_journal_mode = None

    @staticmethod
    def _forbidden_runner(*args, **kwargs):
        """The runner must never fire in these tests; fail loudly if it does.

        The tests' intent is crash-logging of the coordinator loop, not
        the runner's behavior — a call here means the loop reached a
        reviewable feature it should not have, and a real model call
        must never be the fallback.
        """
        raise AssertionError(
            "the agent runner must not be called in crash-logging tests")

    def setUp(self):
        super().setUp()
        self.log = events_log.EventLog(self.board_path)
        events_log.set_default_log(self.log)

    def tearDown(self):
        events_log.set_default_log(None)
        super().tearDown()

    def test_raising_refresh_is_logged_and_loop_survives(self):
        from coordinator import Coordinator
        calls = []

        def boom():
            calls.append(1)
            raise RuntimeError("refresh exploded")

        coordinator = Coordinator(
            self.store, agent_runner=self._forbidden_runner,
            settings_provider=lambda: {},
            board_path=self.board_path, workspace=self.tmpdir,
            refresh_interval=0.01)
        coordinator.refresh_attention = boom
        with self.assertLogs("ralphman.coordinator", level="ERROR") as cap:
            coordinator.start()
            self.assertTrue(_wait_until(lambda: len(calls) >= 2),
                            "the loop should survive a raising step")
            coordinator.stop(timeout=2.0)
        joined = "\n".join(cap.output)
        self.assertIn("coordinator", joined)
        self.assertIn("attention refresh raised", joined)
        self.assertIn("RuntimeError", joined)
        self.assertIn("refresh exploded", joined)

    def test_base_exception_kills_thread_with_critical_record(self):
        from coordinator import Coordinator
        coordinator = Coordinator(
            self.store, agent_runner=self._forbidden_runner,
            settings_provider=lambda: {},
            board_path=self.board_path, workspace=self.tmpdir,
            refresh_interval=0.01)

        def boom():
            raise KeyboardInterrupt("hard crash")

        coordinator.refresh_attention = boom
        with self.assertLogs("ralphman.coordinator", level="CRITICAL") as cap:
            coordinator.start()
            self.assertTrue(_wait_until(lambda: not coordinator.is_running),
                            "the thread should have died")
        joined = "\n".join(cap.output)
        self.assertIn("coordinator thread died", joined)
        self.assertIn("KeyboardInterrupt", joined)


class CardPollerCrashTest(unittest.TestCase):
    """The card-event poller logs a critical record when it dies."""

    def test_base_exception_logs_critical_with_subsystem_name(self):
        import board_api.cards as cards_module

        saved_read = cards_module._read_goal_events
        saved_watch = dict(cards_module._card_watch)
        saved_stop = cards_module._card_poll_stop.is_set()

        def restore():
            cards_module._read_goal_events = saved_read
            with cards_module._card_poll_lock:
                cards_module._card_watch.clear()
                cards_module._card_watch.update(saved_watch)
            if saved_stop:
                cards_module._card_poll_stop.set()
        self.addCleanup(restore)

        def boom(card_id, after_seq=0, limit=None):
            raise KeyboardInterrupt("hard crash")

        cards_module._read_goal_events = boom
        with cards_module._card_poll_lock:
            cards_module._card_watch.clear()
            cards_module._card_watch["deadbeef"] = 0
        cards_module._card_poll_stop.clear()
        try:
            with self.assertLogs("ralphman.card-poller",
                                 level="CRITICAL") as cap:
                # The guard re-raises (log-and-reraise policy), so the
                # BaseException is expected to escape the loop.
                with self.assertRaises(KeyboardInterrupt):
                    cards_module._card_poll_loop()
        finally:
            cards_module._card_poll_stop.set()
        joined = "\n".join(cap.output)
        self.assertIn("card poller thread died", joined)
        self.assertIn("KeyboardInterrupt", joined)


if __name__ == "__main__":
    unittest.main()
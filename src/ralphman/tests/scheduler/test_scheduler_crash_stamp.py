#!/usr/bin/env python3
"""Crash-stamp tests for the scheduler's top-level guard.

When the scheduler thread dies while a card is in flight, the guard
stamps the card with the real error (one-line summary, ``failed``
column, ``card_moved`` published) instead of leaving it stranded in
``wip`` for startup recovery to guess about. Covers:

* a crash while a card is in flight: the card lands in ``failed``
  with ``reason="scheduler"`` and the one-line error text, and a
  ``card_moved`` event is published;
* a stamp that raises (the crash was a database failure): the guard
  logs a warning, does not propagate, and the thread still dies;
* no card in flight when the crash happens: no stamp is attempted,
  only the log record.

The loop engine is injected as a fake, so no network, no model, and
no subprocesses are involved.

Run with:  python -m unittest ralphman.tests.scheduler.test_scheduler_crash_stamp -v
"""

from __future__ import annotations

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))

try:
    from ralphman import migrations  # noqa: F401
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from ralphman.migrations import board_migrations  # noqa: E402,F401  (registers the schemas)
import ralphman.events as event_bus_module  # noqa: E402
events = event_bus_module  # noqa: F811  # noqa: E402
import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
from ralphman.scheduler import Scheduler  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db_template import BoardTemplateMixin  # noqa: E402
from event_wait_helpers import collect_events_until  # noqa: E402
from thread_excepthook_helpers import recording_excepthook  # noqa: E402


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
    """Loop runner that raises ``KeyboardInterrupt`` on every call.

    ``KeyboardInterrupt`` is a ``BaseException``: the scheduler's
    worker deliberately captures ``Exception``s into the failed
    result (existing behavior), so only a BaseException escapes
    ``_run_card`` and reaches the top-level crash guard.
    """

    def __init__(self):
        self.calls = []

    def __call__(self, card, cancel_event, force_progress_event=None):
        self.calls.append(card["id"])
        raise KeyboardInterrupt("loop exploded")


class _BlockingRunner:
    """Loop runner that blocks until its cancel event is set.

    Used to hold a card in flight while the test injects the crash
    from the outside (the runner itself never raises).
    """

    def __init__(self):
        self.calls = []

    def __call__(self, card, cancel_event, force_progress_event=None):
        self.calls.append(card["id"])
        cancel_event.wait(10)
        return None


class _IdleRunner:
    """Loop runner that never runs (no card should be picked)."""

    def __call__(self, card, cancel_event, force_progress_event=None):  # pragma: no cover
        raise AssertionError("runner should not be called")


class SchedulerCrashStampTest(BoardTemplateMixin, unittest.TestCase):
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

    def test_crash_with_card_in_flight_stamps_failed_and_publishes(self):
        # The crash is injected in _apply_result (the wip->lifecycle
        # step) so it escapes _run_card while the card is in flight.
        # The runner blocks so the card is still in flight when the
        # crash fires (a raising runner would be captured by the
        # worker into the failed result instead).
        card = self.make_todo("crasher")
        runner = _BlockingRunner()
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)
        queue_ = self.subscribe_board()

        def boom(card_id, result):
            raise KeyboardInterrupt("lifecycle exploded")

        scheduler._apply_result = boom
        with recording_excepthook(self, "ralphman.scheduler",
                                  "scheduler thread died"):
            scheduler.start()
            try:
                self.assertTrue(
                    _wait_until(
                        lambda: self.store.get_card(card["id"])["column"] == "wip"),
                    "the card should be in flight")
                # Wait until the scheduler thread has actually entered the
                # worker (the cancel event is published there) — the card
                # reaches wip before the worker starts, and stop_current()
                # is a no-op when the cancel event is not yet set.
                self.assertTrue(
                    _wait_until(lambda: scheduler._cancel_event is not None),
                    "the worker should be in flight")
                scheduler.stop_current()
                self.assertTrue(
                    _wait_until(
                        lambda: not scheduler.is_running
                        and self.store.get_card(card["id"])["column"] == "failed"),
                    "the card should be stamped failed and the thread dead")
            finally:
                scheduler.stop()

        stamped = self.store.get_card(card["id"])
        self.assertEqual(stamped["exit_status"], "failed")
        # One-line summary, never a traceback.
        self.assertEqual(stamped["error"],
                         "KeyboardInterrupt: lifecycle exploded")
        self.assertNotIn("Traceback", stamped["error"] or "")
        self.assertIsNotNone(stamped["finished_at"])

        # The move is recorded with reason "scheduler".
        history = self.store.card_history(card["id"])
        moves = [h for h in history if h["to_column"] == "failed"]
        self.assertTrue(moves, "a card_history row should record the move")
        self.assertEqual(moves[-1]["reason"], "scheduler")

        # A card_moved event was published on the board channel.
        events = self.collect_board_events(queue_, expected=1)
        moved = [e for e in events
                 if e.get("type") == "card_moved"
                 and e.get("payload", {}).get("card", {}).get("id")
                 == card["id"]]
        self.assertTrue(moved, "a card_moved event should be published")

    def test_stamp_failure_is_logged_and_thread_still_dies(self):
        # If the crash *was* a database failure, the reporting write
        # fails too: the guard logs a warning, never raises, and the
        # thread still dies (log-and-reraise).
        card = self.make_todo("crasher")
        runner = _BlockingRunner()
        scheduler = Scheduler(self.store, runner, poll_interval=0.01)

        def boom(card_id, result):
            raise KeyboardInterrupt("lifecycle exploded")

        def broken_stamp(self, exc):
            raise RuntimeError("db is corrupt")

        # Patch the class, not the instance: the guard in _run calls
        # self._stamp_inflight_card, and a class-level stub receives
        # the instance as the first argument.
        scheduler._apply_result = boom
        original_stamp = Scheduler._stamp_inflight_card
        Scheduler._stamp_inflight_card = broken_stamp
        self.addCleanup(setattr, Scheduler, "_stamp_inflight_card",
                        original_stamp)
        with self.assertLogs("ralphman.scheduler", level="WARNING") as cap:
            with recording_excepthook(self, "ralphman.scheduler",
                                      "scheduler thread died"):
                scheduler.start()
                self.assertTrue(
                    _wait_until(
                        lambda: self.store.get_card(card["id"])["column"] == "wip"),
                    "the card should be in flight")
                self.assertTrue(
                    _wait_until(lambda: scheduler._cancel_event is not None),
                    "the worker should be in flight")
                scheduler.stop_current()
                self.assertTrue(_wait_until(lambda: not scheduler.is_running),
                                "the scheduler thread should have died")
        joined = "\n".join(cap.output)
        # The guard's own error handling never crashed the process
        # further: the stamp failure is a warning, and the thread died
        # from the original exception only (the critical record is
        # still emitted — assertLogs at WARNING captures it too).
        self.assertIn("could not stamp in-flight card", joined)
        self.assertIn("scheduler thread died", joined)
        self.assertIn("KeyboardInterrupt", joined)

    def test_stamp_failure_logs_warning_and_does_not_propagate(self):
        # Direct check of the best-effort contract: a raising stamp is
        # swallowed with a warning naming the card.
        card = self.make_todo("crasher")
        scheduler = Scheduler(self.store, _IdleRunner(), poll_interval=0.01)
        scheduler._current_card_id = card["id"]

        def broken_store_call(*args, **kwargs):
            raise RuntimeError("disk full")

        original_move = self.store.move_card
        self.store.move_card = broken_store_call
        try:
            with self.assertLogs("ralphman.scheduler", level="WARNING") as cap:
                scheduler._stamp_inflight_card(
                    ValueError("connection reset by peer"))
        finally:
            self.store.move_card = original_move
        joined = "\n".join(cap.output)
        self.assertIn(card["id"], joined)
        self.assertIn("could not stamp in-flight card", joined)
        # The card was NOT moved: the store write failed.
        self.assertEqual(self.store.get_card(card["id"])["column"], "todo")

    def test_crash_without_card_in_flight_only_logs(self):
        # No card in flight: no stamp is attempted, only the log record.
        scheduler = Scheduler(self.store, _IdleRunner(), poll_interval=0.01)
        stamped = []
        original_stamp = scheduler._stamp_inflight_card

        def spy(exc):
            stamped.append(exc)
            return original_stamp(exc)

        scheduler._stamp_inflight_card = spy

        def boom():
            raise KeyboardInterrupt("poll exploded")

        scheduler._next_todo_card = boom
        with self.assertLogs("ralphman.scheduler", level="CRITICAL") as cap:
            with recording_excepthook(self, "ralphman.scheduler",
                                      "scheduler thread died"):
                scheduler.start()
                self.assertTrue(_wait_until(lambda: not scheduler.is_running),
                                "the scheduler thread should have died")
        joined = "\n".join(cap.output)
        self.assertIn("scheduler thread died", joined)
        # The stamp ran but found no card in flight: nothing was moved.
        self.assertEqual(len(stamped), 1)
        self.assertEqual(self.store.list_cards_by_column().get("failed", []),
                         [])

    def subscribe_board(self):
        """Subscribe to the board channel so publishes are observable."""
        queue_ = event_bus_module.bus.subscribe(events_log.BOARD_CHANNEL)
        self.addCleanup(event_bus_module.bus.unsubscribe,
                        events_log.BOARD_CHANNEL, queue_)
        return queue_

    def collect_board_events(self, queue_, timeout: float = 2.0,
                             expected: int = None) -> list:
        """Blocking read of board events (shared helper, see
        ``event_wait_helpers``); returns as soon as ``expected``
        events arrive or the queue stays quiet for a settle window.
        """
        return collect_events_until(queue_, timeout=timeout,
                                    expected=expected)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Shutdown-path tests: ordering, idempotency and the full
integration shutdown.

* Ordering: no consumer connection is open when the stores close.
* Idempotency: ``shutdown_all()`` called twice drains each consumer
  exactly once.
* Integration: full shutdown with all consumers active exits cleanly
  within the bounded budget.

Run with:  python -m unittest ralphman.tests.test_consumer_shutdown_paths -v
"""

from __future__ import annotations

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import events_log  # noqa: E402
import paths  # noqa: E402
import processes  # noqa: E402
import turns as turn_manager_module  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from consumer_shutdown_helpers import (  # noqa: E402
    ConsumerShutdownTestBase,
    _PATH_ATTRS,
)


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

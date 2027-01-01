#!/usr/bin/env python3
"""Regression: the watch delivery resume must not collide with itself.

The delivery path resumes through ``chat_api.resume_chat_turn``, which
starts the turn itself (its own worker thread, its own
``TurnBusyError``). The dispatcher used to wrap that call in its own
``start_turn`` on the SAME turn manager: the outer turn was still
``running`` when the inner start landed, so the inner start always
raised ``TurnBusyError`` — swallowed without a log record — and the
chat never resumed (the tool result was appended, no turn ran).

These tests leave the dispatcher's ``resume_fn`` seam UNSET, so
``_resume`` resolves the real ``chat_api.resume_chat_turn`` — the
production wiring, where the nesting lives. Only the engine body is
faked (no model call, no network); the turn lifecycle around it is the
real one, which is exactly what the test observes.

Run with:  python -m unittest ralphman.tests.watch.test_watch_resume_nesting -v
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import time
import unittest

# Per-module guards (network + chat-store flush), installed below.
# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
from ralphman.shared import chat_store_guard, network_guard


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import ralphman.chat_api
chat_api = ralphman.chat_api  # noqa: F811
import ralphman.events_log
events_log = ralphman.events_log  # noqa: F811
import ralphman.paths
paths = ralphman.paths  # noqa: F811
from ralphman.chat_support import turns as turn_manager_module
from ralphman.tests.db_template import BoardTemplateMixin
from ralphman.tests.paths_snapshot import restore_paths, snapshot_paths
from ralphman.tests.waiting import poll_until
from ralphman.watch_dispatcher import WatchDispatcher


class WatchResumeNestingTest(BoardTemplateMixin, unittest.TestCase):
    """``_start_delivery``'s resume must survive its own turn manager.

    The board store is template-backed (``BoardTemplateMixin``); the
    chat store and every path constant come from ``paths.configure()``
    into a per-test temp dir, so ``resume_chat_turn``'s
    ``paths.get_chat_store()`` resolves to this test's catalogue. The
    durable event log points at a throwaway file in the same dir.
    """

    # The dispatcher's consumer thread and the resume worker touch the
    # board database concurrently: keep the production WAL default.
    template_journal_mode = None

    def setUp(self):
        super().setUp()
        self._paths_saved = snapshot_paths()
        # A fresh root/data dir per test: ``paths.configure()`` builds
        # the chat store and settings store lazily off these.
        self.root = tempfile.mkdtemp(prefix="watch-resume-")
        paths.configure(root=self.root,
                        data_dir=os.path.join(self.root, "data"),
                        journal_mode="OFF")
        # Every board publish this test can trigger lands in a
        # throwaway event log, never the real one. The board store the
        # dispatcher reads stays the template-backed ``self.store``.
        self.log = events_log.EventLog(
            os.path.join(self.root, "events.db"), journal_mode="OFF")
        events_log.set_default_log(self.log)
        # The chat store the resume path resolves through ``paths``.
        self.chat_store = paths.get_chat_store()
        self.chat_id = self.chat_store.create_chat("Nesting")["id"]
        # The engine body is faked: no model call, no network. The turn
        # lifecycle around it (``resume_chat_turn``'s ``start_turn``)
        # is the REAL one — the nesting the test is about.
        self._orig_turn = chat_api.chat_engine.run_chat_turn
        self._engine_runs = []

        def fake_turn(*, store, chat_id, user_text, **kwargs):
            self._engine_runs.append(chat_id)
            store.add_message(chat_id, "assistant", "resumed")
            return {"reply": "resumed"}

        chat_api.chat_engine.run_chat_turn = fake_turn
        self.emitted = []
        self.emit_lock = threading.Lock()

        def record_emit(chat_id, event_type, payload):
            with self.emit_lock:
                self.emitted.append((chat_id, event_type, dict(payload)))

        # The resume seam is UNSET: ``_resume`` resolves the real
        # ``chat_api.resume_chat_turn`` (the production wiring — the
        # nesting lives there).
        self.dispatcher = WatchDispatcher(
            self.store, self.chat_store, event_log=self.log,
            turn_manager=turn_manager_module.manager,
            emit_fn=record_emit, poll_interval=0.02)

    def tearDown(self):
        self.dispatcher.stop()
        chat_api.chat_engine.run_chat_turn = self._orig_turn
        turn_manager_module.manager.cancel_all()
        turn_manager_module.manager.wait_all(timeout=5.0)
        turn_manager_module.manager._turns.clear()
        turn_manager_module.manager._completions.clear()
        events_log.set_default_log(None)
        if paths.chat_store is not None:
            paths.chat_store.close()
        restore_paths(self._paths_saved)
        shutil.rmtree(self.root, ignore_errors=True)
        super().tearDown()

    # -- helpers -----------------------------------------------------------

    def _seed_parked_watch(self):
        """Park a watch call and register its fired subscription.

        Mirrors the engine's parking shape: an assistant message
        carrying the watch tool call with NO tool result, plus a fired
        subscription row recording the call id. Delivery appends the
        real result against that call id.
        """
        from tools.feature_board import watch_support

        feature = self.store.create_feature("Watched", status="running")
        target_id = feature["id"]
        call_id = "watch_c0ffee"
        arguments = {"feature_id": target_id, "until": "complete"}
        tool_calls = [{
            "id": call_id,
            "type": "function",
            "function": {"name": "feature_watch",
                         "arguments": json.dumps(arguments)},
        }]
        self.chat_store.add_message(self.chat_id, "assistant", "",
                                    tool_calls=tool_calls)
        sub_id, error = watch_support.register_subscription(
            self.store, self.chat_id, "feature", target_id, "complete",
            call_id=call_id)
        self.assertIsNone(error)
        # The condition is met: mark it fired so delivery delivers it.
        with self.store._board() as conn:  # noqa: SLF001 - store seam
            conn.execute(
                "UPDATE watch_subscriptions SET status = 'fired', "
                "fired_at = ? WHERE id = ?", (time.time(), sub_id))
        return sub_id, target_id

    def _subscription(self, sub_id) -> dict:
        with self.store._board() as conn:  # noqa: SLF001 - store seam
            row = conn.execute(
                "SELECT * FROM watch_subscriptions WHERE id = ?",
                (sub_id,)).fetchone()
        return dict(row) if row else {}

    def _delivery(self, sub_id):
        sub = self._subscription(sub_id)
        # The delivery formatter reads the target's real fields (a
        # feature target needs ``status``/``title``), so pass the live
        # record, not a hand-built stub.
        target = self.store.get_feature(sub["target_id"])
        return self.dispatcher._start_delivery(sub, target)

    # -- tests -------------------------------------------------------------

    def test_idle_chat_resume_starts_one_turn_and_completes(self):
        sub_id, _target_id = self._seed_parked_watch()
        self._delivery(sub_id)
        # The resume ran: exactly one engine turn, no error state, the
        # delivery marker set, the banner published.
        self.assertTrue(poll_until(lambda: self._engine_runs, 5.0))
        self.assertEqual(self._engine_runs, [self.chat_id])
        turn = turn_manager_module.manager.get_turn(self.chat_id)
        self.assertIsNotNone(turn)
        self.assertTrue(poll_until(
            lambda: turn.state in ("completed", "error"), 5.0))
        self.assertEqual(turn.state, "completed", turn.error)
        # The delivery marker is set and the resume banner published.
        self.assertIsNotNone(self._subscription(sub_id)["delivered_at"])
        resumed = [e for e in self.emitted if e[1] == "watch_resumed"]
        self.assertEqual(len(resumed), 1)
        self.assertEqual(resumed[0][0], self.chat_id)

    def test_busy_chat_degrades_to_queue_without_collision(self):
        # A turn slipped in between the check and the resume: the
        # inner start raises ``TurnBusyError``, the delivery degrades
        # to the per-chat queue (the notification stays pending, the
        # completion hook drains it when the turn ends).
        sub_id, _target_id = self._seed_parked_watch()
        gate = threading.Event()

        def blocking_run(turn):
            gate.wait(5.0)
            turn.state = "completed"

        turn_manager_module.manager.start_turn(self.chat_id, blocking_run)
        self.assertTrue(poll_until(
            lambda: turn_manager_module.manager.is_running(self.chat_id)))
        try:
            self._delivery(sub_id)
            # Degrade path: queued, NOT delivered, no engine turn.
            self.assertIsNone(self._subscription(sub_id)["delivered_at"])
            with self.dispatcher._lock:
                pending = self.dispatcher._pending.get(self.chat_id, [])
            self.assertEqual(len(pending), 1)
            self.assertEqual(self._engine_runs, [])
        finally:
            gate.set()
            self.assertTrue(poll_until(
                lambda: not turn_manager_module.manager.is_running(
                    self.chat_id), 5.0))


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Shared fixture helpers for the watch dispatcher test modules.

Split out of ``test_watch_dispatcher.py`` to keep that module under the
file-size guardrail. The mixin owns the fixture lifecycle (real
``BoardStore`` + ``ChatStore`` in temp dirs, fake resume entry point,
real turn manager) and the small helpers the tests share: seeding
subscriptions, parking watch calls, and waiting for the dispatcher's
async work.

The chat engine is never invoked: the resume entry point is injected as
a fake (``resume_fn``), and the turn manager is the real one (the
serialization contract under test).
"""

from __future__ import annotations

import json
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

from ralphman.migrations import board_migrations  # noqa: E402,F401  (registers the schemas)
from ralphman.migrations import chat_migrations  # noqa: E402,F401  (registers the schemas)
import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
from ralphman.chat_support import turns as turn_manager_module  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_template import BoardTemplateMixin  # noqa: E402
from waiting import poll_until  # noqa: E402
from ralphman.chats import ChatStore  # noqa: E402
from ralphman.watch_dispatcher import WatchDispatcher  # noqa: E402
from tools.feature_board import watch_support  # noqa: E402


class WatchDispatcherFixtureMixin(BoardTemplateMixin):
    """Fixture lifecycle + shared helpers for watch dispatcher tests."""

    # The dispatcher's consumer thread and the turn workers touch the
    # board database concurrently: keep the production WAL default.
    template_journal_mode = None

    def setUp(self):
        super().setUp()
        # The durable event log points at this test's board db.
        self.log = events_log.EventLog(self.board_path)
        events_log.set_default_log(self.log)
        # A real chat store in the test's temp dir.
        self.chat_store = ChatStore(
            os.path.join(self.tmpdir, "chats.db"), journal_mode=None)
        # The resume entry point is injected as a fake: every
        # call is recorded; no engine, no network.
        self.resume_calls = []
        self.resume_lock = threading.Lock()

        def fake_resume(chat_id):
            with self.resume_lock:
                self.resume_calls.append(chat_id)

        # The module-global turn manager's stop-flag seam is
        # repointed at this test's chat store — the lazy default would
        # resolve ``paths.get_chat_store()`` (the production catalogue)
        # and leak stop flags across tests.
        self._orig_stop_store = turn_manager_module.manager._stop_store
        turn_manager_module.manager._stop_store = self.chat_store
        self._fake_resume = fake_resume
        # The chat-channel publish seam is injected as a recorder:
        # every ``emit_fn(chat_id, event_type, payload)`` call lands in
        # ``self.emitted``; no global SSE bus is touched by any test.
        self.emitted = []
        self.emit_lock = threading.Lock()

        def record_emit(chat_id, event_type, payload):
            with self.emit_lock:
                self.emitted.append(
                    (chat_id, event_type, dict(payload)))

        self.dispatcher = WatchDispatcher(
            self.store, self.chat_store, event_log=self.log,
            turn_manager=turn_manager_module.manager,
            resume_fn=fake_resume, emit_fn=record_emit,
            poll_interval=0.02)

    def tearDown(self):
        self.dispatcher.stop()
        turn_manager_module.manager.cancel_all()
        turn_manager_module.manager.wait_all(timeout=5.0)
        turn_manager_module.manager._turns.clear()
        turn_manager_module.manager._completions.clear()
        turn_manager_module.manager._stop_store = self._orig_stop_store
        self.chat_store.close()
        events_log.set_default_log(None)
        super().tearDown()

    # -- helpers -----------------------------------------------------------

    def make_chat(self) -> str:
        return self.chat_store.create_chat()["id"]

    def make_card(self, title="Card", column="todo", feature_id=None) -> dict:
        # Every card must be scoped to a feature; when the caller does
        # not supply one, create a fresh ``running`` feature so the
        # card is eligible by default.
        if not feature_id:
            feature_id = self.make_feature(status="running")["id"]
        return self.store.create_card(title, column=column,
                                      feature_id=feature_id)

    def make_feature(self, title="Feature", status="running") -> dict:
        return self.store.create_feature(title, status=status)

    def subscribe(self, chat_id, kind, target_id, condition=None,
                  call_id=None):
        sub_id, error = watch_support.register_subscription(
            self.store, chat_id, kind, target_id, condition,
            call_id=call_id)
        self.assertIsNone(error)
        return sub_id

    def park_watch_call(self, chat_id, sub_id, kind, target_id,
                        condition=None, call_id=None):
        """Persist the parked turn's dangling watch call.

        Watch parking: the engine parks the turn on the watch call — the
        assistant message carrying the call is stored with NO tool
        result. Delivery appends the real result against this same
        call_id, so the tests seed the call the way the engine would.
        """
        call_id = call_id or ("watch_%08x" % sub_id)
        if kind == "goal":
            arguments = {"goal_id": target_id, "until": condition}
        else:
            arguments = {"feature_id": target_id, "until": condition}
        tool_calls = [{
            "id": call_id,
            "type": "function",
            "function": {
                "name": "goal_watch" if kind == "goal" else "feature_watch",
                "arguments": json.dumps(arguments),
            },
        }]
        self.chat_store.add_message(chat_id, "assistant", "",
                                    tool_calls=tool_calls)
        return call_id

    def subscription(self, sub_id) -> dict:
        with self.store._board() as conn:  # noqa: SLF001
            row = conn.execute(
                "SELECT * FROM watch_subscriptions WHERE id = ?",
                (sub_id,)).fetchone()
        return dict(row)

    def wait_for(self, predicate, timeout: float = 5.0) -> bool:
        return poll_until(predicate, timeout)

    def wait_for_turn_end(self, chat_id, timeout: float = 5.0) -> bool:
        return self.wait_for(
            lambda: not turn_manager_module.manager.is_running(chat_id),
            timeout)

    def consume(self) -> int:
        """Run one consumer pass synchronously (the hook path)."""
        return self.dispatcher.consume_once()

    def flush_seed_events(self) -> None:
        """Ack the seed rows a test's ``make_card``/``make_feature`` left.

        The store publishes a ``card_created`` / ``feature_created``
        row for every create, so seeding a card in a test leaves a
        pending row behind. Tests that count consumed rows per pass
        call this right after seeding so the counted pass only sees
        the events the test itself produces. Synchronous, before any
        test action — it cannot race the dispatcher's thread.
        """
        self.dispatcher.consume_once()

    def start_blocking_turn(self, chat_id, gate: threading.Event):
        """Start a turn for ``chat_id`` that blocks until ``gate`` is set."""
        def run(turn):
            gate.wait(5.0)
            turn.state = "completed"
        turn_manager_module.manager.start_turn(chat_id, run)
        self.assertTrue(self.wait_for(
            lambda: turn_manager_module.manager.is_running(chat_id)))

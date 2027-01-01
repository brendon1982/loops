#!/usr/bin/env python3
"""Spawn-path wiring tests for mid-turn injection.

The engine-boundary rules (where the seams may fire) live in
``test_chat_engine_injection``; this module covers the *wiring*: that
``chat_api.turns._run_engine_turn`` — the single call site for
``run_chat_turn``, used by both ``send_chat_message`` (via
``_spawn_turn``) and the dispatcher's batch spawn
(``queue_dispatch._spawn_queued`` -> ``_spawn_turn``) — hands the
engine the store's real ``drain_queued`` helper and the turn manager's
``clear_stop``, so a rename or a dropped wiring fails here.

Run with:  python -m pytest ralphman/tests/chat_engine/test_chat_spawn_injection_wiring.py
"""

import os
import sys
import threading
import unittest
import unittest.mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Per-module guards (network + chat-store flush), installed below.
from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import ralphman.chat_engine  # noqa: E402
chat_engine = ralphman.chat_engine  # noqa: F811
from chat_engine_helpers import (  # noqa: E402
    ChatEngineTestCase,
    fake_chat_fn,
)

#: A full settings block for ``_run_engine_turn`` (it reads every
#: engine knob from the settings dict).
_SETTINGS = {
    "model": "test-model",
    "baseUrl": "http://127.0.0.1:8080/v1",
    "maxIterations": 100,
    "maxSteps": 250,
    "commandTimeout": 120,
    "maxOutput": 102400,
    "maxTokens": 1024,
    "pollInterval": 0.01,
    "killGraceTimeout": 1,
    "taskkillTimeout": 1,
    "maxWriteSize": 1024,
    "maxEditHunks": 10,
    "readImageMaxSizeMB": 10,
    "boardQueryLimit": 100,
    "boardSearchLimit": 100,
    "searchSkipDirs": [".git"],
    "searchContextLines": 3,
    "searchMaxMatches": 50,
    "searchLineMaxChars": 500,
    "contextWindow": 128000,
}


def _write_call(call_id):
    """One ``write_file`` tool call with content unique per call id."""
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": "write_file",
                     "arguments": '{"path": "note_%s.txt", "content": "%s"}'
                     % (call_id, call_id)},
    }


class SpawnPathInjectionTest(ChatEngineTestCase):
    """``_run_engine_turn`` wires the engine seams to the real queue."""

    def setUp(self):
        super().setUp()
        # ``chat_api`` must be imported first: ``chat_api.turns`` is
        # re-exported by it, and importing the child module directly
        # first hits a partial-initialization cycle.
        import ralphman.chat_api  # noqa: F401
        from ralphman.chat_api import turns as chat_api_turns  # noqa: F811
        from ralphman.chat_support import turns as turn_manager_module
        self._turns_module = turn_manager_module
        # The wired ``clear_stop_flag`` looks ``turn_manager_module.manager``
        # up through the module attribute on every injection, so a fresh
        # manager swapped onto it is what the wired seam hits. Its stop
        # flag is backed by this test's store (ChatEngineTestCase
        # redirects ``paths.get_chat_store``), never the live data dir.
        self._orig_manager = turn_manager_module.manager
        turn_manager_module.manager = turn_manager_module.TurnManager(
            stop_store=self.store)
        # The wired emit publishes on the bus; the test substitutes a
        # recorder so no subscriber (and no global bus state) is touched.
        self._events = []
        self._patcher = unittest.mock.patch.object(
            chat_api_turns.event_bus_module.bus, "publish",
            lambda chat_id, event_type, payload:
            self._events.append((event_type, payload)))
        self._patcher.start()

    def tearDown(self):
        self._patcher.stop()
        self._turns_module.manager = self._orig_manager
        super().tearDown()

    def _engine_kwargs(self):
        """Capture the kwargs block ``_run_engine_turn`` builds.

        The engine is replaced by a recorder; the kwargs captured are
        what the seam tests below exercise directly.
        """
        import ralphman.chat_api  # noqa: F401 (import order — see setUp)
        from ralphman.chat_api import turns as chat_api_turns  # noqa: F811
        captured = {}

        class _Turn:
            cancel = threading.Event()

        def record_engine(**kwargs):
            captured.update(kwargs)
            return {"reply": "ok"}

        original = chat_api_turns.chat_engine.run_chat_turn
        chat_api_turns.chat_engine.run_chat_turn = record_engine
        try:
            chat_api_turns._run_engine_turn(
                self.store, self.chat["id"], "hello",
                _SETTINGS, self.shell, self.shell_kind, _Turn())
        finally:
            chat_api_turns.chat_engine.run_chat_turn = original
        return captured

    def test_wired_drain_queued_pops_the_real_store_queue(self):
        # The seam the spawn path injects is the store's shared
        # delivery helper: rows pop in insertion order, the queue is
        # empty afterwards, and an empty queue yields [].
        self.store.enqueue(self.chat["id"], "first")
        self.store.enqueue(self.chat["id"], "second")
        captured = self._engine_kwargs()
        drain = captured["drain_queued"]
        self.assertEqual([r["text"] for r in drain()],
                         ["first", "second"])
        # The queue is drained: a second call returns nothing, and the
        # store's own view agrees the queue is empty.
        self.assertEqual(drain(), [])
        self.assertEqual(self.store.list_queued(self.chat["id"]), [])

    def test_wired_clear_stop_flag_clears_the_chats_stop_flag(self):
        # The stop-flag clearing lives in ONE owner (the engine seam
        # calls this hook once per injected batch); the spawn path's
        # wiring points it at the turn manager's per-chat flag.
        captured = self._engine_kwargs()
        clear = captured["clear_stop_flag"]
        self._turns_module.manager.set_stop(self.chat["id"])
        self.assertTrue(self._turns_module.manager.is_stop_set(
            self.chat["id"]))
        clear()
        self.assertFalse(self._turns_module.manager.is_stop_set(
            self.chat["id"]))

    def test_wired_seam_drives_the_engine_end_to_end(self):
        # One model call with a two-call tool batch, then a reply. Both
        # messages ride the REAL queue (enqueued through the store,
        # exactly like the busy-send path) and are injected through
        # the WIRED drain: after the batch, in order, persisted, and
        # seen by the model's second call — the model finished the
        # turn having read them.
        responses = [
            {"content": "", "tool_calls": [
                _write_call("call1"), _write_call("call2")]},
            {"content": "done"},
        ]
        _chat_fn, calls = fake_chat_fn(responses)

        def enqueuing_chat_fn(base_url, api_key, model, messages, **kwargs):
            calls["count"] += 1
            calls["all_messages"].append(list(messages))
            if calls["count"] == 1:
                # "Enqueued" while the first model call is in flight
                # (the engine polls only at boundaries, so nothing
                # runs between the call's return and the post-batch
                # drain).
                self.store.enqueue(self.chat["id"], "first")
                self.store.enqueue(self.chat["id"], "second")
            return responses[min(calls["count"] - 1, len(responses) - 1)]

        captured = self._engine_kwargs()
        result = chat_engine.run_chat_turn(
            store=self.store,
            chat_id=self.chat["id"],
            user_text="hello",
            settings=_SETTINGS,
            workspace=self.tmpdir,
            shell=self.shell,
            shell_kind=self.shell_kind,
            command_timeout=30,
            max_output=102400,
            poll_interval=0.01,
            chat_fn=enqueuing_chat_fn,
            emit=lambda event_type, payload: self._events.append(
                (event_type, payload)),
            drain_queued=captured["drain_queued"],
            clear_stop_flag=captured["clear_stop_flag"])

        self.assertEqual(result["reply"], "done")
        # Both injected messages persisted as user messages and
        # reached the transcript as ``message`` events (the engine's
        # _add path — the bus events the live transcript renders).
        self.assertEqual(
            [m["content"] for m in self.store.list_messages(
                self.chat["id"]) if m["role"] == "user"],
            ["hello", "first", "second"])
        message_events = [p for t, p in self._events if t == "message"]
        user_texts = [p["content"] for p in message_events
                      if p.get("role") == "user"]
        self.assertEqual(user_texts, ["hello", "first", "second"])
        # The model's second call saw both messages after the results.
        second_call = [m for m in calls["all_messages"][1]
                       if m["role"] == "user"]
        self.assertEqual([m["content"] for m in second_call],
                         ["hello", "first", "second"])
        # The queue is empty: the end-of-turn drain has nothing left.
        self.assertEqual(self.store.list_queued(self.chat["id"]), [])


if __name__ == "__main__":
    unittest.main()

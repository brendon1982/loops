#!/usr/bin/env python3
"""The parkable-call seam (ralphman/chat_engine/park.py).

The seam generalizes "watch parking": a registry of tool names whose
calls park the turn (:data:`PARKABLE_TOOL_NAMES`) and history helpers
that operate on the SET of dangling parkable calls (N per chat, not
just the first). Covered here:

* the history helpers over a history with TWO dangling calls of
  DIFFERENT parkable names: :func:`dangling_parkable_calls` returns
  both (in announcement order); the watch-only subset returns the
  watch-named one; the orphan complement returns the rest;
* the seam is exercised with a test-registered fake parkable tool
  through the batch executor's dispatch path: a mixed batch of parkable
  (watch + fake) and normal calls still parks, the parkable calls stay
  dangling and the normal call's result persists;
* the turn-start orphan repair still ignores parkable calls when the
  registry carries an extra (fake) member.

The model is faked via the ``chat_fn`` injection point; tool execution
uses the real chat tool registry (``tools.chat_registry``) against a
temporary workspace.

Run with:  python -m unittest ralphman.tests.test_park_seam -v
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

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


import chat_engine  # noqa: E402
import chat_engine.park as park  # noqa: E402
import chat_engine.tool_batch as tool_batch  # noqa: E402
import tools.chat_registry as chat_registry  # noqa: E402
from chat_engine_helpers import (  # noqa: E402
    ChatEngineTestCase,
    fake_chat_fn,
)

FAKE_PARKABLE = "test_fake_parkable"


def _announce(call_id, name, arguments="{}"):
    """One assistant tool-call announcement."""
    return {"id": call_id, "type": "function",
            "function": {"name": name, "arguments": arguments}}


class ParkHistorySeamTest(unittest.TestCase):
    """The helpers over a history with TWO dangling parkable calls."""

    def test_two_dangling_calls_of_different_parkable_names(self):
        history = [
            {"role": "user", "content": "watch both"},
            {"role": "assistant", "content": "",
             "tool_calls": [_announce("call_watch", "goal_watch"),
                            _announce("call_normal", "run_command")]},
            {"role": "assistant", "content": "",
             "tool_calls": [_announce("call_parkable2", FAKE_PARKABLE)]},
        ]
        with _registry_patched():
            # A test-registered fake parkable member exercises the
            # seam with a name that is not a watch tool.
            ids = [c["id"] for c in park.dangling_parkable_calls(history)]
            self.assertEqual(ids, ["call_watch", "call_parkable2"])
            watch_ids = [c["id"] for c in park.dangling_watch_calls(history)]
            self.assertEqual(watch_ids, ["call_watch"])
            orphan_ids = [c["id"] for c in park.orphan_tool_calls(history)]
            self.assertEqual(orphan_ids, ["call_normal"])

    def test_answered_calls_are_not_dangling(self):
        history = [
            {"role": "assistant", "content": "",
             "tool_calls": [_announce("call_watch", "goal_watch"),
                            _announce("call_parkable2", FAKE_PARKABLE)]},
            {"role": "tool", "content": "delivered",
             "tool_call_id": "call_watch"},
        ]
        with _registry_patched():
            ids = [c["id"] for c in park.dangling_parkable_calls(history)]
            self.assertEqual(ids, ["call_parkable2"])


class _registry_patched:
    """Patch the park registry with the fake parkable name.

    Restores the original tuple on exit — the production registry is
    never permanently altered (the seam's members are the watch tools
    until the wiring goal adds more).
    """

    def __enter__(self):
        self._original = park.PARKABLE_TOOL_NAMES
        park.PARKABLE_TOOL_NAMES = self._original + (FAKE_PARKABLE,)
        return self

    def __exit__(self, *exc):
        park.PARKABLE_TOOL_NAMES = self._original
        return False


class ParkBatchDecisionTest(ChatEngineTestCase):
    """The batch executor's park decision over a mixed batch."""

    def test_mixed_parkable_and_normal_batch_parks(self):
        # The batch carries BOTH a watch call and the test-registered
        # fake parkable call plus a normal call: the park decision
        # keys on the registry, so the mixed batch still parks; both
        # parkable calls stay dangling and the normal call's result
        # persists.
        self.store.add_message(self.chat["id"], "user", "watch these")
        self.store.add_message(
            self.chat["id"], "assistant", "",
            tool_calls=[_announce("call_watch", "goal_watch",
                                  '{"goal_id": "", "until": "done"}'),
                        _announce("call_normal", "write_file",
                                  '{"path": "note.txt", "content": "hi"}'),
                        _announce("call_fake", FAKE_PARKABLE)])
        messages = self.store.list_messages(self.chat["id"])
        history = messages
        view = [{"role": m["role"], "content": m.get("content") or ""}
                for m in messages if m["role"] != "system"]

        def add_message(role, content, **kwargs):
            return self.store.add_message(
                self.chat["id"], role, content, **kwargs)

        def fake_execute_tool(name, arguments, **kwargs):
            # The registry has no handler for the fake parkable name:
            # returning a stand-in outcome keeps the batch on its
            # normal path (the park decision reads the registry, not
            # the dispatch result).
            class _Outcome:
                result = "registered"
                images = None
            return _Outcome()

        original_execute = tool_batch._execute_tool
        tool_batch._execute_tool = fake_execute_tool
        try:
            with _registry_patched():
                run_batch = tool_batch.make_batch_executor(
                    store=self.store, chat_id=self.chat["id"],
                    settings={}, messages=view, workspace=self.tmpdir,
                    shell=self.shell, shell_kind=self.shell_kind,
                    command_timeout=30, max_output=102400,
                    add_message=add_message,
                    emit=lambda event_type, payload: None,
                    tool_kwargs_fn=lambda call_id: {},
                    thresholds=None, duplicate_states={},
                    tool_result_images=False,
                    should_cancel=lambda: False,
                    refresh_history=lambda: None,
                    rebuild_messages=lambda history: list(history),
                    state_box={"compactions": []})
                outcome = run_batch(history[-1]["tool_calls"])
        finally:
            tool_batch._execute_tool = original_execute

        self.assertTrue(outcome.get("parked"))
        # The normal call's result persisted; neither parkable call
        # got one.
        stored = self.store.list_messages(self.chat["id"])
        tool_results = [m for m in stored if m["role"] == "tool"]
        self.assertEqual([m["tool_call_id"] for m in tool_results],
                         ["call_normal"])

    def _run_batch_with(self, tool_calls, execute, duplicate_states=None,
                        thresholds=None):
        """Build a batch executor with ``execute`` swapped in."""
        chat_id = self.chat["id"]
        messages = self.store.list_messages(chat_id)
        view = [{"role": m["role"], "content": m.get("content") or ""}
                for m in messages if m["role"] != "system"]

        def add_message(role, content, **kwargs):
            return self.store.add_message(chat_id, role, content, **kwargs)

        original_execute = tool_batch._execute_tool
        tool_batch._execute_tool = execute
        try:
            run_batch = tool_batch.make_batch_executor(
                store=self.store, chat_id=chat_id,
                settings={}, messages=view, workspace=self.tmpdir,
                shell=self.shell, shell_kind=self.shell_kind,
                command_timeout=30, max_output=102400,
                add_message=add_message,
                emit=lambda event_type, payload: None,
                tool_kwargs_fn=lambda call_id: {},
                thresholds=thresholds, duplicate_states=duplicate_states or {},
                tool_result_images=False,
                should_cancel=lambda: False,
                refresh_history=lambda: None,
                rebuild_messages=lambda history: list(history),
                state_box={"compactions": []})
            return run_batch(tool_calls)
        finally:
            tool_batch._execute_tool = original_execute

    def test_error_parkable_result_does_not_park(self):
        # A parkable call whose execution comes back as an ``error:``
        # string does NOT park: the result persists and the turn
        # continues. Otherwise the call would dangle on a delivery
        # that can never arrive (a failed subagent spawn must not
        # wedge the chat).
        chat_id = self.chat["id"]
        self.store.add_message(
            chat_id, "assistant", "",
            tool_calls=[_announce("call_subagent", "subagent",
                                  '{"brief": "do the thing"}')])

        def fake_execute_tool(name, arguments, **kwargs):
            class _Outcome:
                result = "error: RuntimeError: db down"
                images = None
            return _Outcome()

        outcome = self._run_batch_with(
            self.store.list_messages(chat_id)[-1]["tool_calls"],
            fake_execute_tool)
        self.assertFalse(outcome.get("parked"))
        stored = self.store.list_messages(chat_id)
        tool_results = [m for m in stored if m["role"] == "tool"]
        self.assertEqual([m["tool_call_id"] for m in tool_results],
                         ["call_subagent"])
        self.assertIn("error: RuntimeError", tool_results[0]["content"])

    def test_blocked_parkable_call_does_not_park(self):
        # A parkable call BLOCKED by the duplicate ladder never
        # executes and never parks: the block text persists and the
        # turn continues with the reflection. A chat wedged on a
        # blocked call's dangling announcement would never drain.
        chat_id = self.chat["id"]
        self.store.add_message(
            chat_id, "assistant", "",
            tool_calls=[_announce("call_sub", "subagent",
                                  '{"brief": "same brief"}')])
        self.store.add_message(
            chat_id, "assistant", "",
            tool_calls=[_announce("call_sub2", "subagent",
                                  '{"brief": "same brief"}')])

        def fake_execute_tool(name, arguments, **kwargs):
            class _Outcome:
                result = "ok"
                images = None
            return _Outcome()

        # Pre-seed the ladder so the FIRST call of the batch already
        # sits at the block rung: ``same_count`` at ``block_at - 1``
        # evaluates to block without executing. The thresholds and
        # the state map are injected directly (no module patching).
        from shared.duplicates import (
            DuplicateState,
            DuplicateThresholds,
            command_key,
        )
        batch = self.store.list_messages(chat_id)[-1]["tool_calls"]
        arguments = json.loads(batch[0]["function"]["arguments"])
        states = {command_key("subagent", arguments,
                              shell_kind="sh"): DuplicateState(
                                  last_result=None, same_count=2,
                                  blocked_count=0)}
        outcome = self._run_batch_with(
            batch, fake_execute_tool,
            duplicate_states=states,
            thresholds=DuplicateThresholds(warn_at=2, block_at=3,
                                           stop_at=99))
        self.assertFalse(outcome.get("parked"))
        stored = self.store.list_messages(chat_id)
        tool_results = [m for m in stored if m["role"] == "tool"]
        # The block text persisted against the call; no delivery can
        # arrive for it.
        self.assertEqual([m["tool_call_id"] for m in tool_results],
                         ["call_sub2"])

    def test_orphan_repair_ignores_parkable_calls(self):
        # The turn-start guard keys on the same seam: with the fake
        # name registered as parkable, a dangling fake call is a
        # parking signal (left alone) while the normal orphan is
        # repaired.
        chat_id = self.chat["id"]
        self.store.add_message(
            chat_id, "assistant", "",
            tool_calls=[_announce("call_normal", "run_command",
                                  '{"command": "echo hi"}'),
                        _announce("call_fake", FAKE_PARKABLE)])
        with _registry_patched():
            repaired = park.orphan_tool_calls(self.store.list_messages(chat_id))
        self.assertEqual([c["id"] for c in repaired], ["call_normal"])


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Turn-start orphan guard: dangling non-watch tool calls are repaired.

The confirmed producer is a user Stop mid tool batch: the announced
``tool_calls`` are persisted before the batch runs, the per-call cancel
check raises TurnCancelled before any result is persisted, and the
cancel handler only marks the turn cancelled — the transcript keeps a
dangling ``tool_calls`` entry. The next turn's API view must still be
well-formed, so ``run_chat_turn`` repairs every dangling non-watch call
with a placeholder result BEFORE the first model call.

Covered here:

* the mid-batch cancel reproduction (Stop between the announce and the
  batch) leaves the orphan shape in the store;
* the next turn persists placeholder results for every orphan, the
  model call sees a well-formed API view, and the turn completes;
* dangling watch calls are NEVER repaired (the parking signal);
* a well-formed history is untouched (no placeholder writes).

The model is faked via the ``chat_fn`` injection point.

Run with:  python -m unittest ralphman.tests.test_turn_orphan_guard -v
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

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
from ralphman.chat_engine.repair import ORPHAN_CALL_RESULT  # noqa: E402
from db_template import ChatTemplateMixin  # noqa: E402

SETTINGS = {
    "model": "test-model",
    "baseUrl": "http://127.0.0.1:8080/v1",
    "commandTimeout": 120,
    "maxOutput": 102400,
}


def fake_chat_fn(responses):
    """Build a chat_fn that returns the given responses in order."""
    calls = {"count": 0, "messages": []}

    def chat_fn(base_url, api_key, model, messages, **kwargs):
        calls["count"] += 1
        calls["messages"] = list(messages)
        return responses[min(calls["count"] - 1, len(responses) - 1)]

    return chat_fn, calls


def announce_call(call_id, name="run_command", arguments='{"command": "echo hi"}'):
    """One assistant tool-call announcement (the pre-batch persist)."""
    return [{"id": call_id, "type": "function",
             "function": {"name": name, "arguments": arguments}}]


class OrphanGuardTest(ChatTemplateMixin, unittest.TestCase):

    def setUp(self):
        # Per-test copy of the pre-migrated chat catalogue plus an
        # opened store over it (``ChatTemplateMixin`` — the schema
        # migration runs once per class, not per test).
        super().setUp()
        self.chat = self.store.create_chat("Orphan")
        self.shell = ["sh", "-c"] if os.name != "nt" else ["cmd", "/c"]
        self.shell_kind = "posix" if os.name != "nt" else "cmd"

    def _turn(self, chat_fn, **overrides):
        kwargs = {
            "store": self.store,
            "chat_id": self.chat["id"],
            "user_text": None,
            "settings": SETTINGS,
            "workspace": self.tmpdir,
            "shell": self.shell,
            "shell_kind": self.shell_kind,
            "command_timeout": 30,
            "max_output": 102400,
            "chat_fn": chat_fn,
        }
        kwargs.update(overrides)
        return chat_engine.run_chat_turn(**kwargs)

    def test_mid_batch_cancel_leaves_orphan_and_next_turn_repairs(self):
        # The reproduction: an announced assistant batch whose results
        # never landed — the exact shape a user Stop mid-batch produces.
        # (The cancel path raises before the batch runs, so no result is
        # persisted for the announced calls; the announcement is already
        # in the store. Seeded here directly: running the cancelled turn
        # through this harness would immediately trip the turn-start
        # guard that repairs the same shape.)
        chat_id = self.chat["id"]
        self.store.add_message(chat_id, "user", "run it")
        self.store.add_message(
            chat_id, "assistant", "Announced.",
            tool_calls=announce_call("call_a") + announce_call("call_b"))
        stored = self.store.list_messages(chat_id)
        self.assertEqual([m["role"] for m in stored],
                         ["user", "assistant"])

        # The next turn repairs before the first model call: every
        # orphan gets a persisted placeholder result and the API view
        # the model sees is well-formed (each tool_calls entry answered
        # by a matching tool result).
        chat_fn, calls = fake_chat_fn([{"content": "resuming"}])
        result = self._turn(chat_fn, user_text="what happened?")
        self.assertEqual(result["reply"], "resuming")
        self.assertEqual(calls["count"], 1)
        api = calls["messages"]
        roles = [m["role"] for m in api]
        self.assertEqual(roles[:4], ["system", "user", "assistant", "tool"])
        # Every announced call id has a matching tool result in the view.
        announced = [c["id"] for m in api if m["role"] == "assistant"
                     for c in (m.get("tool_calls") or [])]
        answered = [m["tool_call_id"] for m in api if m["role"] == "tool"]
        self.assertEqual(sorted(announced), sorted(answered))
        # Every placeholder result carries the cancellation wording.
        placeholders = [m for m in api if m["role"] == "tool"]
        self.assertEqual(len(placeholders), 2)
        for m in placeholders:
            self.assertEqual(m["content"], ORPHAN_CALL_RESULT)
        # The placeholders are durable: appended to the store, not an
        # API-view-only trick.
        stored = self.store.list_messages(chat_id)
        self.assertEqual([m["role"] for m in stored],
                         ["user", "assistant", "tool", "tool",
                          "user", "assistant"])
        for m in stored[2:4]:
            self.assertEqual(m["content"], ORPHAN_CALL_RESULT)

    def test_watch_calls_are_never_repaired(self):
        # A dangling watch call is the parking signal: the guard must
        # leave it alone (the dispatcher answers it with the real
        # result), while non-watch orphans in the same history are
        # still repaired.
        chat_id = self.chat["id"]
        self.store.add_message(
            chat_id, "assistant", "",
            tool_calls=announce_call("call_a")
            + announce_call("watch_park1", name="goal_watch",
                            arguments='{"goal_id": "g1", "until": "done"}'))

        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn)

        # Only the non-watch orphan was repaired.
        api = calls["messages"]
        answered = [m["tool_call_id"] for m in api if m["role"] == "tool"]
        self.assertEqual(answered, ["call_a"])
        stored = self.store.list_messages(chat_id)
        tool_results = [m for m in stored if m["role"] == "tool"]
        self.assertEqual(len(tool_results), 1)
        self.assertEqual(tool_results[0]["tool_call_id"], "call_a")

    def test_well_formed_history_is_untouched(self):
        # No orphans: the guard writes nothing and the turn proceeds.
        chat_id = self.chat["id"]
        self.store.add_message(
            chat_id, "assistant", "",
            tool_calls=announce_call("call_a"))
        self.store.add_message(chat_id, "tool", "done",
                               tool_call_id="call_a")

        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn, user_text="next")

        stored = self.store.list_messages(chat_id)
        self.assertEqual([m["role"] for m in stored],
                         ["assistant", "tool", "user", "assistant"])
        # No placeholder wording anywhere in the stored transcript.
        for m in stored:
            self.assertNotIn(ORPHAN_CALL_RESULT, m["content"])
        self.assertEqual(calls["count"], 1)


if __name__ == "__main__":
    unittest.main()

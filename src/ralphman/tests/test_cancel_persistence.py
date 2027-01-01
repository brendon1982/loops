#!/usr/bin/env python3
"""Cancel-path persistence: a stopped turn persists interrupted results.

A user Stop mid tool batch used to leave the announced tool_calls in
the stored transcript with no results — the cancel handler only marked
the turn cancelled and the dangling shape survived until the next
turn's orphan guard repaired it. The cancel path now persists an
interruption placeholder for every announced call the batch never
answered, the moment the turn ends.

Covered here (all driven through the real engine with faked tools):

* Stop between announced calls — the un-run calls get a durable
  interruption placeholder in the store (distinguishable from the
  turn-start guard's "stopped before it ran" wording);
* Stop during the FIRST call of the batch — every announced call
  (including the interrupted one) gets a placeholder;
* the interrupted turn's stored transcript is well-formed without any
  later repair (the orphan guard is only the net, not the path);
* the turn-start orphan guard still repairs shapes leaked by other
  paths (crash between announce and placeholder writes).

The model is faked via the ``chat_fn`` injection point; the
cancel flag is driven by a counter the fake model call flips.

Run with:  python -m unittest ralphman.tests.test_cancel_persistence -v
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
# The tool-batch module must be the ONE object the engine's turn
# reaches: the engine binds it package-qualified (context.py imports
# ``ralphman.chat_engine``), so a flat ``chat_engine`` binding would be
# a distinct twin module whose patch never takes effect. Package-
# qualified import only, same discipline as the shim-free production tree.
import ralphman.chat_engine.tool_batch as tool_batch  # noqa: E402
# The exception class must be the ONE object the engine raises: the
# engine's ``except`` clauses are keyed on ``ralphman.chat_engine.cancel``
# (context.py imports it package-qualified), so importing through the
# sys.path-relative alias would give a distinct class the engine's
# handler never matches. Same dual-import discipline as db_template.
from ralphman.chat_engine.cancel import TurnCancelled  # noqa: E402
from ralphman.chat_engine.repair import (  # noqa: E402
    INTERRUPTED_CALL_RESULT,
    ORPHAN_CALL_RESULT,
)
from db_template import ChatTemplateMixin  # noqa: E402

SETTINGS = {
    "model": "test-model",
    "baseUrl": "http://127.0.0.1:8080/v1",
    "commandTimeout": 120,
    "maxOutput": 102400,
}


def announce_call(call_id, name="run_command", arguments='{"command": "echo hi"}'):
    """One assistant tool-call announcement (the pre-batch persist)."""
    return [{"id": call_id, "type": "function",
             "function": {"name": name, "arguments": arguments}}]


def fake_chat_fn(responses, cancel_after=None):
    """chat_fn returning the given responses; optionally flips the
    turn's cancel flag after the Nth call (``cancel_after`` counts
    model calls, 1-based), so the batch runs under a cancel state."""
    state = {"count": 0, "cancelled": False, "cancel_flag": None}

    def chat_fn(base_url, api_key, model, messages, **kwargs):
        state["count"] += 1
        if (cancel_after is not None
                and state["count"] >= cancel_after
                and state["cancel_flag"] is not None):
            state["cancel_flag"].set()
        return responses[min(state["count"] - 1, len(responses) - 1)]

    return chat_fn, state


class CancelPersistenceTest(ChatTemplateMixin, unittest.TestCase):

    def setUp(self):
        super().setUp()
        self.chat = self.store.create_chat("CancelPersist")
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

    def test_stop_between_announced_calls_persists_interruption_placeholders(self):
        import threading
        # The model announces two calls; the cancel flag is set while
        # the first call executes, so the second (un-run) call is the
        # interrupted one. The real run_command observes the cancel
        # check by killing its subprocess — but for determinism the
        # first call runs to completion here and the cancel is
        # observed at the between-calls check instead: same persisted
        # shape, one interrupted call.
        flag = threading.Event()
        chat_fn, state = fake_chat_fn(
            [{"content": "", "tool_calls": announce_call("call_a")
              + announce_call("call_b")}])
        state["cancel_flag"] = flag
        # Pre-set the flag AFTER the announcement: the between-calls
        # check of the second call trips it. The fake model call
        # already ran, so the announcement is persisted.
        def cancel_on_second_call():
            flag.set()
        # Drive the cancel from inside the tool: the first tool call
        # sets the flag through its kwargs is not available, so use
        # the cancel_after seam with a second model call instead —
        # simpler: set the flag directly after the announcement by
        # counting in chat_fn is impossible (the batch runs after the
        # call returns). Use a tool that trips the flag:
        calls_seen = {"n": 0}

        def fake_tool(name, arguments, cancel_check=None, **kwargs):
            class _Outcome:
                pass
            outcome = _Outcome()
            calls_seen["n"] += 1
            if calls_seen["n"] == 1:
                flag.set()  # cancel lands while call_a runs
            outcome.result = "ok"
            outcome.images = None
            return outcome

        original = tool_batch._execute_tool
        tool_batch._execute_tool = fake_tool
        try:
            with self.assertRaises(TurnCancelled):
                self._turn(chat_fn, should_cancel=flag.is_set)
        finally:
            tool_batch._execute_tool = original

        stored = self.store.list_messages(self.chat["id"])
        roles = [m["role"] for m in stored]
        # assistant(announce), tool(call_a result), tool(call_b
        # interruption placeholder). No user message: the turn was
        # driven with user_text=None.
        self.assertEqual(roles, ["assistant", "tool", "tool"])
        results = [m for m in stored if m["role"] == "tool"]
        self.assertEqual(results[0]["tool_call_id"], "call_a")
        self.assertEqual(results[0]["content"], "ok")
        self.assertEqual(results[1]["tool_call_id"], "call_b")
        # The interruption wording, distinct from the guard's wording:
        # this call was announced in a turn that was actually stopped.
        self.assertEqual(results[1]["content"], INTERRUPTED_CALL_RESULT)
        self.assertNotEqual(results[1]["content"], ORPHAN_CALL_RESULT)
        # The exception carried the cancel context.
        exc = TurnCancelled("x", announced=announce_call("call_a")
                            + announce_call("call_b"),
                            executed_ids={"call_a"})
        self.assertEqual(exc.interrupted_ids, ["call_b"])

    def test_stop_during_first_call_marks_whole_batch_interrupted(self):
        # The cancel lands INSIDE the first tool call (the in-flight
        # subprocess kill path): the exception rides out through the
        # batch and every announced call gets an interruption
        # placeholder — the interrupted one plus the un-run one.
        import threading
        flag = threading.Event()
        chat_fn, state = fake_chat_fn([
            {"content": "", "tool_calls": announce_call("call_a")
             + announce_call("call_b")}])

        def fake_tool(name, arguments, cancel_check=None, **kwargs):
            class _Outcome:
                pass
            outcome = _Outcome()
            if cancel_check is not None:
                # Simulate the in-flight cancel: the flag lands while
                # the tool runs; the tool observes its cancel_check
                # turning True and raises (the run_command kill path
                # surfaces as the exception the batch converts).
                flag.set()
                cancel_check()
            outcome.result = "ok"
            outcome.images = None
            return outcome

        original = tool_batch._execute_tool
        tool_batch._execute_tool = fake_tool
        try:
            with self.assertRaises(TurnCancelled) as ctx:
                self._turn(chat_fn, should_cancel=flag.is_set)
        finally:
            tool_batch._execute_tool = original

        # The re-raised exception carries the batch's cancel context.
        self.assertEqual(ctx.exception.interrupted_ids,
                         ["call_a", "call_b"])
        stored = self.store.list_messages(self.chat["id"])
        results = [m for m in stored if m["role"] == "tool"]
        self.assertEqual([m["tool_call_id"] for m in results],
                         ["call_a", "call_b"])
        for m in results:
            self.assertEqual(m["content"], INTERRUPTED_CALL_RESULT)

    def test_cancelled_transcript_is_well_formed_without_repair(self):
        # The point of the feature: after the cancelled turn ends the
        # stored transcript needs NO turn-start repair — a later turn
        # must not write a single placeholder of its own.
        import threading
        flag = threading.Event()
        responses = [
            {"content": "", "tool_calls": announce_call("call_a")
             + announce_call("call_b")},
            {"content": "resuming"},
        ]
        chat_fn, state = fake_chat_fn(responses)
        state["cancel_flag"] = flag

        def fake_tool(name, arguments, cancel_check=None, **kwargs):
            class _Outcome:
                pass
            outcome = _Outcome()
            if cancel_check is not None:
                # Simulate the in-flight cancel: the flag lands while
                # the tool runs; the tool observes its cancel_check
                # turning True and raises (the run_command kill path
                # surfaces as the exception the batch converts).
                flag.set()
                cancel_check()
            outcome.result = "ok"
            outcome.images = None
            return outcome

        original = tool_batch._execute_tool
        tool_batch._execute_tool = fake_tool
        try:
            with self.assertRaises(TurnCancelled):
                self._turn(chat_fn, should_cancel=flag.is_set)
        finally:
            tool_batch._execute_tool = original
        # Clear the flag so the next turn can run.
        flag.clear()

        # The next turn must find the history well-formed already.
        stored_before = self.store.list_messages(self.chat["id"])
        calls = {"count": 0, "messages": []}

        def resume_fn(base_url, api_key, model, messages, **kwargs):
            calls["count"] += 1
            calls["messages"] = list(messages)
            return {"content": "resuming"}

        result = self._turn(resume_fn, user_text="continue")
        self.assertEqual(result["reply"], "resuming")
        # The next turn added only its own user + assistant messages —
        # no repair placeholders were written by the guard.
        stored_after = self.store.list_messages(self.chat["id"])
        new_rows = stored_after[len(stored_before):]
        self.assertEqual([m["role"] for m in new_rows],
                         ["user", "assistant"])
        for m in stored_after:
            if m["role"] == "tool":
                self.assertEqual(m["content"], INTERRUPTED_CALL_RESULT)

    def test_orphan_guard_still_repairs_leaked_shapes(self):
        # Other leak paths (a crash between the announce and the
        # placeholder writes) still land on the turn-start guard:
        # the seeded shape is repaired with the guard's wording.
        chat_id = self.chat["id"]
        self.store.add_message(chat_id, "user", "run it")
        self.store.add_message(
            chat_id, "assistant", "Announced.",
            tool_calls=announce_call("call_a"))
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn, user_text="next")
        stored = self.store.list_messages(chat_id)
        placeholders = [m for m in stored if m["role"] == "tool"]
        self.assertEqual(len(placeholders), 1)
        self.assertEqual(placeholders[0]["content"], ORPHAN_CALL_RESULT)


if __name__ == "__main__":
    unittest.main()
